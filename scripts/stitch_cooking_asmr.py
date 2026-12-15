import math
import os
import re
import shutil
import struct
import subprocess
import wave
from pathlib import Path

import requests

JOB_ID = str(os.getenv("JOB_ID", "") or "").strip()
GAS_DRIVE_URL = str(os.getenv("GAS_DRIVE_URL", "") or os.getenv("GAS_URL", "") or "").strip()
MENU_TITLE = str(os.getenv("MENU_TITLE", "3D Cozy Cooking ASMR") or "3D Cozy Cooking ASMR").strip()
ASMR_EQ = str(os.getenv("ASMR_EQ", "true") or "true").strip().lower() in ("1", "true", "yes", "on")
COZY_BGM = str(os.getenv("COZY_BGM", "true") or "true").strip().lower() in ("1", "true", "yes", "on")
CLEANUP_DRIVE = str(os.getenv("CLEANUP_AFTER", "false") or "false").strip().lower() in ("1", "true", "yes", "on")
CLIP_ORDER = str(os.getenv("CLIP_ORDER", "NORMAL") or "NORMAL").strip().upper()


def write_gh_env_multiline(k: str, v: str):
    gh_env = os.getenv("GITHUB_ENV")
    if gh_env:
        with open(gh_env, "a", encoding="utf-8") as f:
            f.write(f"{k}<<__GH_EOF__\n{v}\n__GH_EOF__\n")


def natural_key(p: Path):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", p.name)]


def download_from_drive(file_id: str, dest: Path):
    sess = requests.Session()
    url = f"https://drive.google.com/uc?export=download&id={file_id}"
    r = sess.get(url, stream=True, timeout=120)
    # รองรับหน้ายืนยันไฟล์ใหญ่ของ Google Drive
    if "text/html" in r.headers.get("Content-Type", "").lower():
        m = re.search(r'confirm=([0-9A-Za-z_-]+)', r.text)
        token = m.group(1) if m else "t"
        r = sess.get(f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm={token}", stream=True, timeout=120)
    r.raise_for_status()
    with open(dest, "wb") as f:
        for chunk in r.iter_content(chunk_size=65536):
            if chunk:
                f.write(chunk)
    assert dest.exists() and dest.stat().st_size > 20_000, f"❌ ดาวน์โหลด {dest.name} จาก Drive ไม่สมบูรณ์ (size={dest.stat().st_size if dest.exists() else 0})"


def fetch_clips_from_gas_drive(tmp_in: Path):
    assert GAS_DRIVE_URL, "❌ ไม่พบ GAS_DRIVE_URL สำหรับดึงคลิปจาก Google Drive"
    params = {"action": "list_cooking_shots"}
    if JOB_ID:
        params["job_id"] = JOB_ID
    print(f"☁️ กำลังดึงรายการช็อตจาก Google Drive ผ่าน GAS (job_id={JOB_ID or 'LATEST'})...", flush=True)
    r = requests.get(GAS_DRIVE_URL, params=params, timeout=60)
    assert r.status_code == 200, f"❌ GAS HTTP {r.status_code}: {r.text[:200]}"
    data = r.json()
    assert data.get("ok") and data.get("shots"), f"❌ ไม่พบคลิปใน Google Drive: {data}"

    resolved_job = str(data.get("job_id") or JOB_ID or "drive_job")
    shots = data["shots"]
    clips = []
    for idx, s in enumerate(shots, start=1):
        fname = s.get("name") or f"shot_{idx:02d}.mp4"
        dest = tmp_in / fname
        print(f"⬇️ โหลดช็อต {idx}/{len(shots)}: {fname} ({int(s.get('size', 0)) / 1024:.0f} KB)...", flush=True)
        download_from_drive(s["file_id"], dest)
        clips.append(dest)
    return resolved_job, sorted(clips, key=natural_key)


def probe_video_size(p: Path):
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", str(p)],
            capture_output=True, text=True, timeout=20,
        )
        parts = r.stdout.strip().split("x")
        if len(parts) == 2:
            return int(parts[0]), int(parts[1])
    except Exception:
        pass
    return 720, 1280


def probe_duration(p: Path) -> float:
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(p)],
            capture_output=True, text=True, timeout=20,
        )
        return max(1.0, float(r.stdout.strip()))
    except Exception:
        return 30.0


def has_audio(p: Path) -> bool:
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", str(p)],
            capture_output=True, text=True, timeout=15,
        )
        return bool(r.stdout.strip())
    except Exception:
        return False


def synthesize_cozy_cooking_bgm(out_wav: Path, tmp_dir: Path) -> bool:
    sr = 24000
    loop_sec = 16.0
    n_samples = int(sr * loop_sec)
    raw_wav = tmp_dir / "cozy_raw.wav"
    two_pi = 2.0 * math.pi
    chords = [
        (130.81, 196.00, 246.94, 329.63),
        (110.00, 164.81, 196.00, 261.63),
        (87.31,  130.81, 164.81, 220.00),
        (98.00,  146.83, 164.81, 246.94),
    ]
    melody = [
        (0.25, 523.25), (1.00, 659.25), (1.75, 783.99), (2.75, 659.25),
        (4.25, 523.25), (5.00, 587.33), (5.75, 659.25), (6.75, 440.00),
        (8.25, 440.00), (9.00, 523.25), (9.75, 659.25), (10.75, 587.33),
        (12.25, 493.88), (13.00, 587.33), (13.75, 659.25), (14.75, 587.33),
    ]
    buf = bytearray(n_samples * 4)
    for i in range(n_samples):
        t = i / sr
        bar_idx = min(3, int(t // 4.0))
        bar_t = t - bar_idx * 4.0
        bar_env = math.sin(math.pi * (bar_t / 4.0)) ** 0.55
        L, R = 0.0, 0.0
        for ci, freq in enumerate(chords[bar_idx]):
            amp = 0.16 if ci == 0 else 0.11
            L += (math.sin(two_pi * freq * t) + 0.14 * math.sin(two_pi * freq * 2.0 * t)) * amp * bar_env
            R += (math.sin(two_pi * (freq * 1.002) * t + 0.35) + 0.14 * math.sin(two_pi * freq * 2.0 * t + 0.25)) * amp * bar_env
        for nt, nfreq in melody:
            dt = t - nt
            if 0.0 <= dt < 1.9:
                att = min(1.0, dt / 0.015)
                dec = math.exp(-dt * 2.9)
                ns = (0.78 * math.sin(two_pi * nfreq * dt) + 0.16 * math.sin(two_pi * nfreq * 2.0 * dt) * math.exp(-dt * 5.0)) * att * dec * 0.24
                pl = 0.62 if (int(nt * 2) % 2 == 0) else 0.44
                L += ns * pl
                R += ns * (1.06 - pl)
        struct.pack_into("<hh", buf, i * 4, max(-32767, min(32767, int(L * 15500))), max(-32767, min(32767, int(R * 15500))))
    with wave.open(str(raw_wav), "wb") as wf:
        wf.setnchannels(2); wf.setsampwidth(2); wf.setframerate(sr); wf.writeframes(bytes(buf))
    af = "lowpass=f=2200,aecho=0.8:0.84:60|125:0.30|0.18,dynaudnorm=f=150:g=9"
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(raw_wav), "-af", af, "-ar", "44100", "-ac", "2", str(out_wav)], capture_output=True, text=True, timeout=30)
    return r.returncode == 0 and out_wav.exists()


def main():
    tmp_dir = Path("_cook_tmp")
    shutil.rmtree(tmp_dir, ignore_errors=True)
    tmp_in = tmp_dir / "in_clips"
    tmp_in.mkdir(parents=True, exist_ok=True)

    resolved_job, clips = fetch_clips_from_gas_drive(tmp_in)
    assert clips, "❌ ไม่พบไฟล์ MP4 สำหรับรวมคลิป"
    if CLIP_ORDER.startswith("REVERSE"):
        clips.reverse()
        print("⇅ กลับลำดับคลิปเป็น ล่างขึ้นบน (Reverse): " + " -> ".join(c.name for c in clips), flush=True)
    else:
        print("⬇️ เรียงลำดับคลิปปกติ (Normal): " + " -> ".join(c.name for c in clips), flush=True)

    w0, h0 = probe_video_size(clips[0])
    is_portrait = h0 >= w0
    tw, th = (720, 1280) if is_portrait else (1280, 720)
    aspect_label = "9:16" if is_portrait else "16:9"
    print(f"🍳 เริ่มรวมคลิป {resolved_job} | {len(clips)} ช็อต | {tw}x{th} ({aspect_label}) | Cozy BGM: {COZY_BGM}", flush=True)

    norm_files = []
    vf = f"scale=trunc(iw*sar/2)*2:trunc(ih/2)*2,setsar=1,scale={tw}:{th}:force_original_aspect_ratio=increase,crop={tw}:{th},setsar=1,fps=30,format=yuv420p"
    af = (
        "highpass=f=70,treble=g=3.2:f=4500:w=0.7,acompressor=threshold=-22dB:ratio=2.2:attack=15:release=180:makeup=1.5,loudnorm=I=-15:TP=-1.5:LRA=11"
        if ASMR_EQ else "loudnorm=I=-16:TP=-1.5:LRA=11"
    )

    for idx, clip in enumerate(clips, start=1):
        out_seg = tmp_dir / f"seg_{idx:03d}.mp4"
        print(f"🎞️ ปรับมาตรฐานช็อต {idx}/{len(clips)}: {clip.name}...", flush=True)
        if has_audio(clip):
            cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(clip), "-vf", vf, "-af", af, "-c:v", "libx264", "-preset", "fast", "-crf", "19", "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "192k", "-movflags", "+faststart", str(out_seg)]
        else:
            cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(clip), "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-map", "0:v:0", "-map", "1:a:0", "-vf", vf, "-shortest", "-c:v", "libx264", "-preset", "fast", "-crf", "19", "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "192k", "-movflags", "+faststart", str(out_seg)]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        assert r.returncode == 0 and out_seg.exists(), f"❌ ปรับช็อต {clip.name} พัง: {r.stderr[:240]}"
        norm_files.append(out_seg)

    list_file = tmp_dir / "concat.txt"
    list_file.write_text("\n".join(f"file '{p.resolve().as_posix()}'" for p in norm_files) + "\n", encoding="utf-8")

    safe_job = re.sub(r"[^A-Za-z0-9_-]+", "_", resolved_job)
    stitched_raw = tmp_dir / "stitched_raw.mp4"
    out_mp4 = Path(f"cooking_{safe_job}.mp4")

    r_cat = subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(list_file), "-c", "copy", "-movflags", "+faststart", str(stitched_raw)], capture_output=True, text=True, timeout=180)
    assert r_cat.returncode == 0 and stitched_raw.exists(), f"❌ รวมคลิปไม่สำเร็จ: {r_cat.stderr[:240]}"

    bgm_added = False
    if COZY_BGM:
        bgm_wav = tmp_dir / "cozy_bgm.wav"
        if synthesize_cozy_cooking_bgm(bgm_wav, tmp_dir):
            total_dur = probe_duration(stitched_raw)
            fade_out_st = max(0.0, total_dur - 2.4)
            fc1 = (
                f"[0:a]asplit=2[asmr_main][asmr_sc];"
                f"[1:a]atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS,"
                f"afade=t=in:st=0:d=1.4,afade=t=out:st={fade_out_st:.3f}:d=2.4,volume=0.14[bgm_pre];"
                f"[bgm_pre][asmr_sc]sidechaincompress=threshold=0.025:ratio=3.5:attack=20:release=320[bgm_duck];"
                f"[asmr_main][bgm_duck]amix=inputs=2:duration=first:dropout_transition=2:normalize=0,alimiter=limit=0.95[aout]"
            )
            fc2 = fc1.replace(":normalize=0", ",volume=1.8")
            for fc in (fc1, fc2):
                r_mix = subprocess.run(
                    ["ffmpeg", "-y", "-v", "error", "-i", str(stitched_raw), "-stream_loop", "-1", "-i", str(bgm_wav), "-filter_complex", fc, "-map", "0:v:0", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out_mp4)],
                    capture_output=True, text=True, timeout=120,
                )
                if r_mix.returncode == 0 and out_mp4.exists() and out_mp4.stat().st_size > 40_000:
                    bgm_added = True
                    print("🎵 มิกซ์เพลงคลอ Cozy BGM เบาๆ + Auto-Ducking สำเร็จ!", flush=True)
                    break

    if not bgm_added:
        shutil.move(str(stitched_raw), str(out_mp4))

    shutil.rmtree(tmp_dir, ignore_errors=True)
    if CLEANUP_DRIVE and GAS_DRIVE_URL:
        try:
            requests.post(GAS_DRIVE_URL, json={"action": "cleanup_cooking_job", "job_id": resolved_job}, timeout=30)
            print(f"🧹 ล้างโฟลเดอร์คิว {resolved_job} ใน Google Drive แล้ว", flush=True)
        except Exception as ex:
            print(f"⚠️ ข้ามขั้นล้าง Drive: {ex}", flush=True)

    size_mb = out_mp4.stat().st_size / (1024 * 1024)
    bgm_tag = "Cozy BGM: ON" if bgm_added else "Cozy BGM: OFF"
    caption = (
        f"🍳 {MENU_TITLE}\n"
        f"รวมครบ {len(clips)} ช็อตจาก Google Drive ({aspect_label} | ASMR EQ: {'ON' if ASMR_EQ else 'OFF'} | {bgm_tag})\n"
        f"#CozyCooking #ASMR #3DAnimation #CookingASMR"
    )
    write_gh_env_multiline("COOKING_MP4", str(out_mp4))
    write_gh_env_multiline("COOKING_CAPTION", caption)
    write_gh_env_multiline("COOKING_ASPECT", aspect_label)
    print(f"✅ รวมคลิปเสร็จสมบูรณ์: {out_mp4} ({size_mb:.1f} MB)", flush=True)


if __name__ == "__main__":
    main()
