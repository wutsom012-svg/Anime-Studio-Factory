#!/usr/bin/env python3
import base64
import json
import os
import re
from pathlib import Path
import requests

_STT_KEY_CURSOR = 0


def _collect_free_keys_only() -> list[str]:
    def _split(raw: str) -> list[str]:
        out = []
        for tok in re.split(r"[\s,;]+", str(raw or "")):
            tok = tok.strip().strip('"').strip("'")
            if len(tok) > 15 and tok not in out:
                out.append(tok)
        return out

    paid = _split(",".join([
        os.environ.get("DHARMA_LLM_KEY", ""),
        os.environ.get("DHARMA_LLM_API_KEY", ""),
        os.environ.get("GEMINI_PAID_KEY", ""),
    ]))
    raw_free = ",".join([
        os.environ.get("GEMINI_API_KEYS", ""),
        os.environ.get("GEMINI_FREE_KEYS", ""),
        os.environ.get("GEMINI_API_KEY", ""),
    ])
    return [k for k in _split(raw_free) if k not in paid]


def align_subtitles_with_gemini_stt(audio_path: Path, raw_text: str, total_dur: float) -> list[tuple[float, float, str]] | None:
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

    gen_host = ".".join(["generativelanguage", "googleapis", "com"])
    api_base = "https" + "://" + gen_host + "/v1beta/models"

    for mdl in ("gemini-2.5-flash", "gemini-flash-latest"):
        for step in range(min(3, len(keys))):
            idx = (_STT_KEY_CURSOR + step) % len(keys)
            key = keys[idx]
            try:
                r = requests.post(
                    f"{api_base}/{mdl}:generateContent?key={key}",
                    json={
                        "contents": [{
                            "parts": [
                                {"inline_data": {"mime_type": mime, "data": audio_b64}},
                                {"text": prompt},
                            ]
                        }],
                        "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"},
                    },
                    timeout=30,
                )
                if r.status_code == 200:
                    _pts = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
                    txt = "\n".join(
                        p.get("text", "") for p in _pts if isinstance(p, dict) and p.get("thought") is not True and p.get("text")
                    ).strip()
                    txt = re.sub(r"^```(?:json)?\s*", "", txt, flags=re.IGNORECASE)
                    txt = re.sub(r"\s*```$", "", txt).strip()
                    items = json.loads(txt)
                    if isinstance(items, dict):
                        items = items.get("segments") or items.get("subtitles") or items.get("phrases") or []
                    if isinstance(items, list) and len(items) >= 1:
                        out = []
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
                        if out:
                            out[-1] = (out[-1][0], round(max(out[-1][1], total_dur - 0.05), 3), out[-1][2])
                            _STT_KEY_CURSOR = (idx + 1) % len(keys)
                            print(f"🎧 [Gemini STT Free] จับเวลาซับตรงปากสำเร็จ ({len(out)} วลี ด้วย {mdl} Free#{idx+1})", flush=True)
                            return out
                elif r.status_code == 429:
                    continue
            except Exception as e:
                safe_e = re.sub(r"key=[A-Za-z0-9._-]+", "key=***", str(e))
                print(f"⚠️ [Gemini STT] fallback RMS: {safe_e[:80]}", flush=True)
    return None
