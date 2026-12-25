# -*- coding: utf-8 -*-
"""Unified Gemini REST client, free-key rotation, and non-thought response parser.

Architectural rule: one-way dependency only (`shared_media_core.py` -> `gemini_client.py`).
This module must never import `shared_media_core` or any engine script.
"""
from __future__ import annotations

import json
import os
import random
import re
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import requests

API_BASE_GEMINI = "https://generativelanguage.googleapis.com/v1beta/models"
BLOCKED_PAID_SUFFIXES: Tuple[str, ...] = ("NOXA",)
PAID_KEY_ENV_VARS: Tuple[str, ...] = (
    "DHARMA_LLM_KEY",
    "DHARMA_LLM_API_KEY",
    "GEMINI_PAID_KEY",
    "GEMINI_IMAGE_PAID_KEY",
)
FREE_KEY_ENV_VARS: Tuple[str, ...] = (
    "GEMINI_API_KEYS",
    "GEMINI_FREE_KEYS",
    "GEMINI_API_KEY",
)
DEFAULT_TEXT_MODELS: Tuple[str, ...] = (
    "gemini-4-helium",
    "gemini-3.8-flash",
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash",
)
TIER_STORY_SCRIPT: Tuple[str, ...] = (
    "gemini-4-helium",
    "gemini-3.8-flash",
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash",
)
TIER_VISION_QC: Tuple[str, ...] = (
    "gemini-4-helium",
    "gemini-3.8-flash",
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash",
)
TIER_PROMPT_BATCH: Tuple[str, ...] = (
    "gemini-3.8-flash",
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash",
    "gemini-4-helium",
)


def _split_raw_keys(raw: str) -> List[str]:
    out: List[str] = []
    for tok in re.split(r"[\s,;]+", str(raw or "")):
        cleaned = tok.strip().strip('"').strip("'")
        if cleaned and cleaned not in out:
            out.append(cleaned)
    return out


def get_free_gemini_keys(shuffle: bool = True, exclude_paid_env: bool = True) -> List[str]:
    """Collect deduplicated free Gemini API keys, blocking NOXA suffixes and Paid env keys."""
    paid_set = set()
    if exclude_paid_env:
        for env_name in PAID_KEY_ENV_VARS:
            paid_set.update(_split_raw_keys(os.environ.get(env_name, "")))

    combined_raw = ",".join(os.environ.get(env_name, "") for env_name in FREE_KEY_ENV_VARS)
    candidates = _split_raw_keys(combined_raw)
    safe = [
        k for k in candidates
        if k not in paid_set
        and not any(k.upper().endswith(sfx.upper()) for sfx in BLOCKED_PAID_SUFFIXES)
    ]
    if shuffle and len(safe) > 1:
        random.shuffle(safe)
    return safe


def load_api_keys() -> List[str]:
    """Backward-compatible loader used by legacy scripts (`episode_assembler.py`, `rig_builder.py`)."""
    keys = get_free_gemini_keys(shuffle=True)
    if not keys:
        raw = os.getenv("GEMINI_API_KEY", "").strip()
        if not raw:
            raise ValueError("Missing GEMINI_API_KEY secret")
        keys = _split_raw_keys(raw)
        if not keys:
            raise ValueError("No valid API keys found in GEMINI_API_KEY")
        random.shuffle(keys)
    return keys


def redact_key_error(msg: Any, max_len: int = 120) -> str:
    """Mask API keys in exception/HTTP strings before logging."""
    s = str(msg or "")
    s = re.sub(r"key=[A-Za-z0-9._-]+", "key=***", s)
    s = re.sub(r"AIza[A-Za-z0-9_-]{16,}", "AIza***", s)
    return s[:max_len]


def extract_gemini_text(payload: Any) -> Tuple[str, str]:
    """Extract non-thought text parts and finishReason from a Gemini generateContent payload."""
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


def clean_json_fence(raw_text: Any) -> str:
    """Strip surrounding markdown ```json ... ``` fences if present."""
    txt = str(raw_text or "").strip()
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", txt, flags=re.IGNORECASE)
    if m:
        return m.group(1).strip()
    return re.sub(r"^```(?:json)?\s*|\s*```$", "", txt, flags=re.IGNORECASE).strip()


def parse_json_lenient(raw_text: Any, expect: str = "any") -> Tuple[Any, bool]:
    """Parse JSON from model text, tolerating markdown fences, prose wrappers, and trailing commas."""
    cleaned = clean_json_fence(raw_text)
    if not cleaned:
        return None, False

    def _matches(obj: Any) -> bool:
        if expect == "dict":
            return isinstance(obj, dict)
        if expect == "list":
            return isinstance(obj, list)
        return isinstance(obj, (dict, list))

    candidates: List[str] = [cleaned]
    for open_ch, close_ch in (("{", "}"), ("[", "]")):
        i0, i1 = cleaned.find(open_ch), cleaned.rfind(close_ch)
        if i0 != -1 and i1 > i0:
            sub = cleaned[i0 : i1 + 1]
            if sub not in candidates:
                candidates.append(sub)

    for cand in candidates:
        for attempt in (cand, re.sub(r",\s*([}\]])", r"\1", cand)):
            try:
                obj = json.loads(attempt)
                if _matches(obj):
                    return obj, True
            except Exception:
                continue

    dec = json.JSONDecoder()
    for m in re.finditer(r"[\[{]", cleaned):
        try:
            obj, _ = dec.raw_decode(cleaned[m.start() :])
            if _matches(obj):
                return obj, True
        except Exception:
            continue
    return None, False


def parse_json_object(raw_text: Any, err_label: str = "JSON") -> Dict[str, Any]:
    """Parse a JSON dict or raise ValueError with `err_label`."""
    obj, ok = parse_json_lenient(raw_text, expect="dict")
    if ok and isinstance(obj, dict):
        return obj
    raise ValueError(f"ไม่สามารถแปลง {err_label} ได้")


def generate_content_with_rotation(
    prompt: str = "",
    *,
    parts: Optional[List[Dict[str, Any]]] = None,
    models: Sequence[str] = DEFAULT_TEXT_MODELS,
    keys: Optional[Sequence[str]] = None,
    temperature: float = 0.5,
    max_output_tokens: Optional[int] = None,
    response_mime_type: Optional[str] = "application/json",
    system_instruction: str = "",
    timeout: int = 45,
    api_base: str = API_BASE_GEMINI,
    key_offset: int = 0,
    max_keys_per_model: Optional[int] = None,
    max_transient_per_model: int = 2,
    quota_sleep_sec: float = 0.4,
    transient_sleep_sec: float = 0.4,
    reject_max_tokens: bool = False,
    timeout_breaks_model: bool = False,
    dead_pairs: Optional[set] = None,
    state_lock: Optional[threading.Lock] = None,
    model_fail_counts: Optional[Dict[str, int]] = None,
    deprioritize_threshold: int = 2,
    validator: Optional[Callable[[str], Tuple[bool, Any, str]]] = None,
    on_attempt: Optional[Callable[[str, int, int], None]] = None,
) -> Tuple[str, Dict[str, Any]]:
    """Call Gemini `generateContent` with model/key rotation, thought-part skipping, and thread-safe state."""
    pool = list(keys) if keys is not None else get_free_gemini_keys(shuffle=True)
    if not pool:
        return "", {
            "ok": False,
            "model": "",
            "key": "",
            "key_index": -1,
            "finish": "",
            "error": "no_keys",
            "value": None,
        }

    base_models = tuple(models)
    if not base_models:
        return "", {
            "ok": False,
            "model": "",
            "key": "",
            "key_index": -1,
            "finish": "",
            "error": "no_models",
            "value": None,
        }

    if dead_pairs is None:
        dead_pairs = set()

    if model_fail_counts is not None:
        if state_lock is not None:
            with state_lock:
                ordered_models = tuple(
                    sorted(
                        base_models,
                        key=lambda m: (model_fail_counts.get(m, 0) >= deprioritize_threshold, base_models.index(m)),
                    )
                )
        else:
            ordered_models = tuple(
                sorted(
                    base_models,
                    key=lambda m: (model_fail_counts.get(m, 0) >= deprioritize_threshold, base_models.index(m)),
                )
            )
    else:
        ordered_models = base_models

    n_pool = len(pool)
    off = key_offset % n_pool
    indexed_rot = [(i, pool[i]) for i in (list(range(off, n_pool)) + list(range(0, off)))]
    if max_keys_per_model is not None and max_keys_per_model > 0:
        indexed_rot = indexed_rot[:max_keys_per_model]

    def _is_dead(mdl_name: str, key_val: str) -> bool:
        if state_lock is not None:
            with state_lock:
                return (mdl_name, key_val) in dead_pairs
        return (mdl_name, key_val) in dead_pairs

    def _mark_dead(mdl_name: str, key_vals: Sequence[str]) -> None:
        if state_lock is not None:
            with state_lock:
                for kv in key_vals:
                    dead_pairs.add((mdl_name, kv))
        else:
            for kv in key_vals:
                dead_pairs.add((mdl_name, kv))

    def _bump_model_fail(mdl_name: str) -> None:
        if model_fail_counts is None:
            return
        if state_lock is not None:
            with state_lock:
                model_fail_counts[mdl_name] = model_fail_counts.get(mdl_name, 0) + 1
        else:
            model_fail_counts[mdl_name] = model_fail_counts.get(mdl_name, 0) + 1

    gen_cfg: Dict[str, Any] = {"temperature": temperature}
    if max_output_tokens is not None:
        gen_cfg["maxOutputTokens"] = int(max_output_tokens)
    if response_mime_type:
        gen_cfg["responseMimeType"] = response_mime_type

    req_parts = list(parts) if parts is not None else [{"text": str(prompt or "")}]
    body: Dict[str, Any] = {
        "contents": [{"parts": req_parts}],
        "generationConfig": gen_cfg,
    }
    if system_instruction:
        body["systemInstruction"] = {"parts": [{"text": system_instruction}]}

    base_url = api_base.rstrip("/")
    last_err = "all_attempts_failed"

    for mdl in ordered_models:
        transient_fails = 0
        eff_transient_cap = max(1, int(max_transient_per_model))
        for try_no, (orig_idx, key) in enumerate(indexed_rot, start=1):
            if _is_dead(mdl, key):
                continue
            if on_attempt is not None:
                on_attempt(mdl, try_no, len(indexed_rot))
            try:
                r = requests.post(
                    f"{base_url}/{mdl}:generateContent?key={key}",
                    json=body,
                    timeout=timeout,
                )
                if r.status_code == 404:
                    last_err = f"{mdl}:HTTP404"
                    _mark_dead(mdl, pool)
                    _bump_model_fail(mdl)
                    break
                if r.status_code in (401, 403, 429):
                    last_err = f"{mdl}:HTTP{r.status_code}"
                    _mark_dead(mdl, [key])
                    if quota_sleep_sec > 0:
                        time.sleep(quota_sleep_sec)
                    continue
                if r.status_code in (500, 502, 503, 504):
                    transient_fails += 1
                    last_err = f"{mdl}:HTTP{r.status_code}"
                    if transient_fails >= eff_transient_cap:
                        _bump_model_fail(mdl)
                        break
                    if transient_sleep_sec > 0:
                        time.sleep(transient_sleep_sec)
                    continue
                if r.status_code != 200:
                    last_err = f"{mdl}:HTTP{r.status_code}"
                    continue

                raw_t, finish = extract_gemini_text(r.json())
                if not raw_t:
                    last_err = f"{mdl}:{finish or 'empty_text'}"
                    continue
                if reject_max_tokens and finish == "MAX_TOKENS":
                    last_err = f"{mdl}:MAX_TOKENS"
                    continue

                val: Any = raw_t
                if validator is not None:
                    try:
                        v_ok, val, v_err = validator(raw_t)
                    except Exception as vex:
                        last_err = f"{mdl}:validator:{redact_key_error(vex, 80)}"
                        continue
                    if not v_ok:
                        last_err = f"{mdl}:{v_err or 'validation_failed'}"
                        continue

                return raw_t, {
                    "ok": True,
                    "model": mdl,
                    "key": key,
                    "key_index": orig_idx,
                    "finish": finish,
                    "error": "",
                    "value": val,
                }
            except requests.exceptions.Timeout as tex:
                transient_fails += 1
                last_err = f"{mdl}:Timeout:{redact_key_error(tex, 80)}"
                if timeout_breaks_model or transient_fails >= eff_transient_cap:
                    _bump_model_fail(mdl)
                    break
                continue
            except Exception as ex:
                transient_fails += 1
                last_err = f"{mdl}:{type(ex).__name__}:{redact_key_error(ex, 80)}"
                if transient_fails >= eff_transient_cap:
                    _bump_model_fail(mdl)
                    break
                continue

        if transient_fails > 0 and transient_fails < eff_transient_cap:
            # Model exhausted all available keys with transient errors
            _bump_model_fail(mdl)

    return "", {
        "ok": False,
        "model": "",
        "key": "",
        "key_index": -1,
        "finish": "",
        "error": last_err,
        "value": None,
    }


def call_gemini_json(
    prompt: str,
    temperature: float = 0.5,
    max_tokens: int = 4096,
    timeout: int = 180,
) -> dict:
    """Backward-compatible JSON object helper for `episode_assembler.py` and `rig_builder.py`."""
    keys = load_api_keys()
    models = ("gemini-flash-latest", "gemini-3.1-flash-lite", "gemini-2.5-flash")
    print(f"🔑 Loaded {len(keys)} Gemini API key(s) for rotation.", flush=True)

    def _validate_dict(raw_t: str) -> Tuple[bool, Any, str]:
        obj, ok = parse_json_lenient(raw_t, expect="dict")
        return (True, obj, "") if (ok and isinstance(obj, dict)) else (False, None, "bad_json")

    _, meta = generate_content_with_rotation(
        prompt,
        models=models,
        keys=keys,
        temperature=temperature,
        max_output_tokens=max_tokens,
        response_mime_type="application/json",
        timeout=timeout,
        validator=_validate_dict,
    )
    if meta.get("ok") and isinstance(meta.get("value"), dict):
        print(f"✅ Success with Key #{meta['key_index'] + 1} / {meta['model']}", flush=True)
        return meta["value"]
    raise RuntimeError(f"All Gemini keys & models failed. Last error: {meta.get('error')}")
