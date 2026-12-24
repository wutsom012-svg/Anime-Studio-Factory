# -*- coding: utf-8 -*-
# Anime-Studio-Factory V12.2 — Shared Media Core (Single Source of Truth)
# รวมโค้ดกลางที่เคยเขียนซ้ำ 4 เอนจิน: Gemini Keys, TTS 429 Cooldown, CF FLUX Fail-Fast, FFprobe & Telegram Delivery
from __future__ import annotations

import base64
import io
import os
import random
import re
import subprocess
import threading
import time
import wave
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests

API_BASE_GEMINI = "https://generativelanguage.googleapis.com/v1beta/models"
BLOCKED_PAID_SUFFIXES = ("NOXA",)

_TTS_COOLDOWN_LOCK = threading.Lock()
_TTS_COOLDOWN_UNTIL: Dict[str, float] = {}

_CF_POOL_LOCK = threading.Lock()
_CF_DEAD_INDICES: set = set()
_CF_CURSOR = 0


def get_free_gemini_keys(shuffle: bool = True) -> List[str]:
    raw = os.environ.get("GEMINI_API_KEYS", "") or os.environ.get("GEMINI_API_KEY", "")
    keys = [k.strip() for k in re.split(r"[\s,;]+", raw) if k.strip()]
    safe = [k for k in keys if not any(k.endswith(sfx) for sfx in BLOCKED_PAID_SUFFIXES)]
    out = list(dict.fromkeys(safe))
    if shuffle and len(out) > 1:
        random.shuffle(out)
    return out


def load_cf_accounts() -> List[Tuple[str, str]]:
    accounts: List[Tuple[str, str]] = []
    seen = set()
    raw_pool = os.environ.get("CF_ACCOUNTS", "").strip()
    if raw_pool:
        for item in re.split(r"[\n,;]+", raw_pool):
            item = item.strip()
            if ":" in item:
                aid, tok = item.split(":", 1)
                aid, tok = aid.strip(), tok.strip()
                if aid and tok and aid not in seen:
                    accounts.append((aid, tok))
                    seen.add(aid)
    s_id = os.environ.get("CF_ACCOUNT_ID", "").strip()
    s_tk = os.environ.get("CF_API_TOKEN", "").strip()
    if s_id and s_tk and s_id not in seen:
        accounts.append((s_id, s_tk))
    return accounts


def write_raw_audio_to_wav(raw_bytes: bytes, mime: str, out_wav: Path) -> None:
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    low = str(mime or "").lower()
    if "wav" in low or raw_bytes[:4] == b"RIFF":
        out_wav.write_bytes(raw_bytes)
        return
    rate_m = re.search(r"rate=(\d+)", low)
    sr = int(rate_m.group(1)) if rate_m else 24000
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(raw_bytes)


def gemini_tts_with_cooldown(
    text_th: str,
    voice_name: str,
    out_wav: Path,
    keys: Optional[List[str]] = None,
    models: Tuple[str, ...] = ("gemini-3.8-flash-lite-tts", "gemini-3.8-flash-tts", "gemini-2.5-flash-preview-tts"),
    temperature: float = 0.2,
    timeout: int = 32,
) -> bool:
    pool = list(keys) if keys else get_free_gemini_keys(shuffle=True)
    if not pool:
        return False
    now_t = time.time()
    with _TTS_COOLDOWN_LOCK:
        ready = [k for k in pool if _TTS_COOLDOWN_UNTIL.get(k, 0.0) <= now_t]
        cooling = [k for k in pool if _TTS_COOLDOWN_UNTIL.get(k, 0.0) > now_t]
    ordered = ready + cooling

    for mdl in models:
        for k_i, key in enumerate(ordered[:6], start=1):
            k_tag = f"...{key[-4:]}" if len(key) >= 4 else f"#{k_i}"
            try:
                r = requests.post(
                    f"{API_BASE_GEMINI}/{mdl}:generateContent?key={key}",
                    json={
                        "contents": [{"parts": [{"text": text_th}]}],
                        "generationConfig": {
                            "temperature": temperature,
                            "responseModalities": ["AUDIO"],
                            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice_name}}},
                        },
                    },
                    timeout=timeout,
                )
                if r.status_code == 404:
                    break
                if r.status_code == 429:
                    with _TTS_COOLDOWN_LOCK:
                        _TTS_COOLDOWN_UNTIL[key] = time.time() + 45.0
                    print(f"  ⏳ [Core TTS {mdl} {k_tag}] HTTP 429 -> พักคีย์นี้ 45 วิ", flush=True)
                    continue
                if r.status_code != 200:
                    continue
                parts = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
                for pt in parts:
                    inl = pt.get("inlineData") or pt.get("inline_data") or {}
                    if inl.get("data"):
                        b = base64.b64decode(inl["data"])
                        if len(b) > 4000:
                            mime = str(inl.get("mimeType") or inl.get("mime_type") or "audio/L16;rate=24000")
                            write_raw_audio_to_wav(b, mime, out_wav)
                            print(f"  ✅ [Core TTS] {mdl} ({voice_name} | Key {k_tag}) สำเร็จ!", flush=True)
                            return True
            except Exception as ex:
                safe_e = re.sub(r"key=[A-Za-z0-9._-]+", lambda _m: "key=***", str(ex))[:65]
                if k_i <= 2:
                    print(f"  ⚠️ [Core TTS {mdl} {k_tag}] {safe_e}", flush=True)
                continue
    return False


def extract_gemini_text(payload: Dict[str, object]) -> Tuple[str, str]:
    """Extract non-thought text parts from a Gemini generateContent JSON payload."""
    if not isinstance(payload, dict):
        return "", "invalid_payload"
    cands = payload.get("candidates") or []
    if not isinstance(cands, list) or not cands:
        fb = payload.get("promptFeedback") or {}
        br = str(fb.get("blockReason") or "").strip() if isinstance(fb, dict) else ""
        return "", (f"blocked:{br}" if br else "empty_candidates")
    c0 = cands[0] if isinstance(cands[0], dict) else {}
    finish = str(c0.get("finishReason") or "").strip()
    content = c0.get("content") if isinstance(c0.get("content"), dict) else {}
    parts = content.get("parts") or []
    texts: List[str] = []
    if isinstance(parts, list):
        for pt in parts:
            if not isinstance(pt, dict):
                continue
            if pt.get("thought") is True:
                continue
            t = pt.get("text")
            if isinstance(t, str) and t.strip():
                texts.append(t)
    return "\n".join(texts).strip(), finish


def sanitize_positive_flux_prompt(prompt: str, strip_photo_terms: bool = False) -> str:
    """Strip Thai characters, AI-slop tokens, and pink-elephant 'NO <visual>' clauses (keeping no text/watermark/letters)."""
    s = re.sub(r"[\u0E00-\u0E7F]+", " ", str(prompt or ""))
    # Remove negative visual instructions that cause FLUX.1-schnell pink-elephant leakage,
    # while preserving 'no text', 'no watermark', 'no letters', 'no logo(s)'.
    s = re.sub(
        r"\b(?:with\s+)?(?:no|never|without|avoid)\s+(?!(?:text|watermark|watermarks|letters|logos?)\b)[a-z0-9][a-z0-9\s\-/]{1,42}(?=,|;|\.|$)",
        " ",
        s,
        flags=re.IGNORECASE,
    )
    # Remove AI slop boosts per AGENTS.md
    s = re.sub(
        r"\b(?:8k|4k|ultra[- ]?detailed|masterpiece|best quality|award[- ]?winning)\b",
        " ",
        s,
        flags=re.IGNORECASE,
    )
    if strip_photo_terms:
        s = re.sub(
            r"\b(?:photorealistic|hyper[- ]?realistic|real photograph|photograph|photography|dslr|35mm|bokeh|cinematic camera|3d cgi|3d render|octane render|unreal engine)\b",
            " ",
            s,
            flags=re.IGNORECASE,
        )
    s = re.sub(r"\s*,\s*(?:,\s*)+", ", ", s)
    s = re.sub(r"\s+", " ", s).strip(" ,.;")
    return s


def compose_flux_prompt(
    base_prompt: str,
    style_prefix: str = "",
    tail_parts: Optional[List[str]] = None,
    max_len: int = 910,
    strip_photo_terms: bool = False,
) -> str:
    """Compose a length-safe FLUX prompt so front style anchor and trailing style/no-text guard are never truncated."""
    clean_base = sanitize_positive_flux_prompt(base_prompt, strip_photo_terms=strip_photo_terms)
    clean_pre = re.sub(r"\s+", " ", str(style_prefix or "")).strip(" ,.")
    if clean_pre and clean_base.lower().startswith(clean_pre[:24].lower()):
        clean_pre = ""

    clean_tails = [re.sub(r"\s+", " ", str(p or "")).strip(" ,.") for p in (tail_parts or []) if str(p or "").strip()]
    tail_joined_low = " ".join(clean_tails).lower()
    if "no text" not in tail_joined_low:
        clean_tails.append("no text, no watermark, no letters")
    elif "no letters" not in tail_joined_low:
        clean_tails.append("no letters")
    tail = ", ".join(clean_tails)

    prefix_part = f"{clean_pre}, " if clean_pre else ""
    reserve = len(prefix_part) + (len(tail) + 2 if tail else 0)
    if reserve >= max_len - 40:
        avail_tail = max(40, max_len - len(prefix_part) - 42)
        tail = tail[:avail_tail].rsplit(" ", 1)[0].strip(" ,.")
        reserve = len(prefix_part) + len(tail) + 2

    budget = max(40, max_len - reserve)
    if len(clean_base) > budget:
        clean_base = clean_base[:budget].rsplit(" ", 1)[0].strip(" ,.")

    body = f"{prefix_part}{clean_base}".strip(" ,.")
    full = f"{body}, {tail}" if (body and tail) else (body or tail)
    return full[:max_len].strip(" ,.")


def _save_image_bytes(raw_bytes: bytes, out_path: Path, target_size: Optional[Tuple[int, int]] = None) -> bool:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if not target_size:
        out_path.write_bytes(raw_bytes)
        return out_path.exists() and out_path.stat().st_size > 4000
    from PIL import Image
    im = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
    tw, th = int(target_size[0]), int(target_size[1])
    sc = max(tw / float(im.width), th / float(im.height))
    nw, nh = max(tw, int(round(im.width * sc))), max(th, int(round(im.height * sc)))
    rs = im.resize((nw, nh), Image.LANCZOS)
    x0 = (nw - tw) // 2
    if nh > th and tw > th:
        # Head-safe upper-weighted crop when converting 1:1 CF FLUX output to landscape (e.g., 16:9).
        # Removes ~12% from top instead of ~22% so faces/heads aren't clipped while subtitles sit near bottom.
        y0 = int(round((nh - th) * 0.28))
    else:
        y0 = (nh - th) // 2
    rs.crop((x0, y0, x0 + tw, y0 + th)).save(out_path, format="JPEG", quality=89, optimize=True)
    return out_path.exists() and out_path.stat().st_size > 4000


def generate_flux_image_failfast(
    prompt: str,
    out_path: Path,
    target_size: Optional[Tuple[int, int]] = None,
    shot_idx: int = 1,
    cf_timeout: int = 35,
    fallback_safe_prompt: str = "",
) -> bool:
    global _CF_CURSOR
    cf_pool = load_cf_accounts()
    hf_tok = os.environ.get("HF_TOKEN", "").strip()
    cur_p = str(prompt or "").strip()[:920]

    if cf_pool:
        n_acc = len(cf_pool)
        max_tries = min(2, n_acc) if hf_tok else n_acc
        with _CF_POOL_LOCK:
            start_idx = (_CF_CURSOR + max(0, shot_idx - 1)) % n_acc
            _CF_CURSOR = (_CF_CURSOR + 1) % n_acc
        for step in range(max_tries):
            acc_idx = (start_idx + step) % n_acc
            with _CF_POOL_LOCK:
                if acc_idx in _CF_DEAD_INDICES:
                    continue
            aid, tok = cf_pool[acc_idx]
            try:
                # Note: Cloudflare @cf/black-forest-labs/flux-1-schnell only accepts prompt & steps
                # and always outputs 1024x1024; landscape framing is preserved by head-safe crop in _save_image_bytes.
                r = requests.post(
                    f"https://api.cloudflare.com/client/v4/accounts/{aid}/ai/run/@cf/black-forest-labs/flux-1-schnell",
                    headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
                    json={"prompt": cur_p, "steps": 4},
                    timeout=cf_timeout,
                )
                if r.status_code == 200:
                    ct = r.headers.get("content-type", "").lower()
                    raw_b = base64.b64decode((r.json().get("result") or {}).get("image") or "") if "application/json" in ct else r.content
                    if raw_b and len(raw_b) > 6000 and _save_image_bytes(raw_b, out_path, target_size):
                        print(f"🎨 [Core CF#{acc_idx+1}] ช็อต #{shot_idx:02d} สำเร็จ ({out_path.stat().st_size // 1024} KB)", flush=True)
                        return True
                elif r.status_code in (401, 403, 429):
                    with _CF_POOL_LOCK:
                        _CF_DEAD_INDICES.add(acc_idx)
                elif r.status_code == 400 and fallback_safe_prompt:
                    cur_p = fallback_safe_prompt[:900]
            except Exception as ex:
                print(f"⚠️ [Core CF#{acc_idx+1}] #{shot_idx:02d}: {str(ex)[:65]}", flush=True)

    if hf_tok:
        hf_params_list: List[Dict[str, int]] = []
        if target_size and target_size[0] != target_size[1]:
            tw, th = int(target_size[0]), int(target_size[1])
            hf_w, hf_h = (1024, 576) if tw > th else (576, 1024)
            hf_params_list.append({"num_inference_steps": 4, "width": hf_w, "height": hf_h})
        hf_params_list.append({"num_inference_steps": 4})

        for hf_params in hf_params_list:
            try:
                r_hf = requests.post(
                    "https://router.huggingface.co/hf-inference/models/black-forest-labs/FLUX.1-schnell",
                    headers={"Authorization": f"Bearer {hf_tok}", "Content-Type": "application/json"},
                    json={"inputs": cur_p[:880], "parameters": hf_params},
                    timeout=65,
                )
                if r_hf.status_code == 200 and len(r_hf.content) > 8000 and r_hf.headers.get("content-type", "").startswith("image"):
                    if _save_image_bytes(r_hf.content, out_path, target_size):
                        print(f"🤗 [Core HF FLUX] ช็อต #{shot_idx:02d} สำเร็จ ({out_path.stat().st_size // 1024} KB)", flush=True)
                        return True
                if r_hf.status_code not in (400, 422):
                    break
            except Exception as ex:
                print(f"⚠️ [Core HF FLUX] #{shot_idx:02d}: {str(ex)[:65]}", flush=True)
                break
    return False


def ffprobe_video_meta(mp4_path: Path, meta: Optional[dict] = None) -> Tuple[int, int, int]:
    meta = meta or {}
    w = int(meta.get("width") or 720)
    h = int(meta.get("height") or 1280)
    dur = int(round(float(meta.get("total_duration") or 0)))
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", str(mp4_path)],
            capture_output=True, text=True, timeout=20,
        )
        parts = r.stdout.strip().split("x")
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            w, h = int(parts[0]), int(parts[1])
    except Exception:
        pass
    try:
        r_d = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(mp4_path)],
            capture_output=True, text=True, timeout=20,
        )
        if r_d.stdout.strip():
            dur = max(1, int(round(float(r_d.stdout.strip()))))
    except Exception:
        pass
    return w, h, max(1, dur)


def make_tg_thumbnail(mp4_path: Path, w: int, h: int) -> Optional[Path]:
    thumb_path = mp4_path.with_name(mp4_path.stem + "_tgthumb.jpg")
    scale_expr = "scale=-2:320" if h >= w else "scale=320:-2"
    try:
        r = subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-ss", "1.0", "-i", str(mp4_path), "-vframes", "1", "-vf", scale_expr, "-q:v", "4", str(thumb_path)],
            capture_output=True, text=True, timeout=25,
        )
        if r.returncode == 0 and thumb_path.exists() and 1000 < thumb_path.stat().st_size <= 195_000:
            return thumb_path
    except Exception:
        pass
    return None


def compress_for_telegram(mp4_path: Path, dur: int, max_mb: float = 48.5) -> Path:
    size_mb = mp4_path.stat().st_size / (1024 * 1024)
    if size_mb <= max_mb:
        return mp4_path
    print(f"📦 [Core TG] ไฟล์ใหญ่ {size_mb:.1f} MB -> บีบอัดอัตโนมัติให้ต่ำกว่า 50 MB...", flush=True)
    aud_kbps = 96 if dur > 600 else 128
    target_kbps = max(120, int((41.0 * 8192.0) / max(1, dur)) - aud_kbps)
    comp = mp4_path.with_name(mp4_path.stem + "_tgcomp.mp4")
    r = subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error", "-i", str(mp4_path),
            "-c:v", "libx264", "-preset", "fast",
            "-b:v", f"{target_kbps}k", "-maxrate", f"{int(target_kbps * 1.15)}k", "-bufsize", f"{target_kbps * 2}k",
            "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2,setsar=1", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", f"{aud_kbps}k", "-movflags", "+faststart", str(comp),
        ],
        capture_output=True, text=True, timeout=240,
    )
    if r.returncode == 0 and comp.exists() and comp.stat().st_size > 40_000:
        return comp
    return mp4_path


def send_telegram_video(
    mp4_path: Path,
    caption: str,
    bot_token: str,
    chat_id: str,
    filename: Optional[str] = None,
    meta: Optional[dict] = None,
    channel_label: str = "Telegram",
) -> bool:
    if not (bot_token and chat_id and mp4_path.exists()):
        print(f"⚠️ [Core TG] ข้อมูลไม่ครบหรือไม่พบไฟล์ {mp4_path}", flush=True)
        return False
    vw, vh, vdur = ffprobe_video_meta(mp4_path, meta)
    send_mp4 = compress_for_telegram(mp4_path, vdur)
    thumb_path = make_tg_thumbnail(send_mp4, vw, vh)
    fname = filename or mp4_path.name
    print(f"📐 [Core TG Meta] {vw}x{vh} | {vdur}s | thumb={'OK' if thumb_path else 'none'} -> {channel_label}", flush=True)
    payload_data = {
        "chat_id": chat_id,
        "caption": str(caption or "")[:1000],
        "supports_streaming": "true",
        "width": str(vw),
        "height": str(vh),
        "duration": str(vdur),
    }
    try:
        with open(send_mp4, "rb") as vf:
            files_dict = {"video": (fname, vf, "video/mp4")}
            tf_handle = None
            try:
                if thumb_path and thumb_path.exists():
                    tf_handle = open(thumb_path, "rb")
                    files_dict["thumbnail"] = (thumb_path.name, tf_handle, "image/jpeg")
                r = requests.post(
                    f"https://api.telegram.org/bot{bot_token}/sendVideo",
                    data=payload_data,
                    files=files_dict,
                    timeout=180,
                )
            finally:
                if tf_handle:
                    tf_handle.close()
        print(f"📨 [{channel_label}] sendVideo HTTP {r.status_code}: {r.text[:160]}", flush=True)
        return r.status_code == 200
    finally:
        if thumb_path and thumb_path.exists():
            thumb_path.unlink(missing_ok=True)
        if send_mp4 != mp4_path and send_mp4.exists():
            send_mp4.unlink(missing_ok=True)
