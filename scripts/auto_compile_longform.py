#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Compile many same-profile .mp4 episodes of ONE channel into a long-form video
using FFmpeg concat `-c copy` (no re-encode) + YouTube chapters.txt.

Pure helpers (offline-testable): probe_stream_profile, filter_compatible_clips,
format_chapter_timestamp, build_chapters_text.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HISTORY_PATH = Path("episodes/compilation_history.json")
PROFILE_KEYS = ("vcodec", "width", "height", "fps", "acodec", "sample_rate")


def _fps(rate: str) -> float:
    try:
        n, _, d = str(rate).partition("/")
        return round(float(n) / float(d or 1), 2) if float(d or 1) else 0.0
    except (ValueError, ZeroDivisionError):
        return 0.0


def probe_stream_profile(path) -> dict | None:
    """ffprobe a file -> {vcodec,width,height,fps,acodec,sample_rate,duration} or None."""
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries",
             "stream=codec_type,codec_name,width,height,avg_frame_rate,sample_rate:format=duration",
             "-of", "json", str(path)],
            capture_output=True, text=True, timeout=60)
        j = json.loads(r.stdout or "{}")
    except Exception:
        return None
    return parse_probe_json(j)


def parse_probe_json(j: dict) -> dict | None:
    v = next((s for s in j.get("streams", []) if s.get("codec_type") == "video"), None)
    a = next((s for s in j.get("streams", []) if s.get("codec_type") == "audio"), None)
    if not v or not a:
        return None
    try:
        dur = float((j.get("format") or {}).get("duration") or 0)
    except ValueError:
        dur = 0.0
    return {
        "vcodec": v.get("codec_name"), "width": v.get("width"), "height": v.get("height"),
        "fps": _fps(v.get("avg_frame_rate", "0/1")),
        "acodec": a.get("codec_name"), "sample_rate": str(a.get("sample_rate")),
        "duration": dur,
    }


def _sig(profile: dict) -> tuple:
    return tuple(profile.get(k) for k in PROFILE_KEYS)


def filter_compatible_clips(clips: list[tuple[str, dict | None]]) -> tuple[list[tuple[str, dict]], list[str]]:
    """clips: [(name, profile)] in order. Keep only clips matching the primary
    (first valid, tie -> most common) profile. Returns (kept, skipped_names)."""
    valid = [(n, p) for n, p in clips if p]
    skipped = [n for n, p in clips if not p]
    if not valid:
        return [], skipped
    counts: dict[tuple, int] = {}
    for _, p in valid:
        counts[_sig(p)] = counts.get(_sig(p), 0) + 1
    best = max(counts.values())
    primary = next(_sig(p) for _, p in valid if counts[_sig(p)] == best)
    kept = []
    for n, p in valid:
        if _sig(p) == primary:
            kept.append((n, p))
        else:
            print(f"⚠️ ข้าม {n}: stream profile ไม่ตรง {_sig(p)} != {primary}", flush=True)
            skipped.append(n)
    return kept, skipped


def format_chapter_timestamp(seconds: float) -> str:
    s = max(0, int(round(float(seconds))))
    return f"{s // 3600:02d}:{(s % 3600) // 60:02d}:{s % 60:02d}"


def build_chapters_text(items: list[tuple[str, float]]) -> str:
    """items: [(title, duration_s)] -> 'HH:MM:SS Title' lines, cumulative offsets."""
    lines, t = [], 0.0
    for title, dur in items:
        lines.append(f"{format_chapter_timestamp(t)} {title}")
        t += float(dur)
    return "\n".join(lines) + "\n"


def load_history(path: Path = HISTORY_PATH) -> dict:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        d = {}
    d.setdefault("compiled", {})
    return d


def title_of(path: Path) -> str:
    return re.sub(r"[_]+", " ", path.stem).strip()


def _natural_key(p: Path):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", p.name)]


def download_from_drive(channel_folder: str, dest: Path, limit: int) -> None:
    """Optional: pull MP4s via the GAS web app (DHARMA_GAS_URL). Requires the GAS to
    implement actions `list_videos` {subfolder} and `get_video` {file_id}; otherwise no-op."""
    import requests
    url = os.environ.get("DHARMA_GAS_URL", "").strip()
    if not url:
        print("ℹ️ ไม่มี DHARMA_GAS_URL -> ข้ามดาวน์โหลดจาก Drive", flush=True)
        return
    dest.mkdir(parents=True, exist_ok=True)
    try:
        r = requests.post(url, json={"action": "list_videos", "subfolder": channel_folder}, timeout=60).json()
        files = r.get("files") or []
    except Exception as e:
        print(f"⚠️ list_videos ล้มเหลว: {str(e)[:100]}", flush=True)
        return
    for f in files[:limit]:
        try:
            g = requests.post(url, json={"action": "get_video", "file_id": f.get("id")}, timeout=300).json()
            (dest / f["name"]).write_bytes(base64.b64decode(g["base64"]))
        except Exception as e:
            print(f"⚠️ ดาวน์โหลด {f.get('name')} ไม่สำเร็จ: {str(e)[:100]}", flush=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input-dir", default="compile_input")
    ap.add_argument("--channel", default=os.environ.get("CHANNEL_FOLDER", ""))
    ap.add_argument("--min-clips", type=int, default=5)
    ap.add_argument("--max-clips", type=int, default=10)
    ap.add_argument("--title", default="")
    ap.add_argument("--out-dir", default="compile_out")
    ap.add_argument("--history", default=str(HISTORY_PATH))
    ap.add_argument("--drive", action="store_true", help="download MP4s from Drive first")
    a = ap.parse_args(argv)

    indir, outdir, hist_p = Path(a.input_dir), Path(a.out_dir), Path(a.history)
    if a.drive:
        download_from_drive(a.channel, indir, a.max_clips * 3)
    hist = load_history(hist_p)
    done = hist["compiled"]
    cands = [p for p in sorted(indir.glob("*.mp4"), key=_natural_key) if p.name not in done]
    probed = [(p.name, probe_stream_profile(p)) for p in cands]
    kept, skipped = filter_compatible_clips(probed)
    kept = kept[: a.max_clips]
    if len(kept) < a.min_clips:
        print(f"ℹ️ คลิปเข้ากันได้ {len(kept)} < min {a.min_clips} -> ยังไม่รวม (skipped={skipped})", flush=True)
        return 0
    outdir.mkdir(parents=True, exist_ok=True)
    listf = outdir / "concat.txt"
    listf.write_text("".join(f"file '{(indir / n).resolve().as_posix()}'\n" for n, _ in kept), encoding="utf-8")
    (outdir / "chapters.txt").write_text(
        build_chapters_text([(title_of(Path(n)), p["duration"]) for n, p in kept]), encoding="utf-8")
    out_mp4 = outdir / "compilation.mp4"
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(listf),
                    "-c", "copy", "-movflags", "+faststart", str(out_mp4)], check=True)
    title = a.title or f"{a.channel or 'Channel'} Compilation"
    (outdir / "title.txt").write_text(title, encoding="utf-8")
    if os.environ.get("DHARMA_GAS_URL", "").strip():
        os.environ["DRIVE_SUBFOLDER"] = a.channel or os.environ.get("DRIVE_SUBFOLDER", "")
        from dharma_drive_sync import upload_mp4_to_drive
        code = re.sub(r"\W+", "_", title)[:60] or "compilation"
        if not upload_mp4_to_drive(code, out_mp4):
            print("❌ อัปโหลด compilation ไม่สำเร็จ -> ไม่บันทึกประวัติ", flush=True)
            return 1
    for n, p in kept:
        done[n] = {"title": title, "duration": p["duration"]}
    hist_p.write_text(json.dumps(hist, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"✅ รวม {len(kept)} คลิป -> {out_mp4}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
