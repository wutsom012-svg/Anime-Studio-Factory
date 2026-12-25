# -*- coding: utf-8 -*-
"""Lightweight QC gate for a 2D `_hf_project` bundle (run BEFORE hf_render_runner.mjs).

Exit 0 = OK, exit 1 = critical asset broken (prints a concise failure report).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import wave
from pathlib import Path
from typing import List, Optional

import numpy as np
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent
MIN_AUDIO_SEC = float(os.environ.get("QC_MIN_AUDIO_SEC", "5") or 5)
MIN_RMS = 0.002  # normalized full-scale; below = silent
AUDIO_EXTS = (".wav", ".mp3")


def _decode_pcm(path: Path) -> Optional[tuple]:
    """Return (mono float32 samples, sample_rate) or None if undecodable here."""
    if path.suffix.lower() == ".wav":
        try:
            with wave.open(str(path), "rb") as w:
                sr, ch, sw = w.getframerate(), w.getnchannels(), w.getsampwidth()
                raw = w.readframes(w.getnframes())
            if sw != 2:
                raise ValueError("non-16bit")
            a = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
            if ch > 1:
                a = a[: len(a) // ch * ch].reshape(-1, ch).mean(axis=1)
            return a, sr
        except Exception:
            pass
    if shutil.which("ffmpeg"):
        try:
            r = subprocess.run(
                ["ffmpeg", "-v", "error", "-i", str(path), "-f", "s16le", "-ac", "1", "-ar", "16000", "-"],
                capture_output=True, timeout=120,
            )
            if r.returncode == 0 and r.stdout:
                return np.frombuffer(r.stdout, dtype="<i2").astype(np.float32) / 32768.0, 16000
        except Exception:
            pass
    return None


def check_audio_file(path: Path, require_duration: bool) -> List[str]:
    errs: List[str] = []
    if not path.exists() or path.stat().st_size == 0:
        return [f"audio missing/empty: {path.name}"]
    pcm = _decode_pcm(path)
    if pcm is None:
        errs.append(f"audio undecodable: {path.name}")
        return errs
    a, sr = pcm
    dur = len(a) / float(sr) if sr else 0.0
    if require_duration and dur < MIN_AUDIO_SEC:
        errs.append(f"audio too short: {path.name} ({dur:.1f}s < {MIN_AUDIO_SEC:.0f}s)")
    if len(a) == 0 or float(np.sqrt(np.mean(a * a))) < MIN_RMS:
        errs.append(f"audio silent: {path.name}")
    return errs


def check_character_png(path: Path) -> List[str]:
    if not path.exists() or path.stat().st_size == 0:
        return [f"character PNG missing/empty: {path.name}"]
    try:
        im = Image.open(path)
        im.load()
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            alpha = np.asarray(im.convert("RGBA"))[:, :, 3]
        else:
            return [f"character PNG has no alpha channel: {path.name}"]
    except Exception as e:
        return [f"character PNG invalid: {path.name} ({str(e)[:40]})"]
    if alpha.max() == 0:
        return [f"character PNG fully transparent: {path.name}"]
    if alpha.min() == 255:
        return [f"character PNG alpha is fully opaque (not die-cut): {path.name}"]
    if float((alpha > 0).mean()) < 0.01:
        return [f"character PNG nearly empty: {path.name}"]
    return []


def _referenced_characters(project: Path, meta: dict, char_dir: Path) -> List[Path]:
    avail = {p.stem: p for p in char_dir.glob("*.png")} if char_dir.exists() else {}
    text = json.dumps(meta, ensure_ascii=False)
    idx = project / "index.html"
    if idx.exists():
        text += idx.read_text(encoding="utf-8", errors="ignore")
    names = set(re.findall(r"characters/([A-Za-z0-9_\-]+)\.png", text))
    try:
        from channel_profile_loader import active_profile
        for c in active_profile().get("cast", []) or []:
            if c in avail:
                names.add(c)
    except Exception:
        pass
    refs = [avail.get(n, char_dir / f"{n}.png") for n in sorted(names)]
    return refs


def run_qc(project: Path, char_dir: Optional[Path] = None) -> List[str]:
    errs: List[str] = []
    meta_p = project / "meta.json"
    meta: dict = {}
    if not meta_p.exists() or meta_p.stat().st_size == 0:
        errs.append("meta.json missing/empty")
    else:
        try:
            meta = json.loads(meta_p.read_text(encoding="utf-8"))
            if not isinstance(meta, dict) or not meta:
                errs.append("meta.json has no content")
                meta = {}
        except Exception:
            errs.append("meta.json is not valid JSON")
    idx = project / "index.html"
    if not idx.exists() or idx.stat().st_size == 0:
        errs.append("index.html missing/empty")

    master = Path(str(meta.get("audio_wav") or "")) if meta.get("audio_wav") else project / "master_audio.wav"
    if not master.is_absolute() and not master.exists():
        master = project / master.name
    if not master.exists():
        alt = sorted(project.glob("*.wav")) + sorted(project.glob("audio/*.wav"))
        master = alt[0] if alt else master
    errs += check_audio_file(master, require_duration=True)
    for seg in sorted(project.glob("audio/*")):
        if seg.suffix.lower() in AUDIO_EXTS and seg != master and (not seg.exists() or seg.stat().st_size == 0):
            errs.append(f"audio missing/empty: {seg.name}")

    if os.environ.get("USE_GITHUB_CHARACTERS", "false").strip().lower() in ("true", "1", "yes", "on"):
        cdir = char_dir or REPO_ROOT / "assets" / "characters"
        refs = _referenced_characters(project, meta, cdir)
        if not refs:
            refs = sorted(cdir.glob("*.png"))
        if not refs:
            errs.append(f"no character PNGs found in {cdir}")
        for p in refs:
            errs += check_character_png(p)
    return errs


def main() -> int:
    project = Path(os.environ.get("QC_PROJECT_DIR") or REPO_ROOT / "_hf_project")
    errs = run_qc(project)
    if errs:
        print("❌ [QC 2D Bundle] FAILED — render/upload blocked:", flush=True)
        for e in errs:
            print(f"  - {e}", flush=True)
        return 1
    print("✅ [QC 2D Bundle] OK", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
