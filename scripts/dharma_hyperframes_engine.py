#!/usr/bin/env python3
# Dharma Studio HyperFrames Cinema Engine (V6.0)
# === [V9.2-D COMIC_TON_FRIEND_ALIAS START] ===
import os as _v92d_os
for _v92d_sk in ('STORY_MODE', 'DHARMA_STORY_MODE', 'INPUT_STORY_MODE'):
    if _v92d_os.environ.get(_v92d_sk, '').strip().upper() == 'COMIC_TON_FRIEND':
        _v92d_os.environ[_v92d_sk] = 'WALK_TON_FRIEND'
        _v92d_os.environ['COMIC_ACTION_FX'] = 'true'
        print('⚡🎭 [V9.2-H] COMIC_TON_FRIEND -> เปิดตัวละคร 2D ต้น/เพื่อน + เอฟเฟกต์คอมิก GitHub เต็มระบบ!', flush=True)
# === [V9.2-D COMIC_TON_FRIEND_ALIAS END] ===
# === [V9.5 STRICT_NO_TON_ISOLATION START] ===
import os as _v95_os
_V95_TON_ALLOWED_MODES = {'WALK_TON_FRIEND', 'COMIC_TON_FRIEND', 'WALK_NEN_DHARMA'}
_v95_cur_mode = (_v95_os.environ.get('STORY_MODE') or _v95_os.environ.get('DHARMA_STORY_MODE') or '').strip().upper()
if _v95_cur_mode and _v95_cur_mode not in _V95_TON_ALLOWED_MODES and _v95_cur_mode != 'AUTO_RANDOM':
    _v95_os.environ['DISABLE_2D_CUTOUT_CHARS'] = 'true'
    _v95_os.environ['FORCE_LOCK_STORY_MODE'] = _v95_cur_mode
    print(f'🛡️ [V9.5 Strict Isolation] โหมด {_v95_cur_mode} -> ปิดตัวละคร ต้น/เพื่อน 100% ห้ามโผล่และห้ามชีตเขียนทับโหมด!', flush=True)
# === [V9.5 STRICT_NO_TON_ISOLATION END] ===
import html as html_lib
import json
import os
import re
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import dharma_hybrid_engine as core

HF_W = 720
HF_H = 1280

def _load_character_png_map_json() -> str:
    import base64
    cmap = {}
    cdir = Path("assets/characters_github/active_rig") if (os.environ.get("USE_GITHUB_CHARACTERS", "false").strip().lower() in ("true", "1", "yes", "on") and Path("assets/characters_github/active_rig/ton.png").exists()) else Path("assets/characters")
    if cdir.exists() and os.environ.get("DISABLE_2D_CUTOUT_CHARS", "false").lower() != "true":
        for p in sorted(cdir.glob("*.png")):
            if p.stat().st_size > 2000:
                cmap[p.stem] = "data:image/png;base64," + base64.b64encode(p.read_bytes()).decode("ascii")
    return json.dumps(cmap)


def _gatekeep_cast_before_render(script_data: dict, mode_key: str) -> None:
    # V12.3: ขาดตัวละคร -> เก็บบทลงชีตเป็น 'รอสร้างตัวละคร' (ไม่ตัดเป็นผลิตแล้ว) + แจ้ง Telegram + ตั้ง CAST_WAITING=true
    import os, re, sys
    mode_u = str(mode_key or "").upper()
    if not (mode_u.startswith("WALK_") or "JONG" in mode_u or "COMIC" in mode_u):
        return
    req = set()
    if mode_u.startswith("WALK_") or "COMIC" in mode_u:
        req.update(["nen", "dharma"] if "NEN" in mode_u else ["ton", "friend"])
    elif "JONG" in mode_u:
        req.add("jong")
    for sc in (script_data.get("scenes") or []):
        for k_id in ("char_id", "speaker"):
            cid = str(sc.get(k_id) or "").strip().lower()
            if cid and cid not in ("narrator", "none", "auto", "system"):
                req.add(cid)
    if not req:
        return
    try:
        from cast_gatekeeper import check_and_enqueue_missing_cast
        ep_id = re.sub(r"[^A-Za-z0-9_-]+", "_", str(script_data.get("episode_code") or script_data.get("episode_id") or script_data.get("title") or mode_u))[:28] or mode_u
        missing = check_and_enqueue_missing_cast(ep_id, sorted(req))
        if missing and str(os.environ.get("ALLOW_SVG_FALLBACK", "")).lower() not in ("1", "true"):
            _v7_sync_drive_and_sheet(script_data, mode_key, [], status_label="รอสร้างตัวละคร")
            gh_env = os.environ.get("GITHUB_ENV", "")
            if gh_env:
                with open(gh_env, "a", encoding="utf-8") as _ef:
                    _ef.write("CAST_WAITING=true\n")
                    _ef.write("DHARMA_CAST_WAITING=true\n")
            print(f"⏸️ [V12.3 Cast Gatekeeper] หยุดก่อนเรนเดอร์เพื่อรอสร้างตัวละครบน Tampermonkey: {missing} (แจ้ง Telegram + เก็บสถานะ 'รอสร้างตัวละคร' แล้ว)", flush=True)
            sys.exit(0)
    except SystemExit:
        raise
    except Exception as e:
        print(f"⚠️ Cast Gatekeeper check skipped: {e}", flush=True)

def _v7_sync_drive_and_sheet(script_data: dict, mode_key: str, img_files: list, status_label: str = "ผลิตแล้ว"):
    try:
        from dharma_drive_sync import sync_episode_to_sheet_v7
        sync_episode_to_sheet_v7(
            script_data=script_data,
            story_mode=mode_key,
            status=status_label,
            image_paths=img_files,
            idea_text=str(os.environ.get("EP_QUERY", "") or script_data.get("title", "")),
        )
    except Exception as e:
        print(f"⚠️ V7 Drive/Sheet sync skipped: {e}", flush=True)

HF_FPS = 24


def synthesize_mode_ambient(dur_sec: float, mode_key: str, out_wav: Path):
    sr = 24000
    n = max(sr, int((dur_sec + 1.5) * sr))
    t = np.linspace(0.0, n / float(sr), n, endpoint=False, dtype=np.float32)
    rng = np.random.default_rng(2026)

    white = rng.normal(0.0, 1.0, size=n).astype(np.float32)
    k = np.ones(48, dtype=np.float32) / 48.0
    air = np.convolve(white, k, mode="same")
    air = air / (np.max(np.abs(air)) + 1e-6)

    u = str(mode_key or "").upper()
    if "EAVESDROP" in u:
        drone = 0.018 * np.sin(2 * np.pi * 65.4 * t) + 0.012 * np.sin(2 * np.pi * 98.0 * t)
        sway = 0.72 + 0.28 * np.sin(2 * np.pi * 0.08 * t)
        sig = (0.045 * air * sway) + drone
    elif "MONTAGE" in u:
        pulse = 0.55 + 0.45 * np.sin(2 * np.pi * 0.85 * t)
        pad = 0.025 * np.sin(2 * np.pi * 110.0 * t) + 0.018 * np.sin(2 * np.pi * 164.8 * t)
        sig = (0.025 * air) + (pad * pulse)
    elif "OFFICE" in u:
        pad = (
            0.020 * np.sin(2 * np.pi * 196.0 * t)
            + 0.016 * np.sin(2 * np.pi * 246.9 * t)
            + 0.014 * np.sin(2 * np.pi * 293.7 * t)
        )
        sway = 0.65 + 0.35 * np.sin(2 * np.pi * 0.16 * t)
        sig = (0.022 * air) + (pad * sway)
    elif "ESSAY" in u or "DIARY" in u:
        pad = (
            0.024 * np.sin(2 * np.pi * 130.8 * t)
            + 0.018 * np.sin(2 * np.pi * 196.0 * t)
            + 0.014 * np.sin(2 * np.pi * 246.9 * t)
        )
        sway = 0.60 + 0.40 * np.sin(2 * np.pi * 0.07 * t)
        sig = (0.032 * air) + (pad * sway)
    else:
        core.synthesize_soft_dharma_bgm(dur_sec, out_wav)
        return

    fi_n = min(n // 4, int(1.5 * sr))
    fo_n = min(n // 4, int(2.0 * sr))
    env = np.ones(n, dtype=np.float32)
    env[:fi_n] = np.linspace(0.0, 1.0, fi_n, dtype=np.float32)
    env[-fo_n:] = np.linspace(1.0, 0.0, fo_n, dtype=np.float32)
    sig = np.clip(sig * env, -0.95, 0.95)
    pcm = (sig * 32767.0).astype(np.int16)

    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def build_jcut_master_audio(scene_wavs: list, scene_durs: list, mode_key: str, out_wav: Path, work_dir: Path, overlap: float = 0.22):
    assert scene_wavs, "No scene wav files"
    starts = []
    cur = 0.0
    for idx, dur in enumerate(scene_durs):
        starts.append(cur)
        step = max(0.8, dur - (overlap if idx < len(scene_durs) - 1 else 0.0))
        cur += step
    total_dur = starts[-1] + scene_durs[-1]

    voice_track = work_dir / "master_voice_only.wav"
    if len(scene_wavs) == 1:
        shutil.copyfile(scene_wavs[0], voice_track)
    else:
        cmd = ["ffmpeg", "-y", "-v", "error"]
        for w in scene_wavs:
            cmd += ["-i", str(w)]
        filters = []
        labels = []
        for idx, st in enumerate(starts):
            ms = int(round(st * 1000.0))
            filters.append(f"[{idx}:a]adelay={ms}|{ms},apad[a{idx}]")
            labels.append(f"[a{idx}]")
        fc = ";".join(filters) + f";{''.join(labels)}amix=inputs={len(scene_wavs)}:duration=longest:normalize=0[vout]"
        cmd += ["-filter_complex", fc, "-map", "[vout]", "-t", f"{total_dur:.3f}", "-ar", "44100", "-ac", "2", str(voice_track)]
        subprocess.run(cmd, check=True)

    amb_wav = work_dir / "mode_ambient.wav"
    synthesize_mode_ambient(total_dur, mode_key, amb_wav)

    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-i", str(voice_track),
            "-i", str(amb_wav),
            "-filter_complex", "[0:a]volume=1.08[v];[1:a]volume=0.22[b];[v][b]amix=inputs=2:duration=first:dropout_transition=2[aout]",
            "-map", "[aout]",
            "-t", f"{total_dur:.3f}",
            "-ar", "44100", "-ac", "2",
            str(out_wav),
        ],
        check=True,
    )
    return starts, total_dur


def clamp_global_subtitles(scenes_meta: list) -> list:
    """กันซับซ้อนทับกันข้ามบรรทัดและข้ามซีน 100% (Audit Gate)"""
    flat = []
    for sc_i, sc in enumerate(scenes_meta):
        st0 = sc["start"]
        sc_end = st0 + sc["dur"]
        for sub in sc.get("subtitles", []):
            gs = st0 + sub["s"]
            ge = min(sc_end - 0.08, st0 + sub["e"])
            flat.append([sc_i, gs, ge, sub["text"]])
    for i in range(len(flat) - 1):
        max_end = flat[i + 1][1] - 0.12
        if flat[i][2] > max_end:
            flat[i][2] = max(flat[i][1] + 0.18, max_end)
    for sc in scenes_meta:
        sc["subtitles"] = []
    for sc_i, gs, ge, txt in flat:
        st0 = scenes_meta[sc_i]["start"]
        scenes_meta[sc_i]["subtitles"].append({
            "s": round(max(0.0, gs - st0), 3),
            "e": round(max(0.20, ge - st0), 3),
            "text": txt,
        })
    return scenes_meta


def build_hyperframes_html(script: dict, timeline_scenes: list, total_dur: float, mode_key: str, has_local_fonts: bool) -> str:
    title_safe = html_lib.escape(core.sanitize_display_text(script.get("title") or "ธรรมใกล้ใจ"))
    is_montage = "MONTAGE" in str(mode_key or "").upper()

    font_faces = ""
    if has_local_fonts:
        font_faces = (
            "    @font-face { font-family: 'KanitLocal'; src: url('./assets/fonts/Kanit-Regular.ttf') format('truetype'); font-weight: 400; font-style: normal; }\n"
            "    @font-face { font-family: 'KanitLocal'; src: url('./assets/fonts/Kanit-Medium.ttf') format('truetype'); font-weight: 500; font-style: normal; }\n"
            "    @font-face { font-family: 'KanitLocal'; src: url('./assets/fonts/Kanit-Bold.ttf') format('truetype'); font-weight: 700; font-style: normal; }\n"
        )

    payload_json = json.dumps(
        {
            "title": core.sanitize_display_text(script.get("title") or "ธรรมใกล้ใจ"),
            "sutta_ref": core.sanitize_display_text(script.get("sutta_ref") or ""),
            "mode": mode_key,
            "is_montage": is_montage,
            "total_dur": round(total_dur, 3),
            "scenes": timeline_scenes,
        },
        ensure_ascii=False,
    )

    tpl = '''<!DOCTYPE html>
<html lang="th">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>__TITLE__</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Kanit:wght@300;400;500;700&display=swap" rel="stylesheet" />
  <script src="https://cdn.jsdelivr.net/npm/gsap@3/dist/gsap.min.js"></script>
  <style>
__FONT_FACES__
    * { box-sizing: border-box; margin: 0; padding: 0; }
    html, body {
      width: 100%; height: 100%; background: #07080c;
      display: flex; align-items: center; justify-content: center;
      overflow: hidden; font-family: 'KanitLocal', 'Kanit', sans-serif;
      -webkit-font-smoothing: antialiased;
    }
    #stage {
      position: relative; width: __W__px; height: __H__px;
      overflow: hidden; background: #0a0c12; color: #fffbf4;
    }
    #shots-layer { position: absolute; inset: 0; z-index: 1; }
    .clip { position: absolute; inset: 0; overflow: hidden; }
    .scene-inner { position: absolute; inset: 0; opacity: 0; visibility: hidden; will-change: transform, opacity, clip-path, filter; }
    .shot-img { position: absolute; inset: -6%; width: 112%; height: 112%; object-fit: cover; will-change: transform, filter; }
    #paper-frame {
      position: absolute; inset: 0; z-index: 9; pointer-events: none;
      box-shadow: inset 0 0 0 10px rgba(249, 243, 232, 0.12), inset 0 0 70px rgba(24, 18, 12, 0.42);
    }
    #hero-quote-layer {
      position: absolute; inset: 0; z-index: 24; pointer-events: none;
      display: flex; align-items: center; justify-content: center; padding: 0 54px;
    }
    .hq-box {
      position: absolute; max-width: 600px; text-align: center; opacity: 0; visibility: hidden;
      padding: 20px 26px; border-radius: 18px; background: rgba(16, 14, 12, 0.46);
      backdrop-filter: blur(8px); -webkit-backdrop-filter: blur(8px);
    }
    .hq-text {
      font-size: 38px; line-height: 1.32; font-weight: 700; color: #fffaf0;
      text-shadow: 0 4px 22px rgba(0, 0, 0, 0.85);
    }
    .hq-underline { display: block; width: 160px; height: 10px; margin: 12px auto 0; }
    #mood-grade {
      position: absolute; inset: 0; z-index: 5; pointer-events: none;
      mix-blend-mode: soft-light; opacity: 0.35;
      background: radial-gradient(circle at 50% 35%, rgba(255, 214, 153, 0.28), rgba(14, 22, 38, 0.52));
    }
    #light-leak {
      position: absolute; top: -180px; left: -240px; width: 560px; height: 760px;
      z-index: 6; pointer-events: none; border-radius: 50%;
      background: radial-gradient(circle, rgba(255, 198, 120, 0.24) 0%, rgba(255, 160, 82, 0.08) 45%, rgba(0, 0, 0, 0) 75%);
      mix-blend-mode: screen; opacity: 0.55;
    }
    #film-grain {
      position: absolute; inset: -40px; z-index: 7; pointer-events: none; opacity: 0.055;
      background-image:
        radial-gradient(rgba(255,255,255,0.6) 1px, transparent 0),
        radial-gradient(rgba(255,240,210,0.4) 1px, transparent 0);
      background-size: 4px 4px, 7px 7px; background-position: 0 0, 2px 3px;
    }
    #scrim {
      position: absolute; inset: 0; z-index: 8; pointer-events: none;
      background:
        linear-gradient(to bottom, rgba(8, 10, 16, 0.52) 0%, rgba(8, 10, 16, 0.0) 20%),
        linear-gradient(to top, rgba(8, 10, 16, 0.86) 0%, rgba(8, 10, 16, 0.56) 24%, rgba(8, 10, 16, 0.0) 46%);
    }
    #top-progress-track {
      position: absolute; top: 98px; left: 42px; right: 42px; height: 2px;
      background: rgba(255, 250, 240, 0.16); z-index: 15; overflow: hidden; border-radius: 2px;
    }
    #top-progress-bar { width: 100%; height: 100%; background: linear-gradient(90deg, #e8c27c, #fff5dc); transform-origin: left center; }
    #brand-watermark {
      position: absolute; top: 114px; left: 0; right: 0; text-align: center;
      font-size: 15px; font-weight: 400; letter-spacing: 3.5px;
      color: rgba(255, 248, 234, 0.62); text-shadow: 0 2px 8px rgba(0, 0, 0, 0.55);
      z-index: 15; opacity: 0; visibility: hidden;
    }
    #opening-title {
      position: absolute; top: 168px; left: 48px; right: 48px;
      text-align: center; z-index: 20; pointer-events: none;
    }
    .ot-eyebrow {
      font-size: 15px; font-weight: 400; letter-spacing: 5px; color: #f4d69c;
      text-shadow: 0 2px 10px rgba(0, 0, 0, 0.65); margin-bottom: 12px; opacity: 0; visibility: hidden;
    }
    .ot-line {
      width: 96px; height: 2px; margin: 0 auto;
      background: linear-gradient(90deg, transparent, #e8c27c, transparent);
      transform-origin: center; opacity: 0; visibility: hidden;
    }
    .ot-main {
      margin: 16px 0; font-size: 36px; line-height: 1.28; font-weight: 700; color: #fffcf5;
      text-shadow: 0 4px 20px rgba(0, 0, 0, 0.72), 0 1px 4px rgba(0, 0, 0, 0.9);
      opacity: 0; visibility: hidden;
    }
    /* Layer 4.5: Walk-and-Talk 2.5D Characters */
    #walk-stage {
      position: absolute; left: 0; right: 0; bottom: 430px; height: 280px;
      z-index: 18; pointer-events: none; display: none;
      align-items: flex-end; justify-content: center; gap: 38px;
    }
    .walk-actor { position: relative; width: 225px; height: 305px; transform-origin: center bottom; }
    .walk-png { width: 100%; height: 100%; object-fit: contain; object-position: bottom center; transform-origin: center bottom; filter: drop-shadow(0 12px 18px rgba(0,0,0,0.34)); }
    .emote-pop { position: absolute; top: -18px; right: 12px; font-size: 44px; opacity: 0; transform: scale(0.4); filter: drop-shadow(0 4px 10px rgba(0,0,0,0.4)); pointer-events: none; }
    .walk-svg { width: 100%; height: 100%; overflow: visible; filter: drop-shadow(0 0 4px #ffffff) drop-shadow(0 0 2px #ffffff) drop-shadow(0 12px 18px rgba(0,0,0,0.32)); }

    /* Layer 4.6: Surreal Dharma Art (Letterbox + Double Exposure) */
    body.surreal-mode { background: #000000 !important; }
    body.surreal-mode #bg-layer {
      top: 22% !important; bottom: 22% !important; left: 0; right: 0;
      overflow: hidden; border-top: 1px solid rgba(255,255,255,0.08); border-bottom: 1px solid rgba(255,255,255,0.08);
    }
    body.surreal-mode #paper-frame, body.surreal-mode #mood-grade, body.surreal-mode #title-card { display: none !important; }
    body.surreal-mode .sub-box {
      bottom: 27% !important; background: transparent !important; backdrop-filter: none !important;
      box-shadow: none !important; border: none !important;
    }
    body.surreal-mode .sub-speaker { display: none !important; }
    body.surreal-mode .sub-text {
      font-size: 32px !important; font-weight: 500 !important; color: #ffffff !important;
      text-shadow: 0 3px 18px rgba(0,0,0,0.95), 0 1px 4px rgba(0,0,0,0.98) !important;
      letter-spacing: 0.4px;
    }
    #surreal-centerpiece {
      position: absolute; top: 22%; bottom: 22%; left: 0; right: 0;
      z-index: 14; pointer-events: none; display: none; overflow: hidden;
    }
    #surreal-centerpiece img {
      width: 100%; height: 100%; object-fit: cover;
      mix-blend-mode: screen; opacity: 0.76; filter: contrast(1.12) saturate(1.15);
    }
    #surreal-particles {
      position: absolute; top: 22%; bottom: 22%; left: 0; right: 0;
      z-index: 16; pointer-events: none; display: none; overflow: hidden;
    }
    .s-mote {
      position: absolute; width: 6px; height: 6px; border-radius: 50%;
      background: radial-gradient(circle, rgba(255,244,214,0.95), rgba(255,220,150,0));
    }
    /* V6.6 Sprite-Swap Stack + Hero Quote Upper Safe Zone in WALK_ mode */
    .sprite-stack { position: relative; width: 100%; height: 100%; transform-origin: center bottom; }
    .sprite-frame {
      position: absolute; inset: 0; width: 100%; height: 100%;
      object-fit: contain; object-position: bottom center;
      filter: drop-shadow(0 12px 18px rgba(0,0,0,0.34));
      will-change: opacity;
    }
    body.walk-mode #hero-quote-layer,
    body.walk-mode #hero-layer,
    body.walk-mode .hero-quote-box,
    body.walk-mode .hero-quote-wrap,
    body.walk-mode .hero-quote,
    body.walk-mode #hero-quote {
      top: 135px !important;
      bottom: auto !important;
      transform: none !important;
    }
    /* V6.6 Dynamic Hero Override */
    body.walk-mode #hero-layer,
    body.walk-mode #hero-quote,
    body.walk-mode #hero-quote-layer,
    body.walk-mode .hero-quote,
    body.walk-mode .hero-quote-box,
    body.walk-mode .hero-quote-wrap,
    body.walk-mode .hero_quote {
      top: 135px !important; bottom: auto !important;
    }
    /* V6.8.4: กันการ์ดสรุปทับหัวตัวละครในโหมด WALK_ */
    body.walk-mode #cards-layer {
      top: 150px !important;
      bottom: auto !important;
      align-items: flex-start !important;
      justify-content: flex-start !important;
      padding-top: 0 !important;
    }
    body.walk-mode .bullet-card,
    body.walk-mode .summary-card,
    body.walk-mode #cards-layer > div {
      max-height: 410px !important;
      padding: 20px 24px !important;
      margin-top: 0 !important;
      transform-origin: top center !important;
    }
    body.walk-mode #walk-stage {
      bottom: 245px !important;
    }
    body.walk-mode .walk-actor {
      width: 205px !important;
      height: 275px !important;
    }
    #cards-layer { position: absolute; top: 230px; left: 42px; width: 558px; z-index: 22; pointer-events: none; }
    .glass-card {
      position: absolute; top: 0; left: 0; width: 100%; padding: 24px 26px 22px;
      border-radius: 22px; background: rgba(252, 247, 236, 0.84);
      backdrop-filter: blur(18px); -webkit-backdrop-filter: blur(18px);
      border: 1px solid rgba(206, 170, 106, 0.68);
      box-shadow: 0 18px 42px rgba(8, 10, 16, 0.38), inset 0 1px 0 rgba(255, 255, 255, 0.75);
      opacity: 0; visibility: hidden;
    }
    .gc-head { font-size: 22px; font-weight: 700; color: #704216; padding-bottom: 12px; border-bottom: 1px solid rgba(206, 170, 106, 0.45); margin-bottom: 14px; }
    .gc-item { display: flex; align-items: flex-start; gap: 14px; margin-bottom: 12px; opacity: 0; visibility: hidden; }
    .gc-num { font-size: 18px; font-weight: 700; color: #b27a2a; min-width: 28px; padding-top: 2px; }
    .gc-txt { font-size: 20px; line-height: 1.38; font-weight: 400; color: #26221e; }
    .gc-ref { margin-top: 10px; font-size: 14px; color: #806c54; }
    #sub-layer {
      position: absolute; left: 42px; right: 116px; bottom: 320px; min-height: 120px;
      display: flex; flex-direction: column; justify-content: flex-end; align-items: center;
      text-align: center; z-index: 25; pointer-events: none;
    }
    .sub-block { position: absolute; bottom: 0; left: 0; right: 0; display: flex; flex-direction: column; align-items: center; opacity: 0; visibility: hidden; }
    .sub-speaker { display: inline-flex; align-items: center; gap: 6px; padding: 4px 14px; border-radius: 999px; background: rgba(20, 18, 16, 0.56); backdrop-filter: blur(10px); -webkit-backdrop-filter: blur(10px); border: 1px solid rgba(240, 200, 120, 0.45); font-size: 16px; font-weight: 500; letter-spacing: 1px; color: #f8d692; margin-bottom: 10px; box-shadow: 0 4px 14px rgba(0, 0, 0, 0.35); }
    .sub-text { font-size: 28px; line-height: 1.38; font-weight: 500; color: #fffbf4; text-shadow: 0 3px 14px rgba(0, 0, 0, 0.92), 0 1px 3px rgba(0, 0, 0, 0.95); word-break: keep-all; }
      /* === V7.4 Studio Thai Typography & Zero-Overlap Walk Layout === */
    body {
      font-family: 'IBM Plex Sans Thai', 'Noto Sans Thai', 'Kanit', sans-serif !important;
      -webkit-font-smoothing: antialiased;
      text-rendering: optimizeLegibility;
    }
    body.walk-mode #cards-layer {
      top: 108px !important;
      bottom: auto !important;
      align-items: flex-start !important;
      justify-content: flex-start !important;
      padding-top: 0 !important;
    }
    body.walk-mode .bullet-card,
    body.walk-mode .summary-card,
    body.walk-mode #cards-layer > div {
      max-height: 390px !important;
      padding: 18px 22px !important;
      margin-top: 0 !important;
    }
    /* ยกตัวละครขึ้นเหนือซับไตเติล (bottom: 350px -> รองเท้าสูงกว่ากล่องซับชัดเจน!) */
    body.walk-mode #walk-stage {
      bottom: 430px !important;
      z-index: 20 !important;
    }
    body.walk-mode .walk-actor {
      width: 205px !important;
      height: 265px !important;
    }
    /* ล็อกกล่องซับไตเติลให้อยู่ใต้รองเท้าตัวละคร และสูงกว่าขอบล่าง TikTok/Reels */
    body.walk-mode #caption-layer,
    body.walk-mode #sub-layer,
    body.walk-mode #sub-wrap,
    body.walk-mode #subtitle-layer,
    body.walk-mode #subtitle-wrap,
    body.walk-mode .sub-box,
    body.walk-mode .subtitle-box {
      bottom: 265px !important;
      top: auto !important;
      z-index: 40 !important;
      padding-left: 40px !important;
      padding-right: 108px !important;
    }
    /* แก้ฟอนต์ไทยแปลก: paint-order: stroke fill ทำให้เส้นขอบออกด้านนอก ไม่กินเนื้อสระ/วรรณยุกต์ */
    #sub-line,
    #sub-text,
    #subtitle-text,
    .caption-text,
    .sub-text,
    .subtitle-text {
      font-family: 'IBM Plex Sans Thai', 'Noto Sans Thai', 'Kanit', sans-serif !important;
      font-weight: 600 !important;
      font-size: 31px !important;
      line-height: 1.54 !important;
      letter-spacing: 0.015em !important;
      color: #ffffff !important;
      paint-order: stroke fill !important;
      -webkit-text-stroke: 5.5px rgba(8, 10, 16, 0.96) !important;
      text-shadow: 0 3px 12px rgba(0, 0, 0, 0.96), 0 6px 24px rgba(0, 0, 0, 0.88) !important;
      background: transparent !important;
      backdrop-filter: none !important;
      -webkit-backdrop-filter: none !important;
      padding: 4px 10px !important;
      border-radius: 0 !important;
      border: none !important;
      display: inline-block !important;
      max-width: 92% !important;
    }
    #speaker-pill,
    #spk-badge,
    .speaker,
    .speaker-badge,
    .speaker-pill,
    .speaker_name,
    .sub-speaker {
      font-family: 'IBM Plex Sans Thai', 'Noto Sans Thai', 'Kanit', sans-serif !important;
      font-weight: 600 !important;
      font-size: 20px !important;
      letter-spacing: 0.02em !important;
      padding: 5px 18px !important;
      margin-bottom: 10px !important;
      background: rgba(24, 28, 38, 0.88) !important;
      color: #f6e7c8 !important;
      border: 1px solid rgba(246, 231, 200, 0.35) !important;
    }
  </style>
  <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+Thai:wght@400;500;600;700&family=Noto+Sans+Thai:wght@400;500;600;700&display=swap" />
</head>
<body>
  <div id="stage" data-composition-id="ep_stage" data-start="0" data-duration="__DUR__" data-width="__W__" data-height="__H__">
    <div id="shots-layer"></div>
    <div id="mood-grade"></div>
    <div id="light-leak"></div>
    <div id="film-grain"></div>
    <div id="scrim"></div>
    <div id="top-progress-track"><div id="top-progress-bar"></div></div>
    <div id="brand-watermark">ธรรมใกล้ใจ</div>
    <div id="opening-title">
      <div class="ot-eyebrow">ธ ร ร ม ใ ก ล้ ใ จ</div>
      <div class="ot-line ot-line-top"></div>
      <div class="ot-main">__TITLE__</div>
      <div class="ot-line ot-line-bot"></div>
    </div>
    <div id="paper-frame"></div>
    <div id="hero-quote-layer"></div>
    <div id="walk-stage"></div>
    <div id="surreal-centerpiece"></div>
    <div id="surreal-particles"></div>
    <div id="cards-layer"></div>
    <div id="sub-layer"></div>
  </div>
  <script>
    const DATA = __PAYLOAD__;
    const shotsLayer = document.getElementById("shots-layer");
    const cardsLayer = document.getElementById("cards-layer");
    const subLayer = document.getElementById("sub-layer");

    window.__timelines = window.__timelines || {};
    const tl = gsap.timeline({ paused: true });

    tl.fromTo("#top-progress-bar", { scaleX: 0 }, { scaleX: 1, duration: DATA.total_dur, ease: "none" }, 0);
    tl.fromTo("#light-leak", { x: -40, y: -20, scale: 0.92, autoAlpha: 0.35 }, { x: 260, y: 180, scale: 1.18, autoAlpha: 0.58, duration: DATA.total_dur, ease: "sine.inOut" }, 0);

    const grainSteps = Math.max(8, Math.floor(DATA.total_dur * 6));
    for (let g = 0; g < grainSteps; g++) {
      const gx = ((g * 17) % 24) - 12;
      const gy = ((g * 29) % 24) - 12;
      tl.set("#film-grain", { x: gx, y: gy }, g / 6);
    }

    tl.fromTo(".ot-eyebrow", { y: 14, autoAlpha: 0 }, { y: 0, autoAlpha: 1, duration: 0.55, ease: "power3.out" }, 0.12);
    tl.fromTo(".ot-line", { scaleX: 0, autoAlpha: 0 }, { scaleX: 1, autoAlpha: 0.9, duration: 0.65, ease: "power3.out" }, 0.22);
    tl.fromTo(".ot-main", { y: 24, scale: 0.96, autoAlpha: 0 }, { y: 0, scale: 1, autoAlpha: 1, duration: 0.72, ease: "power3.out" }, 0.28);
    tl.to(["#opening-title .ot-eyebrow", "#opening-title .ot-line", "#opening-title .ot-main"], {
      y: -14, autoAlpha: 0, filter: "blur(6px)", duration: 0.65, ease: "power2.in", stagger: 0.04
    }, 2.95);
    tl.fromTo("#brand-watermark", { autoAlpha: 0 }, { autoAlpha: 1, duration: 0.6, ease: "power2.out" }, 3.55);

    const MOOD_BG = {
      sad: "radial-gradient(circle at 50% 35%, rgba(64, 112, 185, 0.28), rgba(10, 16, 32, 0.65))",
      warm: "radial-gradient(circle at 50% 35%, rgba(255, 206, 134, 0.34), rgba(34, 22, 12, 0.38))",
      calm: "radial-gradient(circle at 50% 35%, rgba(164, 194, 226, 0.20), rgba(12, 18, 30, 0.50))",
      teach: "radial-gradient(circle at 50% 35%, rgba(252, 232, 192, 0.32), rgba(28, 22, 16, 0.36))",
      shock: "radial-gradient(circle at 50% 35%, rgba(255, 178, 118, 0.28), rgba(20, 16, 36, 0.45))",
      smug: "radial-gradient(circle at 50% 35%, rgba(255, 196, 126, 0.28), rgba(24, 16, 26, 0.45))"
    };

    // Mode Setup: SURREAL_DHARMA_ART (Letterbox + Double Exposure) & WALK_ (2.5D)
    const modeStr = String(DATA.mode || "").toUpperCase();
    const isSurrealMode = modeStr.includes("SURREAL");
    const isWalkMode = modeStr.startsWith("WALK_");
    const isNenCast = modeStr.includes("NEN");

    if (isSurrealMode) {
      document.body.classList.add("surreal-mode");
      const cpBox = document.getElementById("surreal-centerpiece");
      const pBox = document.getElementById("surreal-particles");
      const firstShot = (DATA.scenes && DATA.scenes[0] && DATA.scenes[0].shots && DATA.scenes[0].shots[0]) || "";
      if (cpBox && firstShot) {
        cpBox.style.display = "block";
        const cpImg = document.createElement("img");
        cpImg.src = firstShot;
        cpBox.appendChild(cpImg);
        tl.fromTo(cpImg, { scale: 1.0, opacity: 0.68 }, { scale: 1.08, opacity: 0.84, duration: DATA.total_dur, ease: "sine.inOut" }, 0);
      }
      if (pBox) {
        pBox.style.display = "block";
        for (let i = 0; i < 18; i++) {
          const m = document.createElement("div");
          m.className = "s-mote";
          const x0 = (i * 41) % 700;
          const y0 = 60 + ((i * 53) % 580);
          m.style.left = x0 + "px";
          m.style.top = y0 + "px";
          pBox.appendChild(m);
          tl.fromTo(m,
            { x: 0, y: 0, opacity: 0.15, scale: 0.7 },
            { x: (i % 2 === 0 ? 45 : -45), y: -90 - (i % 4) * 25, opacity: 0.85, scale: 1.3, duration: DATA.total_dur, ease: "none" },
            0
          );
        }
      }
    }

    const walkStage = document.getElementById("walk-stage");
    let leftActor = null, rightActor = null;
    const CHAR_PNG_MAP = __CHAR_PNG_MAP__;
    const EMOTE_BY_MOOD = { tense: '💢', sad: '💧', calm: '✨', warm: '✨', epiphany: '💡', question: '❓' };
    function renderWalkActorHtml(kind) {
      const baseSrc = CHAR_PNG_MAP && CHAR_PNG_MAP[kind];
      if (baseSrc) {
        const stepSrc = (CHAR_PNG_MAP && CHAR_PNG_MAP[kind + "_step"]) || "";
        const talkSrc = (CHAR_PNG_MAP && CHAR_PNG_MAP[kind + "_talk"]) || "";
        const blinkSrc = (CHAR_PNG_MAP && CHAR_PNG_MAP[kind + "_blink"]) || "";
        let imgs = `<img class="sprite-frame sp-base" src="${baseSrc}" style="opacity:1;" />`;
        if (stepSrc) imgs += `<img class="sprite-frame sp-step" src="${stepSrc}" style="opacity:0;" />`;
        if (talkSrc) imgs += `<img class="sprite-frame sp-talk" src="${talkSrc}" style="opacity:0;" />`;
        if (blinkSrc) imgs += `<img class="sprite-frame sp-blink" src="${blinkSrc}" style="opacity:0;z-index:5;" />`;
        return `<div class="actor-bob sprite-stack">${imgs}<div class="emote-pop">✨</div></div>`;
      }
      return makeWalkCharSvg(kind) + `<div class="emote-pop">✨</div>`;
    }
    function makeWalkCharSvg(kind) {
      const cfg = {
        nen:    { shirt: "#ee8f34", accent: "#d6721a", pants: "#cf6c16", hair: "none",    stroke: "#4a2c18", skin: "#ffe4c8" },
        dharma: { shirt: "#f8f2e6", accent: "#e5d7be", pants: "#5b6d82", hair: "#3d332c", stroke: "#3a3028", skin: "#ffe0c2" },
        friend: { shirt: "#f29d5b", accent: "#dc7e3a", pants: "#4b5e7a", hair: "#332924", stroke: "#38261a", skin: "#ffe3c6" },
        ton:    { shirt: "#6b9ab0", accent: "#507d94", pants: "#3f4f63", hair: "#2b282e", stroke: "#23303a", skin: "#ffe1c4" },
      }[kind] || { shirt: "#6b9ab0", accent: "#507d94", pants: "#3f4f63", hair: "#2b282e", stroke: "#23303a", skin: "#ffe1c4" };

      const hairSvg = cfg.hair === "none"
        ? `<path d="M74 44 Q86 38 96 42" fill="none" stroke="#ffffff" stroke-width="3.5" stroke-linecap="round" opacity="0.65"/>`
        : `<path d="M48 76 C46 34, 134 34, 132 76 C122 58, 108 56, 90 57 C72 58, 58 58, 48 76 Z" fill="${cfg.hair}" stroke="${cfg.stroke}" stroke-width="3.2" stroke-linejoin="round"/>
           <path d="M68 42 Q82 36 96 40" fill="none" stroke="#ffffff" stroke-width="2.6" stroke-linecap="round" opacity="0.28"/>`;

      const robeAccent = kind === "nen"
        ? `<path d="M56 130 Q90 154 124 140 L122 196 Q90 208 58 196 Z" fill="${cfg.accent}" opacity="0.72"/>`
        : `<path d="M76 124 Q90 134 104 124" fill="none" stroke="${cfg.accent}" stroke-width="4" stroke-linecap="round"/>`;

      return `<svg viewBox="0 0 180 260" class="walk-svg">
        <ellipse cx="90" cy="244" rx="38" ry="9" fill="rgba(0,0,0,0.22)"/>
        <g class="actor-bob">
          <g class="leg-l" style="transform-origin:74px 194px">
            <path d="M66 192 C64 214, 66 228, 74 234 C82 238, 86 232, 84 216 L82 192 Z" fill="${cfg.pants}" stroke="${cfg.stroke}" stroke-width="3.2" stroke-linejoin="round"/>
          </g>
          <g class="leg-r" style="transform-origin:106px 194px">
            <path d="M98 192 L96 216 C94 232, 98 238, 106 234 C114 228, 116 214, 114 192 Z" fill="${cfg.pants}" stroke="${cfg.stroke}" stroke-width="3.2" stroke-linejoin="round"/>
          </g>
          <g class="arm-l" style="transform-origin:56px 136px">
            <path d="M58 134 C42 144, 38 166, 46 178 C52 184, 60 178, 62 164 Z" fill="${cfg.shirt}" stroke="${cfg.stroke}" stroke-width="3.2" stroke-linejoin="round"/>
          </g>
          <g class="arm-r" style="transform-origin:124px 136px">
            <path d="M122 134 C138 144, 142 166, 134 178 C128 184, 120 178, 118 164 Z" fill="${cfg.shirt}" stroke="${cfg.stroke}" stroke-width="3.2" stroke-linejoin="round"/>
          </g>
          <path d="M56 130 C56 112, 124 112, 124 130 C130 156, 130 184, 122 198 C108 208, 72 208, 58 198 C50 184, 50 156, 56 130 Z" fill="${cfg.shirt}" stroke="${cfg.stroke}" stroke-width="3.5" stroke-linejoin="round"/>
          ${robeAccent}
          <ellipse cx="90" cy="80" rx="43" ry="40" fill="${cfg.skin}" stroke="${cfg.stroke}" stroke-width="3.5"/>
          <circle cx="47" cy="84" r="7" fill="${cfg.skin}" stroke="${cfg.stroke}" stroke-width="3"/>
          <circle cx="133" cy="84" r="7" fill="${cfg.skin}" stroke="${cfg.stroke}" stroke-width="3"/>
          ${hairSvg}
          <g class="eyes">
            <circle cx="74" cy="82" r="5.2" fill="#2b1e16"/><circle cx="72.4" cy="80.2" r="1.9" fill="#ffffff"/>
            <circle cx="106" cy="82" r="5.2" fill="#2b1e16"/><circle cx="104.4" cy="80.2" r="1.9" fill="#ffffff"/>
          </g>
          <ellipse cx="63" cy="92" rx="6.5" ry="3.8" fill="#f79ca0" opacity="0.58"/>
          <ellipse cx="117" cy="92" rx="6.5" ry="3.8" fill="#f79ca0" opacity="0.58"/>
          <ellipse class="mouth" cx="90" cy="97" rx="6.5" ry="2.8" fill="#9c4238"/>
        </g>
      </svg>`;
    }

    if (isWalkMode && walkStage) {
      document.body.classList.add("walk-mode");
      walkStage.style.display = "flex";
      leftActor = document.createElement("div");
      leftActor.className = "walk-actor";
      leftActor.innerHTML = renderWalkActorHtml(isNenCast ? "nen" : "friend");
      rightActor = document.createElement("div");
      rightActor.className = "walk-actor";
      rightActor.innerHTML = renderWalkActorHtml(isNenCast ? "dharma" : "ton");
      walkStage.appendChild(leftActor);
      walkStage.appendChild(rightActor);

      const stepDur = 0.55;
      const steps = Math.ceil(DATA.total_dur / stepDur);
      // V6.8.4: เก็บช่วงเวลาที่ตัวละครแต่ละฝั่งกำลังพูด เพื่อไม่ให้ลูปเดินเปิด sp-step ซ้อนกับ sp-talk
      const talkWindows = [[], []];
      (DATA.scenes || []).forEach((sc) => {
        const s0 = Number(sc.start || 0);
        const s1 = s0 + Number(sc.dur || sc.duration || 0);
        const spk = String(sc.speaker || sc.side || "").toLowerCase();
        const isLeft = spk === "left" || spk === "friend" || spk === "nen";
        const isRight = spk === "right" || spk === "ton" || spk === "dharma";
        if (isLeft) talkWindows[0].push([s0 - 0.05, s1 + 0.05]);
        if (isRight) talkWindows[1].push([s0 - 0.05, s1 + 0.05]);
      });
      const isTalkingAt = (ai, t) => talkWindows[ai].some(([a, b]) => t >= a && t <= b);

      [leftActor, rightActor].forEach((act, ai) => {
        const bob = act.querySelector(".actor-bob");
        const spBase = act.querySelector(".sp-base");
        const spStep = act.querySelector(".sp-step");
        const spTalk = act.querySelector(".sp-talk");
        const spBlink = act.querySelector(".sp-blink");
        const phase = ai * 0.24;

        if (spBase) {
          const strideDur = 0.56;
          const strideCount = Math.ceil(DATA.total_dur / strideDur);
          for (let s = 0; s < strideCount; s++) {
            const st = s * strideDur + phase;
            if (st >= DATA.total_dur) break;
            if (isTalkingAt(ai, st)) continue;
            if (bob) {
              tl.to(bob, { y: -6, rotation: (s % 2 === 0 ? -1.2 : 1.2), duration: strideDur * 0.5, ease: "sine.out" }, st);
              tl.to(bob, { y: 0, rotation: 0, duration: strideDur * 0.5, ease: "sine.in" }, st + strideDur * 0.5);
            }
            if (spStep) {
              const showStep = (s % 2 === 1);
              tl.set(spBase, { opacity: showStep ? 0 : 1 }, st);
              tl.set(spStep, { opacity: showStep ? 1 : 0 }, st);
              if (spTalk) tl.set(spTalk, { opacity: 0 }, st);
            }
          }
          if (spBlink) {
            for (let bt = 1.8 + ai * 1.1; bt < DATA.total_dur - 0.3; bt += 3.6) {
              if (isTalkingAt(ai, bt)) continue;
              tl.set(spBlink, { opacity: 1 }, bt);
              tl.set(spBlink, { opacity: 0 }, bt + 0.14);
            }
          }
        } else {
          const ll = act.querySelector(".leg-l");
          const lr = act.querySelector(".leg-r");
          const al = act.querySelector(".arm-l");
          const ar = act.querySelector(".arm-r");
          for (let s = 0; s < steps; s++) {
            const st = s * stepDur + phase;
            if (st >= DATA.total_dur) break;
            if (bob) {
              tl.to(bob, { y: -7, duration: stepDur * 0.5, ease: "sine.out" }, st);
              tl.to(bob, { y: 0, duration: stepDur * 0.5, ease: "sine.in" }, st + stepDur * 0.5);
            }
            if (ll) tl.to(ll, { rotation: (s % 2 === 0 ? 14 : -14), duration: stepDur, ease: "sine.inOut" }, st);
            if (lr) tl.to(lr, { rotation: (s % 2 === 0 ? -14 : 14), duration: stepDur, ease: "sine.inOut" }, st);
            if (al) tl.to(al, { rotation: (s % 2 === 0 ? -16 : 16), duration: stepDur, ease: "sine.inOut" }, st);
            if (ar) tl.to(ar, { rotation: (s % 2 === 0 ? 16 : -16), duration: stepDur, ease: "sine.inOut" }, st);
          }
        }
      });
    }

    let globalShotCounter = 0;

    DATA.scenes.forEach((sc, scIdx) => {
      const scStart = sc.start;
      const scDur = sc.dur;
      const shots = sc.shots && sc.shots.length ? sc.shots : [];
      const nShots = Math.max(1, shots.length);
      const weights = nShots === 2 ? (scIdx % 2 === 0 ? [0.60, 0.40] : [0.40, 0.60])
                    : nShots === 3 ? [0.44, 0.26, 0.30]
                    : Array(nShots).fill(1 / nShots);
      let accOffset = 0;

      if (isWalkMode && leftActor && rightActor) {
        const isLeftSpk = (sc.speaker === "friend" || sc.speaker === "nen");
        const isRightSpk = (sc.speaker === "ton" || sc.speaker === "dharma");
        tl.to(leftActor, { scale: isLeftSpk ? 1.07 : 0.94, opacity: isRightSpk ? 0.78 : 1.0, duration: 0.35, ease: "power2.out" }, scStart);
        tl.to(rightActor, { scale: isRightSpk ? 1.07 : 0.94, opacity: isLeftSpk ? 0.78 : 1.0, duration: 0.35, ease: "power2.out" }, scStart);
        const talkAct = isLeftSpk ? leftActor : (isRightSpk ? rightActor : null);
        if (talkAct) {
          const mouth = talkAct.querySelector(".mouth");
          const bobEl = talkAct.querySelector(".actor-bob");
          const emoteEl = talkAct.querySelector(".emote-pop");
          const spBase = talkAct.querySelector(".sp-base");
          const spStep = talkAct.querySelector(".sp-step");
          const spTalk = talkAct.querySelector(".sp-talk");
          const spBlinkT = talkAct.querySelector(".sp-blink");
          if (spStep) tl.set(spStep, { opacity: 0 }, scStart);
          if (spBlinkT) tl.set(spBlinkT, { opacity: 0 }, scStart);

          if (emoteEl) {
            const em = EMOTE_BY_MOOD[sc.mood] || "✨";
            tl.set(emoteEl, { textContent: em }, scStart);
            tl.fromTo(emoteEl, { opacity: 0, scale: 0.4, y: 12 }, { opacity: 1, scale: 1.12, y: -6, duration: 0.35, ease: "back.out(2)" }, scStart + 0.1);
            tl.to(emoteEl, { opacity: 0, y: -22, duration: 0.35, ease: "power2.in" }, scStart + Math.min(scDur - 0.15, 2.2));
          }

          // V6.6: สลับเฟรมอ้าปาก+ยกมือพูด (_talk.png) และเด้งรับจังหวะโดยไม่บิด scaleX/scaleY
          const beats = Math.max(2, Math.floor(scDur / 0.28));
          for (let b = 0; b < beats; b++) {
            const bt = scStart + b * 0.28;
            if (bt + 0.14 < scStart + scDur) {
              const isOpen = (b % 2 === 0);
              if (mouth) tl.to(mouth, { attr: { ry: isOpen ? 6.2 : 2.5 }, duration: 0.12, ease: "none" }, bt);
              if (spTalk) {
                tl.set(spTalk, { opacity: isOpen ? 1 : 0 }, bt);
                if (spBase) tl.set(spBase, { opacity: isOpen ? 0 : 1 }, bt);
                if (spStep) tl.set(spStep, { opacity: 0 }, bt);
              }
              if (bobEl) {
                tl.to(bobEl, { y: isOpen ? -11 : -2, rotation: isOpen ? -1.8 : 1.4, duration: 0.14, ease: "sine.inOut" }, bt);
              }
            }
          }
          if (mouth) tl.set(mouth, { attr: { ry: 2.5 } }, scStart + scDur);
          if (spTalk) {
            tl.set(spTalk, { opacity: 0 }, scStart + scDur);
            if (spBase) tl.set(spBase, { opacity: 1 }, scStart + scDur);
          }
          if (bobEl) tl.to(bobEl, { y: 0, rotation: 0, duration: 0.18 }, scStart + scDur);
        }
      }

      tl.set("#mood-grade", { background: MOOD_BG[sc.mood] || MOOD_BG.calm }, scStart);

      shots.forEach((shotSrc, shIdx) => {
        const clip = document.createElement("div");
        clip.className = "clip";
        const inner = document.createElement("div");
        inner.className = "scene-inner";
        const img = document.createElement("img");
        img.className = "shot-img";
        img.src = shotSrc;
        inner.appendChild(img);
        clip.appendChild(inner);
        shotsLayer.appendChild(clip);

        const shotDur = scDur * (weights[shIdx] || (1 / nShots));
        const sStart = scStart + accOffset;
        const sEnd = sStart + shotDur;
        accOffset += shotDur;
        const isFirstEver = (scIdx === 0 && shIdx === 0);
        const moveType = (globalShotCounter++) % 4;
        const transDur = DATA.is_montage ? 0.16 : 0.42;

        if (DATA.is_montage) {
          tl.fromTo(
            img,
            { scale: 1.09, x: (shIdx % 2 === 0 ? -8 : 8), y: 4, rotation: (shIdx % 2 === 0 ? -0.45 : 0.45) },
            { scale: 1.02, x: 0, y: -4, rotation: 0, duration: shotDur + transDur, ease: "power2.out" },
            sStart
          );
        } else if (moveType === 0) {
          tl.fromTo(img, { scale: 1.02, x: 0, y: 0 }, { scale: 1.11, x: -6, y: -8, duration: shotDur + transDur, ease: "sine.inOut" }, sStart);
        } else if (moveType === 1) {
          tl.fromTo(img, { scale: 1.12, x: 8, y: -6 }, { scale: 1.02, x: -4, y: 4, duration: shotDur + transDur, ease: "sine.inOut" }, sStart);
        } else if (moveType === 2) {
          tl.fromTo(img, { scale: 1.08, x: -20, y: 0 }, { scale: 1.08, x: 20, y: -6, duration: shotDur + transDur, ease: "sine.inOut" }, sStart);
        } else {
          tl.fromTo(img, { scale: 1.08, x: 20, y: -8 }, { scale: 1.06, x: -18, y: 8, duration: shotDur + transDur, ease: "sine.inOut" }, sStart);
        }

        if (isFirstEver) {
          tl.set(inner, { autoAlpha: 1 }, 0);
        } else if (shIdx === 0 && !DATA.is_montage && (scIdx % 2 === 1)) {
          tl.fromTo(
            inner,
            { autoAlpha: 1, clipPath: "inset(0% 0% 100% 0%)", filter: "blur(3px)" },
            { autoAlpha: 1, clipPath: "inset(0% 0% 0% 0%)", filter: "blur(0px)", duration: 0.55, ease: "power3.out" },
            Math.max(0, sStart - 0.12)
          );
        } else {
          tl.fromTo(
            inner,
            { autoAlpha: 0, filter: DATA.is_montage ? "brightness(1.16)" : "blur(4px)" },
            { autoAlpha: 1, filter: "blur(0px) brightness(1)", duration: transDur, ease: "power2.out" },
            Math.max(0, sStart - (DATA.is_montage ? 0.04 : 0.18))
          );
        }

        const isLastEver = (scIdx === DATA.scenes.length - 1 && shIdx === nShots - 1);
        if (!isLastEver) {
          tl.set(inner, { autoAlpha: 0 }, sEnd + (DATA.is_montage ? 0.12 : 0.45));
        }
      });

      if (sc.bullet_card && sc.bullet_card.length) {
        const card = document.createElement("div");
        card.className = "glass-card";
        const head = document.createElement("div");
        head.className = "gc-head";
        head.textContent = sc.caption_pop || "ข้อคิดฝากไว้ในคืนนี้";
        card.appendChild(head);

        const itemEls = [];
        sc.bullet_card.slice(0, 4).forEach((btxt, bi) => {
          const row = document.createElement("div");
          row.className = "gc-item";
          const num = document.createElement("div");
          num.className = "gc-num";
          num.textContent = String(bi + 1).padStart(2, "0");
          const txt = document.createElement("div");
          txt.className = "gc-txt";
          txt.textContent = btxt;
          row.appendChild(num);
          row.appendChild(txt);
          card.appendChild(row);
          itemEls.push(row);
        });

        if (DATA.sutta_ref) {
          const refEl = document.createElement("div");
          refEl.className = "gc-ref";
          refEl.textContent = "อ้างอิง: " + DATA.sutta_ref;
          card.appendChild(refEl);
        }

        cardsLayer.appendChild(card);

        tl.fromTo(card, { y: 22, scale: 0.96, autoAlpha: 0 }, { y: 0, scale: 1, autoAlpha: 1, duration: 0.48, ease: "power3.out" }, scStart + 0.15);
        itemEls.forEach((el, bi) => {
          const revealT = scStart + 0.35 + (bi / Math.max(1, itemEls.length)) * (scDur * 0.48);
          tl.fromTo(el, { x: -16, autoAlpha: 0 }, { x: 0, autoAlpha: 1, duration: 0.38, ease: "back.out(1.4)" }, revealT);
        });
        tl.to(card, { y: -12, autoAlpha: 0, duration: 0.35, ease: "power2.in" }, Math.max(scStart + 0.8, scStart + scDur - 0.38));
      }

      const hqLayer = document.getElementById("hero-quote-layer");
      if (sc.hero_quote && sc.hero_quote.trim() && hqLayer) {
        const hq = document.createElement("div");
        hq.className = "hq-box";
        hq.innerHTML = `<div class="hq-text">${sc.hero_quote}</div><svg class="hq-underline" viewBox="0 0 160 10"><path d="M4 6 Q 80 1, 156 6" fill="none" stroke="#f0c878" stroke-width="3.2" stroke-linecap="round" stroke-dasharray="160" stroke-dashoffset="160"/></svg>`;
        hqLayer.appendChild(hq);
        const pathEl = hq.querySelector("path");
        const hqStart = scStart + Math.min(0.6, scDur * 0.15);
        const hqEnd = Math.max(hqStart + 1.4, scStart + scDur - 0.45);
        tl.fromTo(hq, { y: 26, scale: 0.94, autoAlpha: 0 }, { y: 0, scale: 1, autoAlpha: 1, duration: 0.55, ease: "power3.out" }, hqStart);
        if (pathEl) tl.to(pathEl, { strokeDashoffset: 0, duration: 0.65, ease: "power2.out" }, hqStart + 0.18);
        tl.to(hq, { y: -14, autoAlpha: 0, duration: 0.38, ease: "power2.in" }, hqEnd);
      }

      const spkName = sc.speaker_name || "";
      (sc.subtitles || []).forEach((sub) => {
        const block = document.createElement("div");
        block.className = "sub-block";
        if (spkName) {
          const spkEl = document.createElement("div");
          spkEl.className = "sub-speaker";
          spkEl.textContent = spkName;
          block.appendChild(spkEl);
        }
        const txtEl = document.createElement("div");
        txtEl.className = "sub-text";
        txtEl.textContent = sub.text;
        block.appendChild(txtEl);
        subLayer.appendChild(block);

        const st = scStart + sub.s;
        const et = scStart + sub.e;
        const sd = Math.max(0.25, et - st);
        const fadeIn = Math.min(0.22, sd * 0.25);
        const fadeOut = Math.min(0.18, sd * 0.22);

        tl.fromTo(block, { y: 0, autoAlpha: 0 }, { y: 0, autoAlpha: 1, duration: Math.min(0.08, fadeIn), ease: "none" }, st);
        tl.to(block, { y: 0, autoAlpha: 0, duration: Math.min(0.08, fadeOut), ease: "none" }, Math.max(st + 0.08, et - Math.min(0.08, fadeOut)));
      });
    });

    tl.to({}, { duration: 0.01 }, DATA.total_dur);
    window.__timelines["ep_stage"] = tl;
    if (!window.__HYPERFRAMES__) {
      tl.play();
    }
  </script>
</body>
</html>
'''
    return (
        tpl.replace("__TITLE__", title_safe)
        .replace("__FONT_FACES__", font_faces)
        .replace("__W__", str(HF_W))
        .replace("__H__", str(HF_H))
        .replace("__DUR__", f"{total_dur:.3f}")
        .replace("__PAYLOAD__", payload_json)
    )


def main():
    try:
        from channel_profile_loader import active_profile, apply_profile_to_topic
        _prof = active_profile()
    except Exception:
        _prof = {}
    if _prof:  # CHANNEL_PROFILE set: inject cast/topic guidance (unset -> unchanged)
        _cp0 = str(os.environ.get("CUSTOM_PROMPT", "") or "").strip()
        if not str(os.environ.get("EP_QUERY", "") or "").strip():
            os.environ["CUSTOM_PROMPT"] = apply_profile_to_topic(_prof, _cp0)
        print(f"📺 [CHANNEL_PROFILE] {os.environ.get('CHANNEL_PROFILE')} | {_prof.get('label', '')}", flush=True)
    project_dir = Path("_hf_project")
    assets_dir = project_dir / "assets"
    fonts_out = assets_dir / "fonts"
    work_dir = Path("_hf_work")
    for d in (project_dir, assets_dir, fonts_out, work_dir):
        d.mkdir(parents=True, exist_ok=True)

    has_local_fonts = False
    for fn in ("Kanit-Regular.ttf", "Kanit-Medium.ttf", "Kanit-Bold.ttf"):
        src_f = Path("_fonts") / fn
        if src_f.exists() and src_f.stat().st_size > 20000:
            shutil.copyfile(src_f, fonts_out / fn)
            has_local_fonts = True

    print(f"🔑 [HyperFrames V6.0] Cloudflare Pool: {len(core.CF_POOL)} บัญชี | HF Fallback: {'พร้อม' if core.HF_TOKEN else 'ไม่มี'}", flush=True)

    sm_key = core._parse_story_mode_key(core.STORY_MODE)
    gas_data = None
    src_upper = str(core.SCRIPT_SOURCE or "RANDOM").upper()
    is_code_or_kw = (core.EP_QUERY.upper() in ("", "LATEST", "LAST", "NEXT", "AUTO")) or bool(re.match(r"^[A-Za-z0-9_-]{2,28}$", core.EP_QUERY))

    if core.EP_QUERY and not is_code_or_kw:
        print(f"✍️ ใช้ไอเดียที่พิมพ์เอง: {core.EP_QUERY}", flush=True)
        script = core.resolve_script_by_source({}, direct_idea=core.EP_QUERY)
    elif ("RANDOM" in src_upper) and ("JSON" not in src_upper):
        script = core.resolve_script_by_source({})
    elif str(os.environ.get("CUSTOM_PROMPT", "") or "").strip() and not core.EP_QUERY:
        _cp_in = str(os.environ.get("CUSTOM_PROMPT", "")).strip()
        print(f"✍️ ใช้พร้อมท์จากกล่อง Custom Prompt: {_cp_in[:60]}...", flush=True)
        script = core.resolve_script_by_source({}, direct_idea=_cp_in)
    elif is_code_or_kw and core.DHARMA_GAS_URL:
        try:
            gas_data = core.fetch_idea_from_gas(core.EP_QUERY)
            script = core.resolve_script_by_source(gas_data)
        except Exception as _ge:
            _cp_fb = str(os.environ.get("CUSTOM_PROMPT", "") or "").strip()
            if _cp_fb:
                print(f"⚠️ ดึงชีตไม่เจอ ({_ge}) -> สลับใช้ Custom Prompt แทนทันที!", flush=True)
                script = core.resolve_script_by_source({}, direct_idea=_cp_fb)
            else:
                raise
    else:
        script = core.resolve_script_by_source({})

    resolved_mode = str(script.get("story_mode") or sm_key)
    print(f"🎬 HyperFrames Cinema V6.2 | {script.get('title', 'ธรรมใกล้ใจ')} | Mode={resolved_mode}", flush=True)
    _gatekeep_cast_before_render(script, script.get("story_mode") or script.get("mode") or os.environ.get("STORY_MODE", ""))
    _exec_stage = str(os.environ.get('EXECUTION_STAGE', 'FULL_VIDEO')).strip().upper()
    if _exec_stage == 'SCRIPT_ONLY_REVIEW':
        _v7_sync_drive_and_sheet(script, str(script.get('story_mode') or os.environ.get('STORY_MODE', '')), [], status_label='รอผู้รู้รีเช็ก')
        print('📝 [SCRIPT_ONLY_REVIEW] บันทึกบทพูด + หลักธรรม + JSON ลงชีตครบ 13 คอลัมน์แล้ว (หยุดก่อนเรนเดอร์ตามสั่ง)', flush=True)
        return

    scene_wavs = []
    scene_durs = []
    scene_meta_raw = []

    for idx, sc in enumerate(script.get("scenes") or []):
        sid = int(sc.get("id") or (idx + 1))
        sc["id"] = sid
        sc["bg_prompt"] = (
            sc.get("bg_prompt")
            or sc.get("video_prompt")
            or sc.get("image_prompt")
            or "cinematic warm Thailand atmosphere, 35mm film still, no text, vertical 9:16"
        )
        wav_path = work_dir / f"voice_{sid:02d}.wav"
        core.synthesize_scene_voice(sc, wav_path)
        dur, _, sub_timeline = core.analyze_audio_and_subtitles(wav_path, str(sc.get("text") or ""))
        scene_wavs.append(wav_path)
        scene_durs.append(dur)

        shot_prompts = [str(sp).strip() for sp in (sc.get("shots") or []) if str(sp).strip()] or [sc["bg_prompt"]]
        rel_shots = []
        for shot_i, sp in enumerate(shot_prompts):
            shot_name = f"bg_{sid:02d}_s{shot_i+1:02d}.png"
            shot_path = assets_dir / shot_name
            print(f"🎞️ [ซีน {sid} | ช็อต {shot_i+1}/{len(shot_prompts)}] เจนภาพต่อเนื่อง...", flush=True)
            core.generate_hybrid_scene_image(sp, shot_path, seed=100 + sid * 13 + shot_i, mood=sc.get("mood", "calm"))
            rel_shots.append(f"./assets/{shot_name}")

        spk_key = str(sc.get("speaker") or "narrator").lower()
        spk_name = ""
        if spk_key in ("friend", "ton", "nen", "dharma"):
            spk_meta = core.CHAR_META.get(spk_key, core.CHAR_META["narrator"])
            spk_name = core.sanitize_display_text(sc.get("speaker_name") or spk_meta["label"])[:14]

        scene_meta_raw.append(
            {
                "id": sid,
                "dur": round(dur, 3),
                "mood": str(sc.get("mood") or "calm").lower(),
                "speaker": spk_key,
                "speaker_name": spk_name,
                "hero_quote": core.sanitize_display_text(sc.get("hero_quote") or "")[:36],
                "caption_pop": core.sanitize_display_text(sc.get("caption_pop") or ""),
                "bullet_card": [core.sanitize_display_text(b) for b in (sc.get("bullet_card") or []) if str(b).strip()],
                "shots": rel_shots,
                "subtitles": [{"s": round(s, 3), "e": round(e, 3), "text": txt} for (s, e, txt) in sub_timeline if txt.strip()],
            }
        )

    master_wav = project_dir / "master_audio.wav"
    starts, total_dur = build_jcut_master_audio(scene_wavs, scene_durs, resolved_mode, master_wav, work_dir, overlap=0.22)
    for sc_m, st in zip(scene_meta_raw, starts):
        sc_m["start"] = round(st, 3)

    scene_meta_raw = clamp_global_subtitles(scene_meta_raw)
    html_code = build_hyperframes_html(script, scene_meta_raw, total_dur, resolved_mode, has_local_fonts)
    (project_dir / "index.html").write_text(html_code.replace("__CHAR_PNG_MAP__", _load_character_png_map_json()), encoding="utf-8")

    safe_code = re.sub(r"[^a-zA-Z0-9_-]", "", str(script.get("episode_code") or "hf")).lower() or "hf"
    final_mp4 = f"dharma_hf_{safe_code}.mp4"
    disc = f"\n⚠️ {script['disclaimer']}" if script.get("disclaimer") else ""
    ref_line = f"\n📖 อ้างอิง: {script['sutta_ref']}" if script.get("sutta_ref") else ""
    caption = (
        f"🎬 [{script.get('episode_code', '')}] {script.get('title', 'ธรรมใกล้ใจ')}\n"
        f"✨ Engine: HyperFrames + GSAP Cinema ({resolved_mode}){ref_line}{disc}\n\n"
        f"{script.get('hashtags', '#ธรรมใกล้ใจ #หนังสั้น')}"
    )

    meta = {
        "episode_code": script.get("episode_code", ""),
        "title": script.get("title", ""),
        "dharma_principle": script.get("dharma_principle", ""),
        "sutta_ref": script.get("sutta_ref", ""),
        "hashtags": script.get("hashtags", "#ธรรมใกล้ใจ #ข้อคิดชีวิต"),
        "story_mode": resolved_mode,
        "total_duration": round(total_dur, 3),
        "fps": HF_FPS,
        "width": HF_W,
        "height": HF_H,
        "audio_wav": str(master_wav),
        "final_mp4": final_mp4,
        "caption": caption,
    }
    (project_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    if gas_data:
        core.mark_done_in_gas(gas_data, script)

    core.write_gh_env_multiline("DHARMA_MP4", final_mp4)
    core.write_gh_env_multiline("DHARMA_CAPTION", caption)
    print(f"✅ [HyperFrames Project Ready] _hf_project/index.html ({total_dur:.1f}s | {len(scene_meta_raw)} ซีน) -> {final_mp4}", flush=True)
    import time as _v7_time
    _now_ts = _v7_time.time()
    _ep_imgs = sorted(assets_dir.glob("bg_*.png"))[:35]
    _v7_sync_drive_and_sheet(script, str(script.get("story_mode") or os.environ.get("STORY_MODE", "")), _ep_imgs, status_label="ผลิตแล้ว")





# === [V9.2 STEP_B_DHARMA_FX START] ===
def _v92_attach_dharma_motion_fx():
    import json as _json, os as _os, sys as _sys
    from pathlib import Path as _Path
    try:
        _sc = _Path(__file__).resolve().parent
        if str(_sc) not in _sys.path:
            _sys.path.insert(0, str(_sc))
        from beat_analyzer import pick_and_lock_episode_bgm as _lock_bgm
        _root = _sc.parent
        _hf_idx = _root / "_hf_project" / "index.html"
        if not _hf_idx.exists():
            _cands = sorted(
                [p for p in _root.rglob("index.html") if "vendor" not in str(p) and ("_hf_project" in str(p) or "dharma" in str(p).lower())],
                key=lambda p: p.stat().st_mtime, reverse=True,
            )
            if not _cands:
                return
            _hf_idx = _cands[0]
        _is_comic = _os.environ.get("COMIC_ACTION_FX", "false").strip().lower() in ("true", "1", "yes", "on")
        _lock_bgm(_hf_idx.parent, category="dharma", html_path=_hf_idx, fx_mode=("comic" if _is_comic else "dharma"))
    except Exception as _de:
        print(f"⚠️ [V9.2-H Dharma FX] skip: {str(_de)[:90]}", flush=True)
# === [V9.2 STEP_B_DHARMA_FX END] ===

if __name__ == "__main__":
    main()
    _v92_attach_dharma_motion_fx()
