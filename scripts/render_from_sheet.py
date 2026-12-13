import os
import re
import json
import sys
import html
import time
import urllib.parse
import requests
from pathlib import Path

from thai_normalizer import load_pronunciation_dict, normalize_thai_for_tts
from tts_pipeline import generate_scene_audios

GAS_URL = os.getenv("GAS_URL", "").strip()
EP_NUMBER = os.getenv("EP_NUMBER", "LATEST").strip()
RENDER_MODE = os.getenv("RENDER_MODE", "AUTO_CANVAS_OR_V23").strip()
ASPECT_RATIO = os.getenv("ASPECT_RATIO", "9:16").strip()
VOICE_GENDER = os.getenv("VOICE_GENDER", "MALE").upper().strip()
VOICE_RATE = os.getenv("VOICE_RATE", "+8%").strip()
SHOW_SUBTITLES = os.getenv("SHOW_SUBTITLES", "true").lower().strip() == "true"
STYLE_BLUEPRINT_RAW = os.getenv("STYLE_BLUEPRINT", "").strip()

DEFAULT_BLUEPRINT = {
    "font_family": "Kanit",
    "sub_x_pct": 50,
    "sub_y_pct": 84,
    "sub_size": 46,
    "stroke_width": 6.5,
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
    "syswin_x_pct": 50,
    "syswin_y_pct": 30,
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
                print(f"🎨 โหลด Studio Blueprint สำเร็จ: font={bp['font_family']}, sub_y={bp['sub_y_pct']}%, size={bp['sub_size']}px", flush=True)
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
        raise RuntimeError("ยังไม่มีข้อมูลตอนในแท็บ video_series เลยครับ")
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

def build_fallback_image_prompt(sc: dict, idx: int) -> str:
    theme_map = {
        "wooden_hall_2d": "grand dark marble and wooden fantasy academy hall with tall glowing windows, golden sunbeams",
        "courtyard_day_2d": "ancient fantasy stone courtyard arena under dramatic twilight sky, floating mana embers",
        "battlefield_forest": "mystical dark fantasy forest with glowing blue mist and moonlight shafts",
        "gothic_castle": "dark gothic fantasy castle corridor with flickering blue torches, cinematic shadows",
        "bedroom_castle_25d": "moody medieval noble chamber at night with moonlight streaming through tall window"
    }
    shot_map = {
        "ecu_hero_prop": "Extreme close-up macro shot on a glowing ancient golden artifact ring radiating cyan mana energy, shallow depth of field",
        "over_shoulder": "Dramatic over-the-shoulder cinematic anime shot looking across a tense fantasy hall",
        "top_down_flatlay": "Top-down 90-degree bird-eye view of a glowing runic summoning circle on stone floor",
        "solo_center": "Dramatic low-angle medium close-up of a sharp-eyed dark-haired anime protagonist in dark royal coat with glowing blue aura",
        "dutch_angle_tension": "Tense dutch-angle anime shot, dramatic high-contrast shadow lighting, intense atmosphere",
        "action_clash": "Dynamic anime action shot, explosive golden and cyan mana energy clash, speed lines, glowing sparks"
    }
    bg = theme_map.get(str(sc.get("theme") or ""), theme_map["wooden_hall_2d"])
    shot = shot_map.get(str(sc.get("camCut") or ""), shot_map["solo_center"])
    prop = str(sc.get("focusProp") or "").strip()
    extra = f", focusing on mystical glowing {prop}" if prop else ""
    return f"{shot}{extra}, {bg}, Solo Leveling manhwa anime art style, sharp cel shading, volumetric lighting, ultra detailed, 8k, no text, no watermark, no speech bubble"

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
        cuts = ["over_shoulder", "ecu_hero_prop", "solo_center", "top_down_flatlay", "dutch_angle_tension", "action_clash"]
        for i, ln in enumerate(lines, start=1):
            scenes.append({"scene_no": i, "theme": "wooden_hall_2d", "camCut": cuts[(i - 1) % len(cuts)], "narration": ln})

    normalized = []
    for idx, s in enumerate(scenes, start=1):
        dial = str(s.get("narration") or s.get("dialogue") or "").strip()
        if not dial:
            continue
        item = dict(s)
        item["scene_no"] = idx
        item["narration"] = dial
        item["dialogue"] = dial
        item["highlight"] = str(s.get("highlight") or "").strip()
        item["camera_motion"] = str(s.get("camera_motion") or s.get("cameraMotion") or ("zoom_in" if idx % 2 == 1 else "pan_right")).strip()
        item["fx_overlay"] = str(s.get("fx_overlay") or s.get("fxOverlay") or "dust_particles").strip()
        img_p = str(s.get("image_prompt") or "").strip()
        item["image_prompt"] = img_p if len(img_p) > 15 else build_fallback_image_prompt(item, idx)

        mc = s.get("motion_card")
        if not isinstance(mc, dict):
            sys_txt = str(s.get("systemWindow") or "").strip()
            if sys_txt:
                mc = {"type": "system_alert", "title": "SYSTEM NOTIFICATION", "text": sys_txt, "accent": "#38bdf8"}
            else:
                mc = {"type": "none"}
        item["motion_card"] = mc
        normalized.append(item)

    if not normalized:
        raise RuntimeError("ไม่พบข้อความบทพากย์หรือซีนในตอนนี้เลยครับ")
    return normalized

def download_anime_images(scenes: list, img_dir: Path, is_portrait: bool):
    img_dir.mkdir(parents=True, exist_ok=True)
    w, h = (768, 1344) if is_portrait else (1280, 720)
    for sc in scenes:
        idx = sc["scene_no"]
        out_path = img_dir / f"scene_{idx}.jpg"
        prompt = sc["image_prompt"]
        enc = urllib.parse.quote(prompt, safe="")
        seed = 1000 + idx * 77
        url = f"https://image.pollinations.ai/prompt/{enc}?width={w}&height={h}&model=flux&nologo=true&seed={seed}"

        ok = False
        for attempt in range(1, 4):
            try:
                print(f"🖼️ [{idx}/{len(scenes)}] กำลังเจนภาพอนิเมะ Flux (รอบ {attempt})...", flush=True)
                r = requests.get(url, timeout=65, headers={"User-Agent": "Mozilla/5.0"})
                if r.status_code == 200 and len(r.content) > 8000:
                    out_path.write_bytes(r.content)
                    sc["image_file"] = f"images/scene_{idx}.jpg"
                    ok = True
                    break
            except Exception as e:
                print(f"⚠️ Image attempt {attempt} failed: {e}", flush=True)
            time.sleep(2.5)
        if not ok:
            print(f"⚠️ ซีน {idx} โหลดภาพไม่สำเร็จ -> ใช้พื้นหลัง Dark Fantasy Gradient แทน", flush=True)
            sc["image_file"] = ""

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

def build_blueprint_css(bp: dict, is_portrait: bool) -> str:
    font_name = bp.get("font_family", "Kanit")
    sub_x = max(10, min(90, float(bp.get("sub_x_pct", 50))))
    sub_y = max(5, min(95, float(bp.get("sub_y_pct", 84))))
    sub_size = int(bp.get("sub_size", 46))
    stroke_w = max(0, min(16, float(bp.get("stroke_width", 6.5))))
    sub_color = bp.get("sub_color", "#ffffff")
    sub_stroke = bp.get("sub_stroke", "#09090b")
    k_style = bp.get("karaoke_style", "pill")
    k_bg = bp.get("karaoke_bg", "#ffd54f")
    k_text = bp.get("karaoke_text", "#0b1015")
    badge_top = max(1, min(40, float(bp.get("badge_y_pct", 4))))
    badge_border = bp.get("badge_border", "#38bdf8")
    sys_y = max(12, min(75, float(bp.get("syswin_y_pct", 30))))

    if k_style == "text_color":
        hl_css = f"color: {k_bg}; background: transparent; padding: 0;"
    elif k_style == "pill":
        hl_css = f"background: {k_bg}; color: {k_text}; padding: 2px 16px; border-radius: 12px; -webkit-text-stroke: 0; text-shadow: none;"
    else:
        hl_css = ""

    return f"""
    body {{ font-family: '{font_name}', 'Kanit', sans-serif; }}
    .hud-top {{ position: absolute; top: {badge_top}%; left: 44px; right: 44px; display: flex; justify-content: space-between; align-items: center; z-index: 40; }}
    .badge {{ background: rgba(10,15,28,0.82); backdrop-filter: blur(8px); border: 2px solid {badge_border}; padding: 10px 22px; border-radius: 14px; font-size: {26 if is_portrait else 22}px; font-weight: 800; color: {badge_border}; max-width: 72%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; box-shadow: 0 8px 24px rgba(0,0,0,0.45); }}
    .timer {{ font-size: {28 if is_portrait else 22}px; font-weight: 800; color: #facc15; background: rgba(10,15,28,0.82); backdrop-filter: blur(8px); padding: 10px 20px; border-radius: 14px; border: 2px solid #facc15; }}
    .motion-card {{ position: absolute; top: {sys_y}%; left: 50%; transform: translate(-50%, -50%) scale(0.85); width: {840 if is_portrait else 760}px; background: rgba(11, 18, 34, 0.90); backdrop-filter: blur(12px); border: 2px solid rgba(56,189,248,0.45); border-left: 10px solid var(--accent, #38bdf8); border-radius: 18px; padding: 24px 30px; box-shadow: 0 20px 50px rgba(0,0,0,0.72), 0 0 30px rgba(56,189,248,0.22); z-index: 32; opacity: 0; }}
    .mc-title {{ font-size: 20px; font-weight: 800; letter-spacing: 2px; color: var(--accent, #38bdf8); margin-bottom: 8px; text-transform: uppercase; }}
    .mc-text {{ font-size: {36 if is_portrait else 30}px; font-weight: 900; color: #f8fafc; line-height: 1.3; }}
    .subtitle-box {{ position: absolute; top: {sub_y}%; left: {sub_x}%; transform: translate(-50%, -50%); width: {940 if is_portrait else 1100}px; text-align: center; font-size: {sub_size}px; font-weight: 900; line-height: 1.38; color: {sub_color}; -webkit-text-stroke: {max(1, round(stroke_w * 0.45, 1))}px {sub_stroke}; paint-order: stroke fill; text-shadow: 0 6px 20px rgba(0,0,0,0.96), 0 0 {max(2, round(stroke_w))}px {sub_stroke}; }}
    .hl {{ {hl_css} }}
    """

def build_ab_hyperframes_html(ep_id: str, ep_label: str, ep_title: str, scenes: list, timings: list, bp: dict) -> str:
    total_dur = round(sum(t["duration"] for t in timings), 2)
    is_portrait = (ASPECT_RATIO != "16:9")
    stage_w, stage_h = (1080, 1920) if is_portrait else (1280, 720)
    bp_css = build_blueprint_css(bp, is_portrait)
    font_q = bp.get("font_family", "Kanit").replace(" ", "+")

    show_badge = bp.get("badge_show", True)
    show_timer = bp.get("timer_show", True)
    b_html = f'<div class="badge">{html.escape(ep_label)} | {html.escape(ep_title)}</div>' if show_badge else '<div></div>'
    t_html = '<div class="timer" id="timerText">00:00</div>' if show_timer else '<div></div>'
    hud_html = f'    <div class="hud-top clip" data-start="0" data-duration="{total_dur}" data-track-index="1">{b_html}{t_html}</div>' if (show_badge or show_timer) else ""

    scene_layers, sub_layers, audio_layers, gsap_lines = [], [], [], []

    for i, (sc, tm) in enumerate(zip(scenes, timings), start=1):
        st, du = tm["start"], tm["duration"]
        end_t = round(st + du, 2)
        sc_id = f"scene_{i}"
        sub_id = f"sub_{i}"
        mc = sc.get("motion_card") or {}
        has_mc = (mc.get("type") not in (None, "", "none")) and bool(mc.get("text"))
        img_src = sc.get("image_file", "")

        bg_tag = f'<img class="bg-img" src="{img_src}" alt="">' if img_src else '<div class="bg-fallback"></div>'
        mc_html = ""
        if has_mc:
            accent = html.escape(str(mc.get("accent") or "#38bdf8"))
            mc_title = html.escape(str(mc.get("title") or "SYSTEM NOTIFICATION"))
            mc_text = html.escape(str(mc.get("text") or ""))
            mc_html = f'<div class="motion-card" id="mc_{i}" style="--accent:{accent}"><div class="mc-title">💠 {mc_title}</div><div class="mc-text">{mc_text}</div></div>'

        scene_layers.append(
            f'    <div class="scene-layer clip" id="{sc_id}" data-start="{st}" data-duration="{du}" data-track-index="0">'
            f'{bg_tag}<div class="vignette"></div>{mc_html}</div>'
        )

        mot = sc.get("camera_motion", "zoom_in")
        gsap_lines.append(f'      tl.set("#{sc_id}", {{ opacity: 1 }}, {st});')
        if mot == "zoom_out":
            gsap_lines.append(f'      tl.fromTo("#{sc_id} .bg-img", {{ scale: 1.18, x: 0 }}, {{ scale: 1.02, duration: {du}, ease: "none" }}, {st});')
        elif mot == "pan_left":
            gsap_lines.append(f'      tl.fromTo("#{sc_id} .bg-img", {{ scale: 1.14, x: 35 }}, {{ scale: 1.14, x: -35, duration: {du}, ease: "none" }}, {st});')
        elif mot == "pan_right":
            gsap_lines.append(f'      tl.fromTo("#{sc_id} .bg-img", {{ scale: 1.14, x: -35 }}, {{ scale: 1.14, x: 35, duration: {du}, ease: "none" }}, {st});')
        elif mot in ("shake_impact", "impact_shake"):
            gsap_lines.append(f'      tl.fromTo("#{sc_id} .bg-img", {{ scale: 1.16, x: -12 }}, {{ scale: 1.06, x: 0, duration: 0.45, ease: "elastic.out(1, 0.3)" }}, {st});')
        else:
            gsap_lines.append(f'      tl.fromTo("#{sc_id} .bg-img", {{ scale: 1.02, y: 0 }}, {{ scale: 1.16, y: -14, duration: {du}, ease: "none" }}, {st});')

        if has_mc:
            gsap_lines.append(f'      tl.to("#{sc_id} .bg-img", {{ filter: "brightness(0.42) blur(4px)", duration: 0.35 }}, {round(st + 0.15, 2)});')
            gsap_lines.append(f'      tl.to("#mc_{i}", {{ opacity: 1, scale: 1, duration: 0.45, ease: "back.out(1.7)" }}, {round(st + 0.18, 2)});')

        gsap_lines.append(f'      tl.set("#{sc_id}", {{ opacity: 0 }}, {end_t});')

        if SHOW_SUBTITLES:
            sub_html = format_subtitle_html(sc.get("narration", ""), sc.get("highlight", ""), bp)
            sub_layers.append(
                f'    <div class="sub-wrap clip" id="{sub_id}" data-start="{st}" data-duration="{du}" data-track-index="1">'
                f'<div class="subtitle-box">{sub_html}</div></div>'
            )
            gsap_lines.append(f'      tl.set("#{sub_id}", {{ opacity: 1 }}, {st});')
            gsap_lines.append(f'      tl.from("#{sub_id} .subtitle-box", {{ y: 24, opacity: 0, duration: 0.28, ease: "power3.out" }}, {st});')
            gsap_lines.append(f'      tl.set("#{sub_id}", {{ opacity: 0 }}, {end_t});')

        audio_layers.append(
            f'    <audio data-start="{st}" data-duration="{tm["audio_duration"]}" '
            f'data-track-index="2" data-volume="1.0" src="{tm["audio_file"]}"></audio>'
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
    body {{ background: #05080c; display: flex; justify-content: center; align-items: center; min-height: 100vh; overflow: hidden; }}
    #stage {{ position: relative; width: {stage_w}px; height: {stage_h}px; background: #05080c; overflow: hidden; color: #fff; }}
    .scene-layer {{ position: absolute; inset: 0; opacity: 0; overflow: hidden; z-index: 5; }}
    .bg-img {{ width: 100%; height: 100%; object-fit: cover; transform-origin: center center; will-change: transform, filter; }}
    .bg-fallback {{ width: 100%; height: 100%; background: radial-gradient(circle at 50% 35%, #1e293b, #05080c 78%); }}
    .vignette {{ position: absolute; inset: 0; background: linear-gradient(180deg, rgba(5,8,15,0.52) 0%, rgba(5,8,15,0.08) 28%, rgba(5,8,15,0.12) 68%, rgba(5,8,15,0.88) 100%); pointer-events: none; z-index: 10; }}
    #fxCanvas {{ position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; z-index: 20; }}
    .sub-wrap {{ position: absolute; inset: 0; opacity: 0; pointer-events: none; z-index: 35; }}
{bp_css}
  </style>
</head>
<body>
  <div id="stage" data-composition-id="{ep_id}" data-start="0" data-width="{stage_w}" data-height="{stage_h}">
{chr(10).join(scene_layers)}
    <canvas id="fxCanvas" width="{stage_w}" height="{stage_h}"></canvas>
{hud_html}
{chr(10).join(sub_layers)}
{chr(10).join(audio_layers)}
    <script>
      const fx = document.getElementById("fxCanvas");
      const fctx = fx.getContext("2d");
      const particles = Array.from({{ length: 42 }}, (_, i) => ({{
        x: (i * 197) % {stage_w},
        y: (i * 311) % {stage_h},
        r: 2 + (i % 4) * 1.4,
        vy: 18 + (i % 5) * 10,
        col: i % 3 === 0 ? "#facc15" : "#38bdf8"
      }}));
      function drawFx(t) {{
        fctx.clearRect(0, 0, {stage_w}, {stage_h});
        for (const p of particles) {{
          const py = (p.y - t * p.vy + {stage_h} * 10) % {stage_h};
          const px = p.x + Math.sin(t * 1.6 + p.y * 0.01) * 18;
          fctx.globalAlpha = 0.28 + Math.abs(Math.sin(t * 2 + p.x)) * 0.35;
          fctx.fillStyle = p.col;
          fctx.beginPath(); fctx.arc(px, py, p.r, 0, Math.PI * 2); fctx.fill();
        }}
        fctx.globalAlpha = 1;
      }}
      const totalDur = {total_dur};
      const tl = gsap.timeline({{ paused: true }});
      const clock = {{ t: 0 }};
      tl.to(clock, {{
        t: totalDur,
        duration: totalDur,
        ease: "none",
        onUpdate: () => {{
          drawFx(clock.t);
          const tEl = document.getElementById("timerText");
          if (tEl) {{
            const rem = Math.max(0, Math.ceil(totalDur - clock.t));
            tEl.innerText = String(Math.floor(rem / 60)).padStart(2, "0") + ":" + String(rem % 60).padStart(2, "0");
          }}
        }}
      }}, 0);
{chr(10).join(gsap_lines)}
      drawFx(0);
      window.__timelines = window.__timelines || {{}};
      window.__timelines["{ep_id}"] = tl;
    </script>
  </div>
</body>
</html>
"""

def main():
    print(f"📡 Fetching saved episode '{EP_NUMBER}' from Google Sheets (GAS)...", flush=True)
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
    ep_dir.mkdir(parents=True, exist_ok=True)

    gh_env = os.getenv("GITHUB_ENV")
    if gh_env:
        with open(gh_env, "a", encoding="utf-8") as f:
            f.write(f"EP_DIR={ep_dir_name}\n")
            f.write(f"EP_LABEL={ep_label}\n")

    spd_val = float(bp.get("voice_speed", 1.0))
    rate_pct = int(round((spd_val - 1.0) * 100))
    eff_rate = f"{rate_pct:+d}%" if rate_pct != 0 else VOICE_RATE

    is_portrait = (ASPECT_RATIO != "16:9")
    download_anime_images(scenes, ep_dir / "images", is_portrait=is_portrait)
    timings = generate_scene_audios(scenes, ep_dir / "audio", voice_gender=VOICE_GENDER, rate=eff_rate)

    (ep_dir / "storyboard.json").write_text(
        json.dumps({"ep_number": ep_label, "ep_title": ep_title, "style_blueprint": bp, "scenes": scenes, "timings": timings}, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    html_out = build_ab_hyperframes_html(ep_dir_name.lower(), ep_label, ep_title, scenes, timings, bp)
    (ep_dir / "index.html").write_text(html_out, encoding="utf-8")
    print(f"✅ พร้อมเรนเดอร์แนวทาง A+B: episodes/{ep_dir_name}/index.html ({len(scenes)} ซีน, {sum(t['duration'] for t in timings):.2f}s)", flush=True)

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"❌ Render From Sheet (A+B) failed: {e}", file=sys.stderr, flush=True)
        sys.exit(1)
