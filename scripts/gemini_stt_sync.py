#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations

import base64
import os
import re
import sys
from pathlib import Path
from typing import Any, List, Optional, Tuple

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from gemini_client import (  # noqa: E402
    generate_content_with_rotation,
    get_free_gemini_keys,
    parse_json_lenient,
    redact_key_error,
)

_STT_KEY_CURSOR = 0


def _collect_free_keys_only() -> list[str]:
    return [k for k in get_free_gemini_keys(shuffle=False, exclude_paid_env=True) if len(k) > 15]


def align_subtitles_with_gemini_stt(audio_path: Path, raw_text: str, total_dur: float) -> Optional[List[Tuple[float, float, str]]]:
    global _STT_KEY_CURSOR
    if str(os.getenv("DISABLE_GEMINI_STT", "")).lower() in ("1", "true"):
        return None
    p = Path(audio_path)
    if not p.exists() or p.stat().st_size < 1000 or p.stat().st_size > 12_000_000:
        return None
    keys = _collect_free_keys_only()
    if not keys:
        return None

    clean_script = re.sub(r"\[pause(?::[0-9.]+)?\]", " ", str(raw_text or ""), flags=re.IGNORECASE)
    clean_script = re.sub(r"\s+", " ", clean_script).strip()
    if len(clean_script) < 6:
        return None

    ext = p.suffix.lower()
    mime = "audio/wav" if ext == ".wav" else ("audio/mpeg" if ext == ".mp3" else "audio/wav")
    audio_b64 = base64.b64encode(p.read_bytes()).decode("ascii")

    prompt = (
        f"Listen carefully to this Thai speech audio (total duration {total_dur:.2f}s) and force-align it to this exact Thai transcript:\n"
        f"Transcript: {clean_script}\n\n"
        "Split into natural readable Thai subtitle phrases (18-38 Thai characters per phrase, never cut mid-word). "
        "Return ONLY a JSON array of objects with exact spoken start/end timestamps in seconds: "
        '[{"s": 0.0, "e": 1.85, "text": "..."}] '
        f"All timestamps must be monotonic within 0.0 to {total_dur:.2f}."
    )

    def _validate_stt(raw_t: str) -> Tuple[bool, Any, str]:
        items, ok = parse_json_lenient(raw_t, expect="any")
        if not ok:
            return False, None, "bad_json"
        if isinstance(items, dict):
            items = items.get("segments") or items.get("subtitles") or items.get("phrases") or []
        if not isinstance(items, list) or not items:
            return False, None, "empty_items"
        out: List[Tuple[float, float, str]] = []
        prev_e = 0.0
        for it in items:
            if not isinstance(it, dict):
                continue
            t_str = str(it.get("text") or "").strip()
            if not t_str:
                continue
            s_val = max(prev_e, min(total_dur - 0.15, float(it.get("s", prev_e))))
            e_val = max(s_val + 0.18, min(total_dur, float(it.get("e", s_val + 1.0))))
            out.append((round(s_val, 3), round(e_val, 3), t_str))
            prev_e = e_val
        if not out:
            return False, None, "no_valid_phrases"
        out[-1] = (out[-1][0], round(max(out[-1][1], total_dur - 0.05), 3), out[-1][2])
        return True, out, ""

    _, meta = generate_content_with_rotation(
        parts=[
            {"inline_data": {"mime_type": mime, "data": audio_b64}},
            {"text": prompt},
        ],
        models=("gemini-3.1-flash-lite", "gemini-2.5-flash", "gemini-flash-latest"),
        keys=keys,
        key_offset=_STT_KEY_CURSOR,
        max_keys_per_model=min(3, len(keys)),
        temperature=0.1,
        response_mime_type="application/json",
        timeout=30,
        validator=_validate_stt,
    )
    if meta.get("ok") and isinstance(meta.get("value"), list):
        out = meta["value"]
        idx = int(meta.get("key_index", 0))
        _STT_KEY_CURSOR = (idx + 1) % len(keys)
        print(f"🎧 [Gemini STT Free] จับเวลาซับตรงปากสำเร็จ ({len(out)} วลี ด้วย {meta['model']} Free#{idx + 1})", flush=True)
        return out

    if meta.get("error"):
        print(f"⚠️ [Gemini STT] fallback RMS: {redact_key_error(meta.get('error'), 80)}", flush=True)
    return None
