import os
import re
import shutil
import subprocess
from pathlib import Path

JOB_ID = str(os.getenv("JOB_ID", "") or "").strip()
MENU_TITLE = str(os.getenv("MENU_TITLE", "3D Cozy Cooking ASMR") or "3D Cozy Cooking ASMR").strip()
ASMR_EQ = str(os.getenv("ASMR_EQ", "true") or "true").strip().lower() in ("1", "true", "yes", "on")


def write_gh_env_multiline(k: str, v: str):
    gh_env = os.getenv("GITHUB_ENV")
    if gh_env:
        with open(gh_env, "a", encoding="utf-8") as f:
            f.write(f"{k}<<__GH_EOF__\n{v}\n__GH_EOF__\n")


def natural_key(p: Path):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", p.name)]


def probe_video_size(p: Path):
    try:
        r = subprocess.run(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x",
                str(p),
            ],
            capture_output=True, text=True, timeout=20,
        )
        parts = r.stdout.strip().split("x")
        if len(parts) == 2:
            return int(parts[0]), int(parts[1])
    except Exception:
        pass
    return 720, 1280


def has_audio(p: Path) -> bool:
    try:
        r = subprocess.run(
            [
                "ffprobe", "-v", "error", "-select_streams", "a",
                "-show_entries", "stream=index", "-of", "csv=p=0",
                str(p),
            ],
            capture_output=True, text=True, timeout=15,
        )
        return bool(r.stdout.strip())
    except Exception:
        return False


def main():
    q_root = Path("cooking_queue")
    assert q_root.exists(), "❌ ไม่พบโฟลเดอร์ cooking_queue ใน Repo"

    if JOB_ID:
        job_dir = q_root / JOB_ID
    else:
        sub_dirs = [d for d in q_root.iterdir() if d.is_dir() and list(d.glob("*.mp4"))]
        assert sub_dirs, "❌ ไม่พบคิววิดีโอ MP4 ใน cooking_queue/"
        sub_dirs.sort(key=lambda d: d.name, reverse=True)
        job_dir = sub_dirs[0]

    assert job_dir.exists(), f"❌ ไม่พบโฟลเดอร์คิว: {job_dir}"
    clips = sorted(job_dir.glob("*.mp4"), key=natural_key)
    assert clips, f"❌ ไม่พบไฟล์ .mp4 ใน {job_dir}"

    w0, h0 = probe_video_size(clips[0])
    is_portrait = h0 >= w0
    tw, th = (720, 1280) if is_portrait else (1280, 720)
    aspect_label = "9:16" if is_portrait else "16:9"
    print(f"🍳 เริ่มรวมคลิป {job_dir.name} | จำนวน {len(clips)} ช็อต | สัดส่วน {tw}x{th} ({aspect_label})", flush=True)

    tmp_dir = Path("_cook_tmp")
    shutil.rmtree(tmp_dir, ignore_errors=True)
    tmp_dir.mkdir(exist_ok=True)

    norm_files = []
    vf = (
        f"scale={tw}:{th}:force_original_aspect_ratio=increase,"
        f"crop={tw}:{th},fps=30,format=yuv420p"
    )
    af = (
        "highpass=f=70,treble=g=3.2:f=4500:w=0.7,"
        "acompressor=threshold=-22dB:ratio=2.2:attack=15:release=180:makeup=1.5,"
        "loudnorm=I=-15:TP=-1.5:LRA=11"
        if ASMR_EQ
        else "loudnorm=I=-16:TP=-1.5:LRA=11"
    )

    for idx, clip in enumerate(clips, start=1):
        out_seg = tmp_dir / f"seg_{idx:03d}.mp4"
        print(f"🎞️ ปรับมาตรฐานช็อต {idx}/{len(clips)}: {clip.name}...", flush=True)
        if has_audio(clip):
            cmd = [
                "ffmpeg", "-y", "-v", "error",
                "-i", str(clip),
                "-vf", vf, "-af", af,
                "-c:v", "libx264", "-preset", "fast", "-crf", "19",
                "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "192k",
                "-movflags", "+faststart",
                str(out_seg),
            ]
        else:
            cmd = [
                "ffmpeg", "-y", "-v", "error",
                "-i", str(clip),
                "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                "-map", "0:v:0", "-map", "1:a:0",
                "-vf", vf, "-shortest",
                "-c:v", "libx264", "-preset", "fast", "-crf", "19",
                "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "192k",
                "-movflags", "+faststart",
                str(out_seg),
            ]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        assert r.returncode == 0 and out_seg.exists(), f"❌ ปรับช็อต {clip.name} พัง: {r.stderr[:240]}"
        norm_files.append(out_seg)

    list_file = tmp_dir / "concat.txt"
    list_file.write_text(
        "\n".join(f"file '{p.resolve().as_posix()}'" for p in norm_files) + "\n",
        encoding="utf-8",
    )

    safe_job = re.sub(r"[^A-Za-z0-9_-]+", "_", job_dir.name)
    out_mp4 = Path(f"cooking_{safe_job}.mp4")
    r_cat = subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "concat", "-safe", "0", "-i", str(list_file),
            "-c", "copy", "-movflags", "+faststart",
            str(out_mp4),
        ],
        capture_output=True, text=True, timeout=180,
    )
    assert r_cat.returncode == 0 and out_mp4.exists(), f"❌ รวมคลิปไม่สำเร็จ: {r_cat.stderr[:240]}"

    shutil.rmtree(tmp_dir, ignore_errors=True)
    size_mb = out_mp4.stat().st_size / (1024 * 1024)
    caption = (
        f"🍳 {MENU_TITLE}\n"
        f"รวมครบ {len(clips)} ช็อต ({aspect_label} | ASMR EQ: {'ON' if ASMR_EQ else 'OFF'})\n"
        f"#CozyCooking #ASMR #3DAnimation #CookingASMR"
    )
    write_gh_env_multiline("COOKING_MP4", str(out_mp4))
    write_gh_env_multiline("COOKING_CAPTION", caption)
    write_gh_env_multiline("COOKING_ASPECT", aspect_label)
    write_gh_env_multiline("COOKING_JOB_DIR", str(job_dir))
    print(f"✅ รวมคลิปเสร็จสมบูรณ์: {out_mp4} ({size_mb:.1f} MB)", flush=True)


if __name__ == "__main__":
    main()
