import os
import re
import json
import sys
import html
import shutil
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
    "sub_y_pct": 85,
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
    "syswin_y_pct": 24,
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
                print(f"🎨 รับค่า Studio V25.1 สำเร็จ: font={bp['font_family']}, sub=({bp['sub_x_pct']}%,{bp['sub_y_pct']}%), size={bp['sub_size']}px, karaoke={bp['karaoke_style']}", flush=True)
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
        raise RuntimeError("ยังไม่มีข้อมูลตอนในแท็บ video_series เลยครับ กรุณากดบันทึกตอนจากหน้าเว็บลงชีตก่อน")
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
    avail = ", ".join([str(e.get("ep_number", "?")) for e in episodes[-8:]])
    raise RuntimeError(f"ไม่พบตอน '{ep_query}' ในแท็บ video_series (ตอนที่มีในชีต: {avail})")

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
            scenes.append({
                "scene_no": i,
                "theme": "courtyard_day_2d",
                "camCut": cuts[(i - 1) % len(cuts)],
                "cameraMotion": "zoom_in" if i % 2 == 1 else "dramatic_push",
                "dialogue": ln,
                "narration": ln,
                "speaker": "left"
            })

    normalized = []
    for idx, s in enumerate(scenes, start=1):
        dial = str(s.get("dialogue") or s.get("narration") or "").strip()
        if not dial:
            continue
        item = dict(s)
        item["scene_no"] = idx
        item["dialogue"] = dial
        item["narration"] = dial
        item.setdefault("theme", "courtyard_day_2d")
        item.setdefault("camCut", "over_shoulder" if idx % 2 == 1 else "ecu_hero_prop")
        item.setdefault("cameraMotion", "zoom_in")
        item.setdefault("puppetPose", "point_talk")
        item.setdefault("expression", "smirk_calm")
        item.setdefault("fxOverlay", "none")
        item.setdefault("highlight", "")
        normalized.append(item)

    if not normalized:
        raise RuntimeError("ไม่พบข้อความบทพากย์หรือซีนในตอนนี้เลยครับ")
    return normalized

def is_full_html_code(code: str) -> bool:
    c = (code or "").strip().lower()
    return c.startswith("<!doctype") or c.startswith("<html") or ("<body" in c and "</html>" in c)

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

def prepare_canvas_iframe_html(raw_html: str) -> str:
    bridge = """
<style id="hf-canvas-clean-css">
  html, body { margin: 0 !important; padding: 0 !important; width: 100% !important; height: 100% !important; overflow: hidden !important; background: #05080c !important; }
  .controls, .control-bar, .export-dock, #controls, #dock, [data-dock] { display: none !important; }
</style>
<script id="hf-canvas-bridge">
  window.addEventListener("message", function(ev) {
    if (!ev.data || ev.data.type !== "HF_SEEK") return;
    var t = Number(ev.data.time || 0);
    try {
      if (window.gsap && window.gsap.globalTimeline) {
        window.gsap.globalTimeline.pause();
        window.gsap.globalTimeline.time(t);
      }
      if (typeof window.seekTo === "function") window.seekTo(t);
      if (typeof window.renderAt === "function") window.renderAt(t);
      window.dispatchEvent(new CustomEvent("hf-seek", { detail: { time: t } }));
    } catch (e) {}
  });
</script>
"""
    if "</head>" in raw_html:
        return raw_html.replace("</head>", bridge + "\n</head>", 1)
    return bridge + "\n" + raw_html

def build_blueprint_css(bp: dict, is_portrait: bool) -> str:
    font_name = bp.get("font_family", "Kanit")
    sub_x = max(10, min(90, float(bp.get("sub_x_pct", 50))))
    sub_y = max(5, min(95, float(bp.get("sub_y_pct", 85))))
    sub_size = int(bp.get("sub_size", 46))
    stroke_w = max(0, min(16, float(bp.get("stroke_width", 6.5))))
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

    return f"""
    body {{ font-family: '{font_name}', 'Kanit', sans-serif; }}
    .hud-top {{ position: absolute; top: {badge_top}%; left: 48px; right: 48px; display: flex; justify-content: space-between; align-items: center; z-index: 30; }}
    .badge {{ background: rgba(15,23,42,0.88); border: 2px solid {badge_border}; padding: 10px 22px; border-radius: 14px; font-size: {28 if is_portrait else 22}px; font-weight: 800; color: {badge_border}; max-width: 72%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
    .timer {{ font-size: {30 if is_portrait else 22}px; font-weight: 800; color: #facc15; background: rgba(15,23,42,0.88); padding: 10px 20px; border-radius: 14px; border: 2px solid #facc15; }}
    .subtitle-box {{ position: absolute; top: {sub_y}%; left: {sub_x}%; transform: translate(-50%, -50%); width: {930 if is_portrait else 1080}px; text-align: center; font-size: {sub_size}px; font-weight: 900; line-height: 1.38; color: {sub_color}; -webkit-text-stroke: {max(1, round(stroke_w * 0.45, 1))}px {sub_stroke}; paint-order: stroke fill; text-shadow: 0 5px 16px rgba(0,0,0,0.96), 0 0 {max(2, round(stroke_w))}px {sub_stroke}; }}
    .hl {{ {hl_css} }}
    """

def build_audio_and_sub_blocks(scenes: list, timings: list, bp: dict):
    audio_tags = []
    for t in timings:
        audio_tags.append(
            f'    <audio data-start="{t["start"]}" data-duration="{t["audio_duration"]}" '
            f'data-track-index="2" data-volume="1.0" src="{t["audio_file"]}"></audio>'
        )
    sub_divs, sub_gsap = [], []
    if SHOW_SUBTITLES:
        for i, (sc, tm) in enumerate(zip(scenes, timings), start=1):
            sid = f"sub_{i}"
            st, du = tm["start"], tm["duration"]
            sub_html = format_subtitle_html(sc.get("narration", ""), sc.get("highlight", ""), bp)
            sub_divs.append(
                f'    <div class="sub-wrap clip" id="{sid}" data-start="{st}" data-duration="{du}" data-track-index="1">'
                f'<div class="subtitle-box">{sub_html}</div></div>'
            )
            sub_gsap.append(
                f'      tl.set("#{sid}", {{ opacity: 1 }}, {st});\n'
                f'      tl.from("#{sid} .subtitle-box", {{ y: 26, opacity: 0, duration: 0.32, ease: "power3.out" }}, {st});\n'
                f'      tl.set("#{sid}", {{ opacity: 0 }}, {round(st + du, 2)});'
            )
    return "\n".join(audio_tags), "\n".join(sub_divs), "\n".join(sub_gsap)

def build_hud_html(ep_label: str, ep_title: str, total_dur: float, bp: dict) -> str:
    show_badge = bp.get("badge_show", True)
    show_timer = bp.get("timer_show", True)
    if not show_badge and not show_timer:
        return ""
    b_html = f'<div class="badge">{html.escape(ep_label)} | {html.escape(ep_title)}</div>' if show_badge else '<div></div>'
    t_html = '<div class="timer" id="timerText">00:00</div>' if show_timer else '<div></div>'
    return f'    <div class="hud-top clip" data-start="0" data-duration="{total_dur}" data-track-index="1">{b_html}{t_html}</div>'

def build_canvas_wrapper_html(ep_id: str, ep_label: str, ep_title: str, scenes: list, timings: list, bp: dict) -> str:
    total_dur = round(sum(t["duration"] for t in timings), 2)
    is_portrait = (ASPECT_RATIO != "16:9")
    stage_w, stage_h = (1080, 1920) if is_portrait else (1280, 720)
    audio_html, sub_divs, sub_gsap = build_audio_and_sub_blocks(scenes, timings, bp)
    hud_html = build_hud_html(ep_label, ep_title, total_dur, bp)
    bp_css = build_blueprint_css(bp, is_portrait)
    font_q = bp.get("font_family", "Kanit").replace(" ", "+")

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
    #canvasFrame {{ position: absolute; inset: 0; width: 100%; height: 100%; border: none; z-index: 1; }}
    .sub-wrap {{ position: absolute; inset: 0; opacity: 0; pointer-events: none; z-index: 25; }}
{bp_css}
  </style>
</head>
<body>
  <div id="stage" data-composition-id="{ep_id}" data-start="0" data-width="{stage_w}" data-height="{stage_h}">
    <iframe id="canvasFrame" class="clip" src="canvas_scene.html" data-start="0" data-duration="{total_dur}" data-track-index="0"></iframe>
{hud_html}
{sub_divs}
{audio_html}
    <script>
      const frame = document.getElementById("canvasFrame");
      const totalDur = {total_dur};
      const tl = gsap.timeline({{ paused: true }});
      const clock = {{ t: 0 }};
      tl.to(clock, {{
        t: totalDur,
        duration: totalDur,
        ease: "none",
        onUpdate: () => {{
          try {{
            if (frame && frame.contentWindow) frame.contentWindow.postMessage({{ type: "HF_SEEK", time: clock.t }}, "*");
            const tEl = document.getElementById("timerText");
            if (tEl) {{
              const rem = Math.max(0, Math.ceil(totalDur - clock.t));
              tEl.innerText = String(Math.floor(rem / 60)).padStart(2, "0") + ":" + String(rem % 60).padStart(2, "0");
            }}
          }} catch (e) {{}}
        }}
      }}, 0);
{sub_gsap}
      window.__timelines = window.__timelines || {{}};
      window.__timelines["{ep_id}"] = tl;
    </script>
  </div>
</body>
</html>
"""

def build_v23_html(ep_id: str, ep_label: str, ep_title: str, scenes: list, timings: list, sheet_data: dict, engine_mode: str, bp: dict) -> str:
    total_dur = round(sum(t["duration"] for t in timings), 2)
    is_portrait = (ASPECT_RATIO != "16:9")
    stage_w, stage_h = (1080, 1920) if is_portrait else (1280, 720)
    audio_html, sub_divs, sub_gsap = build_audio_and_sub_blocks(scenes, timings, bp)
    hud_html = build_hud_html(ep_label, ep_title, total_dur, bp)
    bp_css = build_blueprint_css(bp, is_portrait)
    font_q = bp.get("font_family", "Kanit").replace(" ", "+")

    sys_x = max(0.10, min(0.90, float(bp.get("syswin_x_pct", 50)) / 100.0))
    sys_y = max(0.08, min(0.85, float(bp.get("syswin_y_pct", 24)) / 100.0))
    for sc in scenes:
        if isinstance(sc.get("elemLayout"), dict) and isinstance(sc["elemLayout"].get("sysWin"), dict):
            sc["elemLayout"]["sysWin"]["x"] = sys_x
            sc["elemLayout"]["sysWin"]["y"] = sys_y

    payload_for_js = {
        "renderMode": engine_mode,
        "scenes": scenes,
        "timings": timings,
        "characters": sheet_data.get("characters", []),
        "character_vault": sheet_data.get("character_vault", {}),
        "location_vault": sheet_data.get("location_vault", {})
    }
    safe_json_str = json.dumps(payload_for_js, ensure_ascii=False).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="th">
<head>
  <meta charset="UTF-8">
  <title>{html.escape(ep_label)} — {html.escape(ep_title)}</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link href="https://fonts.googleapis.com/css2?family={font_q}:wght@600;800;900&family=Kanit:wght@600;800;900&display=swap" rel="stylesheet">
  <script src="https://cdn.jsdelivr.net/npm/gsap@3/dist/gsap.min.js"></script>
  <script src="v23_hyper_engine.js"></script>
  <script src="rigs_and_modules.js"></script>
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ background: #05080c; display: flex; justify-content: center; align-items: center; min-height: 100vh; overflow: hidden; }}
    #stage {{ position: relative; width: {stage_w}px; height: {stage_h}px; background: #05080c; overflow: hidden; color: #fff; }}
    #v23Canvas {{ position: absolute; inset: 0; width: 100%; height: 100%; display: block; z-index: 1; }}
    .sub-wrap {{ position: absolute; inset: 0; opacity: 0; pointer-events: none; z-index: 25; }}
{bp_css}
  </style>
</head>
<body>
  <div id="stage" data-composition-id="{ep_id}" data-start="0" data-width="{stage_w}" data-height="{stage_h}">
    <canvas id="v23Canvas" class="clip" width="{stage_w}" height="{stage_h}" data-start="0" data-duration="{total_dur}" data-track-index="0"></canvas>
{hud_html}
{sub_divs}
{audio_html}
    <script>
      window.EPISODE_DATA = {safe_json_str};
      const canvas = document.getElementById("v23Canvas");
      const totalDur = {total_dur};
      const tl = gsap.timeline({{ paused: true }});
      const clock = {{ t: 0 }};
      tl.to(clock, {{
        t: totalDur,
        duration: totalDur,
        ease: "none",
        onUpdate: () => {{
          window.V23HyperEngine.renderAt(canvas, clock.t, window.EPISODE_DATA);
          const tEl = document.getElementById("timerText");
          if (tEl) {{
            const rem = Math.max(0, Math.ceil(totalDur - clock.t));
            tEl.innerText = String(Math.floor(rem / 60)).padStart(2, "0") + ":" + String(rem % 60).padStart(2, "0");
          }}
        }}
      }}, 0);
{sub_gsap}
      window.V23HyperEngine.renderAt(canvas, 0, window.EPISODE_DATA);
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
    live_code = str(ep.get("live_scene_code") or "").strip()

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

    timings = generate_scene_audios(scenes, ep_dir / "audio", voice_gender=VOICE_GENDER, rate=eff_rate)
    (ep_dir / "storyboard.json").write_text(
        json.dumps({"ep_number": ep_label, "ep_title": ep_title, "style_blueprint": bp, "scenes": scenes, "timings": timings}, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    use_canvas_html = (RENDER_MODE == "AUTO_CANVAS_OR_V23" and is_full_html_code(live_code))
    if use_canvas_html:
        print(f"🎨 ตรวจพบโค้ด HTML เต็มจาก Gemini Canvas -> ประกอบร่างพร้อม Studio V25.1 Config ({len(scenes)} ซีน)!", flush=True)
        (ep_dir / "canvas_scene.html").write_text(prepare_canvas_iframe_html(live_code), encoding="utf-8")
        html_out = build_canvas_wrapper_html(ep_dir_name.lower(), ep_label, ep_title, scenes, timings, bp)
    else:
        engine_mode = "anime_25d_sharp" if RENDER_MODE == "AUTO_CANVAS_OR_V23" else RENDER_MODE
        print(f"🎬 ใช้เอนจิน V23/V25.1 ({engine_mode}) + Studio Config ({len(scenes)} ซีน)!", flush=True)
        shutil.copy2(Path("engine/v23_hyper_engine.js"), ep_dir / "v23_hyper_engine.js")
        rig_parts = ["window.RIG_REGISTRY = window.RIG_REGISTRY || {};"]
        for js_file in sorted(Path("assets/rigs").rglob("*.js")):
            try:
                rig_parts.append(f"// [REPO RIG] {js_file.name}\n" + js_file.read_text(encoding="utf-8"))
            except Exception:
                pass
        for ent_name, rig_obj in (sheet_data.get("asset_rigs") or {}).items():
            snippet = str((rig_obj or {}).get("rig_code_snippet", "")).strip()
            if snippet:
                rig_parts.append(f"// [GAS RIG] {ent_name}\n" + snippet)
        if live_code and not is_full_html_code(live_code):
            clean_js = re.sub(r"^<script[^>]*>|</script>$", "", live_code, flags=re.IGNORECASE).strip()
            rig_parts.append("// [SHEET LIVE MODULE]\ntry {\n" + clean_js + "\n} catch(e) { console.warn(e); }")
        (ep_dir / "rigs_and_modules.js").write_text("\n\n".join(rig_parts) + "\n", encoding="utf-8")
        html_out = build_v23_html(ep_dir_name.lower(), ep_label, ep_title, scenes, timings, sheet_data, engine_mode, bp)

    (ep_dir / "index.html").write_text(html_out, encoding="utf-8")
    print(f"✅ พร้อมเรนเดอร์ episodes/{ep_dir_name}/index.html (รวม {sum(t['duration'] for t in timings):.2f} วินาที)", flush=True)

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"❌ Render From Sheet failed: {e}", file=sys.stderr, flush=True)
        sys.exit(1)
