# -*- coding: utf-8 -*-
"""Generate 6 separate 1:1 expression PNGs for one character (no grid chopping).

Env/CLI: CHAR_ID, CHAR_PROMPT, BASE_SEED (optional), STYLE_HINT (optional).
Output : assets/characters_raw/{char_id}_{mood}.png  (picked up by diecut_raw_characters.py)
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import zlib
from pathlib import Path
from typing import Callable, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

RAW_DIR = REPO_ROOT / "assets" / "characters_raw"
MOODS: Dict[str, str] = {
    "happy": "happy cheerful smile, bright eyes, relaxed posture",
    "shock": "shocked surprised face, wide eyes, open mouth, hands raised",
    "angry": "angry furious face, furrowed brows, clenched fists",
    "sad": "sad teary eyes, drooping shoulders, downcast look",
    "think": "thinking pose, hand on chin, eyes looking up, curious expression",
    "point": "pointing one finger forward at the viewer, confident expression",
}
DEFAULT_STYLE = "flat 2D cel-shaded anime cartoon sticker style, clean bold outlines, pure solid white #FFFFFF background"
SUFFIX = "no text, no labels, no watermark, pure solid white background, full upper body centered with generous margins"
_SLUG = re.compile(r"^[A-Za-z0-9_]+$")


def default_seed(char_id: str) -> int:
    return zlib.crc32(char_id.encode("utf-8")) % 2_000_000_000


def build_prompt(char_prompt: str, style_hint: str, mood: str) -> str:
    return f"{style_hint}, {char_prompt.strip()}, {MOODS[mood]}, {SUFFIX}"


def generate_all(
    char_id: str,
    char_prompt: str,
    base_seed: Optional[int] = None,
    style_hint: str = "",
    out_dir: Path = RAW_DIR,
    generator: Optional[Callable[..., bool]] = None,
) -> List[Path]:
    char_id = str(char_id or "").strip().lower()
    if not _SLUG.match(char_id):
        raise ValueError("CHAR_ID must be an alphanumeric slug (a-z, 0-9, _)")
    if not str(char_prompt or "").strip():
        raise ValueError("CHAR_PROMPT is required")
    if generator is None:
        from shared_media_core import generate_flux_image_failfast as generator
    seed = default_seed(char_id) if base_seed is None else int(base_seed)
    style = (style_hint or "").strip() or DEFAULT_STYLE
    out_dir.mkdir(parents=True, exist_ok=True)
    written: List[Path] = []
    for i, mood in enumerate(MOODS, 1):
        dst = out_dir / f"{char_id}_{mood}.png"
        ok = generator(build_prompt(char_prompt, style, mood), dst, target_size=(1024, 1024), shot_idx=i, seed=seed)
        if ok and dst.exists() and dst.stat().st_size > 0:
            written.append(dst)
        else:
            print(f"⚠️ [Expressions] {char_id}/{mood} generation failed", flush=True)
    return written


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--char-id", default=os.environ.get("CHAR_ID", ""))
    ap.add_argument("--char-prompt", default=os.environ.get("CHAR_PROMPT", ""))
    ap.add_argument("--base-seed", default=os.environ.get("BASE_SEED", ""))
    ap.add_argument("--style-hint", default=os.environ.get("STYLE_HINT", ""))
    a = ap.parse_args(argv)
    seed = int(a.base_seed) if str(a.base_seed).strip().lstrip("-").isdigit() else None
    try:
        files = generate_all(a.char_id, a.char_prompt, seed, a.style_hint)
    except ValueError as e:
        print(f"❌ {e}", flush=True)
        return 2
    print(f"✅ [Expressions] {len(files)}/{len(MOODS)} moods -> {RAW_DIR}", flush=True)
    return 0 if len(files) == len(MOODS) else 1


if __name__ == "__main__":
    sys.exit(main())
