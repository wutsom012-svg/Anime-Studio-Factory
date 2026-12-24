#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Google Colab VoxCPM2 dual-speaker voice cloning & single-sentence repair worker.

Workflow:
1. Parse Thai dialogue scripts (`.docx`, `.txt`, `.md`, `.pdf`) into clean speaker segments
   (`แม่:` -> `ajarn`, `ลูก:` -> `phipan`, preserving commit `85a9173` prefix-stripping rules).
2. Synthesize with `openbmb/VoxCPM2` (`load_denoiser=False` for VRAM safety) in
   **Batch-by-Speaker** order: all `ajarn` segments -> `torch.cuda.empty_cache()` -> all `phipan` segments.
3. Save individual WAVs (`001_ajarn.wav`, `002_phipan.wav`, ...) and atomically persist
   `manifest.json` (`id`, `speaker`, `text`, `file`, `status`) inside `--episode-dir` so
   interrupted Colab sessions resume without regenerating `"done"` segments.
4. Support `--repair-ids 014,038` to regenerate ONLY specified segment IDs, overwrite their WAVs,
   and re-concatenate all segments in order with 0.4-0.8s speaker-turn silence into `master_audio.wav`
   (reusing `concat_wav_files` from `scripts/shared_media_core.py`).
5. Optionally trigger `.github/workflows/audiobook_factory.yml` via GitHub REST API (`workflow_dispatch`)
   with `external_audio_url` using `GH_TOKEN` from environment or Colab userdata.
"""
from __future__ import annotations

import argparse
import gc
import inspect
import json
import math
import os
import re
import shutil
import subprocess
import sys
import wave
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import requests

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

TZ_BKK = timezone(timedelta(hours=7))

DEFAULT_MODEL_ID = "openbmb/VoxCPM2"
DEFAULT_GITHUB_REPO = "wutsom012-svg/Anime-Studio-Factory"
DEFAULT_WORKFLOW_FILE = "audiobook_factory.yml"
DEFAULT_GITHUB_REF = "main"
TARGET_SAMPLE_RATE = 44100

SPEAKER_ORDER: Tuple[str, str] = ("ajarn", "phipan")
SPEAKER_REF_FILENAMES: Dict[str, str] = {
    "ajarn": "ref_ajarn.wav",
    "phipan": "ref_phipan.wav",
}


def now_bkk_iso() -> str:
    return datetime.now(TZ_BKK).isoformat(timespec="seconds")


def log_bkk(msg: str) -> None:
    ts = datetime.now(TZ_BKK).strftime("%Y-%m-%d %H:%M:%S+07:00")
    print(f"[{ts}] {msg}", flush=True)


# -------------------- Dialogue Script Parsing --------------------

def _normalize_speaker_aliases(raw_text: str) -> str:
    """Map explicit `ajarn:`/`อาจารย์:` -> `แม่:` and `phipan:`/`พี่ปัน:` -> `ลูก:` before unified QA parsing."""
    s = str(raw_text or "")
    # Normalize inline and line-start aliases so `_v125_split_qa_segments` strips them cleanly.
    s = re.sub(
        r"(^|[ \t\n])(?:\*\*|\[)?(?:ajarn|อาจารย์|ครูแม่)(?:\*\*|\])?\s*([:：])",
        r"\1แม่\2",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(
        r"(^|[ \t\n])(?:\*\*|\[)?(?:phipan|phi_pan|พี่ปัน|น้องปัน|ปัน)(?:\*\*|\])?\s*([:：])",
        r"\1ลูก\2",
        s,
        flags=re.IGNORECASE,
    )
    return s


def extract_script_text(script_path: Path) -> str:
    """Extract raw text from `.docx`, `.txt`, `.md`, or `.pdf` reusing `tripitaka_audiobook_engine`."""
    from tripitaka_audiobook_engine import extract_book_text

    return extract_book_text(script_path)


def parse_dialogue_segments(
    raw_text: str,
    max_chars: int = 320,
) -> List[Dict[str, Any]]:
    """Parse dialogue text into manifest entries using `ajarn` (แม่) / `phipan` (ลูก) speakers.

    Preserves commit `85a9173` clean prefix-stripping (`แม่:`, `ลูก:`, `แม่ตอบ:`, `ลูกถาม:`,
    inline speaker tags, divider lines, and greeting-based speaker switching).
    """
    from tripitaka_audiobook_engine import _v125_split_qa_segments

    aliased = _normalize_speaker_aliases(raw_text)
    qa_pairs = _v125_split_qa_segments(aliased, voice_mode="DUAL_MOM_SON", max_chars=max_chars)

    entries: List[Dict[str, Any]] = []
    for idx, (spk_code, seg_text) in enumerate(qa_pairs, start=1):
        clean_seg = re.sub(r"[ \t]+", " ", str(seg_text or "")).strip()
        if not clean_seg:
            continue
        speaker = "phipan" if str(spk_code).upper() == "SON" else "ajarn"
        seg_id = f"{idx:03d}"
        entries.append(
            {
                "id": seg_id,
                "speaker": speaker,
                "text": clean_seg,
                "file": f"{seg_id}_{speaker}.wav",
                "status": "pending",
            }
        )
    return entries


def normalize_thai_for_voxcpm(text: str) -> str:
    """Apply repository Thai TTS pronunciation normalizer when available, preserving newlines."""
    raw = str(text or "").strip()
    if not raw:
        return ""
    try:
        from thai_tts_normalizer import normalize_for_tts

        lines = [normalize_for_tts(ln.strip(), mode="DHARMA") for ln in raw.splitlines() if ln.strip()]
        return "\n".join(lines).strip()
    except Exception:
        return raw


# -------------------- Manifest Persistence (Resume-Safe) --------------------

def save_manifest_atomic(manifest_path: Path, entries: List[Dict[str, Any]]) -> None:
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = manifest_path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(entries, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_path, manifest_path)


def load_manifest(manifest_path: Path) -> List[Dict[str, Any]]:
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and isinstance(data.get("segments"), list):
        data = data["segments"]
    if not isinstance(data, list):
        raise ValueError(f"Invalid manifest format in {manifest_path}: expected JSON list")
    return data


def normalize_repair_ids(raw_ids: str) -> List[str]:
    """Parse `--repair-ids` like '014,038' or '14, 38' into normalized zero-padded 3-digit IDs."""
    out: List[str] = []
    for tok in re.split(r"[\s,;]+", str(raw_ids or "").strip()):
        tok = tok.strip()
        if not tok:
            continue
        digits = re.sub(r"[^\d]", "", tok)
        if not digits:
            continue
        norm = f"{int(digits):03d}"
        if norm not in out:
            out.append(norm)
    return out


def _is_valid_wav(wav_path: Path) -> bool:
    if not wav_path.exists() or wav_path.stat().st_size < 1000:
        return False
    try:
        with wave.open(str(wav_path), "rb") as wf:
            return wf.getnframes() > 0 and wf.getframerate() > 0
    except Exception:
        return False


def _wav_duration_sec(wav_path: Path) -> float:
    try:
        with wave.open(str(wav_path), "rb") as wf:
            fr = wf.getframerate() or TARGET_SAMPLE_RATE
            return round(wf.getnframes() / float(fr), 3)
    except Exception:
        return 0.0


# -------------------- Audio Writing, Silence & Concatenation --------------------

def _write_pcm16_mono_wav(samples: np.ndarray, src_sr: int, out_wav: Path, target_sr: int = TARGET_SAMPLE_RATE) -> float:
    """Write float/int audio array to clean mono 16-bit PCM WAV (with anti-pop edge fades & 44.1kHz resample)."""
    arr = np.asarray(samples, dtype=np.float32)
    if arr.ndim > 1:
        # Collapse stereo/multi-channel to mono
        arr = arr.mean(axis=0 if arr.shape[0] <= 8 and arr.shape[0] < arr.shape[-1] else -1)
    arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
    if arr.size == 0:
        raise RuntimeError("VoxCPM2 returned empty audio array")

    # Remove DC offset and clip safely
    arr = arr - float(np.mean(arr))
    peak = float(np.max(np.abs(arr)))
    if peak > 0.98:
        arr = arr * (0.98 / peak)

    # Gentle 12ms Hann fade-in and 25ms fade-out to prevent boundary clicks
    sr_in = max(8000, int(src_sr))
    fade_in = min(arr.size // 4, max(1, int(sr_in * 0.012)))
    fade_out = min(arr.size // 4, max(1, int(sr_in * 0.025)))
    if fade_in > 1:
        t_in = np.linspace(0.0, math.pi, fade_in, dtype=np.float32)
        arr[:fade_in] *= 0.5 * (1.0 - np.cos(t_in))
    if fade_out > 1:
        t_out = np.linspace(0.0, math.pi, fade_out, dtype=np.float32)
        arr[-fade_out:] *= 0.5 * (1.0 + np.cos(t_out))

    pcm16 = np.clip(arr * 32767.0, -32767, 32767).astype(np.int16)
    out_wav.parent.mkdir(parents=True, exist_ok=True)

    if sr_in == target_sr or shutil.which("ffmpeg") is None:
        if sr_in != target_sr:
            # Pure-numpy linear resample fallback if ffmpeg is unavailable
            new_n = max(1, int(round(arr.size * (float(target_sr) / float(sr_in)))))
            x_old = np.linspace(0.0, 1.0, arr.size, endpoint=False)
            x_new = np.linspace(0.0, 1.0, new_n, endpoint=False)
            rs = np.interp(x_new, x_old, arr).astype(np.float32)
            pcm16 = np.clip(rs * 32767.0, -32767, 32767).astype(np.int16)
            sr_out = target_sr
        else:
            sr_out = sr_in
        tmp_wav = out_wav.with_suffix(".tmp.wav")
        with wave.open(str(tmp_wav), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr_out)
            wf.writeframes(pcm16.tobytes())
        os.replace(tmp_wav, out_wav)
        return _wav_duration_sec(out_wav)

    raw_tmp = out_wav.with_suffix(".raw.wav")
    conv_tmp = out_wav.with_suffix(".conv.wav")
    try:
        with wave.open(str(raw_tmp), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr_in)
            wf.writeframes(pcm16.tobytes())
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-i", str(raw_tmp),
                "-ar", str(int(target_sr)),
                "-ac", "1",
                "-c:a", "pcm_s16le",
                str(conv_tmp),
            ],
            check=True,
        )
        os.replace(conv_tmp, out_wav)
    finally:
        raw_tmp.unlink(missing_ok=True)
        conv_tmp.unlink(missing_ok=True)
    return _wav_duration_sec(out_wav)


def _write_silence_wav(out_wav: Path, duration_sec: float, sample_rate: int = TARGET_SAMPLE_RATE) -> Path:
    n_frames = max(1, int(round(max(0.01, float(duration_sec)) * sample_rate)))
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * n_frames)
    return out_wav


def _ensure_uniform_wav(src_wav: Path, dst_wav: Path, sample_rate: int = TARGET_SAMPLE_RATE) -> Path:
    """Return `src_wav` if already mono 16-bit PCM at `sample_rate`, else convert to `dst_wav`."""
    try:
        with wave.open(str(src_wav), "rb") as wf:
            if wf.getnchannels() == 1 and wf.getsampwidth() == 2 and wf.getframerate() == sample_rate:
                return src_wav
    except Exception:
        pass
    dst_wav.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-i", str(src_wav),
            "-ar", str(int(sample_rate)),
            "-ac", "1",
            "-c:a", "pcm_s16le",
            str(dst_wav),
        ],
        check=True,
    )
    return dst_wav


def build_master_audio(
    episode_dir: Path,
    manifest: List[Dict[str, Any]],
    *,
    master_filename: str = "master_audio.wav",
    turn_silence_sec: float = 0.60,
    same_speaker_silence_sec: float = 0.35,
    sample_rate: int = TARGET_SAMPLE_RATE,
) -> Path:
    """Concatenate all manifest segment WAVs in order with 0.4-0.8s speaker-turn silence into `master_audio.wav`.

    Reuses `concat_wav_files` from `scripts/shared_media_core.py`.
    """
    from shared_media_core import concat_wav_files

    turn_sec = max(0.4, min(0.8, float(turn_silence_sec)))
    same_sec = max(0.05, min(0.8, float(same_speaker_silence_sec)))

    work_dir = episode_dir / "_concat_tmp"
    work_dir.mkdir(parents=True, exist_ok=True)
    sil_turn = _write_silence_wav(work_dir / "_sil_turn.wav", turn_sec, sample_rate=sample_rate)
    sil_same = _write_silence_wav(work_dir / "_sil_same.wav", same_sec, sample_rate=sample_rate)

    missing: List[str] = []
    ordered_wavs: List[Path] = []
    prev_speaker: Optional[str] = None

    for idx, entry in enumerate(manifest):
        seg_file = episode_dir / str(entry["file"])
        if not _is_valid_wav(seg_file):
            missing.append(f"{entry.get('id')}:{entry.get('file')}")
            continue
        spk = str(entry.get("speaker") or "ajarn")
        if prev_speaker is not None:
            ordered_wavs.append(sil_turn if spk != prev_speaker else sil_same)
        uniform_p = _ensure_uniform_wav(seg_file, work_dir / f"norm_{idx:04d}.wav", sample_rate=sample_rate)
        ordered_wavs.append(uniform_p)
        prev_speaker = spk

    if missing:
        raise RuntimeError(f"Cannot build {master_filename}; missing/corrupt segment WAVs: {', '.join(missing[:10])}")
    if not ordered_wavs:
        raise RuntimeError("Manifest has no valid audio segments to concatenate")

    master_wav = episode_dir / master_filename
    list_file = work_dir / "_concat_master.txt"
    try:
        concat_wav_files(ordered_wavs, master_wav, list_file=list_file, sample_rate=sample_rate, channels=1)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)

    dur = _wav_duration_sec(master_wav)
    log_bkk(
        f"🔊 Built {master_wav.name} ({dur:.2f}s / {dur / 60.0:.2f} min) "
        f"from {len(manifest)} segments (turn_silence={turn_sec:.2f}s, same_speaker_silence={same_sec:.2f}s)"
    )
    return master_wav


# -------------------- VoxCPM2 Batch-by-Speaker Engine --------------------

def _clear_cuda_cache() -> None:
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            if hasattr(torch.cuda, "ipc_collect"):
                torch.cuda.ipc_collect()
    except Exception:
        pass


def _resolve_ref_wav(speaker: str, refs_dir: Optional[Path], explicit_override: Optional[Path]) -> Path:
    if explicit_override is not None:
        if not explicit_override.exists():
            raise FileNotFoundError(f"Reference WAV for '{speaker}' not found: {explicit_override}")
        return explicit_override
    if refs_dir is None:
        raise FileNotFoundError(f"No --refs-dir or explicit --ref-{speaker} provided for speaker '{speaker}'")
    cand = refs_dir / SPEAKER_REF_FILENAMES[speaker]
    if not cand.exists():
        raise FileNotFoundError(f"Reference WAV for '{speaker}' not found: {cand}")
    return cand


def _resolve_ref_text(ref_wav: Path, explicit_text: str = "") -> str:
    if explicit_text.strip():
        return explicit_text.strip()
    txt_sidecar = ref_wav.with_suffix(".txt")
    if txt_sidecar.exists():
        return txt_sidecar.read_text(encoding="utf-8").strip()
    return ""


def _load_voxcpm2_model(model_id: str) -> Tuple[Any, int]:
    """Load `openbmb/VoxCPM2` with `load_denoiser=False` for Colab VRAM safety."""
    try:
        from voxcpm import VoxCPM
    except ImportError as exc:
        raise RuntimeError(
            "Missing `voxcpm` package. Install in Colab with: pip install -U voxcpm"
        ) from exc

    log_bkk(f"🚀 Loading VoxCPM2 model `{model_id}` (load_denoiser=False)...")
    sig = inspect.signature(VoxCPM.from_pretrained)
    kwargs: Dict[str, Any] = {}
    if "load_denoiser" in sig.parameters:
        kwargs["load_denoiser"] = False
    model = VoxCPM.from_pretrained(model_id, **kwargs)

    sr = int(
        getattr(getattr(model, "tts_model", None), "sample_rate", 0)
        or getattr(model, "sample_rate", 0)
        or 48000
    )
    log_bkk(f"✅ Loaded `{model_id}` (native sample_rate={sr} Hz)")
    return model, sr


def _generate_voxcpm2_segment(
    model: Any,
    text: str,
    ref_wav: Path,
    ref_text: str = "",
    *,
    cfg_value: float = 2.0,
    inference_timesteps: int = 10,
) -> np.ndarray:
    """Invoke `model.generate(...)` adapting safely to VoxCPM2 / VoxCPM1 parameter names."""
    gen_fn = model.generate
    params = inspect.signature(gen_fn).parameters
    kwargs: Dict[str, Any] = {"text": text}

    if ref_text and "prompt_wav_path" in params and "prompt_text" in params:
        kwargs["prompt_wav_path"] = str(ref_wav)
        kwargs["prompt_text"] = ref_text
    elif "reference_wav_path" in params:
        kwargs["reference_wav_path"] = str(ref_wav)
    elif "prompt_wav_path" in params:
        kwargs["prompt_wav_path"] = str(ref_wav)
        if "prompt_text" in params:
            kwargs["prompt_text"] = ref_text

    if "cfg_value" in params:
        kwargs["cfg_value"] = float(cfg_value)
    if "inference_timesteps" in params:
        kwargs["inference_timesteps"] = int(inference_timesteps)
    if "normalize" in params:
        kwargs["normalize"] = False
    if "denoise" in params:
        kwargs["denoise"] = False
    if "retry_badcase" in params:
        kwargs["retry_badcase"] = True

    wav_out = gen_fn(**kwargs)
    if hasattr(wav_out, "detach"):
        wav_out = wav_out.detach().cpu().numpy()
    return np.asarray(wav_out, dtype=np.float32)


def synthesize_batch_by_speaker(
    episode_dir: Path,
    manifest: List[Dict[str, Any]],
    manifest_path: Path,
    *,
    ref_wavs: Dict[str, Path],
    ref_texts: Dict[str, str],
    model_id: str = DEFAULT_MODEL_ID,
    target_ids: Optional[Sequence[str]] = None,
    normalize_thai: bool = True,
    cfg_value: float = 2.0,
    inference_timesteps: int = 10,
    model_loader: Any = _load_voxcpm2_model,
    synth_fn: Any = _generate_voxcpm2_segment,
) -> Dict[str, int]:
    """Run VoxCPM2 in Batch-by-Speaker order (`ajarn` -> empty_cache -> `phipan`).

    - When `target_ids` is None: resumes by skipping entries whose `status == "done"` and WAV exists.
    - When `target_ids` is provided (`--repair-ids`): regenerates ONLY those IDs and overwrites their WAVs.
    """
    target_set = set(target_ids) if target_ids is not None else None
    todo_by_speaker: Dict[str, List[Dict[str, Any]]] = {spk: [] for spk in SPEAKER_ORDER}
    skipped = 0

    for entry in manifest:
        seg_id = str(entry["id"])
        spk = str(entry.get("speaker") or "ajarn")
        if spk not in todo_by_speaker:
            todo_by_speaker[spk] = []
        wav_path = episode_dir / str(entry["file"])

        if target_set is not None:
            if seg_id not in target_set:
                skipped += 1
                continue
            todo_by_speaker[spk].append(entry)
        else:
            if entry.get("status") == "done" and _is_valid_wav(wav_path):
                skipped += 1
                continue
            todo_by_speaker[spk].append(entry)

    total_todo = sum(len(v) for v in todo_by_speaker.values())
    if total_todo == 0:
        log_bkk(f"✅ All {len(manifest)} segments already done (skipped={skipped}); nothing to synthesize.")
        return {"generated": 0, "skipped": skipped, "errors": 0}

    log_bkk(
        f"🎙️ Batch-by-Speaker plan: ajarn={len(todo_by_speaker.get('ajarn', []))} | "
        f"phipan={len(todo_by_speaker.get('phipan', []))} | skipped={skipped}"
    )

    model, native_sr = model_loader(model_id)
    generated = 0
    errors = 0

    ordered_speakers = list(SPEAKER_ORDER) + [s for s in todo_by_speaker if s not in SPEAKER_ORDER]
    try:
        for spk_idx, spk in enumerate(ordered_speakers):
            batch = todo_by_speaker.get(spk) or []
            if not batch:
                continue
            ref_wav = ref_wavs[spk]
            ref_txt = ref_texts.get(spk, "")
            log_bkk(f"🗣️ Starting speaker batch `{spk}` ({len(batch)} segments) using `{ref_wav.name}`...")

            for b_i, entry in enumerate(batch, start=1):
                seg_id = str(entry["id"])
                out_wav = episode_dir / str(entry["file"])
                spoken_text = normalize_thai_for_voxcpm(entry["text"]) if normalize_thai else str(entry["text"])
                try:
                    audio_arr = synth_fn(
                        model,
                        spoken_text,
                        ref_wav,
                        ref_txt,
                        cfg_value=cfg_value,
                        inference_timesteps=inference_timesteps,
                    )
                    dur_sec = _write_pcm16_mono_wav(audio_arr, native_sr, out_wav, target_sr=TARGET_SAMPLE_RATE)
                    entry["status"] = "done"
                    entry["duration_sec"] = dur_sec
                    entry["updated_at"] = now_bkk_iso()
                    entry.pop("error", None)
                    save_manifest_atomic(manifest_path, manifest)
                    generated += 1
                    log_bkk(
                        f"  ✅ [{spk} {b_i}/{len(batch)}] #{seg_id} -> {out_wav.name} ({dur_sec:.2f}s): "
                        f"{entry['text'][:42]}..."
                    )
                except Exception as exc:
                    errors += 1
                    entry["status"] = "error"
                    entry["error"] = f"{type(exc).__name__}: {str(exc)[:180]}"
                    entry["updated_at"] = now_bkk_iso()
                    save_manifest_atomic(manifest_path, manifest)
                    log_bkk(f"  ❌ [{spk} {b_i}/{len(batch)}] #{seg_id} failed: {entry['error']}")

            log_bkk(f"🧹 Clearing CUDA cache after `{spk}` batch...")
            _clear_cuda_cache()
    finally:
        del model
        _clear_cuda_cache()

    log_bkk(f"📊 Synthesis summary: generated={generated} | skipped={skipped} | errors={errors}")
    return {"generated": generated, "skipped": skipped, "errors": errors}


# -------------------- GitHub Actions Dispatch --------------------

def _resolve_gh_token() -> str:
    for env_key in ("GH_TOKEN", "GITHUB_TOKEN"):
        val = str(os.environ.get(env_key) or "").strip()
        if val:
            return val
    try:
        from google.colab import userdata  # type: ignore

        for secret_key in ("GH_TOKEN", "GITHUB_TOKEN"):
            val = str(userdata.get(secret_key) or "").strip()
            if val:
                return val
    except Exception:
        pass
    return ""


def trigger_audiobook_workflow(
    external_audio_url: str,
    *,
    github_repo: str = DEFAULT_GITHUB_REPO,
    workflow_file: str = DEFAULT_WORKFLOW_FILE,
    ref: str = DEFAULT_GITHUB_REF,
    book_file: str = "",
    aspect_ratio: str = "",
    clip_length: str = "",
    voice_mode: str = "",
    tg_target: str = "",
    seconds_per_image: str = "",
    max_images_cap: str = "",
    token: Optional[str] = None,
) -> bool:
    """Dispatch `.github/workflows/audiobook_factory.yml` via GitHub REST API passing `external_audio_url`."""
    ext_url = str(external_audio_url or "").strip()
    if not ext_url:
        raise ValueError("`external_audio_url` is required when using --trigger-action")

    gh_token = (token or "").strip() or _resolve_gh_token()
    if not gh_token:
        raise RuntimeError(
            "Missing GH_TOKEN. Set `GH_TOKEN` in environment or Colab Secrets (userdata) before using --trigger-action."
        )

    inputs: Dict[str, str] = {"external_audio_url": ext_url}
    optional_inputs = {
        "book_file": book_file,
        "aspect_ratio": aspect_ratio,
        "clip_length": clip_length,
        "voice_mode": voice_mode,
        "tg_target": tg_target,
        "seconds_per_image": seconds_per_image,
        "max_images_cap": max_images_cap,
    }
    for key, val in optional_inputs.items():
        if str(val or "").strip():
            inputs[key] = str(val).strip()

    api_url = f"https://api.github.com/repos/{github_repo}/actions/workflows/{workflow_file}/dispatches"
    resp = requests.post(
        api_url,
        headers={
            "Authorization": f"Bearer {gh_token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        json={"ref": ref, "inputs": inputs},
        timeout=30,
    )
    if resp.status_code in (200, 201, 204):
        log_bkk(f"🚀 Dispatched `{workflow_file}` on `{github_repo}@{ref}` with external_audio_url!")
        return True
    raise RuntimeError(f"GitHub workflow_dispatch failed (HTTP {resp.status_code}): {resp.text[:240]}")


# -------------------- CLI --------------------

def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=(
            "Colab VoxCPM2 dual-speaker voice cloning & single-sentence repair worker "
            "(Batch-by-Speaker: ajarn -> CUDA empty_cache -> phipan)."
        )
    )
    p.add_argument(
        "--script",
        type=Path,
        default=None,
        help="Path to dialogue script (.docx, .txt, .md, .pdf). Required on initial run unless manifest.json exists.",
    )
    p.add_argument(
        "--episode-dir",
        type=Path,
        required=True,
        help="Target episode directory (e.g. on Google Drive) storing 001_ajarn.wav, manifest.json, and master_audio.wav.",
    )
    p.add_argument(
        "--refs-dir",
        type=Path,
        default=None,
        help="Directory containing reference WAVs (ref_ajarn.wav, ref_phipan.wav) and optional .txt sidecars.",
    )
    p.add_argument("--ref-ajarn", type=Path, default=None, help="Explicit path to ref_ajarn.wav.")
    p.add_argument("--ref-phipan", type=Path, default=None, help="Explicit path to ref_phipan.wav.")
    p.add_argument("--ref-ajarn-text", type=str, default="", help="Optional reference transcript for ajarn.")
    p.add_argument("--ref-phipan-text", type=str, default="", help="Optional reference transcript for phipan.")
    p.add_argument("--model-id", type=str, default=DEFAULT_MODEL_ID, help=f"HuggingFace model ID (default: {DEFAULT_MODEL_ID}).")
    p.add_argument("--max-chars", type=int, default=320, help="Max Thai characters per synthesized segment (default: 320).")
    p.add_argument("--cfg-value", type=float, default=2.0, help="VoxCPM2 CFG guidance scale (default: 2.0).")
    p.add_argument("--inference-timesteps", type=int, default=10, help="VoxCPM2 inference timesteps (default: 10).")
    p.add_argument(
        "--no-normalize-thai",
        action="store_true",
        help="Disable Thai TTS pronunciation normalization before synthesis.",
    )
    p.add_argument(
        "--repair-ids",
        type=str,
        default="",
        help="Comma-separated segment IDs to regenerate only (e.g. '014,038'), overwriting their WAVs and rebuilding master_audio.wav.",
    )
    p.add_argument(
        "--force-rebuild-manifest",
        action="store_true",
        help="Re-parse --script and overwrite existing manifest.json (ignored when --repair-ids is set).",
    )
    p.add_argument(
        "--turn-silence",
        type=float,
        default=0.60,
        help="Silence in seconds between speaker turns (clamped to 0.4-0.8s, default: 0.60).",
    )
    p.add_argument(
        "--same-speaker-silence",
        type=float,
        default=0.35,
        help="Silence in seconds between consecutive segments by the same speaker (default: 0.35).",
    )
    p.add_argument(
        "--skip-concat",
        action="store_true",
        help="Skip building master_audio.wav after synthesis.",
    )
    p.add_argument(
        "--trigger-action",
        action="store_true",
        help="Dispatch .github/workflows/audiobook_factory.yml via GitHub REST API using GH_TOKEN.",
    )
    p.add_argument(
        "--external-audio-url",
        type=str,
        default=os.environ.get("EXTERNAL_AUDIO_URL", ""),
        help="Download URL (e.g. Google Drive share link) for master_audio.wav passed to workflow_dispatch.",
    )
    p.add_argument("--github-repo", type=str, default=DEFAULT_GITHUB_REPO, help=f"GitHub owner/repo (default: {DEFAULT_GITHUB_REPO}).")
    p.add_argument("--github-ref", type=str, default=DEFAULT_GITHUB_REF, help=f"Git branch/ref (default: {DEFAULT_GITHUB_REF}).")
    p.add_argument("--book-file", type=str, default="", help="Optional book_file input for audiobook_factory.yml.")
    p.add_argument("--aspect-ratio", type=str, default="", help="Optional aspect_ratio input (16:9 or 9:16).")
    p.add_argument("--clip-length", type=str, default="", help="Optional clip_length input.")
    p.add_argument("--tg-target", type=str, default="", help="Optional tg_target input (YOUTUBE or TRIPITAKA).")
    p.add_argument("--seconds-per-image", type=str, default="", help="Optional seconds_per_image input.")
    p.add_argument("--max-images-cap", type=str, default="", help="Optional max_images_cap input.")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    episode_dir: Path = args.episode_dir.expanduser().resolve()
    episode_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = episode_dir / "manifest.json"
    repair_ids = normalize_repair_ids(args.repair_ids)

    if repair_ids:
        if not manifest_path.exists():
            raise FileNotFoundError(f"--repair-ids requires an existing manifest.json at {manifest_path}")
        manifest = load_manifest(manifest_path)
        valid_ids = {str(e["id"]) for e in manifest}
        unknown = [rid for rid in repair_ids if rid not in valid_ids]
        if unknown:
            raise ValueError(f"Repair IDs not found in manifest.json: {', '.join(unknown)}")
        log_bkk(f"🔧 Repair mode: reloading {manifest_path} -> regenerating IDs {', '.join(repair_ids)}")
    elif manifest_path.exists() and not args.force_rebuild_manifest:
        manifest = load_manifest(manifest_path)
        log_bkk(f"♻️ Resuming from existing {manifest_path} ({len(manifest)} segments)")
    else:
        if args.script is None:
            raise ValueError("Provide --script to parse dialogue segments (no existing manifest.json found).")
        script_path = args.script.expanduser().resolve()
        if not script_path.exists():
            raise FileNotFoundError(f"Script file not found: {script_path}")
        raw_text = extract_script_text(script_path)
        manifest = parse_dialogue_segments(raw_text, max_chars=int(args.max_chars))
        if not manifest:
            raise RuntimeError(f"No dialogue segments parsed from {script_path}")
        save_manifest_atomic(manifest_path, manifest)
        n_aj = sum(1 for e in manifest if e["speaker"] == "ajarn")
        n_ph = sum(1 for e in manifest if e["speaker"] == "phipan")
        log_bkk(
            f"📝 Parsed {script_path.name} -> {len(manifest)} segments "
            f"(ajarn={n_aj}, phipan={n_ph}) -> saved {manifest_path}"
        )

    needed_speakers = sorted(
        {
            str(e.get("speaker") or "ajarn")
            for e in manifest
            if (
                (repair_ids and str(e["id"]) in repair_ids)
                or (not repair_ids and not (e.get("status") == "done" and _is_valid_wav(episode_dir / str(e["file"]))))
            )
        }
    )

    ref_wavs: Dict[str, Path] = {}
    ref_texts: Dict[str, str] = {}
    for spk in needed_speakers:
        override = args.ref_ajarn if spk == "ajarn" else (args.ref_phipan if spk == "phipan" else None)
        explicit_txt = args.ref_ajarn_text if spk == "ajarn" else (args.ref_phipan_text if spk == "phipan" else "")
        rw = _resolve_ref_wav(spk, args.refs_dir, override)
        ref_wavs[spk] = rw
        ref_texts[spk] = _resolve_ref_text(rw, explicit_txt)

    stats = synthesize_batch_by_speaker(
        episode_dir,
        manifest,
        manifest_path,
        ref_wavs=ref_wavs,
        ref_texts=ref_texts,
        model_id=args.model_id,
        target_ids=repair_ids if repair_ids else None,
        normalize_thai=not args.no_normalize_thai,
        cfg_value=args.cfg_value,
        inference_timesteps=args.inference_timesteps,
    )
    if stats["errors"] > 0:
        raise RuntimeError(
            f"{stats['errors']} segment(s) failed synthesis. Re-run the same command to resume failed segments."
        )

    if not args.skip_concat:
        build_master_audio(
            episode_dir,
            manifest,
            turn_silence_sec=args.turn_silence,
            same_speaker_silence_sec=args.same_speaker_silence,
        )

    if args.trigger_action:
        book_name = args.book_file or (args.script.name if args.script else "")
        trigger_audiobook_workflow(
            args.external_audio_url,
            github_repo=args.github_repo,
            ref=args.github_ref,
            book_file=book_name,
            aspect_ratio=args.aspect_ratio,
            clip_length=args.clip_length,
            tg_target=args.tg_target,
            seconds_per_image=args.seconds_per_image,
            max_images_cap=args.max_images_cap,
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
