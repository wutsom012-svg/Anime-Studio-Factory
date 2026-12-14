import os
import re
import json
import sys
import html
import time
import base64
import requests
from pathlib import Path

from thai_normalizer import load_pronunciation_dict, normalize_thai_for_tts
from tts_pipeline import generate_scene_audios

GAS_URL = os.getenv("GAS_URL", "").strip()
CF_ACCOUNT_ID = os.getenv("CF_ACCOUNT_ID", "").strip()
CF_API_TOKEN = os.getenv("CF_API_TOKEN", "").strip()
EP_NUMBER = os.getenv("EP_NUMBER", "LATEST").strip()
ASPECT_RATIO = os.getenv("ASPECT_RATIO", "9:16").strip()
VOICE_GENDER = os.getenv("VOICE_GENDER", "FEMALE").upper().strip()
VOICE_RATE = os.getenv("VOICE_RATE", "+6%").strip()
SHOW_SUBTITLES = os.getenv("SHOW_SUBTITLES", "true").lower().strip() == "true"
STYLE_BLUEPRINT_RAW = os.getenv("STYLE_BLUEPRINT", "").strip()

DEFAULT_BLUEPRINT = {
    "font_family": "Kanit",
    "sub_x_pct": 50,
    "sub_y_pct": 84,
    "sub_size": 56,
    "stroke_width": 8.0,
    "sub_color": "#ffffff",
    "sub_stroke": "#09090b",
    "karaoke_style": "pill",
    "karaoke_bg": "#ffd54f",
    "karaoke_text": "#0b1015",
    "badge_show": True,
    "badge_x_pct": 5,
    "badge_y_pct": 4,
    "badge_border": "#38bdf8",
    "timer_show": True,
    "voice_speed": 1.0
}

def load_blueprint(ep: dict) -> dict:
    bp = dict(DEFAULT_BLUEPRINT)
    raw = STYLE_BLUEPRINT_RAW or str(ep.get("style_blueprint") or "").strip()
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                bp.update(parsed)
        except Exception as e:
            print(f"⚠️ STYLE_BLUEPRINT parse warning: {e}", flush=True)
    return bp

def ep_folder_name(ep_str: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9]+", "", ep_str).upper()
    return clean if clean else "EP1"

def fetch_sheet_data() -> dict:
    if not GAS_URL:
        raise ValueError("Missing GAS_URL secret")
    resp = requests.get(f"{GAS_URL}?action=video_series", timeout=35)
    resp.raise_for_status()
    return resp.json()

def pick_episode_from_sheet(data: dict, ep_query: str) -> dict:
    episodes = data.get("episodes", [])
    if not episodes:
        raise RuntimeError("ยังไม่มีข้อมูลตอนในแท็บ video_series")
    if not ep_query or ep_query.upper() == "LATEST":
        return episodes[-1]
    q_norm = re.sub(r"\s+", "", ep_query).lower()
    q_digits = re.sub(r"\D+", "", ep_query)
    for ep in reversed(episodes):
        ep_val = str(ep.get("ep_number", "")).strip()
        if q_norm == re.sub(r"\s+", "", ep_val).lower():
            return ep
        if q_digits and q_digits == re.sub(r"\D+", "", ep_val):
            return ep
    return episodes[-1]

def parse_scenes(ep: dict) -> list:
    raw_json = str(ep.get("scenes_code_json", "") or "").strip()
    scenes = []
    if raw_json:
        try:
            parsed = json.loads(raw_json)
            if isinstance(parsed, list):
                scenes = parsed
            elif isinstance(parsed, dict) and isinstance(parsed.get("scenes"), list):
                scenes = parsed["scenes"]
        except Exception as e:
            print(f"⚠️ scenes_code_json parse warning: {e}", flush=True)

    if not scenes:
        lines = [ln.strip() for ln in re.split(r"[\r\n]+", str(ep.get("voice_script", "") or "")) if ln.strip()]
        for i, ln in enumerate(lines, start=1):
            scenes.append({"scene_no": i, "narration": ln})

    normalized = []
    for idx, s in enumerate(scenes, start=1):
        dial = str(s.get("narration") or s.get("dialogue") or "").strip()
        if not dial:
            continue
        item = dict(s)
        item["scene_no"] = idx
        item["narration"] = dial
        item["highlight"] = str(str() or "").strip()
        if not str():
            words = [w for w in dial.split(" ") if len(w) >= 3]
            item["highlight"] = words[0] if words else dial[:16]
        item["camera_motion"] = str(s.get("camera_motion") or s.get("cameraMotion") or ("zoom_in" if idx % 2 == 1 else "pan_right")).strip()
        item["image_prompt"] = str(s.get("image_prompt") or s.get("imagePrompt") or "").strip()

        mc = s.get("motion_card")
        if not isinstance(mc, dict):
            sys_txt = str(s.get("systemWindow") or "").strip()
            mc = {"type": "system_alert", "title": "SYSTEM ALERT", "text": sys_txt, "accent": "#38bdf8"} if sys_txt else {"type": "none"}
        item["motion_card"] = mc
        normalized.append(item)

    if not normalized:
        raise RuntimeError("ไม่พบข้อความบทพากย์หรือซีนในตอนนี้")
    return normalized




# === [V28.0 CF MULTI-ACCOUNT POOL (STEPS=4)] ===
_CF_DEAD_ACCOUNTS = set()
_CF_POOL_CURSOR = 0

def _load_cf_accounts():
    import re as _re
    accounts = []
    seen = set()

    raw_pool = os.getenv("CF_ACCOUNTS", "").strip()
    if raw_pool:
        for item in _re.split(r"[\n,;]+", raw_pool):
            item = item.strip()
            if ":" in item:
                acc_id, token = item.split(":", 1)
                acc_id, token = acc_id.strip(), token.strip()
                if acc_id and token and acc_id not in seen:
                    accounts.append((acc_id, token))
                    seen.add(acc_id)

    # ดึงบัญชีเก่าจาก CF_ACCOUNT_ID / CF_API_TOKEN มารวมให้ด้วยอัตโนมัติ (ไม่ซ้ำ)
    single_id = os.getenv("CF_ACCOUNT_ID", "").strip()
    single_tk = os.getenv("CF_API_TOKEN", "").strip()
    if single_id and single_tk and single_id not in seen:
        accounts.append((single_id, single_tk))
        seen.add(single_id)

    return accounts

def _generate_image_cf_pool(prompt: str, out_path) -> bool:
    global _CF_POOL_CURSOR
    import base64 as _b64

    accounts = _load_cf_accounts()
    clean_prompt = str(prompt or "").strip()[:1000]
    total = len(accounts)

    if total == 0:
        print("❌ ไม่พบบัญชี Cloudflare ใน CF_ACCOUNTS หรือ CF_ACCOUNT_ID/CF_API_TOKEN", flush=True)
    else:
        for step in range(total):
            idx = (_CF_POOL_CURSOR + step) % total
            if idx in _CF_DEAD_ACCOUNTS:
                continue

            acc_id, token = accounts[idx]
            url = f"https://api.cloudflare.com/client/v4/accounts/{acc_id}/ai/run/@cf/black-forest-labs/flux-1-schnell"
            headers = {
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            }
            payload = {
                "prompt": clean_prompt,
                "steps": 4,
            }

            try:
                print(f"🎨 เจนภาพ FLUX (steps=4) ด้วย Cloudflare บัญชี #{idx + 1}/{total}...", flush=True)
                r = requests.post(url, headers=headers, json=payload, timeout=75)
                if r.status_code == 200:
                    ct = r.headers.get("content-type", "").lower()
                    if "image/" in ct:
                        Path(out_path).write_bytes(r.content)
                    else:
                        data = r.json()
                        img_b64 = (data.get("result") or {}).get("image")
                        if not img_b64:
                            print(f"⚠️ บัญชี #{idx + 1} ตอบกลับไม่มีข้อมูลภาพ", flush=True)
                            continue
                        Path(out_path).write_bytes(_b64.b64decode(img_b64))
                    _CF_POOL_CURSOR = (idx + 1) % total
                    print(f"✅ สำเร็จด้วย Cloudflare บัญชี #{idx + 1}/{total}", flush=True)
                    return True
                elif r.status_code in (401, 403, 429):
                    _CF_DEAD_ACCOUNTS.add(idx)
                    print(f"⚡ บัญชี #{idx + 1} ติด HTTP {r.status_code} (โควต้าเต็ม/คีย์มีปัญหา) -> ข้ามไปบัญชีถัดไปทันที", flush=True)
                else:
                    print(f"⚠️ บัญชี #{idx + 1} ตอบกลับ HTTP {r.status_code}: {r.text[:140]}", flush=True)
            except Exception as ex:
                print(f"⚠️ บัญชี #{idx + 1} error: {ex}", flush=True)

    # สำรองขั้นสุดท้าย: Hugging Face FLUX (ถ้าใส่ HF_TOKEN ไว้ใน Secrets)
    hf_token = os.getenv("HF_TOKEN", "").strip()
    if hf_token:
        try:
            print("🤗 Cloudflare เต็มทุกบัญชี -> สลับไปใช้ Hugging Face FLUX.1-schnell...", flush=True)
            hf_url = "https://router.huggingface.co/hf-inference/models/black-forest-labs/FLUX.1-schnell"
            r_hf = requests.post(
                hf_url,
                headers={"Authorization": f"Bearer {hf_token}", "Content-Type": "application/json"},
                json={"inputs": clean_prompt},
                timeout=90,
            )
            if r_hf.status_code == 200 and "image/" in r_hf.headers.get("content-type", "").lower():
                Path(out_path).write_bytes(r_hf.content)
                print("✅ สำเร็จด้วย Hugging Face FLUX!", flush=True)
                return True
            print(f"⚠️ Hugging Face HTTP {r_hf.status_code}: {r_hf.text[:140]}", flush=True)
        except Exception as ex:
            print(f"⚠️ Hugging Face error: {ex}", flush=True)

    print("❌ เจนภาพไม่สำเร็จ (ทุกบัญชี Cloudflare เต็มหรือคีย์ไม่ถูกต้อง)", flush=True)
    return False
# === [END V28.0 CF MULTI-ACCOUNT POOL] ===

def generate_cf_flux_image(prompt: str, out_path: Path, scene_no: int) -> bool:
    # [V28.0 HOOK] วนหลายบัญชี Cloudflare (steps=4) + Optional HF
    return _generate_image_cf_pool(prompt, out_path)


    if not CF_ACCOUNT_ID or not CF_API_TOKEN:
        print(f"⚠️ ซีน {scene_no}: ไม่พบ CF_ACCOUNT_ID หรือ CF_API_TOKEN ใน GitHub Secrets", flush=True)
        return False

    is_portrait = (ASPECT_RATIO != "16:9")
    img_w, img_h = (768, 1344) if is_portrait else (1344, 768)
    style_suffix = ", modern high-budget anime manhwa art style, Solo Leveling aesthetic, clean crisp lineart, symmetrical eyes, anatomically correct hands and proportions, dramatic cinematic lighting, cel shading, ultra detailed, no text, no watermark"
    full_prompt = (prompt if prompt else "dramatic dark fantasy anime scene, glowing magical aura, high detail") + style_suffix

    url = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/@cf/black-forest-labs/flux-1-schnell"
    headers = {
        "Authorization": f"Bearer {CF_API_TOKEN}",
        "Content-Type": "application/json"
    }
    payload = {"prompt": full_prompt[:950], "steps": 8}

    for attempt in range(1, 4):
        try:
            print(f"🎨 ซีน {scene_no}: กำลังเจนภาพ Cloudflare FLUX 1 Schnell (รอบ {attempt})...", flush=True)
            r = requests.post(url, headers=headers, json=payload, timeout=60)
            if r.status_code == 200:
                ctype = (r.headers.get("content-type") or "").lower()
                if "application/json" in ctype:
                    data = r.json()
                    b64 = (data.get("result") or {}).get("image")
                    if b64:
                        out_path.write_bytes(base64.b64decode(b64))
                        print(f"   ✅ ซีน {scene_no}: เจนภาพสำเร็จ ({out_path.stat().st_size // 1024} KB)", flush=True)
                        return True
                elif len(r.content) > 5000:
                    out_path.write_bytes(r.content)
                    print(f"   ✅ ซีน {scene_no}: เจนภาพสำเร็จ ({len(r.content) // 1024} KB)", flush=True)
                    return True
            print(f"   ⚠️ Cloudflare ตอบกลับ HTTP {r.status_code}: {r.text[:140]}", flush=True)
        except Exception as e:
            print(f"   ⚠️ Cloudflare Error รอบ {attempt}: {str(e)[:100]}", flush=True)
        time.sleep(2.0 * attempt)
    return False

def format_subtitle_html(narration: str, highlight: str, bp: dict) -> str:
    safe_text = html.escape(narration)
    if bp.get("karaoke_style") == "none":
        return safe_text
    safe_hl = html.escape(highlight or "").strip()
    if safe_hl and safe_hl in safe_text:
        return safe_text.replace(safe_hl, f'<span class="hl">{safe_hl}</span>', 1)
    words = safe_text.split(" ")
    if len(words) >= 2:
        return f'<span class="hl">{words[0]}</span> ' + " ".join(words[1:])
    return safe_text

def build_v27_cf_html(ep_id: str, ep_label: str, ep_title: str, scenes: list, timings: list, bp: dict) -> str:
    total_dur = round(sum(t["duration"] for t in timings), 2)
    is_portrait = (ASPECT_RATIO != "16:9")
    stage_w, stage_h = (1080, 1920) if is_portrait else (1280, 720)

    font_name = bp.get("font_family", "Kanit")
    font_q = font_name.replace(" ", "+")
    sub_x = max(10, min(90, float(bp.get("sub_x_pct", 50))))
    sub_y = max(5, min(95, float(bp.get("sub_y_pct", 84))))
    raw_size = int(bp.get("sub_size", 56))
    sub_size = max(54, int(raw_size * 1.48)) if (is_portrait and raw_size < 54) else raw_size
    stroke_w = max(6.0, min(16.0, float(bp.get("stroke_width", 8.0))))
    sub_color = bp.get("sub_color", "#ffffff")
    sub_stroke = bp.get("sub_stroke", "#09090b")
    k_style = bp.get("karaoke_style", "pill")
    k_bg = bp.get("karaoke_bg", "#ffd54f")
    k_text = bp.get("karaoke_text", "#0b1015")
    badge_top = max(1, min(40, float(bp.get("badge_y_pct", 4))))
    badge_border = bp.get("badge_border", "#38bdf8")

    if k_style == "text_color":
        hl_css = f"color: {k_bg}; background: transparent; padding: 0;"
    elif k_style == "pill":
        hl_css = f"background: {k_bg}; color: {k_text}; padding: 2px 16px; border-radius: 12px; -webkit-text-stroke: 0; text-shadow: none;"
    else:
        hl_css = ""

    show_badge = False
    show_timer = False
    b_html = f'<div class="badge">{html.escape(ep_label)} | {html.escape(ep_title)}</div>' if show_badge else '<div></div>'
    t_html = '<div class="timer" id="timerText">00:00</div>' if show_timer else '<div></div>'
    hud_html = f'    <div class="hud-top clip" data-start="0" data-duration="{total_dur}" data-track-index="2"><div class="hud-inner">{b_html}{t_html}</div></div>' if (show_badge or show_timer) else ""

    scene_clips, sub_clips, audio_clips, gsap_lines = [], [], [], []
    for i, (sc, tm) in enumerate(zip(scenes, timings), start=1):
        st, du = tm["start"], tm["duration"]
        img_file = sc.get("image_file", "")
        mc = sc.get("motion_card") or {}
        has_mc = False
        accent = html.escape(str(mc.get("accent") or "#38bdf8"))

        img_html = f'<img class="bg-img" id="img_{i}" src="{img_file}" alt="scene {i}">' if img_file else '<div class="bg-fallback"></div>'
        card_html = ""
        if has_mc:
            mc_title = html.escape(str(mc.get("title") or "SYSTEM NOTIFICATION"))
            mc_text = html.escape(str(mc.get("text") or ""))
            card_html = f"""
        <div class="holo-card" id="card_{i}" style="--accent:{accent}">
          <div class="holo-tag">💠 {mc_title}</div>
          <div class="holo-text">{mc_text}</div>
        </div>"""

        scene_clips.append(f"""    <div class="scene-clip clip" id="scene_{i}" data-start="{st}" data-duration="{du}" data-track-index="0">
      <div class="scene-inner" id="inner_{i}">
        {img_html}
        <div class="vignette"></div>
        {card_html}
      </div>
    </div>""")

        gsap_lines.append(f'      tl.fromTo("#inner_{i}", {{ autoAlpha: 0 }}, {{ autoAlpha: 1, duration: 0.18 }}, {st});')
        if img_file:
            mot = sc.get("camera_motion", "zoom_in")
            if mot == "zoom_out":
                gsap_lines.append(f'      tl.fromTo("#img_{i}", {{ scale: 1.18, x: 0 }}, {{ scale: 1.04, x: 0, duration: {du}, ease: "none" }}, {st});')
            elif mot == "pan_right":
                gsap_lines.append(f'      tl.fromTo("#img_{i}", {{ scale: 1.14, x: -28 }}, {{ scale: 1.14, x: 28, duration: {du}, ease: "none" }}, {st});')
            elif mot == "pan_left":
                gsap_lines.append(f'      tl.fromTo("#img_{i}", {{ scale: 1.14, x: 28 }}, {{ scale: 1.14, x: -28, duration: {du}, ease: "none" }}, {st});')
            else:
                gsap_lines.append(f'      tl.fromTo("#img_{i}", {{ scale: 1.03, y: 0 }}, {{ scale: 1.16, y: -12, duration: {du}, ease: "none" }}, {st});')

        if has_mc:
            gsap_lines.append(f'      tl.fromTo("#card_{i}", {{ y: 36, scale: 0.86, autoAlpha: 0 }}, {{ y: 0, scale: 1, autoAlpha: 1, duration: 0.42, ease: "back.out(1.7)" }}, {round(st + 0.15, 2)});')

        gsap_lines.append(f'      tl.to("#inner_{i}", {{ autoAlpha: 0, duration: 0.16 }}, {max(st, round(st + du - 0.16, 2))});')

        if SHOW_SUBTITLES:
            sub_html = format_subtitle_html(sc.get("narration", ""), str(), bp)
            sub_clips.append(
                f'    <div class="sub-clip clip" id="sub_{i}" data-start="{st}" data-duration="{du}" data-track-index="1">'
                f'<div class="sub-inner" id="subin_{i}"><div class="subtitle-box">{sub_html}</div></div></div>'
            )
            gsap_lines.append(f'      tl.fromTo("#subin_{i}", {{ y: 22, autoAlpha: 0 }}, {{ y: 0, autoAlpha: 1, duration: 0.22, ease: "power2.out" }}, {st});')
            gsap_lines.append(f'      tl.to("#subin_{i}", {{ autoAlpha: 0, duration: 0.12 }}, {max(st, round(st + du - 0.12, 2))});')

        audio_clips.append(
            f'    <audio id="audio_{i}" data-start="{st}" data-duration="{tm["audio_duration"]}" '
            f'data-track-index="3" data-volume="1.0" src="{tm["audio_file"]}"></audio>'
        )

    return f"""<!DOCTYPE html>
<html lang="th">
<head>
  <meta charset="UTF-8">
  <title>{html.escape(ep_label)} — {html.escape(ep_title)}</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link href="https://fonts.googleapis.com/css2?family={font_q}:wght@600;800;900&family=Kanit:wght@600;800;900&display=swap" rel="stylesheet">
  <script src="https://cdn.jsdelivr.net/npm/gsap@3/dist/gsap.min.js"></script>
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ background: #05080f; display: flex; justify-content: center; align-items: center; min-height: 100vh; overflow: hidden; font-family: '{font_name}', 'Kanit', sans-serif; }}
    #stage {{ position: relative; width: {stage_w}px; height: {stage_h}px; background: #05080f; overflow: hidden; color: #fff; }}
    .scene-clip {{ position: absolute; inset: 0; z-index: 5; }}
    .scene-inner {{ position: relative; width: 100%; height: 100%; overflow: hidden; visibility: hidden; background: #090d1a; }}
    .bg-img {{ position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }}
    .bg-fallback {{ position: absolute; inset: 0; background: radial-gradient(circle at 50% 35%, #1e293b, #05080f 80%); }}
    .vignette {{ position: absolute; inset: 0; background: linear-gradient(180deg, rgba(4,7,15,0.55) 0%, rgba(4,7,15,0.08) 30%, rgba(4,7,15,0.18) 65%, rgba(4,7,15,0.88) 100%); pointer-events: none; }}
    .holo-card {{ position: absolute; top: 18%; left: 50%; width: {880 if is_portrait else 780}px; margin-left: {-440 if is_portrait else -390}px; background: rgba(10, 18, 34, 0.88); border: 2px solid var(--accent); border-left: 12px solid var(--accent); border-radius: 18px; padding: 24px 30px; box-shadow: 0 20px 50px rgba(0,0,0,0.65); z-index: 15; }}
    .holo-tag {{ font-size: 22px; font-weight: 800; letter-spacing: 2px; color: var(--accent); margin-bottom: 8px; }}
    .holo-text {{ font-size: {38 if is_portrait else 32}px; font-weight: 900; color: #fef08a; line-height: 1.3; }}
    .hud-top {{ position: absolute; top: {badge_top}%; left: 40px; right: 40px; z-index: 40; }}
    .hud-inner {{ display: flex; justify-content: space-between; align-items: center; }}
    .badge {{ background: rgba(10,15,28,0.85); border: 2px solid {badge_border}; padding: 10px 22px; border-radius: 14px; font-size: {26 if is_portrait else 22}px; font-weight: 800; color: {badge_border}; max-width: 72%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
    .timer {{ font-size: {28 if is_portrait else 22}px; font-weight: 800; color: #facc15; background: rgba(10,15,28,0.85); padding: 10px 20px; border-radius: 14px; border: 2px solid #facc15; }}
    .sub-clip {{ position: absolute; inset: 0; pointer-events: none; z-index: 35; }}
    .sub-inner {{ position: absolute; top: {sub_y}%; left: {sub_x}%; width: {940 if is_portrait else 1100}px; margin-left: {-470 if is_portrait else -550}px; margin-top: -60px; visibility: hidden; }}
    .subtitle-box {{ text-align: center; font-size: {sub_size}px; font-weight: 900; line-height: 1.38; color: {sub_color}; -webkit-text-stroke: {max(2, round(stroke_w * 0.45, 1))}px {sub_stroke}; paint-order: stroke fill; text-shadow: 0 6px 20px rgba(0,0,0,0.95), 0 0 {max(3, round(stroke_w))}px {sub_stroke}; }}
    .hl {{ {hl_css} }}
  



/* [V28.2 CLEAN WHITE SUBTITLE - NO YELLOW KARAOKE PILL] */
[class*="sub"] span, [id*="sub"] span,
[class*="cap"] span, [id*="cap"] span,
[class*="narr"] span, [id*="narr"] span,
[class*="karaoke"] span, [id*="karaoke"] span,
[class*="word"], [class*="chunk"], [class*="highlight"], [class*="hl-"],
mark {{
  background: transparent !important;
  background-color: transparent !important;
  background-image: none !important;
  box-shadow: none !important;
  border: none !important;
  border-radius: 0 !important;
  padding: 0 !important;
  color: #FFFFFF !important;
  -webkit-text-fill-color: #FFFFFF !important;
}}
/* [END V28.2 CLEAN WHITE SUBTITLE] */




/* [V28.8 CINEMA CLEAN SUBTITLE] */
.subtitle, .subtitles, .sub-box, .subtitle-box, .sub-wrap, .subtitle-wrap,
.caption, .captions, .cap-box, .caption-box, .narration, .narration-box,
.karaoke-box, #subtitle, #subtitles, #sub-box, #subtitle-box, #caption, #caption-box, #narration,
[class*="subtitle"], [id*="subtitle"], [class*="caption"], [id*="caption"], [class*="sub-box"], [id*="sub-box"] {{
  top: auto !important;
  bottom: 3.2% !important;
  height: auto !important;
  max-height: 26% !important;
  overflow: visible !important;
  -webkit-line-clamp: unset !important;
  transform: none !important;
  box-sizing: border-box !important;
  width: 82% !important;
  max-width: 82% !important;
  left: 50% !important;
  margin-left: -41% !important;
  padding: 0 2% !important;
  margin-bottom: 0 !important;
  font-family: 'Noto Sans Thai', 'Sarabun', 'IBM Plex Sans Thai', 'Prompt', sans-serif !important;
  font-weight: 600 !important;
  letter-spacing: 0.015em !important;
  word-break: break-word !important;
  overflow-wrap: break-word !important;
  text-wrap: balance;
  paint-order: stroke fill !important;
}}
@media (min-aspect-ratio: 1/1) {{
  .subtitle, .subtitles, .sub-box, .subtitle-box, .sub-wrap, .subtitle-wrap,
  .caption, .captions, .cap-box, .caption-box, .narration, .narration-box,
  .karaoke-box, #subtitle, #subtitles, #sub-box, #subtitle-box, #caption, #caption-box, #narration,
  [class*="subtitle"], [id*="subtitle"], [class*="caption"], [id*="caption"], [class*="sub-"], [id*="sub-"],
  [class*="subtitle"] *, [id*="subtitle"] *, [class*="caption"] *, [id*="caption"] *, [class*="sub-"] *, [id*="sub-"] * {{
    font-family: 'Noto Sans Thai', 'Sarabun', 'IBM Plex Sans Thai', 'Prompt', sans-serif !important;
    font-weight: 600 !important;
    font-size: clamp(20px, 3.0vh, 33px) !important;
    line-height: 1.38 !important;
    -webkit-text-stroke: 3.5px rgba(0, 0, 0, 0.88) !important;
    text-shadow: 0 2px 10px rgba(0, 0, 0, 0.92), 0 0 4px rgba(0, 0, 0, 0.95) !important;
  }}
}}
@media (max-aspect-ratio: 1/1) {{
  .subtitle, .subtitles, .sub-box, .subtitle-box, .sub-wrap, .subtitle-wrap,
  .caption, .captions, .cap-box, .caption-box, .narration, .narration-box,
  .karaoke-box, #subtitle, #subtitles, #sub-box, #subtitle-box, #caption, #caption-box, #narration,
  [class*="subtitle"], [id*="subtitle"], [class*="caption"], [id*="caption"], [class*="sub-"], [id*="sub-"] {{
    bottom: 6% !important;
    width: 88% !important;
    max-width: 88% !important;
    left: 50% !important;
    margin-left: -44% !important;
  }}
  .subtitle, .subtitles, .sub-box, .subtitle-box, .sub-wrap, .subtitle-wrap,
  .caption, .captions, .cap-box, .caption-box, .narration, .narration-box,
  .karaoke-box, #subtitle, #subtitles, #sub-box, #subtitle-box, #caption, #caption-box, #narration,
  [class*="subtitle"], [id*="subtitle"], [class*="caption"], [id*="caption"], [class*="sub-"], [id*="sub-"],
  [class*="subtitle"] *, [id*="subtitle"] *, [class*="caption"] *, [id*="caption"] *, [class*="sub-"] *, [id*="sub-"] * {{
    font-family: 'Noto Sans Thai', 'Sarabun', 'IBM Plex Sans Thai', 'Prompt', sans-serif !important;
    font-weight: 600 !important;
    font-size: clamp(22px, 2.15vh, 38px) !important;
    line-height: 1.38 !important;
    -webkit-text-stroke: 4px rgba(0, 0, 0, 0.88) !important;
    text-shadow: 0 2px 10px rgba(0, 0, 0, 0.92), 0 0 4px rgba(0, 0, 0, 0.95) !important;
  }}
}}
/* [END V28.8 CINEMA CLEAN SUBTITLE] */
</style>
</head>
<body>
  <div id="stage" data-composition-id="{ep_id}" data-start="0" data-duration="{total_dur}" data-width="{stage_w}" data-height="{stage_h}">
{chr(10).join(scene_clips)}
{hud_html}
{chr(10).join(sub_clips)}
{chr(10).join(audio_clips)}
    <script>
      const totalDur = {total_dur};
      const tl = gsap.timeline({{ paused: true }});
      const clock = {{ t: 0 }};
      tl.to(clock, {{
        t: totalDur,
        duration: totalDur,
        ease: "none",
        onUpdate: () => {{
          const tEl = document.getElementById("timerText");
          if (tEl) {{
            const rem = Math.max(0, Math.ceil(totalDur - clock.t));
            tEl.innerText = String(Math.floor(rem / 60)).padStart(2, "0") + ":" + String(rem % 60).padStart(2, "0");
          }}
        }}
      }}, 0);
{chr(10).join(gsap_lines)}
      window.__timelines = window.__timelines || {{}};
      window.__timelines["{ep_id}"] = tl;
    </script>
  </div>
<!-- [V28.8 AUTOFIT JS] -->
<script>
(function() {{
  var busy = false;
  function fitSubs() {{
    if (busy) return;
    busy = true;
    try {{
      var vh = window.innerHeight || 1080;
      var vw = window.innerWidth || 1920;
      var isLand = vw >= vh;
      var maxBot = vh * (isLand ? 0.965 : 0.94);
      var maxH = vh * (isLand ? 0.24 : 0.24);
      var sels = '[class*="sub"],[id*="sub"],[class*="cap"],[id*="cap"],[class*="narr"],[id*="narr"],[class*="karaoke"],[id*="karaoke"]';
      var nodes = document.querySelectorAll(sels);
      nodes.forEach(function(el) {{
        var txt = (el.innerText || '').trim();
        if (!txt || txt.length < 4) return;
        var cs = window.getComputedStyle(el);
        if (cs.display === 'none' || cs.visibility === 'hidden' || cs.opacity === '0') return;
        if (el.offsetHeight < 12) return;
        var rect = el.getBoundingClientRect();
        if (rect.top < vh * 0.45 && rect.height > vh * 0.5) return;
        if (isLand && (cs.position === 'absolute' || cs.position === 'fixed')) {{
          el.style.setProperty('top', 'auto', 'important');
          el.style.setProperty('bottom', '3.2%', 'important');
          el.style.setProperty('transform', 'none', 'important');
        }}
        rect = el.getBoundingClientRect();
        var fs = parseFloat(cs.fontSize) || (isLand ? 30 : 34);
        var guard = 0;
        while ((rect.bottom > maxBot || rect.height > maxH) && fs > 17 && guard < 18) {{
          fs = Math.max(17, Math.floor(fs * 0.92));
          el.style.setProperty('font-size', fs + 'px', 'important');
          el.style.setProperty('line-height', '1.32', 'important');
          rect = el.getBoundingClientRect();
          guard++;
        }}
      }});
    }} finally {{
      busy = false;
    }}
  }}
  window.addEventListener('load', fitSubs);
  new MutationObserver(fitSubs).observe(document.documentElement, {{ childList: true, subtree: true, characterData: true }});
  setInterval(fitSubs, 200);
}})();
</script>
<!-- [END V28.8 AUTOFIT JS] -->
</body>
</html>
"""

def main():
    print(f"📡 Fetching episode '{EP_NUMBER}' from Google Sheets (Voice={VOICE_GENDER})...", flush=True)
    sheet_data = fetch_sheet_data()
    ep = pick_episode_from_sheet(sheet_data, EP_NUMBER)
    bp = load_blueprint(ep)
    ep_label = str(ep.get("ep_number") or EP_NUMBER).strip()
    ep_title = str(ep.get("episode_title") or ep_label).strip()

    scenes = parse_scenes(ep)
    pron_rules = load_pronunciation_dict(sheet_data.get("glossary", []))
    for sc in scenes:
        sc["tts_text"] = normalize_thai_for_tts(sc.get("narration", ""), pron_rules)

    ep_dir_name = ep_folder_name(ep_label)
    ep_dir = Path("episodes") / ep_dir_name
    img_dir = ep_dir / "images"
    img_dir.mkdir(parents=True, exist_ok=True)

    gh_env = os.getenv("GITHUB_ENV")
    if gh_env:
        with open(gh_env, "a", encoding="utf-8") as f:
            f.write(f"EP_DIR={ep_dir_name}\n")
            f.write(f"EP_LABEL={ep_label}\n")

    # เจนภาพอนิเมะทุกซีนด้วย Cloudflare FLUX 1 Schnell
    ok_imgs = 0
    for sc in scenes:
        fname = f"s{sc['scene_no']:02d}.jpg"
        out_img = img_dir / fname
        if generate_cf_flux_image(sc.get("image_prompt", ""), out_img, sc["scene_no"]):
            sc["image_file"] = f"images/{fname}"
            ok_imgs += 1
        else:
            sc["image_file"] = ""
    print(f"🖼️ เจนภาพอนิเมะสำเร็จ {ok_imgs}/{len(scenes)} ซีน", flush=True)

    spd_val = float(bp.get("voice_speed", 1.0))
    rate_pct = int(round((spd_val - 1.0) * 100))
    eff_rate = f"{rate_pct:+d}%" if rate_pct != 0 else VOICE_RATE

    timings = generate_scene_audios(scenes, ep_dir / "audio", voice_gender=VOICE_GENDER, rate=eff_rate)
    html_out = build_v27_cf_html(ep_dir_name.lower(), ep_label, ep_title, scenes, timings, bp)
    (ep_dir / "index.html").write_text(html_out, encoding="utf-8")
    print(f"✅ พร้อมเรนเดอร์ V27.5 Cloudflare FLUX: episodes/{ep_dir_name}/index.html ({len(scenes)} ซีน, {sum(t['duration'] for t in timings):.2f}s)", flush=True)




# === [V28.8 VOICE ENGINE & CLEAN EQ] ===
_V288_GEMINI_TTS_CURSOR = 0
_V288_GEMINI_TTS_DEAD = False

def _v288_resolve_voice_cfg(default_voice=None):
    tone = str(os.getenv("VOICE_TONE", "DOCUMENTARY_NATURAL") or "DOCUMENTARY_NATURAL").upper()
    gender = str(os.getenv("VOICE_GENDER", "FEMALE") or "FEMALE").upper()
    base_voice = default_voice or ("th-TH-NiwatNeural" if ("MALE" in gender and "FEMALE" not in gender) else "th-TH-PremwadeeNeural")

    if "GEMINI_TTS_DEEP" in tone:
        return "GEMINI_DEEP", "th-TH-NiwatNeural", "-5%", "+0Hz", "Gemini AI เสียงชายสุขุม (Charon -> Fallback Niwat)"
    if "GEMINI_TTS_FEMALE" in tone:
        return "GEMINI_FEMALE", "th-TH-PremwadeeNeural", "-2%", "+0Hz", "Gemini AI เสียงหญิงนุ่มนวล (Aoede -> Fallback Premwadee)"
    if "DOCUMENTARY" in tone or "DEEP" in tone:
        return "EDGE", "th-TH-NiwatNeural", "-5%", "+0Hz", "โทนสารคดี/พระไตรปิฎกธรรมชาติ (Niwat -5%, 0Hz ไม่ดัดเสียง)"
    if "ANIME" in tone or "ACTION" in tone:
        return "EDGE", base_voice, "+10%", "+0Hz", f"โทนสปอยล์อนิเมะกระชับ ({base_voice} +10%, 0Hz)"
    if "STORY" in tone or "BRIGHT" in tone:
        return "EDGE", "th-TH-PremwadeeNeural", "+4%", "+0Hz", "โทนเล่านิทานสดใส (Premwadee +4%, 0Hz)"
    return "EDGE", base_voice, "+0%", "+0Hz", f"โทนปกติ ({base_voice})"

def _v288_try_gemini_tts(text, out_path, style_mode):
    global _V288_GEMINI_TTS_CURSOR, _V288_GEMINI_TTS_DEAD
    if _V288_GEMINI_TTS_DEAD:
        return False
    raw_keys = os.getenv("GEMINI_API_KEYS", "").strip()
    keys = [k.strip() for k in raw_keys.split(",") if k.strip()]
    if not keys:
        return False

    import base64 as _b64
    import subprocess as _sp
    _orig_run = getattr(_sp, "_v288_orig_run", _sp.run)

    voice_name = "Charon" if style_mode == "GEMINI_DEEP" else "Aoede"
    style_hint = (
        "อ่านออกเสียงภาษาไทยด้วยน้ำเสียงทุ้มนุ่ม สุขุม อบอุ่น จังหวะพอดีเหมือนนักเล่าสารคดีมืออาชีพ: "
        if style_mode == "GEMINI_DEEP"
        else "อ่านออกเสียงภาษาไทยด้วยน้ำเสียงนุ่มนวล ชัดเจน ฟังสบาย เป็นธรรมชาติ: "
    )
    api_base = "https" + "://generativelanguage.googleapis.com/v1beta/models"
    mdl = "gemini-2.5-flash-preview-tts"

    for step in range(len(keys)):
        idx = (_V288_GEMINI_TTS_CURSOR + step) % len(keys)
        key = keys[idx]
        url = f"{api_base}/{mdl}:generateContent?key={key}"
        payload = {
            "contents": [{"parts": [{"text": style_hint + str(text).strip()}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {
                        "prebuiltVoiceConfig": {"voiceName": voice_name}
                    }
                }
            }
        }
        try:
            r = requests.post(url, json=payload, timeout=45)
            if r.status_code == 200:
                cands = r.json().get("candidates") or []
                parts = (cands[0].get("content") or {}).get("parts") or [] if cands else []
                for pt in parts:
                    inline = pt.get("inlineData") or pt.get("inline_data")
                    if inline and inline.get("data"):
                        pcm_bytes = _b64.b64decode(inline["data"])
                        p_out = Path(out_path)
                        pcm_tmp = p_out.with_suffix(".v288.pcm")
                        pcm_tmp.write_bytes(pcm_bytes)
                        ff = _orig_run(
                            ["ffmpeg", "-y", "-v", "error", "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", str(pcm_tmp), "-c:a", "libmp3lame", "-b:a", "192k", str(p_out)],
                            capture_output=True, text=True, timeout=30
                        )
                        pcm_tmp.unlink(missing_ok=True)
                        if ff.returncode == 0 and p_out.exists() and p_out.stat().st_size > 400:
                            _V288_GEMINI_TTS_CURSOR = (idx + 1) % len(keys)
                            return True
            elif r.status_code == 404:
                _V288_GEMINI_TTS_DEAD = True
                print("⚠️ Gemini TTS ไม่รองรับบนคีย์นี้ (404) -> สลับกลับ Edge-TTS ธรรมชาติ", flush=True)
                return False
            elif r.status_code == 429:
                print(f"⚠️ Gemini TTS คีย์ #{idx + 1} ติดโควต้า (429) -> ลองคีย์ถัดไป", flush=True)
            else:
                print(f"⚠️ Gemini TTS HTTP {r.status_code}", flush=True)
        except Exception as ex:
            print(f"⚠️ Gemini TTS error: {ex}", flush=True)

    _V288_GEMINI_TTS_DEAD = True
    print("⚡ Gemini TTS เต็มทุกคีย์ -> สลับกลับ Edge-TTS ธรรมชาติทันที", flush=True)
    return False

def _v288_apply_clean_eq(audio_path):
    if str(os.getenv("AUDIO_PODCAST_EQ", "true")).lower() not in ("1", "true", "yes", "on"):
        return
    import shutil as _shutil
    import subprocess as _sp
    p = Path(audio_path)
    if not p.exists() or p.stat().st_size < 400:
        return
    tmp_p = p.with_name(p.stem + "_v288eq" + p.suffix)
    # EQ แบบนุ่มสะอาด ไม่เร่งเบสจนอู้อี้
    af = "highpass=f=80,acompressor=threshold=-20dB:ratio=2:attack=20:release=200:makeup=1.5,alimiter=limit=0.95"
    _orig_run = getattr(_sp, "_v288_orig_run", _sp.run)
    try:
        r = _orig_run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(p), "-af", af, "-c:a", "libmp3lame", "-b:a", "192k", str(tmp_p)],
            capture_output=True, text=True, timeout=60
        )
        if r.returncode == 0 and tmp_p.exists() and tmp_p.stat().st_size > 400:
            _shutil.move(str(tmp_p), str(p))
        else:
            tmp_p.unlink(missing_ok=True)
    except Exception:
        tmp_p.unlink(missing_ok=True)

def _v288_install_tts_hooks():
    import subprocess as _sp
    try:
        import edge_tts as _et
        if not getattr(_et.Communicate, "_v288_wrapped", False):
            _OrigComm = _et.Communicate
            class _V288Communicate(_OrigComm):
                _v288_wrapped = True
                def __init__(self, text, voice="th-TH-PremwadeeNeural", *args, **kwargs):
                    engine, v, rate, pitch, label = _v288_resolve_voice_cfg(voice)
                    self._v288_text = text
                    self._v288_engine = engine
                    kwargs["rate"] = rate
                    kwargs["pitch"] = pitch
                    if not getattr(_V288Communicate, "_logged_once", False):
                        eq_on = str(os.getenv("AUDIO_PODCAST_EQ", "true")).lower() in ("1", "true", "yes", "on")
                        print(f"🎙️ [V28.8 Voice] {label} | Clean EQ: {'ON' if eq_on else 'OFF'}", flush=True)
                        _V288Communicate._logged_once = True
                    super().__init__(text, v, *args, **kwargs)
                async def save(self, audio_fname, *args, **kwargs):
                    if self._v288_engine.startswith("GEMINI_"):
                        if _v288_try_gemini_tts(self._v288_text, audio_fname, self._v288_engine):
                            _v288_apply_clean_eq(audio_fname)
                            return
                    res = await super().save(audio_fname, *args, **kwargs)
                    _v288_apply_clean_eq(audio_fname)
                    return res
            _et.Communicate = _V288Communicate
            if "Communicate" in globals():
                globals()["Communicate"] = _V288Communicate
    except Exception:
        pass

    if not getattr(_sp, "_v288_run_wrapped", False):
        _sp._v288_orig_run = _sp.run
        _sp._v288_cli_logged = False
        def _v288_run(cmd, *args, **kwargs):
            is_edge_list = isinstance(cmd, (list, tuple)) and any("edge-tts" in str(x) or "edge_tts" in str(x) for x in cmd[:3])
            if is_edge_list:
                cmd_list = [str(x) for x in cmd]
                cur_voice = None
                out_media = None
                txt_arg = None
                new_cmd = []
                i = 0
                while i < len(cmd_list):
                    tok = cmd_list[i]
                    if tok in ("--voice", "-v") and i + 1 < len(cmd_list):
                        cur_voice = cmd_list[i + 1]; i += 2; continue
                    if tok.startswith("--voice="):
                        cur_voice = tok.split("=", 1)[1]; i += 1; continue
                    if tok in ("--rate", "--pitch") and i + 1 < len(cmd_list):
                        i += 2; continue
                    if tok.startswith("--rate=") or tok.startswith("--pitch="):
                        i += 1; continue
                    if tok in ("--text", "-t") and i + 1 < len(cmd_list):
                        txt_arg = cmd_list[i + 1]
                    elif tok.startswith("--text="):
                        txt_arg = tok.split("=", 1)[1]
                    if tok == "--write-media" and i + 1 < len(cmd_list):
                        out_media = cmd_list[i + 1]
                    elif tok.startswith("--write-media="):
                        out_media = tok.split("=", 1)[1]
                    new_cmd.append(tok)
                    i += 1
                engine, v, rate, pitch, label = _v288_resolve_voice_cfg(cur_voice)
                if not _sp._v288_cli_logged:
                    eq_on = str(os.getenv("AUDIO_PODCAST_EQ", "true")).lower() in ("1", "true", "yes", "on")
                    print(f"🎙️ [V28.8 Voice CLI] {label} | Clean EQ: {'ON' if eq_on else 'OFF'}", flush=True)
                    _sp._v288_cli_logged = True
                if engine.startswith("GEMINI_") and txt_arg and out_media:
                    if _v288_try_gemini_tts(txt_arg, out_media, engine):
                        _v288_apply_clean_eq(out_media)
                        return _sp.CompletedProcess(cmd, 0, "", "")
                new_cmd.extend(["--voice", v, f"--rate={rate}", f"--pitch={pitch}"])
                res = _sp._v288_orig_run(new_cmd, *args, **kwargs)
                if res.returncode == 0 and out_media:
                    _v288_apply_clean_eq(out_media)
                return res
            return _sp._v288_orig_run(cmd, *args, **kwargs)
        _sp.run = _v288_run
        _sp._v288_run_wrapped = True

_v288_install_tts_hooks()
# === [END V28.8 VOICE ENGINE & CLEAN EQ] ===

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"❌ V27.5 Failed: {e}", file=sys.stderr, flush=True)
        sys.exit(1)
