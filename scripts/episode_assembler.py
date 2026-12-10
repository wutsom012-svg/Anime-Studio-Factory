import os
import re
import json
import sys
import html
import requests
from pathlib import Path

from thai_normalizer import load_pronunciation_dict, normalize_thai_for_tts
from tts_pipeline import generate_scene_audios

GAS_URL = os.getenv("GAS_URL", "").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
EP_NUMBER = os.getenv("EP_NUMBER", "EP.1").strip()
VOICE_GENDER = os.getenv("VOICE_GENDER", "MALE").upper().strip()
VOICE_RATE = os.getenv("VOICE_RATE", "+8%").strip()
SKIP_TTS = os.getenv("SKIP_TTS", "false").lower().strip() == "true"

def ep_folder_name(ep_str: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9]+", "", ep_str).upper()
    return clean if clean else "EP1"

def fetch_sheet_data() -> dict:
    if not GAS_URL:
        raise ValueError("Missing GAS_URL secret")
    resp = requests.get(f"{GAS_URL}?action=video_series", timeout=30)
    resp.raise_for_status()
    return resp.json()

def find_episode_recap(data: dict, ep_query: str) -> dict:
    recaps = data.get("recaps", [])
    if not recaps:
        raise RuntimeError("ไม่พบข้อมูลในแท็บ recap ของ Google Sheets")
    q_norm = re.sub(r"\s+", "", ep_query).lower()
    q_digits = re.sub(r"\D+", "", ep_query)
    for r in recaps:
        ep_val = str(r.get("ep", "") or r.get("episode", "") or r.get("title", "")).strip()
        if q_norm in re.sub(r"\s+", "", ep_val).lower():
            return r
        if q_digits and q_digits == re.sub(r"\D+", "", ep_val):
            return r
    print(f"⚠️ ไม่พบตอน '{ep_query}' แบบตรงตัว ใช้ตอนล่าสุดในชีตแทน")
    return recaps[-1]

def discover_models() -> list:
    candidates = ["gemini-flash-latest", "gemini-2.5-flash", "gemini-2.0-flash"]
    try:
        r = requests.get(f"https://generativelanguage.googleapis.com/v1beta/models?key={GEMINI_API_KEY}", timeout=15)
        if r.status_code == 200:
            for m in r.json().get("models", []):
                name = m.get("name", "").replace("models/", "")
                methods = m.get("supportedGenerationMethods", [])
                if "generateContent" in methods and "flash" in name.lower() and "tts" not in name.lower() and name not in candidates:
                    candidates.append(name)
    except Exception:
        pass
    return candidates

def generate_storyboard(recap: dict, characters: list) -> dict:
    if not GEMINI_API_KEY:
        raise ValueError("Missing GEMINI_API_KEY secret")

    rules = Path("skills/director_6shot_rules.md").read_text(encoding="utf-8")
    char_names = [str(c.get("name", "")).strip() for c in characters[:30] if c.get("name")]
    recap_text = json.dumps(recap, ensure_ascii=False)

    prompt = f"""You are an elite Anime Shorts Director for 9:16 vertical videos (HyperFrames).
Follow these rules strictly:
{rules}

## AVAILABLE CHARACTERS:
{", ".join(char_names)}

## SOURCE EPISODE RECAP FROM GOOGLE SHEETS:
{recap_text}

Return ONLY a valid JSON object with this exact schema:
{{
  "ep_title": "ชื่อตอนสั้นๆ กระชากใจ (ภาษาไทย)",
  "theme_color": "#38bdf8",
  "scenes": [
    {{
      "shot_type": "ECU_PROP | OTS_DIALOGUE | TOP_DOWN_90 | POV_IMPACT | ORBIT_HERO | SPLIT_SCREEN",
      "mood": "MYSTERY | ACTION | SHOCK | EPIC | CALM",
      "bg_gradient": "radial-gradient(circle at 50% 35%, #1b2838 0%, #0b1015 75%)",
      "narration": "บทพากย์ภาษาไทย 1-2 ประโยคสั้นๆ กระชับ",
      "highlight": "คำสำคัญ 1-2 คำจากบทพากย์ที่จะทำแถบไฮไลต์สีเขียวสะท้อนแสง",
      "rule_card_title": "หัวข้อการ์ดแจ้งเตือน (หรือค่าว่าง '' ถ้าซีนนี้ไม่มีการ์ด)",
      "rule_card_text": "ข้อความในการ์ด (หรือค่าว่าง '')",
      "visual_icon": "อีโมจิหรือสัญลักษณ์แทนพร็อพ/ซีน เช่น 🥚, 🐉, ⚔️, 🔥, 💍",
      "actor_name": "ชื่อตัวละครหลักในซีน (หรือค่าว่าง '')"
    }}
  ]
}}
"""
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.6, "responseMimeType": "application/json"}
    }

    last_err = None
    for model in discover_models():
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={GEMINI_API_KEY}"
        print(f"🎬 Directing storyboard with {model}...")
        resp = requests.post(url, json=payload, timeout=90)
        if resp.status_code == 200:
            text = resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
            text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE).strip()
            print(f"✅ Storyboard generated via {model}")
            return json.loads(text)
        last_err = f"{model} -> HTTP {resp.status_code}: {resp.text[:160]}"
        print(f"⚠️ {last_err}")

    raise RuntimeError(f"All Gemini models failed: {last_err}")

def format_subtitle_html(narration: str, highlight: str) -> str:
    safe_text = html.escape(narration)
    safe_hl = html.escape(highlight or "").strip()
    if safe_hl and safe_hl in safe_text:
        return safe_text.replace(safe_hl, f'<span class="hl">{safe_hl}</span>', 1)
    return safe_text

def build_hyperframes_html(ep_id: str, ep_label: str, storyboard: dict, timings: list) -> str:
    scenes = storyboard.get("scenes", [])
    total_dur = round(sum(t["duration"] for t in timings), 2) if timings else 10.0
    ep_title = html.escape(storyboard.get("ep_title", ep_label))

    audio_tags = []
    if not SKIP_TTS:
        for t in timings:
            audio_tags.append(
                f'    <audio data-start="{t["start"]}" data-duration="{t["audio_duration"]}" '
                f'data-track-index="2" data-volume="1.0" src="{t["audio_file"]}"></audio>'
            )
    audio_html = "\n".join(audio_tags)

    scene_divs = []
    gsap_steps = []

    for i, (sc, tm) in enumerate(zip(scenes, timings), start=1):
        sid = f"scene_{i}"
        st = tm["start"]
        du = tm["duration"]
        bg = sc.get("bg_gradient") or "radial-gradient(circle at 50% 35%, #1b2838 0%, #0b1015 75%)"
        shot = html.escape(sc.get("shot_type", "ORBIT_HERO"))
        icon = html.escape(sc.get("visual_icon", "✨"))
        actor = html.escape(sc.get("actor_name", ""))
        sub_html = format_subtitle_html(sc.get("narration", ""), sc.get("highlight", ""))
        rc_title = html.escape(sc.get("rule_card_title", "").strip())
        rc_text = html.escape(sc.get("rule_card_text", "").strip())

        card_html = ""
        if rc_title or rc_text:
            card_html = f"""
      <div class="rule-card" id="{sid}_card">
        <div class="rule-title">💠 {rc_title or "SYSTEM ALERT"}</div>
        <div class="rule-text">{rc_text}</div>
      </div>"""

        actor_badge = f'<div class="actor-tag">{actor}</div>' if actor else ""

        scene_divs.append(f"""
    <div class="scene-layer clip" id="{sid}" data-start="{st}" data-duration="{du}" data-track-index="0" style="background:{bg};">
      <div class="light-cone"></div>
      <div class="shot-pill">{shot}</div>{card_html}
      <div class="hero-stage" id="{sid}_hero">
        <div class="rune-ring" id="{sid}_ring"></div>
        <div class="hero-emblem">{icon}</div>
        {actor_badge}
      </div>
      <div class="subtitle-box" id="{sid}_sub">{sub_html}</div>
    </div>""")

        gsap_steps.append(f"""
      tl.set("#{sid}", {{ opacity: 1, zIndex: {10 + i} }}, {st});
      tl.fromTo("#{sid}_hero", {{ scale: 0.92, y: 20 }}, {{ scale: 1.12, y: -10, duration: {du}, ease: "none" }}, {st});
      tl.to("#{sid}_ring", {{ rotation: 360, duration: {du}, ease: "none" }}, {st});
      tl.from("#{sid}_sub", {{ y: 35, opacity: 0, duration: 0.4, ease: "power3.out" }}, {st});""")

        if rc_title or rc_text:
            gsap_steps.append(f'      tl.fromTo("#{sid}_card", {{ scale: 0, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.5, ease: "back.out(1.7)" }}, {round(st + 0.35, 2)});')

        gsap_steps.append(f'      tl.set("#{sid}", {{ opacity: 0 }}, {round(st + du, 2)});')

    scenes_html = "\n".join(scene_divs)
    gsap_code = "\n".join(gsap_steps)

    return f"""<!DOCTYPE html>
<html lang="th">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{ep_label} — {ep_title}</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link href="https://fonts.googleapis.com/css2?family=Kanit:wght@600;800;900&display=swap" rel="stylesheet">
  <script src="https://cdn.jsdelivr.net/npm/gsap@3/dist/gsap.min.js"></script>
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ background: #05080c; display: flex; justify-content: center; align-items: center; min-height: 100vh; font-family: 'Kanit', sans-serif; overflow: hidden; }}
    #stage {{ position: relative; width: 1080px; height: 1920px; background: #05080c; overflow: hidden; color: #fff; }}
    .scene-layer {{ position: absolute; inset: 0; opacity: 0; overflow: hidden; }}
    .light-cone {{ position: absolute; top: -120px; left: 50%; transform: translateX(-50%); width: 920px; height: 1650px; background: linear-gradient(180deg, rgba(250,204,21,0.25) 0%, rgba(56,189,248,0.06) 55%, rgba(0,0,0,0) 100%); clip-path: polygon(34% 0%, 66% 0%, 100% 100%, 0% 100%); mix-blend-mode: screen; pointer-events: none; }}
    .hud-top {{ position: absolute; top: 80px; left: 56px; right: 56px; display: flex; justify-content: space-between; align-items: center; z-index: 90; }}
    .badge {{ background: rgba(15,23,42,0.88); border: 2px solid #38bdf8; padding: 12px 24px; border-radius: 14px; font-size: 30px; font-weight: 800; color: #38bdf8; max-width: 720px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
    .timer {{ font-size: 32px; font-weight: 800; color: #facc15; background: rgba(15,23,42,0.88); padding: 12px 22px; border-radius: 14px; border: 2px solid #facc15; }}
    .shot-pill {{ position: absolute; top: 180px; left: 56px; font-size: 22px; font-weight: 700; color: rgba(255,255,255,0.55); letter-spacing: 2px; }}
    .rule-card {{ position: absolute; top: 240px; left: 50%; transform: translateX(-50%); width: 900px; background: rgba(15,23,42,0.92); border-left: 12px solid #facc15; border-radius: 18px; padding: 28px 36px; box-shadow: 0 24px 60px rgba(0,0,0,0.65); z-index: 30; }}
    .rule-title {{ font-size: 28px; color: #facc15; font-weight: 800; margin-bottom: 6px; }}
    .rule-text {{ font-size: 38px; color: #f8fafc; font-weight: 800; line-height: 1.3; }}
    .hero-stage {{ position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%); width: 520px; height: 520px; display: flex; flex-direction: column; justify-content: center; align-items: center; }}
    .rune-ring {{ position: absolute; width: 500px; height: 500px; border-radius: 50%; border: 6px dashed rgba(56,189,248,0.65); box-shadow: 0 0 60px rgba(56,189,248,0.35); }}
    .hero-emblem {{ font-size: 190px; filter: drop-shadow(0 0 40px rgba(250,204,21,0.55)); z-index: 5; }}
    .actor-tag {{ margin-top: 24px; background: rgba(15,23,42,0.85); border: 2px solid rgba(250,204,21,0.75); color: #fef08a; font-size: 32px; font-weight: 800; padding: 6px 26px; border-radius: 999px; z-index: 6; }}
    .subtitle-box {{ position: absolute; bottom: 220px; left: 50%; transform: translateX(-50%); width: 930px; text-align: center; font-size: 52px; font-weight: 900; line-height: 1.38; text-shadow: 0 6px 18px rgba(0,0,0,0.96), 0 0 4px #000; z-index: 40; }}
    .hl {{ background: #d4e157; color: #0b1015; padding: 2px 16px; border-radius: 12px; text-shadow: none; }}
  </style>
</head>
<body>
  <div id="stage" data-composition-id="{ep_id}" data-start="0" data-width="1080" data-height="1920">
    <div class="hud-top clip" data-start="0" data-duration="{total_dur}" data-track-index="1">
      <div class="badge">{ep_label} | {ep_title}</div>
      <div class="timer" id="timerText">00:00</div>
    </div>
{scenes_html}
{audio_html}
    <script>
      const tl = gsap.timeline({{ paused: true }});
{gsap_code}
      const totalDur = {total_dur};
      const timerObj = {{ sec: totalDur }};
      tl.to(timerObj, {{
        sec: 0,
        duration: totalDur,
        ease: "none",
        onUpdate: () => {{
          const s = Math.max(0, Math.ceil(timerObj.sec));
          const m = Math.floor(s / 60);
          const r = s % 60;
          document.getElementById("timerText").innerText = String(m).padStart(2, "0") + ":" + String(r).padStart(2, "0");
        }}
      }}, 0);

      window.__timelines = window.__timelines || {{}};
      window.__timelines["{ep_id}"] = tl;
    </script>
  </div>
</body>
</html>
"""

def main():
    print(f"📡 Fetching Google Sheets data for {EP_NUMBER}...")
    sheet_data = fetch_sheet_data()
    recap = find_episode_recap(sheet_data, EP_NUMBER)
    characters = sheet_data.get("characters", [])
    glossary = sheet_data.get("glossary", [])

    storyboard = generate_storyboard(recap, characters)
    scenes = storyboard.get("scenes", [])
    if not scenes:
        raise RuntimeError("Gemini returned empty scenes")

    pron_rules = load_pronunciation_dict(glossary)
    voice_lines = []
    for idx, sc in enumerate(scenes, start=1):
        clean_tts = normalize_thai_for_tts(sc.get("narration", ""), pron_rules)
        sc["tts_text"] = clean_tts
        voice_lines.append(f"[S{idx:02d}] {clean_tts}")

    ep_dir_name = ep_folder_name(EP_NUMBER)
    ep_dir = Path("episodes") / ep_dir_name
    ep_dir.mkdir(parents=True, exist_ok=True)

    (ep_dir / "voice_clean.txt").write_text("\n".join(voice_lines) + "\n", encoding="utf-8")

    if SKIP_TTS:
        timings = []
        cursor = 0.0
        for idx, _ in enumerate(scenes, start=1):
            dur = 4.5
            timings.append({"scene_index": idx, "audio_file": f"audio/s{idx:02d}.mp3", "start": round(cursor, 2), "audio_duration": 4.25, "duration": dur})
            cursor = round(cursor + dur, 2)
    else:
        timings = generate_scene_audios(scenes, ep_dir / "audio", voice_gender=VOICE_GENDER, rate=VOICE_RATE)

    storyboard["timings"] = timings
    (ep_dir / "storyboard.json").write_text(json.dumps(storyboard, ensure_ascii=False, indent=2), encoding="utf-8")

    ep_id = ep_dir_name.lower()
    html_out = build_hyperframes_html(ep_id, EP_NUMBER, storyboard, timings)
    (ep_dir / "index.html").write_text(html_out, encoding="utf-8")

    print(f"✅ Episode {ep_dir_name} assembled! ({len(scenes)} scenes, total {sum(t['duration'] for t in timings):.2f}s)")

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"❌ Episode Assembler failed: {e}", file=sys.stderr)
        sys.exit(1)
