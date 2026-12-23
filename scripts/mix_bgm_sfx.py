import base64
import json
import math
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import time
import wave
from pathlib import Path

import requests

CINEMA_MODE = str(os.getenv("CINEMA_FX_BGM", "AUTO_FULL") or "AUTO_FULL").strip()
RAW_KEYS = os.getenv("GEMINI_API_KEYS", "").strip()
PLAN_FILE = Path("v292_audio_plan.json")


def ffprobe_duration(media_path: Path) -> float:
    try:
        r = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(media_path),
            ],
            capture_output=True, text=True, timeout=20,
        )
        return max(0.0, float(r.stdout.strip()))
    except Exception:
        return 0.0


def has_audio_stream(media_path: Path) -> bool:
    try:
        r = subprocess.run(
            [
                "ffprobe", "-v", "error", "-select_streams", "a",
                "-show_entries", "stream=index", "-of", "csv=p=0",
                str(media_path),
            ],
            capture_output=True, text=True, timeout=15,
        )
        return bool(r.stdout.strip())
    except Exception:
        return False


def find_latest_mp4() -> Path | None:
    now = time.time()
    cands = []
    for p in Path(".").rglob("*.mp4"):
        if any(part in p.parts for part in (".git", "node_modules", "_v292_tmp")):
            continue
        if p.name.endswith("_v292mix.mp4"):
            continue
        try:
            st = p.stat()
            if st.st_size > 40_000 and (now - st.st_mtime) < 3600:
                cands.append((st.st_mtime, p))
        except Exception:
            pass
    if not cands:
        return None
    cands.sort(key=lambda x: x[0], reverse=True)
    return cands[0][1]


def detect_theme(mode_str: str, sample_text: str) -> str:
    up = mode_str.upper()
    if "DHARMA" in up or "ZEN" in up:
        return "DHARMA_GOLD"
    if "ANIME" in up or "EPIC" in up:
        return "ANIME_EPIC"
    dharma_kw = (
        "พระพุทธ", "พระสูตร", "พระไตรปิฎก", "ธรรมะ", "พระสงฆ์",
        "พระราหุล", "อชาตศัตรู", "กุศล", "อกุศล", "มิจฉา", "สามัญผล",
        "นิพพาน", "สมาธิ", "ปัญญา", "สติ", "ศีล", "กรรม", "อุทยาน",
    )
    hits = sum(1 for kw in dharma_kw if kw in sample_text)
    return "DHARMA_GOLD" if hits >= 2 else "ANIME_EPIC"


def try_generate_lyria_bgm(theme: str, out_wav: Path, tmp_dir: Path, total_dur: float = 60.0) -> bool:
    # [V8.9 LOCAL_BGM_POOL] เช็กเพลงฟรีใน assets/bgm/ ก่อนยิง Lyria (0 API Call!)
    try:
        import random as _rnd, subprocess as _sp
        _bgm_root = Path(__file__).resolve().parent.parent / 'assets' / 'bgm'
        _tone_u = str(theme or '').upper()
        _sub = _bgm_root / ('dharma' if ('DHARMA' in _tone_u or 'CALM' in _tone_u) else 'anime')
        _pool = []
        for _d in (_sub, _bgm_root):
            if _d.exists():
                _pool.extend([p for p in _d.iterdir() if p.is_file() and p.suffix.lower() in ('.mp3', '.wav', '.m4a', '.ogg') and p.stat().st_size > 10000])
        if _pool:
            _pick = _rnd.choice(_pool)
            _target_dur = max(10.0, float(total_dur or 60.0))
            _p_out = Path(out_wav)
            _codec = 'pcm_s16le' if _p_out.suffix.lower() == '.wav' else 'libmp3lame'
            _ff = _sp.run(['ffmpeg', '-y', '-v', 'error', '-stream_loop', '-1', '-i', str(_pick), '-t', f'{_target_dur:.2f}', '-af', f'afade=t=in:st=0:d=1.2,afade=t=out:st={max(1.0, _target_dur - 2.0):.2f}:d=2.0', '-c:a', _codec, str(_p_out)], capture_output=True, text=True)
            if _ff.returncode == 0 and _p_out.exists() and _p_out.stat().st_size > 4000:
                print(f'🎵 [Local BGM Pool] ใช้เพลงฟรีใน Repo: {_pick.name} (0 API Quota!)', flush=True)
                return True
    except Exception as _le:
        print(f'⚠️ Local BGM check skipped: {_le}', flush=True)
    keys = [k.strip() for k in RAW_KEYS.split(",") if k.strip()]
    if not keys:
        return False

    if theme == "DHARMA_GOLD":
        music_prompt = (
            "Peaceful meditative ancient Indian ambient instrumental background music for a Buddhist documentary. "
            "Soft warm bansuri bamboo flute melody, gentle subtle singing bowl harmonic drone, calm serene atmosphere, "
            "slow tempo 65 BPM, soft dynamics, strictly instrumental, no vocals, no lyrics, no drums."
        )
    else:
        music_prompt = (
            "Cinematic anime storytelling atmospheric instrumental background music. "
            "Emotional warm orchestral strings, subtle ambient synth pad, gentle dramatic tension, "
            "mid-slow tempo 85 BPM, smooth background bed for narration, strictly instrumental, no vocals, no lyrics."
        )

    models = ["lyria-3-clip-preview", "lyria-3.5", "lyria-3-pro-preview"]
    api_base = "https" + "://" + ".".join(["generativelanguage", "googleapis", "com"]) + "/v1beta/models"

    for mdl in models:
        zero_quota_hits = 0
        for idx, key in enumerate(keys, start=1):
            url = f"{api_base}/{mdl}:generateContent?key={key}"
            for modalities in (["AUDIO"], ["AUDIO", "TEXT"]):
                payload = {
                    "contents": [{"parts": [{"text": music_prompt}]}],
                    "generationConfig": {"responseModalities": modalities},
                }
                try:
                    print(f"🎵 ลองเจนเพลง BGM ด้วย {mdl} (คีย์ #{idx}/{len(keys)})...", flush=True)
                    r = requests.post(url, json=payload, timeout=55)
                    if r.status_code == 200:
                        data = r.json()
                        cands = data.get("candidates") or []
                        parts = (cands[0].get("content") or {}).get("parts") or [] if cands else []
                        for pt in parts:
                            inline = pt.get("inlineData") or pt.get("inline_data")
                            if inline and inline.get("data"):
                                raw_bytes = base64.b64decode(inline["data"])
                                mime = str(inline.get("mimeType") or inline.get("mime_type") or "").lower()
                                ext = ".mp3" if ("mpeg" in mime or "mp3" in mime) else (".wav" if "wav" in mime else ".bin")
                                raw_file = tmp_dir / f"lyria_raw{ext}"
                                raw_file.write_bytes(raw_bytes)
                                cmd = ["ffmpeg", "-y", "-v", "error"]
                                if "l16" in mime or "pcm" in mime:
                                    cmd += ["-f", "s16le", "-ar", "48000", "-ac", "2"]
                                cmd += ["-i", str(raw_file), "-ar", "44100", "-ac", "2", str(out_wav)]
                                ff = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
                                if ff.returncode == 0 and out_wav.exists() and ffprobe_duration(out_wav) >= 4.0:
                                    print(f"✨ เจนเพลง BGM สำเร็จด้วย {mdl} (คีย์ #{idx})!", flush=True)
                                    return True
                        break
                    elif r.status_code == 400 and modalities == ["AUDIO"]:
                        continue
                    elif r.status_code == 404:
                        print(f"⚠️ {mdl} ไม่รองรับ endpoint นี้ (404) -> ข้ามไปรุ่นถัดไป", flush=True)
                        zero_quota_hits = 99
                        break
                    elif r.status_code == 429:
                        print(f"⚠️ {mdl} คีย์ #{idx} ติดโควต้า (429)", flush=True)
                        if "limit: 0" in r.text.lower() or "check your plan" in r.text.lower():
                            zero_quota_hits += 1
                        break
                    else:
                        print(f"⚠️ {mdl} HTTP {r.status_code}: {r.text[:110]}", flush=True)
                        break
                except Exception as ex:
                    safe_err = re.sub(r"key=[A-Za-z0-9._-]+", "key=***", str(ex))
                    print(f"⚠️ {mdl} error: {safe_err}", flush=True)
                    break
            if zero_quota_hits >= 2:
                print(f"⚡ {mdl} โควต้าฟรีเป็น 0 -> ข้ามไปรุ่นถัดไปทันที", flush=True)
                break
    return False


def synthesize_procedural_bgm(theme: str, out_wav: Path, tmp_dir: Path) -> bool:
    """สร้างดนตรี Ambient Pad + เสียงขันทิเบต/บรรยากาศแบบนุ่มละมุนด้วย Python + FFmpeg Reverb"""
    sr = 24000
    loop_sec = 20.0
    n_samples = int(sr * loop_sec)
    raw_wav = tmp_dir / "proc_bgm_raw.wav"

    # ความถี่คอร์ดกลมกลืน (ลูปลงตัวทุก 20 วินาทีโดยไม่กระตุก)
    if theme == "DHARMA_GOLD":
        # คอร์ด Dsus2 / Pentatonic อุ่นสงบ (D3, A3, E4, F#4) + สปริงเบส D2
        voices = [
            (73.42, 0.22, 0.05, 0.0),
            (146.83, 0.24, 0.10, 0.7),
            (220.00, 0.20, 0.15, 1.5),
            (293.66, 0.14, 0.10, 2.3),
            (329.63, 0.09, 0.20, 3.1),
            (369.99, 0.06, 0.15, 4.0),
        ]
        bowl_times = [2.0, 11.5]
        bowl_freq = 432.0
    else:
        # คอร์ด D minor Cinematic (D2, A2, D3, F3, A3, C4)
        voices = [
            (73.42, 0.28, 0.10, 0.0),
            (110.00, 0.22, 0.15, 0.6),
            (146.83, 0.20, 0.10, 1.4),
            (174.61, 0.15, 0.20, 2.2),
            (220.00, 0.12, 0.15, 3.0),
            (261.63, 0.08, 0.10, 3.8),
        ]
        bowl_times = [0.5, 10.5]
        bowl_freq = 293.66

    buf = bytearray(n_samples * 4)  # Stereo 16-bit PCM
    two_pi = 2.0 * math.pi

    for i in range(n_samples):
        t = i / sr
        L = 0.0
        R = 0.0
        for freq, amp, lfo_hz, phase in voices:
            env = 0.62 + 0.38 * math.sin(two_pi * lfo_hz * t + phase)
            # ผสมฮาร์มอนิกอ่อนๆ ให้ได้เนื้อเสียงแบบแพดอบอุ่น
            s_l = math.sin(two_pi * freq * t + phase) + 0.18 * math.sin(two_pi * freq * 2.0 * t + phase)
            s_r = math.sin(two_pi * (freq * 1.0025) * t + phase + 0.5) + 0.18 * math.sin(two_pi * freq * 2.0 * t + phase + 0.4)
            L += s_l * amp * env
            R += s_r * amp * env

        # ใส่เสียงกังวานเบาๆ ของขันทิเบต/ระฆังแก้วเป็นระยะ
        for bt in bowl_times:
            dt = t - bt
            if 0.0 <= dt < 5.5:
                att = min(1.0, dt / 0.06)
                dec = math.exp(-dt * 0.72)
                b_sig = (
                    0.55 * math.sin(two_pi * bowl_freq * dt)
                    + 0.22 * math.sin(two_pi * bowl_freq * 2.756 * dt) * math.exp(-dt * 1.4)
                    + 0.10 * math.sin(two_pi * bowl_freq * 5.404 * dt) * math.exp(-dt * 2.4)
                ) * att * dec * 0.22
                L += b_sig
                R += b_sig * 0.92

        # Crossfade ขอบหัว-ท้าย 1 วินาทีให้วนลูปเนียนไร้รอยต่อ
        edge = 1.0
        if t < 0.8:
            edge = 0.65 + 0.35 * (t / 0.8)
        elif t > (loop_sec - 0.8):
            edge = 0.65 + 0.35 * ((loop_sec - t) / 0.8)

        il = max(-32767, min(32767, int(L * edge * 14000)))
        ir = max(-32767, min(32767, int(R * edge * 14000)))
        struct.pack_into("<hh", buf, i * 4, il, ir)

    with wave.open(str(raw_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(buf))

    # ใส่ FFmpeg Lowpass + Reverb ให้นุ่มเหมือนดนตรีสตูดิโอ
    af = "lowpass=f=1850,aecho=0.8:0.86:55|115:0.35|0.22,dynaudnorm=f=150:g=11"
    r = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(raw_wav), "-af", af, "-ar", "44100", "-ac", "2", str(out_wav)],
        capture_output=True, text=True, timeout=30,
    )
    return r.returncode == 0 and out_wav.exists()


def build_sfx_track(theme: str, total_dur: float, scene_cuts: list[float], out_wav: Path, tmp_dir: Path) -> bool:
    """สร้างแทร็กซาวด์ประกอบเปลี่ยนฉาก (ระฆังทิเบต/เสียงลมนุ่ม หรือ ซับเบส/วูชอนิเมะ) ตรงตำแหน่งคัตซีนเป๊ะ"""
    sr = 24000
    total_n = max(sr, int(math.ceil((total_dur + 0.5) * sr)))
    mix_buf = [0.0] * total_n
    two_pi = 2.0 * math.pi
    rng = random.Random(292)

    def add_chime(start_sec: float, base_hz: float = 528.0, gain: float = 0.50, dur: float = 2.6):
        s0 = int(start_sec * sr)
        n = int(dur * sr)
        for i in range(n):
            idx = s0 + i
            if idx >= total_n:
                break
            t = i / sr
            att = min(1.0, t / 0.025)
            sig = (
                0.65 * math.sin(two_pi * base_hz * t) * math.exp(-t * 1.15)
                + 0.25 * math.sin(two_pi * base_hz * 2.756 * t) * math.exp(-t * 2.1)
                + 0.12 * math.sin(two_pi * base_hz * 5.404 * t) * math.exp(-t * 3.5)
            ) * att * gain
            mix_buf[idx] += sig

    def add_whoosh(start_sec: float, gain: float = 0.26, dur: float = 0.72, low_smooth: float = 0.88):
        s0 = int(max(0.0, start_sec - dur * 0.45) * sr)
        n = int(dur * sr)
        lp = 0.0
        for i in range(n):
            idx = s0 + i
            if idx >= total_n:
                break
            u = i / max(1, n - 1)
            env = math.sin(math.pi * u) ** 2
            noise = rng.uniform(-1.0, 1.0)
            lp = low_smooth * lp + (1.0 - low_smooth) * noise
            mix_buf[idx] += lp * env * gain

    def add_sub_boom(start_sec: float, gain: float = 0.42, dur: float = 0.85):
        s0 = int(max(0.0, start_sec - 0.05) * sr)
        n = int(dur * sr)
        phase = 0.0
        for i in range(n):
            idx = s0 + i
            if idx >= total_n:
                break
            t = i / sr
            freq = 105.0 * math.exp(-t * 2.4) + 38.0
            phase += two_pi * freq / sr
            att = min(1.0, t / 0.015)
            dec = math.exp(-t * 3.8)
            mix_buf[idx] += math.sin(phase) * att * dec * gain

    clean_cuts = sorted({round(c, 2) for c in scene_cuts if 0.5 < c < (total_dur - 1.0)})
    if not clean_cuts and total_dur > 10.0:
        step = max(6.0, total_dur / 8.0)
        t_cur = step
        while t_cur < total_dur - 2.0:
            clean_cuts.append(round(t_cur, 2))
            t_cur += step

    if theme == "DHARMA_GOLD":
        add_chime(0.10, base_hz=528.0, gain=0.45, dur=2.8)
        for ci, cut_t in enumerate(clean_cuts):
            add_whoosh(cut_t, gain=0.22, dur=0.75, low_smooth=0.91)
            if ci == len(clean_cuts) - 1:
                add_chime(cut_t + 0.05, base_hz=432.0, gain=0.34, dur=2.5)
    else:
        add_sub_boom(0.08, gain=0.40, dur=0.80)
        for ci, cut_t in enumerate(clean_cuts):
            add_whoosh(cut_t, gain=0.28, dur=0.55, low_smooth=0.84)
            if ci % 2 == 0:
                add_sub_boom(cut_t, gain=0.28, dur=0.65)

    raw_sfx = tmp_dir / "sfx_raw.wav"
    pcm = bytearray(total_n * 2)
    for i, v in enumerate(mix_buf):
        iv = max(-32767, min(32767, int(v * 24000)))
        struct.pack_into("<h", pcm, i * 2, iv)

    with wave.open(str(raw_sfx), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(pcm))

    af = "lowpass=f=2600,aecho=0.8:0.75:45|90:0.28|0.15"
    r = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(raw_sfx), "-af", af, "-ar", "44100", "-ac", "2", str(out_wav)],
        capture_output=True, text=True, timeout=30,
    )
    return r.returncode == 0 and out_wav.exists()


def main():
    mode_up = CINEMA_MODE.upper()
    if mode_up.startswith("OFF") or "FX_25D_ONLY" in mode_up:
        print(f"⏭️ ข้ามการมิกซ์ BGM & SFX ตามตัวเลือก ({CINEMA_MODE})", flush=True)
        return

    mp4_path = find_latest_mp4()
    if not mp4_path:
        print("⚠️ ไม่พบไฟล์ MP4 ล่าสุดสำหรับมิกซ์ BGM & SFX -> ข้ามขั้นตอนนี้", flush=True)
        return

    total_dur = ffprobe_duration(mp4_path)
    if total_dur < 1.5:
        print(f"⚠️ ความยาวไฟล์ {mp4_path} สั้นเกินไป ({total_dur:.2f}s) -> ข้าม", flush=True)
        return

    plan = {}
    if PLAN_FILE.exists():
        try:
            plan = json.loads(PLAN_FILE.read_text(encoding="utf-8"))
        except Exception:
            plan = {}

    sample_text = str(plan.get("sample_text") or "")
    scene_cuts = plan.get("scene_cuts") or []
    theme = plan.get("theme") or detect_theme(CINEMA_MODE, sample_text)

    print(f"🎬 เริ่มมิกซ์ BGM & SFX | ไฟล์: {mp4_path} ({total_dur:.1f}s) | โทน: {theme} | คัตซีน: {len(scene_cuts)} จุด", flush=True)

    tmp_dir = Path("_v292_tmp")
    tmp_dir.mkdir(exist_ok=True)
    bgm_wav = tmp_dir / "bgm.wav"
    sfx_wav = tmp_dir / "sfx.wav"
    out_mp4 = mp4_path.with_name(mp4_path.stem + "_v292mix.mp4")

    # 1. สร้าง BGM (ลอง Lyria ก่อน -> สำรองด้วย Ambient Pad นุ่มๆ)
    used_lyria = try_generate_lyria_bgm(theme, bgm_wav, tmp_dir, total_dur=total_dur)
    if not used_lyria:
        print("🎹 สลับไปสังเคราะห์เพลง Ambient Pad + Reverb แบบนุ่ม (Zero-Quota Fallback)...", flush=True)
        assert synthesize_procedural_bgm(theme, bgm_wav, tmp_dir), "❌ สร้างเพลง Ambient Fallback ไม่สำเร็จ"

    # 2. สร้างแทร็กซาวด์เปลี่ยนฉาก (Transition SFX)
    has_sfx = build_sfx_track(theme, total_dur, scene_cuts, sfx_wav, tmp_dir)

    # 3. มิกซ์เสียงลง MP4 (Auto-Ducking ด้วย sidechaincompress + ไม่เรนเดอร์ภาพซ้ำด้วย -c:v copy)
    bgm_vol = 0.16 if used_lyria else 0.24
    sfx_vol = 0.26
    fade_out_st = max(0.0, total_dur - 2.2)

    voice_present = has_audio_stream(mp4_path)
    if voice_present and has_sfx:
        fc_v1 = (
            f"[0:a]asplit=2[v_main][v_sc];"
            f"[1:a]atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS,"
            f"afade=t=in:st=0:d=1.4,afade=t=out:st={fade_out_st:.3f}:d=2.2,volume={bgm_vol:.3f}[bgm_pre];"
            f"[bgm_pre][v_sc]sidechaincompress=threshold=0.03:ratio=4:attack=25:release=350[bgm_duck];"
            f"[2:a]atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS,volume={sfx_vol:.3f}[sfx_lvl];"
            f"[v_main][bgm_duck][sfx_lvl]amix=inputs=3:duration=first:dropout_transition=2:normalize=0,alimiter=limit=0.95[aout]"
        )
        fc_v2 = (
            f"[0:a]asplit=2[v_main][v_sc];"
            f"[1:a]atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS,"
            f"afade=t=in:st=0:d=1.4,afade=t=out:st={fade_out_st:.3f}:d=2.2,volume={bgm_vol:.3f}[bgm_pre];"
            f"[bgm_pre][v_sc]sidechaincompress=threshold=0.03:ratio=4:attack=25:release=350[bgm_duck];"
            f"[2:a]atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS,volume={sfx_vol:.3f}[sfx_lvl];"
            f"[v_main][bgm_duck][sfx_lvl]amix=inputs=3:duration=first:dropout_transition=2,volume=2.4,alimiter=limit=0.95[aout]"
        )
        base_cmd = [
            "ffmpeg", "-y", "-v", "error",
            "-i", str(mp4_path),
            "-stream_loop", "-1", "-i", str(bgm_wav),
            "-i", str(sfx_wav),
        ]
    elif voice_present:
        fc_v1 = (
            f"[0:a]asplit=2[v_main][v_sc];"
            f"[1:a]atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS,"
            f"afade=t=in:st=0:d=1.4,afade=t=out:st={fade_out_st:.3f}:d=2.2,volume={bgm_vol:.3f}[bgm_pre];"
            f"[bgm_pre][v_sc]sidechaincompress=threshold=0.03:ratio=4:attack=25:release=350[bgm_duck];"
            f"[v_main][bgm_duck]amix=inputs=2:duration=first:dropout_transition=2:normalize=0,alimiter=limit=0.95[aout]"
        )
        fc_v2 = fc_v1.replace(":normalize=0", ",volume=1.8")
        base_cmd = [
            "ffmpeg", "-y", "-v", "error",
            "-i", str(mp4_path),
            "-stream_loop", "-1", "-i", str(bgm_wav),
        ]
    else:
        fc_v1 = f"[1:a]atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS,volume=0.35[aout]"
        fc_v2 = fc_v1
        base_cmd = [
            "ffmpeg", "-y", "-v", "error",
            "-i", str(mp4_path),
            "-stream_loop", "-1", "-i", str(bgm_wav),
        ]

    ok = False
    for fc in (fc_v1, fc_v2):
        cmd = base_cmd + [
            "-filter_complex", fc,
            "-map", "0:v:0", "-map", "[aout]",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
            "-shortest", str(out_mp4),
        ]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if r.returncode == 0 and out_mp4.exists() and out_mp4.stat().st_size > 40_000:
            ok = True
            break
        print(f"⚠️ FFmpeg mix attempt failed: {r.stderr[:180]}", flush=True)

    if ok:
        shutil.move(str(out_mp4), str(mp4_path))
        src_label = "Lyria AI BGM" if used_lyria else "Ambient Reverb BGM"
        print(f"✅ มิกซ์เสียงสำเร็จ ({src_label} + Transition SFX + Auto-Ducking) -> {mp4_path}", flush=True)
    else:
        print("⚠️ มิกซ์เสียงไม่สำเร็จ คงไฟล์วิดีโอเสียงพากย์เดิมไว้เพื่อไม่ให้สายพานสะดุด", flush=True)
        out_mp4.unlink(missing_ok=True)

    shutil.rmtree(tmp_dir, ignore_errors=True)



# === [V9.0.2 SFX_OPT_IN START] ===
import os as _v902_os
def _v902_sfx_enabled() -> bool:
    raw = _v902_os.environ.get("ENABLE_TRANSITION_SFX", "").strip().lower()
    if raw in ("false", "0", "no", "off"):
        return False
    if raw in ("true", "1", "yes", "on"):
        return True
    cm = _v902_os.environ.get("CINEMA_FX_BGM", "AUTO_FULL").strip().upper()
    return any(k in cm for k in ("AUTO_FULL", "ANIME_EPIC", "DHARMA_ZEN", "BGM_ONLY"))


_v902_orig_build_sfx_track = build_sfx_track
def build_sfx_track(*args, **kwargs):
    if not _v902_sfx_enabled():
        return None
    return _v902_orig_build_sfx_track(*args, **kwargs)

# === [V9.0.2 SFX_OPT_IN END] ===






# === [V9.0.4 LOCAL_BGM_AND_KILL_DRONE START] ===
import sys as _v904_sys
from pathlib import Path as _v904_Path
if str(_v904_Path(__file__).resolve().parent) not in _v904_sys.path:
    _v904_sys.path.insert(0, str(_v904_Path(__file__).resolve().parent))
from v896_free_router import pick_local_bgm as _v904_pick_local_bgm

_v904_orig_bgm_try_generate_lyria_bgm = try_generate_lyria_bgm
def try_generate_lyria_bgm(*args, **kwargs):
    import inspect as _insp
    try:
        _ba = _insp.signature(_v904_orig_bgm_try_generate_lyria_bgm).bind_partial(*args, **kwargs)
        _ba.apply_defaults()
        _am = _ba.arguments
        _ap = next((_am[k] for k in _am if any(w in k.lower() for w in ("out", "path", "wav", "mp3", "file", "dest"))), None)
        _dur = next((_am[k] for k in _am if any(w in k.lower() for w in ("dur", "sec", "len"))), 60.0)
        _tone = next((_am[k] for k in _am if any(w in k.lower() for w in ("theme", "tone", "mood", "cat", "style", "prompt"))), "anime")
        if _ap and _v904_pick_local_bgm(_ap, float(_dur or 60.0), category=str(_tone or "anime")):
            return True
    except Exception as _be:
        print(f"⚠️ [V9.0.4 Local BGM] {str(_be)[:90]}", flush=True)
    return _v904_orig_bgm_try_generate_lyria_bgm(*args, **kwargs)

# === [V9.0.4 LOCAL_BGM_AND_KILL_DRONE END] ===

if __name__ == "__main__":
    main()
