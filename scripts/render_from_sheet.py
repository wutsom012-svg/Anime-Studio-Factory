import os
import re
import json
import sys
import html
import time
import base64
import requests

# === [V8.9.7 PURE_THAI_TTS_GUARD START] ===



# === [V8.9.7 PURE_THAI_TTS_GUARD END] ===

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
import threading as _rfs_th
_CF_POOL_LOCK = _rfs_th.Lock()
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
    clean_prompt = re.sub(r"[\u0E00-\u0E7F]+", " ", str(prompt or ""))
    clean_prompt = re.sub(r"\s+", " ", clean_prompt).strip(" ,.")
    if clean_prompt and "no text" not in clean_prompt.lower():
        clean_prompt += ", no text, no watermark, no letters"
    clean_prompt = clean_prompt[:1000]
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

# === [V9.0 HYBRID_NANO_BANANA_ANIME START] ===
_v90_orig_img__generate_image_cf_pool = _generate_image_cf_pool
def _generate_image_cf_pool(*args, **kwargs):
    import inspect as _insp, os as _os, sys as _sys
    from pathlib import Path as _Path
    try:
        if str(_Path(__file__).resolve().parent) not in _sys.path:
            _sys.path.insert(0, str(_Path(__file__).resolve().parent))
        from nano_banana_hybrid import try_generate_hybrid_image as _v90_try_nb
        _ba = _insp.signature(_v90_orig_img__generate_image_cf_pool).bind_partial(*args, **kwargs)
        _ba.apply_defaults()
        _am = _ba.arguments
        _pr = next((_am[k] for k in _am if any(w in k.lower() for w in ("prompt", "desc"))), "")
        _ap = next((_am[k] for k in _am if any(w in k.lower() for w in ("out", "path", "img", "file", "dest", "png", "jpg"))), None)
        _ar = next((_am[k] for k in _am if any(w in k.lower() for w in ("aspect", "ratio"))), _os.environ.get("ASPECT_RATIO", "9:16"))
        _cat = next((_am[k] for k in _am if any(w in k.lower() for w in ("cat", "shot_type", "kind"))), "")
        _nar = next((_am[k] for k in _am if any(w in k.lower() for w in ("narr", "caption", "spoken"))), "")
        for _v in _am.values():
            if isinstance(_v, dict):
                _cat = _cat or _v.get("shot_category", "")
                _nar = _nar or _v.get("narration", "") or _v.get("text", "")
        if _pr and _ap and _v90_try_nb(str(_pr), _ap, studio="anime", narration=str(_nar or ""), shot_category=str(_cat or ""), aspect_ratio=str(_ar or "9:16")):
            return True
    except Exception as _nbe:
        print(f"⚠️ [V9.0 Nano Banana hook fallback -> FLUX] {str(_nbe)[:90]}", flush=True)
    return _v90_orig_img__generate_image_cf_pool(*args, **kwargs)
# === [V9.0 HYBRID_NANO_BANANA_ANIME END] ===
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
    raw = str(narration or "").strip()
    try:
        from pythainlp.tokenize import word_tokenize as _th_tok
        tokens = _th_tok(raw, engine="newmm", keep_whitespace=True)
        safe_text = "<wbr>".join(html.escape(tok) for tok in tokens)
    except Exception:
        safe_text = html.escape(raw)
    if bp.get("karaoke_style") == "none":
        return safe_text
    safe_hl = html.escape(highlight or "").strip()
    if safe_hl and safe_hl in safe_text:
        return safe_text.replace(safe_hl, f'<span class="hl">{safe_hl}</span>', 1)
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






/* [V29.0 PRESET SUBTITLE] */
[data-v290-sub-box="1"] {{
  position: absolute !important;
  left: 0 !important;
  right: 0 !important;
  top: auto !important;
  width: 100% !important;
  max-width: 100% !important;
  height: auto !important;
  margin: 0 !important;
  transform: none !important;
  box-sizing: border-box !important;
  display: block !important;
  text-align: center !important;
  overflow: visible !important;
  -webkit-line-clamp: unset !important;
  font-family: 'Noto Sans Thai', 'Sarabun', 'IBM Plex Sans Thai', 'Prompt', sans-serif !important;
  font-weight: 600 !important;
  letter-spacing: 0.015em !important;
  word-break: keep-all !important;
  overflow-wrap: break-word !important;
  text-wrap: balance;
  paint-order: stroke fill !important;
  text-shadow: 0 2px 10px rgba(0, 0, 0, 0.92), 0 0 4px rgba(0, 0, 0, 0.95) !important;
}}
[data-v290-sub-box="1"] * {{
  font-family: inherit !important;
  font-weight: inherit !important;
  font-size: inherit !important;
  line-height: inherit !important;
  -webkit-text-stroke: inherit !important;
  text-shadow: inherit !important;
  paint-order: stroke fill !important;
  position: static !important;
  left: auto !important;
  right: auto !important;
  top: auto !important;
  bottom: auto !important;
  margin-left: 0 !important;
  margin-right: 0 !important;
  transform: none !important;
  max-width: 100% !important;
}}
/* [END V29.0 PRESET SUBTITLE] */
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
<!-- [V29.0 PRESET LAYOUT JS] -->
<script>
(function() {{
  var PRESETS = {{"9:16": {{"fontSize": 42, "minFontSize": 28, "bottom": "10%", "sidePadding": "7%", "lineHeight": "1.38", "stroke": "4px", "maxHeightRatio": 0.22}}, "16:9": {{"fontSize": 32, "minFontSize": 22, "bottom": "4.5%", "sidePadding": "10%", "lineHeight": "1.35", "stroke": "3px", "maxHeightRatio": 0.2}}}};
  var busy = false;

  function findOuterSubBoxes() {{
    var sels = '[class*="subtitle"],[id*="subtitle"],[class*="caption"],[id*="caption"],[class*="sub-box"],[id*="sub-box"],[class*="sub-wrap"],[id*="sub-wrap"],[class*="karaoke"],[id*="karaoke"],[class*="narr"],[id*="narr"],.sub,.subs,#sub,#subs';
    var all = Array.prototype.slice.call(document.querySelectorAll(sels));
    var vh = window.innerHeight || 1080;
    var valid = all.filter(function(el) {{
      if (!el || el.tagName === 'SCRIPT' || el.tagName === 'STYLE' || el.tagName === 'SVG') return false;
      var txt = (el.innerText || '').trim();
      if (txt.length < 2) return false;
      var cs = window.getComputedStyle(el);
      if (cs.display === 'none' || cs.visibility === 'hidden') return false;
      var r = el.getBoundingClientRect();
      // ข้ามกล่องคลุมทั้งหน้าจอ (stage/scene wrapper)
      if (r.height > vh * 0.65 && r.top < vh * 0.25) return false;
      return true;
    }});
    // เลือกเฉพาะกล่องซับชั้นนอกสุด (ไม่เอา span/div ลูกข้างใน)
    return valid.filter(function(el) {{
      return !valid.some(function(other) {{ return other !== el && other.contains(el); }});
    }});
  }}

  function applyPresetLayout() {{
    if (busy) return;
    busy = true;
    try {{
      var boxes = findOuterSubBoxes();
      boxes.forEach(function(box) {{
        var parent = box.offsetParent || document.documentElement;
        var vw = (parent && parent.clientWidth > 100) ? parent.clientWidth : (window.innerWidth || 1080);
        var vh = (parent && parent.clientHeight > 100) ? parent.clientHeight : (window.innerHeight || 1920);
        var mode = (vw >= vh) ? '16:9' : '9:16';
        var cfg = PRESETS[mode];
        var txt = (box.innerText || '').trim();
        var sig = mode + '|' + vw + 'x' + vh + '|' + txt;

        if (box.getAttribute('data-v290-sig') === sig) return;

        box.setAttribute('data-v290-sub-box', '1');
        box.style.setProperty('bottom', cfg.bottom, 'important');
        box.style.setProperty('padding', '0 ' + cfg.sidePadding, 'important');
        box.style.setProperty('line-height', cfg.lineHeight, 'important');
        box.style.setProperty('-webkit-text-stroke', cfg.stroke + ' rgba(0, 0, 0, 0.88)', 'important');

        var fs = cfg.fontSize;
        box.style.setProperty('font-size', fs + 'px', 'important');

        // ย่อขนาดเฉพาะซีนที่ยาวเกินเพดานความสูงของ Preset นั้น
        var maxH = vh * cfg.maxHeightRatio;
        var guard = 0;
        while (box.getBoundingClientRect().height > maxH && fs > cfg.minFontSize && guard < 16) {{
          fs = Math.max(cfg.minFontSize, fs - 2);
          box.style.setProperty('font-size', fs + 'px', 'important');
          guard++;
        }}

        box.setAttribute('data-v290-sig', sig);
      }});
    }} finally {{
      busy = false;
    }}
  }}

  window.addEventListener('load', applyPresetLayout);
  window.addEventListener('resize', applyPresetLayout);
  new MutationObserver(applyPresetLayout).observe(document.documentElement, {{ childList: true, subtree: true, characterData: true }});
  setInterval(applyPresetLayout, 180);
}})();
</script>
<!-- [END V29.0 PRESET LAYOUT JS] -->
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

    # === [V9.2 STEP_C SINGLE_SHOT_TTS PREBUILD START] ===
    try:
        import os as _ss_os, sys as _ss_sys
        from pathlib import Path as _ss_Path
        if str(_ss_Path(__file__).resolve().parent) not in _ss_sys.path:
            _ss_sys.path.insert(0, str(_ss_Path(__file__).resolve().parent))
        from single_shot_tts import generate_single_shot_episode_audio as _v92_ss_gen
        if _ss_os.environ.get('DISABLE_SINGLE_SHOT_TTS', '').lower() not in ('1', 'true'):
            _ss_texts = [
                (sc.get('narration') or sc.get('voice_text') or sc.get('text') or sc.get('subtitle') or sc.get('thai_text') or sc.get('script') or sc.get('line') or '')
                if isinstance(sc, dict) else str(sc)
                for sc in scenes
            ]
            _v92_ss_gen(_ss_texts, ep_dir / 'audio', gender=VOICE_GENDER, mode='ANIME')
    except Exception as _sse:
        print(f'⚠️ [V9.2 Single-Shot prebuild] fallback to per-scene: {str(_sse)[:90]}', flush=True)
    # === [V9.2 STEP_C SINGLE_SHOT_TTS PREBUILD END] ===
    timings = generate_scene_audios(scenes, ep_dir / "audio", voice_gender=VOICE_GENDER, rate=eff_rate)
    # === [V9.2 STEP_C KARAOKE_MAP_SYNC START] ===
    try:
        import json as _k_json, os as _k_os, sys as _k_sys
        from pathlib import Path as _k_Path
        if str(_k_Path(__file__).resolve().parent) not in _k_sys.path:
            _k_sys.path.insert(0, str(_k_Path(__file__).resolve().parent))
        from single_shot_tts import build_karaoke_map_for_scenes as _v92_build_kmap
        _k_texts = [
            (sc.get('narration') or sc.get('voice_text') or sc.get('text') or sc.get('subtitle') or sc.get('thai_text') or sc.get('script') or sc.get('line') or '')
            if isinstance(sc, dict) else str(sc)
            for sc in scenes
        ]
        _k_audios = [
            (ep_dir / 'audio' / str(t.get('file') or f's{i:02d}.mp3')) if isinstance(t, dict) else (ep_dir / 'audio' / f's{i:02d}.mp3')
            for i, t in enumerate(timings, start=1)
        ]
        _k_show = _k_os.environ.get('SHOW_SUBTITLES', 'true').strip().lower() not in ('false', '0', 'no', 'off')
        _k_map = _v92_build_kmap(_k_texts, _k_audios, category='anime', enabled=_k_show)
        (ep_dir / 'karaoke_map.json').write_text(_k_json.dumps(_k_map, ensure_ascii=False), encoding='utf-8')
    except Exception as _kse:
        print(f'⚠️ [V9.2 Karaoke map sync] skip: {str(_kse)[:90]}', flush=True)
    # === [V9.2 STEP_C KARAOKE_MAP_SYNC END] ===
    html_out = build_v27_cf_html(ep_dir_name.lower(), ep_label, ep_title, scenes, timings, bp)
    (ep_dir / "index.html").write_text(html_out, encoding="utf-8")
    print(f"✅ พร้อมเรนเดอร์ V27.5 Cloudflare FLUX: episodes/{ep_dir_name}/index.html ({len(scenes)} ซีน, {sum(t['duration'] for t in timings):.2f}s)", flush=True)






# === [V29.2 2.5D CINEMA FX & AUDIO PLANNER] ===
import atexit as _v292_atexit
import time as _v292_time

_V292_START_TS = _v292_time.time()

def _v292_detect_theme(mode_str: str, text_blob: str) -> str:
    up = str(mode_str or "AUTO_FULL").upper()
    if "DHARMA" in up or "ZEN" in up:
        return "DHARMA_GOLD"
    if "ANIME" in up or "EPIC" in up:
        return "ANIME_EPIC"
    dharma_kw = (
        "พระพุทธ", "พระสูตร", "พระไตรปิฎก", "ธรรมะ", "พระสงฆ์",
        "พระราหุล", "อชาตศัตรู", "กุศล", "อกุศล", "มิจฉา", "สามัญผล",
        "นิพพาน", "สมาธิ", "ปัญญา", "สติ", "ศีล", "กรรม", "อุทยาน",
    )
    hits = sum(1 for kw in dharma_kw if kw in text_blob)
    return "DHARMA_GOLD" if hits >= 2 else "ANIME_EPIC"

def _v292_build_25d_snippet(theme: str) -> str:
    is_dharma = (theme == "DHARMA_GOLD")
    ray_color = "rgba(255, 224, 150, 0.24)" if is_dharma else "rgba(130, 195, 255, 0.20)"
    ray_color_2 = "rgba(255, 196, 105, 0.16)" if is_dharma else "rgba(255, 145, 90, 0.16)"
    p_far_col = "rgba(255, 236, 175, 0.85)" if is_dharma else "rgba(255, 185, 110, 0.85)"
    p_near_col = "rgba(255, 214, 120, 0.42)" if is_dharma else "rgba(255, 115, 70, 0.40)"
    vig_warm = "rgba(42, 24, 8, 0.24)" if is_dharma else "rgba(8, 12, 28, 0.28)"

    return f"""<!-- [V29.2 2.5D CINEMA ENGINE] -->
<style>
[data-v290-sub-box="1"] {{
  z-index: 9999 !important;
}}
#v292-fx-layer {{
  position: fixed;
  inset: 0;
  pointer-events: none;
  overflow: hidden;
  z-index: 40;
}}
.v292-vignette {{
  position: absolute;
  inset: 0;
  background:
    radial-gradient(ellipse at 50% 44%, transparent 52%, {vig_warm} 82%, rgba(0, 0, 0, 0.52) 100%),
    linear-gradient(to top, rgba(0, 0, 0, 0.56) 0%, rgba(0, 0, 0, 0.14) 22%, transparent 40%);
}}
.v292-rays {{
  position: absolute;
  top: -28%;
  left: -18%;
  width: 140%;
  height: 120%;
  mix-blend-mode: screen;
  background:
    repeating-linear-gradient(
      118deg,
      transparent 0%,
      transparent 9%,
      {ray_color} 13%,
      transparent 19%,
      {ray_color_2} 25%,
      transparent 33%
    );
  filter: blur(18px);
  opacity: 0.72;
  transform-origin: 35% 0%;
  animation: v292RaySway 14s ease-in-out infinite alternate;
}}
.v292-mote-far {{
  position: absolute;
  border-radius: 50%;
  background: radial-gradient(circle, #ffffff 0%, {p_far_col} 45%, transparent 72%);
  mix-blend-mode: screen;
  animation: v292FloatFar var(--dur, 11s) linear var(--del, 0s) infinite;
}}
.v292-mote-near {{
  position: absolute;
  border-radius: 50%;
  background: radial-gradient(circle, {p_far_col} 0%, {p_near_col} 50%, transparent 75%);
  filter: blur(2.6px);
  mix-blend-mode: screen;
  animation: v292FloatNear var(--dur, 7s) linear var(--del, 0s) infinite;
}}
[data-v292-stage="1"] {{
  perspective: 1150px !important;
  transform-style: preserve-3d !important;
}}
.v292-cam-0 {{
  transform-origin: 50% 46% !important;
  animation: v292CamA 13s ease-in-out infinite alternate !important;
}}
.v292-cam-1 {{
  transform-origin: 48% 52% !important;
  animation: v292CamB 14s ease-in-out infinite alternate !important;
}}
.v292-cam-2 {{
  transform-origin: 52% 48% !important;
  animation: v292CamC 12s ease-in-out infinite alternate !important;
}}
.v292-cam-3 {{
  transform-origin: 50% 50% !important;
  animation: v292CamD 15s ease-in-out infinite alternate !important;
}}
@keyframes v292RaySway {{
  0% {{ transform: translate3d(-3%, -2%, 0) rotate(-3deg) scale(1.02); opacity: 0.52; }}
  50% {{ transform: translate3d(2%, 1%, 0) rotate(2deg) scale(1.07); opacity: 0.82; }}
  100% {{ transform: translate3d(4%, -1%, 0) rotate(4deg) scale(1.04); opacity: 0.62; }}
}}
@keyframes v292FloatFar {{
  0% {{ transform: translate3d(0, 8vh, 0) scale(0.7); opacity: 0; }}
  18% {{ opacity: 0.85; }}
  82% {{ opacity: 0.70; }}
  100% {{ transform: translate3d(var(--dx, 35px), -95vh, 0) scale(1.1); opacity: 0; }}
}}
@keyframes v292FloatNear {{
  0% {{ transform: translate3d(0, 12vh, 0) scale(0.85); opacity: 0; }}
  20% {{ opacity: 0.68; }}
  80% {{ opacity: 0.55; }}
  100% {{ transform: translate3d(var(--dx, 95px), -110vh, 0) scale(1.35); opacity: 0; }}
}}
@keyframes v292CamA {{
  0% {{ transform: perspective(1150px) scale(1.06) translate3d(-1.4%, 0.6%, 0) rotateY(-2.0deg) rotateX(0.9deg); }}
  100% {{ transform: perspective(1150px) scale(1.15) translate3d(1.6%, -0.8%, 0) rotateY(2.0deg) rotateX(-0.9deg); }}
}}
@keyframes v292CamB {{
  0% {{ transform: perspective(1150px) scale(1.14) translate3d(1.5%, -0.7%, 0) rotateY(1.8deg) rotateX(-0.8deg); }}
  100% {{ transform: perspective(1150px) scale(1.06) translate3d(-1.5%, 0.7%, 0) rotateY(-1.8deg) rotateX(0.8deg); }}
}}
@keyframes v292CamC {{
  0% {{ transform: perspective(1150px) scale(1.07) translate3d(0%, 1.4%, 0) rotateY(-1.4deg) rotateX(1.3deg); }}
  100% {{ transform: perspective(1150px) scale(1.16) translate3d(0.8%, -1.4%, 0) rotateY(1.4deg) rotateX(-1.1deg); }}
}}
@keyframes v292CamD {{
  0% {{ transform: perspective(1150px) scale(1.13) translate3d(-1.6%, -0.5%, 0) rotateY(1.5deg) rotateX(0.7deg); }}
  100% {{ transform: perspective(1150px) scale(1.07) translate3d(1.6%, 0.5%, 0) rotateY(-1.5deg) rotateX(-0.7deg); }}
}}
</style>
<script>
(function() {{
  function seedRand(s) {{
    var x = Math.sin(s * 9999.13) * 10000;
    return x - Math.floor(x);
  }}
  function mount25DFX() {{
    if (!document.getElementById('v292-fx-layer')) {{
      var layer = document.createElement('div');
      layer.id = 'v292-fx-layer';

      var vig = document.createElement('div');
      vig.className = 'v292-vignette';
      layer.appendChild(vig);

      var rays = document.createElement('div');
      rays.className = 'v292-rays';
      layer.appendChild(rays);

      // ชั้นไกล: ละอองแสงเล็กคม 24 จุด
      for (var i = 0; i < 24; i++) {{
        var p = document.createElement('div');
        p.className = 'v292-mote-far';
        var sz = 3 + seedRand(i + 1) * 5;
        p.style.width = sz.toFixed(1) + 'px';
        p.style.height = sz.toFixed(1) + 'px';
        p.style.left = (seedRand(i + 31) * 98).toFixed(1) + '%';
        p.style.top = (65 + seedRand(i + 61) * 40).toFixed(1) + '%';
        p.style.setProperty('--dur', (9 + seedRand(i + 91) * 7).toFixed(1) + 's');
        p.style.setProperty('--del', (-seedRand(i + 121) * 14).toFixed(1) + 's');
        p.style.setProperty('--dx', ((seedRand(i + 151) - 0.35) * 90).toFixed(0) + 'px');
        layer.appendChild(p);
      }}

      // ชั้นใกล้: โบเก้เบลอใหญ่ 11 จุด เคลื่อนที่ไวกว่า = มิติ Parallax 2.5D
      for (var j = 0; j < 11; j++) {{
        var q = document.createElement('div');
        q.className = 'v292-mote-near';
        var sz2 = 12 + seedRand(j + 201) * 16;
        q.style.width = sz2.toFixed(1) + 'px';
        q.style.height = sz2.toFixed(1) + 'px';
        q.style.left = (seedRand(j + 231) * 96).toFixed(1) + '%';
        q.style.top = (70 + seedRand(j + 261) * 38).toFixed(1) + '%';
        q.style.setProperty('--dur', (5.5 + seedRand(j + 291) * 4.5).toFixed(1) + 's');
        q.style.setProperty('--del', (-seedRand(j + 321) * 9).toFixed(1) + 's');
        q.style.setProperty('--dx', ((seedRand(j + 351) - 0.3) * 150).toFixed(0) + 'px');
        layer.appendChild(q);
      }}

      document.body.appendChild(layer);
    }}

    // เพิ่ม 2.5D Perspective Parallax ให้ภาพซีนทุกเฟรม (ไม่กระทบกล่องซับ)
    var imgs = document.querySelectorAll('img');
    imgs.forEach(function(img, idx) {{
      if (img.getAttribute('data-v292-cam')) return;
      var w = img.clientWidth || img.naturalWidth || 0;
      var h = img.clientHeight || img.naturalHeight || 0;
      if (w < 180 && h < 180) return;
      if (img.parentElement) {{
        img.parentElement.setAttribute('data-v292-stage', '1');
      }}
      img.setAttribute('data-v292-cam', '1');
      img.classList.add('v292-cam-' + (idx % 4));
    }});
  }}
  window.addEventListener('load', mount25DFX);
  new MutationObserver(mount25DFX).observe(document.documentElement, {{ childList: true, subtree: true }});
  setTimeout(mount25DFX, 120);
}})();
</script>
<!-- [END V29.2 2.5D CINEMA ENGINE] -->"""

def _v292_post_bundle():
    try:
        import json as _json
        import re as _re
        import subprocess as _sp

        mode_str = str(os.getenv("CINEMA_FX_BGM", "AUTO_FULL") or "AUTO_FULL").strip()
        mode_up = mode_str.upper()
        enable_25d = not (mode_up.startswith("OFF") or "BGM_ONLY" in mode_up)

        # 1. หาไฟล์ HTML บันเดิลที่เพิ่งถูกสร้างในรอบนี้
        html_files = []
        for p in Path(".").rglob("*.html"):
            if any(part in p.parts for part in (".git", "node_modules", "_v292_tmp")):
                continue
            try:
                if p.stat().st_mtime >= (_V292_START_TS - 10):
                    html_files.append(p)
            except Exception:
                pass

        sample_text = ""
        for hp in html_files:
            try:
                sample_text += "\n" + hp.read_text(encoding="utf-8", errors="ignore")[:8000]
            except Exception:
                pass

        theme = _v292_detect_theme(mode_str, sample_text)

        # 2. ฉีดเอฟเฟกต์ 2.5D ลงไฟล์ HTML บันเดิลโดยตรง
        if enable_25d and html_files:
            snippet = _v292_build_25d_snippet(theme)
            for hp in html_files:
                htxt = hp.read_text(encoding="utf-8", errors="ignore")
                if "V29.2 2.5D CINEMA ENGINE" not in htxt and "</body>" in htxt:
                    htxt = htxt.replace("</body>", snippet + "\n</body>", 1)
                    hp.write_text(htxt, encoding="utf-8")
                    print(f"✨ [V29.2 2.5D] ติดตั้งภาพขยับ 2.5D + แสง/ละออง ({theme}) ลง {hp} แล้ว!", flush=True)

        # 3. เก็บเวลาคัตซีนจากไฟล์เสียง s01.mp3, s02.mp3... เพื่อส่งต่อให้ mix_bgm_sfx.py
        audio_files = []
        for ap in Path(".").rglob("*.mp3"):
            if any(part in ap.parts for part in (".git", "node_modules", "_v292_tmp")):
                continue
            m = _re.match(r"^(?:s|scene)[_-]?(\d+)\.mp3$", ap.name, _re.IGNORECASE)
            if m:
                try:
                    if ap.stat().st_mtime >= (_V292_START_TS - 10):
                        audio_files.append((int(m.group(1)), ap))
                except Exception:
                    pass
        audio_files.sort(key=lambda x: x[0])

        scene_cuts = []
        acc_t = 0.0
        _orig_run = getattr(_sp, "_v289_orig_run", _sp.run)
        for _, ap in audio_files:
            try:
                rr = _orig_run(
                    ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(ap)],
                    capture_output=True, text=True, timeout=10,
                )
                dur = float(rr.stdout.strip())
                if dur > 0.2:
                    acc_t += dur
                    scene_cuts.append(round(acc_t, 2))
            except Exception:
                pass

        if scene_cuts:
            scene_cuts = scene_cuts[:-1]  # ไม่วางซาวด์เปลี่ยนฉากหลังจบซีนสุดท้าย

        plan = {
            "cinema_mode": mode_str,
            "theme": theme,
            "scene_cuts": scene_cuts,
            "sample_text": sample_text[:3000],
        }
        Path("v292_audio_plan.json").write_text(_json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"📝 [V29.2 Audio Plan] โทน={theme}, พบจังหวะเปลี่ยนฉาก {len(scene_cuts)} จุด", flush=True)
    except Exception as ex:
        print(f"⚠️ [V29.2 Post-Bundle] warning: {ex}", flush=True)

_v292_atexit.register(_v292_post_bundle)
# === [END V29.2 2.5D CINEMA FX & AUDIO PLANNER] ===




# === [V29.4 VOICE ENGINE: V28.8 GEMINI TTS + NATURAL EDGE + CLEAN EQ] ===
_V294_GEMINI_TTS_CURSOR = 0
_V294_GEMINI_TTS_DEAD = False

def _v294_resolve_voice_cfg(default_voice=None):
    tone = str(os.getenv("VOICE_TONE", "GEMINI_ANIME_AUTO") or "GEMINI_ANIME_AUTO").upper()
    gender = str(os.getenv("VOICE_GENDER", "MALE") or "MALE").upper()
    is_male = ("MALE" in gender and "FEMALE" not in gender)
    base_voice = default_voice or ("th-TH-NiwatNeural" if is_male else "th-TH-PremwadeeNeural")

    if "GEMINI_ANIME" in tone or "ANIME_HYPE" in tone or "TON" in tone:
        if is_male:
            return "GEMINI_ANIME_MALE", "th-TH-NiwatNeural", "+22%", "+0Hz", "Gemini AI สูตรเสียงต้น (Fenrir ธรรมชาติ -> Fallback Niwat +8%)"
        return "GEMINI_ANIME_FEMALE", "th-TH-PremwadeeNeural", "+22%", "+0Hz", "Gemini AI เสียงหญิงธรรมชาติ (Aoede -> Fallback Premwadee +8%)"
    if "GEMINI_TTS_DEEP" in tone:
        return "GEMINI_DEEP", "th-TH-NiwatNeural", "-4%", "+0Hz", "Gemini AI เสียงชายสุขุม (Charon -> Fallback Niwat)"
    if "GEMINI_TTS_FEMALE" in tone:
        return "GEMINI_FEMALE", "th-TH-PremwadeeNeural", "+4%", "+0Hz", "Gemini AI เสียงหญิงนุ่มนวล (Aoede -> Fallback Premwadee)"
    if "DOCUMENTARY" in tone or "DEEP" in tone:
        return "EDGE", "th-TH-NiwatNeural", "-4%", "+0Hz", "โทนสารคดีธรรมชาติ (Niwat -4%, 0Hz)"
    if "ANIME" in tone or "ACTION" in tone:
        return "EDGE", base_voice, "+10%", "+0Hz", f"โทนสปอยล์อนิเมะ Edge-TTS ({base_voice} +10%, 0Hz)"
    if "STORY" in tone or "BRIGHT" in tone:
        return "EDGE", "th-TH-PremwadeeNeural", "+4%", "+0Hz", "โทนเล่านิทานสดใส (Premwadee +4%, 0Hz)"
    return "EDGE", base_voice, "+6%", "+0Hz", f"โทนปกติ ({base_voice} +6%)"


def _v295_estimate_median_f0_hz(pcm_bytes, sr=24000):
    import math as _math
    import struct as _struct
    n_samples = len(pcm_bytes) // 2
    if n_samples < sr // 4:
        return 0.0
    decim = 4
    eff_sr = sr // decim
    samples = _struct.unpack(f"<{n_samples}h", pcm_bytes[: n_samples * 2])[::decim]
    win = int(eff_sr * 0.04)
    hop = int(eff_sr * 0.04)
    min_lag = max(1, int(eff_sr / 340))
    max_lag = int(eff_sr / 75)
    sq_sum = sum(x * x for x in samples)
    rms_global = _math.sqrt(sq_sum / max(1, len(samples)))
    if rms_global < 200:
        return 0.0
    energy_thr = (rms_global * 0.45) ** 2
    total_frames = max(1, (len(samples) - win) // hop)
    step_frames = max(1, total_frames // 60)
    f0s = []
    for fi in range(0, total_frames, step_frames):
        i0 = fi * hop
        frame = samples[i0 : i0 + win]
        mean_val = sum(frame) / win
        zf = [x - mean_val for x in frame]
        e0 = sum(x * x for x in zf)
        if e0 < energy_thr * win:
            continue
        best_lag = 0
        best_corr = 0.0
        for lag in range(min_lag, min(max_lag, win - 1)):
            c = 0.0
            for j in range(win - lag):
                c += zf[j] * zf[j + lag]
            norm_c = c / e0
            if norm_c > best_corr:
                best_corr = norm_c
                best_lag = lag
        if best_lag > 0 and best_corr >= 0.42:
            f0s.append(eff_sr / best_lag)
    if len(f0s) < 3:
        return 0.0
    f0s.sort()
    return f0s[len(f0s) // 2]

# === [V9.1 CLEAN_GOOGLE_TTS START] ===
def _v294_try_gemini_tts(*args, **kwargs):
    """V9.1 Clean Google TTS: โค้ดชั้นเดียวสะอาด 100% (ไม่มี Wrapper ซ้อน, ไม่มี F0 Loop, ไม่มี recursion)"""
    import base64 as _b64, os as _os, random as _rnd, re as _re, subprocess as _sp, sys as _sys
    from pathlib import Path as _Path
    import requests as _req

    arg_names = ['text', 'out_path', 'style_mode']
    am = {}
    for _i, _v in enumerate(args):
        if _i < len(arg_names):
            am[arg_names[_i]] = _v
    am.update(kwargs)

    text_val = next((am[k] for k in am if any(w in k.lower() for w in ("text", "narr", "script", "line"))), "")
    out_val = next((am[k] for k in am if any(w in k.lower() for w in ("out", "path", "mp3", "file", "dest"))), None)
    gender_val = next((am[k] for k in am if any(w in k.lower() for w in ("gender", "voice"))), "")

    if not text_val and len(args) >= 1 and isinstance(args[0], str):
        text_val = args[0]
    if not out_val and len(args) >= 2:
        out_val = args[1]
    if not text_val or not out_val:
        return False

    # V9.2 Step C: ถ้า Single-Shot Full-Episode TTS สร้างไฟล์ซีนนี้ไว้แล้ว ใช้ทันที (เสียงเดียวทั้งตอน 0 API Call!)
    try:
        if str(_Path(__file__).resolve().parent) not in _sys.path:
            _sys.path.insert(0, str(_Path(__file__).resolve().parent))
        from single_shot_tts import check_single_shot_cache as _v92_chk_cache
        if _v92_chk_cache(out_val, str(text_val)):
            return True
    except Exception:
        pass

    # 1) ปรับคำอ่านไทย (เช่น ทว่า -> ทะว่า, อิ่นหง -> อิ่น หง) และล้างคำสั่งอังกฤษออกให้เหลือไทยล้วน
    spoken = str(text_val).strip()
    if ":" in spoken:
        _hd, _tl = spoken.split(":", 1)
        if len(_re.findall(r"[A-Za-z]", _hd)) >= 8 and len(_re.findall(r"[\u0E00-\u0E7F]", _tl)) >= 4:
            spoken = _tl.strip()
    spoken = _re.sub(r"[A-Za-z]{2,}", " ", spoken)
    try:
        if str(_Path(__file__).resolve().parent) not in _sys.path:
            _sys.path.insert(0, str(_Path(__file__).resolve().parent))
        from thai_tts_normalizer import normalize_for_tts as _norm_th
        spoken = _norm_th(spoken, mode="ANIME")
    except Exception:
        pass
    spoken = _re.sub(r"\s{2,}", " ", spoken).strip()
    if not spoken:
        return False

    p_out = _Path(str(out_val))
    p_out.parent.mkdir(parents=True, exist_ok=True)
    speed = 1.22
    mode = "GEMINI_GOOGLE_TTS"

    g_raw = str(gender_val or _os.environ.get("VOICE_GENDER", "MALE")).strip().upper()
    is_female = any(k in g_raw for k in ("FEMALE", "หญิง", "PREMWADEE", "ACHARA", "AOEDE", "KORE"))
    voice_name = "Aoede" if is_female else "Puck"

    af_chain = (
        "silenceremove=start_periods=1:start_silence=0.02:start_threshold=-44dB,"
        "areverse,"
        "silenceremove=start_periods=1:start_silence=0.06:start_threshold=-44dB,"
        "areverse,"
        f"atempo={speed:.2f},"
        "apad=pad_dur=0.07"
    )

    def _run_gtts_google(dest_mp3: _Path) -> bool:
        tmp_g = dest_mp3.with_name(dest_mp3.stem + "_v91_gtts.mp3")
        try:
            try:
                from gtts import gTTS as _gTTS
            except ImportError:
                _sp.run([_sys.executable, "-m", "pip", "install", "-q", "gTTS"], capture_output=True, timeout=45)
                from gtts import gTTS as _gTTS
            _gTTS(text=spoken, lang="th", slow=False).save(str(tmp_g))
            if not tmp_g.exists() or tmp_g.stat().st_size < 1000:
                return False
            ff = _sp.run(
                ["ffmpeg", "-y", "-v", "error", "-i", str(tmp_g), "-af", af_chain, "-c:a", "libmp3lame", "-b:a", "192k", str(dest_mp3)],
                capture_output=True, text=True, timeout=25,
            )
            if ff.returncode == 0 and dest_mp3.exists() and dest_mp3.stat().st_size > 1000:
                print(f"🎙️ [V9.1 Google Translate TTS] {dest_mp3.name} (th, {speed:.2f}x) เรียบร้อย!", flush=True)
                return True
            tmp_g.replace(dest_mp3)
            return True
        except Exception as _ge:
            print(f"⚠️ [V9.1 gTTS] err: {str(_ge)[:90]}", flush=True)
            return False
        finally:
            if tmp_g.exists():
                try:
                    tmp_g.unlink()
                except Exception:
                    pass

    # โหมด 1: ใช้ Google Translate TTS (gTTS) ตรง 100% (ฟรี 0 คีย์ เร็วมาก)
    if mode == "GTTS_GOOGLE_TRANSLATE":
        return _run_gtts_google(p_out)

    # โหมด 2: ใช้ Google Gemini TTS (8 คีย์ฟรีสุ่มสลับ, gemini-2.5-flash-preview-tts, ล็อกเสียงชาย/หญิงตรง)
    raw_keys = _os.environ.get("GEMINI_API_KEYS", "") or _os.environ.get("GEMINI_API_KEY", "")
    keys = [k.strip() for k in _re.split(r"[\s,;]+", raw_keys) if k.strip() and not k.strip().endswith("NOXA")]
    keys = list(dict.fromkeys(keys))
    _rnd.shuffle(keys)

    tts_models = ["gemini-2.5-flash-preview-tts", "gemini-3.8-flash-lite-tts"]
    api_base = "https://generativelanguage.googleapis.com/v1beta/models"

    for mdl in tts_models:
        for k_idx, api_key in enumerate(keys[:4], start=1):
            tmp_raw = p_out.with_name(p_out.stem + "_v91_gem.raw")
            try:
                resp = _req.post(
                    f"{api_base}/{mdl}:generateContent?key={api_key}",
                    json={
                        "contents": [{"parts": [{"text": spoken}]}],
                        "generationConfig": {
                            "temperature": 0.15, "responseModalities": ["AUDIO"],
                            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice_name}}},
                        },
                    },
                    timeout=24,
                )
                if resp.status_code != 200:
                    continue
                cands = resp.json().get("candidates") or []
                b64_data, mime = "", ""
                for c in cands:
                    for prt in (c.get("content") or {}).get("parts") or []:
                        idata = prt.get("inlineData") or prt.get("inline_data") or {}
                        if idata.get("data"):
                            b64_data = idata["data"]
                            mime = str(idata.get("mimeType") or idata.get("mime_type") or "").lower()
                            break
                    if b64_data:
                        break
                if not b64_data:
                    continue

                raw_bytes = _b64.b64decode(b64_data)
                if len(raw_bytes) < 2000:
                    continue
                tmp_raw.write_bytes(raw_bytes)

                if "l16" in mime or "pcm" in mime or not mime:
                    sr_m = _re.search(r"rate=(\d+)", mime)
                    sr_val = sr_m.group(1) if sr_m else "24000"
                    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "s16le", "-ar", sr_val, "-ac", "1", "-i", str(tmp_raw), "-af", af_chain, "-c:a", "libmp3lame", "-b:a", "192k", str(p_out)]
                else:
                    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(tmp_raw), "-af", af_chain, "-c:a", "libmp3lame", "-b:a", "192k", str(p_out)]

                ff = _sp.run(cmd, capture_output=True, text=True, timeout=25)
                if ff.returncode == 0 and p_out.exists() and p_out.stat().st_size > 1200:
                    print(f"🎙️ [V9.1 Google Gemini TTS] {p_out.name} -> {mdl} ({voice_name} | {speed:.2f}x | K#{k_idx}) เรียบร้อย!", flush=True)
                    return True
            except Exception as _ex:
                safe_e = _re.sub(r"key=[A-Za-z0-9._-]+", "key=***", str(_ex))[:65]
                print(f"⚠️ [V9.1 Google Gemini TTS] {mdl} K#{k_idx}: {safe_e}", flush=True)
            finally:
                if tmp_raw.exists():
                    try:
                        tmp_raw.unlink()
                    except Exception:
                        pass

    # ถ้าคีย์ Gemini ล่มหมด -> ตกไป Google Translate TTS (gTTS) ทันที ไม่ค้าง ไม่ลูป!
    print(f"↪️ [V9.1 Fallback] Gemini TTS ไม่ว่าง -> สลับ Google Translate TTS (gTTS) ให้ {p_out.name}", flush=True)
    return _run_gtts_google(p_out)
# === [V9.1 CLEAN_GOOGLE_TTS END] ===



def _v294_apply_clean_eq(audio_path):
    if str(os.getenv("AUDIO_PODCAST_EQ", "true")).lower() not in ("1", "true", "yes", "on"):
        return
    import shutil as _shutil
    import subprocess as _sp
    p = Path(audio_path)
    if not p.exists() or p.stat().st_size < 400:
        return
    tmp_p = p.with_name(p.stem + "_v294eq" + p.suffix)
    af = "highpass=f=80,acompressor=threshold=-20dB:ratio=2:attack=20:release=200:makeup=1.5,alimiter=limit=0.95"
    _orig_run = getattr(_sp, "_v294_orig_run", _sp.run)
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

def _v294_install_tts_hooks():
    import subprocess as _sp
    try:
        import edge_tts as _et
        if not getattr(_et.Communicate, "_v294_wrapped", False):
            _OrigComm = _et.Communicate
            class _V294Communicate(_OrigComm):
                _v294_wrapped = True
                def __init__(self, text, voice="th-TH-PremwadeeNeural", *args, **kwargs):
                    engine, v, rate, pitch, label = _v294_resolve_voice_cfg(voice)
                    self._v294_text = text
                    self._v294_engine = engine
                    kwargs["rate"] = rate
                    kwargs["pitch"] = pitch
                    if not getattr(_V294Communicate, "_logged_once", False):
                        eq_on = str(os.getenv("AUDIO_PODCAST_EQ", "true")).lower() in ("1", "true", "yes", "on")
                        print(f"🎙️ [V29.4 Voice] {label} | Clean EQ: {'ON' if eq_on else 'OFF'}", flush=True)
                        _V294Communicate._logged_once = True
                    super().__init__(text, v, *args, **kwargs)
                async def save(self, audio_fname, *args, **kwargs):
                    if self._v294_engine.startswith("GEMINI_"):
                        if _v294_try_gemini_tts(self._v294_text, audio_fname, self._v294_engine):
                            _v294_apply_clean_eq(audio_fname)
                            return
                    res = await super().save(audio_fname, *args, **kwargs)
                    _v294_apply_clean_eq(audio_fname)
                    return res
            _et.Communicate = _V294Communicate
            if "Communicate" in globals():
                globals()["Communicate"] = _V294Communicate
    except Exception:
        pass

    if not getattr(_sp, "_v294_run_wrapped", False):
        _sp._v294_orig_run = _sp.run
        _sp._v294_cli_logged = False
        def _v294_run(cmd, *args, **kwargs):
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
                engine, v, rate, pitch, label = _v294_resolve_voice_cfg(cur_voice)
                if not _sp._v294_cli_logged:
                    eq_on = str(os.getenv("AUDIO_PODCAST_EQ", "true")).lower() in ("1", "true", "yes", "on")
                    print(f"🎙️ [V29.4 Voice CLI] {label} | Clean EQ: {'ON' if eq_on else 'OFF'}", flush=True)
                    _sp._v294_cli_logged = True
                if engine.startswith("GEMINI_") and txt_arg and out_media:
                    if _v294_try_gemini_tts(txt_arg, out_media, engine):
                        _v294_apply_clean_eq(out_media)
                        return _sp.CompletedProcess(cmd, 0, "", "")
                new_cmd.extend(["--voice", v, f"--rate={rate}", f"--pitch={pitch}"])
                res = _sp._v294_orig_run(new_cmd, *args, **kwargs)
                if res.returncode == 0 and out_media:
                    _v294_apply_clean_eq(out_media)
                return res
            return _sp._v294_orig_run(cmd, *args, **kwargs)
        _sp.run = _v294_run
        _sp._v294_run_wrapped = True

_v294_install_tts_hooks()
# === [END V29.4 VOICE ENGINE] ===






# === [V9.0.3 TTS_AND_FLUX_NSFW_GUARD START] ===
def _v903_sanitize_flux_prompt(prompt: str, strict: bool = False) -> str:
    import re as _re
    s = str(prompt or "")
    reps = {
        r"\bblood\w*\b": "crimson spiritual energy",
        r"\bgore\b|\bgory\b": "intense battle aura",
        r"\bslaughter\w*\b|\bmassacre\w*\b": "overwhelming clash",
        r"\bkill\w*\b|\bmurder\w*\b": "defeat",
        r"\bdead\b|\bcorpse\w*\b|\bdeath\b": "fallen",
        r"\bbrutal\w*\b|\bviolent\w*\b|\bviolence\b": "fierce dramatic",
        r"\bpierc\w*\b|\bpenetrat\w*\b|\bthrust\w*\b|\bstab\w*\b": "striking",
        r"\bnaked\b|\bnude\b|\bbare\b|\bexposed\b|\bundress\w*\b": "armored",
        r"\bcleavage\b|\bbreast\w*\b|\bchest\b|\bthigh\w*\b|\bhip\w*\b|\bwaist\b|\bcurves?\b|\bskin\b|\bflesh\b|\bsweat\w*\b": "tactical uniform",
        r"\bseduct\w*\b|\bsensual\w*\b|\bsexy\b|\balluring\b|\bprovocative\b|\btempt\w*\b|\blust\w*\b": "elegant noble",
        r"\bmoan\w*\b|\bgasp\w*\b|\bscream\w*\b": "shouting",
        r"\bwhip\w*\b|\btortur\w*\b|\bbound\b|\bchain\w*\b|\bstrangl\w*\b|\bchok\w*\b": "energy-sealed",
        r"\bweapon\w*\b|\bknife\b|\bknives\b|\bblade\w*\b|\bsword\w*\b|\bgun\w*\b": "glowing spirit artifact",
        r"\bdemon\w*\b|\bdevil\w*\b|\bhell\w*\b": "shadow spirit",
    }
    for _pat, _rep in reps.items():
        s = _re.sub(_pat, _rep, s, flags=_re.IGNORECASE)
    if strict:
        s = (
            "Cinematic dramatic fantasy anime scene, dynamic rim lighting, glowing golden and blue mystical aura, "
            "Solo Leveling manhwa anime film still, crisp cel shading, vertical 9:16, safe for all ages, no text, no watermark"
        )
    return _re.sub(r"\s{2,}", " ", s).strip()


if "_generate_image_cf_pool" in globals():
    _v903_orig_cf_pool = _generate_image_cf_pool
    def _generate_image_cf_pool(*args, **kwargs):
        import inspect as _insp
        _ba = _insp.signature(_v903_orig_cf_pool).bind_partial(*args, **kwargs)
        _ba.apply_defaults()
        _pk = next((k for k in _ba.arguments if any(w in k.lower() for w in ("prompt", "desc"))), None)
        if _pk and isinstance(_ba.arguments[_pk], str):
            _orig_p = _ba.arguments[_pk]
            _safe_p = _v903_sanitize_flux_prompt(_orig_p, strict=False)
            if _safe_p != _orig_p:
                print("🧹 [V9.0.3 FLUX NSFW Guard] ปรับคำเสี่ยงก่อนส่ง FLUX กัน HTTP 400 (code 8007)", flush=True)
                _ba.arguments[_pk] = _safe_p
        _ok = _v903_orig_cf_pool(*_ba.args, **_ba.kwargs)
        if not _ok and _pk and isinstance(_ba.arguments[_pk], str):
            print("🛡️ [V9.0.3 FLUX NSFW Retry] รอบแรกไม่ผ่าน -> ยิงซ้ำด้วยพรอมพ์ปลอดภัย 100%", flush=True)
            _ba.arguments[_pk] = _v903_sanitize_flux_prompt(_ba.arguments[_pk], strict=True)
            _ok = _v903_orig_cf_pool(*_ba.args, **_ba.kwargs)
        return _ok

# === [V9.0.3 TTS_AND_FLUX_NSFW_GUARD END] ===








# === [V9.2 STEP_A_BEAT_SYNC START] ===
def _v92_attach_episode_beat_sync():
    import sys as _sys
    from pathlib import Path as _Path
    try:
        _sc_dir = _Path(__file__).resolve().parent
        if str(_sc_dir) not in _sys.path:
            _sys.path.insert(0, str(_sc_dir))
        from beat_analyzer import pick_and_lock_episode_bgm as _lock_bgm
        _eps = _sc_dir.parent / "episodes"
        if not _eps.exists():
            return
        _htmls = sorted(_eps.glob("*/index.html"), key=lambda p: p.stat().st_mtime, reverse=True)
        if _htmls:
            _hp = _htmls[0]
            _lock_bgm(_hp.parent, category="anime", html_path=_hp)
    except Exception as _be:
        print(f"⚠️ [V9.2 Beat Sync] skip: {str(_be)[:90]}", flush=True)
# === [V9.2 STEP_A_BEAT_SYNC END] ===

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"❌ V27.5 Failed: {e}", file=sys.stderr, flush=True)
        sys.exit(1)
    _v92_attach_episode_beat_sync()
