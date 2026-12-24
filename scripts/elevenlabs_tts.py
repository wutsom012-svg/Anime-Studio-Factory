# -*- coding: utf-8 -*-
"""ElevenLabs Dual-Speaker TTS for Audiobook Studio (ลูกถาม-แม่ตอบ).

- Reads secrets strictly from environment variables (never hardcoded):
  * ELEVENLABS_API_KEY
  * ELEVENLABS_VOICE_AJARN   (for `แม่:` and opening/intro/heading lines)
  * ELEVENLABS_VOICE_PHIPAN  (for `ลูก:` lines)
- Parses dialogue turns cleanly (reusing _v125_split_qa_segments prefix stripping).
- Calls ElevenLabs TTS REST API with retry + exponential backoff on HTTP 429/5xx/timeouts.
- Inserts ~0.6s clean zero-pop turn silence, exports `master_audio.wav` (44.1kHz mono 16-bit PCM)
  plus per-turn WAVs and `timestamps.json` for frame-exact subtitle alignment.
- Logs all timestamps in `Asia/Bangkok` (UTC+7).
"""
from __future__ import annotations

import argparse
import array
from datetime import datetime, timedelta, timezone
import io
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union
import wave

import requests

if "__file__" in globals():
    REPO_ROOT = Path(__file__).resolve().parent.parent
else:
    REPO_ROOT = Path.cwd().resolve()

SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

BKK_TZ = timezone(timedelta(hours=7))
SAMPLE_RATE = 44100
RETRYABLE_HTTP_CODES = {408, 429, 500, 502, 503, 504}


def bkk_now_str() -> str:
    return datetime.now(BKK_TZ).strftime("%Y-%m-%d %H:%M:%S+07:00")


def log_bkk(msg: str) -> None:
    print(f"[{bkk_now_str()}] {msg}", flush=True)


def load_elevenlabs_config_from_env(env: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """Read ElevenLabs credentials and voice IDs strictly from environment variables."""
    src = env if env is not None else os.environ
    api_key = str(src.get("ELEVENLABS_API_KEY") or "").strip()
    voice_ajarn = str(src.get("ELEVENLABS_VOICE_AJARN") or "").strip()
    voice_phipan = str(src.get("ELEVENLABS_VOICE_PHIPAN") or "").strip()

    missing: List[str] = []
    if not api_key:
        missing.append("ELEVENLABS_API_KEY")
    if not voice_ajarn:
        missing.append("ELEVENLABS_VOICE_AJARN")
    if not voice_phipan:
        missing.append("ELEVENLABS_VOICE_PHIPAN")
    if missing:
        raise RuntimeError(
            f"ขาดตัวแปร Environment สำหรับ ElevenLabs TTS: {', '.join(missing)} "
            "(ต้องตั้งใน GitHub Secrets / Env เท่านั้น ห้ามฝังในโค้ด)"
        )

    model_id = str(src.get("ELEVENLABS_MODEL_ID") or "eleven_multilingual_v2").strip() or "eleven_multilingual_v2"
    output_format = str(src.get("ELEVENLABS_OUTPUT_FORMAT") or "mp3_44100_128").strip() or "mp3_44100_128"
    return {
        "api_key": api_key,
        "voice_ajarn": voice_ajarn,
        "voice_phipan": voice_phipan,
        "model_id": model_id,
        "output_format": output_format,
    }


def _map_role_to_speaker(role: str) -> Tuple[str, str]:
    """Normalize role tag into ('ajarn'|'phipan', 'MOM'|'SON')."""
    norm = str(role or "").strip().upper()
    if norm in ("SON", "PHIPAN", "CHILD", "BOY") or norm.startswith("ลูก"):
        return "phipan", "SON"
    # Default: MOM / AJARN / INTRO / NARRATOR / แม่ -> ajarn
    return "ajarn", "MOM"


def parse_dialogue_turns(
    script_or_pairs: Union[str, Sequence[Tuple[str, str]]],
    *,
    voice_ajarn: str,
    voice_phipan: str,
    max_chars: int = 480,
) -> List[Dict[str, Any]]:
    """Parse raw dialogue script (or `(role, text)` pairs) and route turns to Ajarn / Phipan voices.

    Routing rules:
    - Opening / intro lines (before first `ลูก:`) and `แม่:` lines -> speaker=`ajarn` (`voice_ajarn`)
    - `ลูก:` lines -> speaker=`phipan` (`voice_phipan`)
    """
    if not str(voice_ajarn or "").strip() or not str(voice_phipan or "").strip():
        raise ValueError("ต้องระบุ voice_ajarn และ voice_phipan ให้ครบถ้วน")

    pairs: List[Tuple[str, str]] = []
    if isinstance(script_or_pairs, str):
        import tripitaka_audiobook_engine as _eng

        raw_text = str(script_or_pairs or "").strip()
        if not raw_text:
            return []
        pairs = list(_eng._v125_split_qa_segments(raw_text, voice_mode="DUAL_MOM_SON", max_chars=max_chars))
    else:
        import tripitaka_audiobook_engine as _eng

        for raw_role, raw_txt in script_or_pairs:
            cleaned_txt = str(raw_txt or "").strip()
            if not cleaned_txt:
                continue
            spk_key, canonical_role = _map_role_to_speaker(raw_role)
            # Strip any lingering `แม่:` / `ลูก:` prefix inside pre-split tuples as well
            sub_pairs = _eng._v125_split_qa_segments(
                f"{'ลูก: ' if spk_key == 'phipan' else 'แม่: '}{cleaned_txt}",
                voice_mode="DUAL_MOM_SON",
                max_chars=max_chars,
            )
            if sub_pairs:
                pairs.extend(sub_pairs)
            else:
                pairs.append((canonical_role, cleaned_txt))

    turns: List[Dict[str, Any]] = []
    for idx, (role, text) in enumerate(pairs, start=1):
        clean_text = str(text or "").strip()
        if not clean_text:
            continue
        speaker, canonical_role = _map_role_to_speaker(role)
        voice_id = voice_phipan if speaker == "phipan" else voice_ajarn
        turns.append(
            {
                "id": len(turns) + 1,
                "speaker": speaker,
                "role": canonical_role,
                "voice_id": voice_id,
                "text": clean_text,
            }
        )
    return turns


def request_elevenlabs_tts(
    text: str,
    voice_id: str,
    api_key: str,
    *,
    model_id: str = "eleven_multilingual_v2",
    output_format: str = "mp3_44100_128",
    max_retries: int = 4,
    base_backoff_sec: float = 1.5,
    timeout: float = 75.0,
    post_fn: Optional[Callable[..., Any]] = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> bytes:
    """Call ElevenLabs text-to-speech REST endpoint with exponential backoff on 429/503/timeouts."""
    clean_text = str(text or "").strip()
    if not clean_text:
        raise ValueError("ข้อความสำหรับสังเคราะห์เสียง ElevenLabs ว่างเปล่า")
    if not str(voice_id or "").strip():
        raise ValueError("ไม่พบ voice_id สำหรับ ElevenLabs")
    if not str(api_key or "").strip():
        raise ValueError("ไม่พบ ELEVENLABS_API_KEY")

    http_post = post_fn or requests.post
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id.strip()}"
    headers = {
        "xi-api-key": api_key.strip(),
        "Accept": "audio/mpeg",
        "Content-Type": "application/json",
    }
    payload = {
        "text": clean_text,
        "model_id": model_id,
        "voice_settings": {
            "stability": 0.52,
            "similarity_boost": 0.78,
            "style": 0.15,
            "use_speaker_boost": True,
        },
    }
    params = {"output_format": output_format}

    last_err = "unknown"
    total_attempts = max(1, int(max_retries) + 1)
    for attempt in range(total_attempts):
        try:
            resp = http_post(url, headers=headers, params=params, json=payload, timeout=timeout)
            status = int(getattr(resp, "status_code", 0) or 0)
            if status == 200:
                audio_bytes = bytes(getattr(resp, "content", b"") or b"")
                if len(audio_bytes) < 128:
                    raise RuntimeError(f"ElevenLabs คืนข้อมูลเสียงสั้นผิดปกติ ({len(audio_bytes)} bytes)")
                return audio_bytes

            err_snippet = ""
            try:
                err_snippet = str(getattr(resp, "text", "") or "")[:180].replace("\n", " ").strip()
            except Exception:
                err_snippet = ""
            last_err = f"HTTP {status}" + (f" ({err_snippet})" if err_snippet else "")

            if status not in RETRYABLE_HTTP_CODES:
                raise RuntimeError(f"ElevenLabs API ปฏิเสธคำขอแบบไม่ลองซ้ำ: {last_err}")

            if attempt < total_attempts - 1:
                retry_after_hdr = ""
                try:
                    retry_after_hdr = str((getattr(resp, "headers", {}) or {}).get("Retry-After") or "").strip()
                except Exception:
                    retry_after_hdr = ""
                if retry_after_hdr and retry_after_hdr.replace(".", "", 1).isdigit():
                    wait_s = min(45.0, max(0.5, float(retry_after_hdr)))
                else:
                    wait_s = min(45.0, float(base_backoff_sec) * (2 ** attempt))
                log_bkk(
                    f"⚠️ [ElevenLabs Retry {attempt + 1}/{total_attempts - 1}] {last_err} -> พัก {wait_s:.1f}s ก่อนลองใหม่"
                )
                sleep_fn(wait_s)
                continue
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError, TimeoutError) as net_ex:
            last_err = f"{type(net_ex).__name__}: {str(net_ex)[:140]}"
            if attempt < total_attempts - 1:
                wait_s = min(45.0, float(base_backoff_sec) * (2 ** attempt))
                log_bkk(
                    f"⚠️ [ElevenLabs Timeout/Net Retry {attempt + 1}/{total_attempts - 1}] {last_err} -> พัก {wait_s:.1f}s"
                )
                sleep_fn(wait_s)
                continue

    raise RuntimeError(f"ElevenLabs TTS ล้มเหลวหลังลอง {total_attempts} ครั้ง: {last_err}")


def _decode_audio_bytes_to_pcm16_mono(audio_bytes: bytes, tmp_dir: Path, stem: str) -> array.array:
    """Decode WAV or MP3 bytes into 44.1kHz mono 16-bit signed PCM samples."""
    if audio_bytes[:4] == b"RIFF" and b"WAVE" in audio_bytes[:16]:
        with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
            ch = wf.getnchannels()
            sw = wf.getsampwidth()
            sr = wf.getframerate()
            n_fr = wf.getnframes()
            raw_frames = wf.readframes(n_fr)
        if sw == 2 and ch == 1 and sr == SAMPLE_RATE:
            samples = array.array("h")
            samples.frombytes(raw_frames)
            if sys.byteorder != "little":
                samples.byteswap()
            return samples

    tmp_dir.mkdir(parents=True, exist_ok=True)
    ext = ".wav" if audio_bytes[:4] == b"RIFF" else ".mp3"
    in_p = tmp_dir / f"_{stem}_raw{ext}"
    out_p = tmp_dir / f"_{stem}_44k.wav"
    in_p.write_bytes(audio_bytes)
    try:
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-i", str(in_p),
                "-ar", str(SAMPLE_RATE), "-ac", "1", "-c:a", "pcm_s16le",
                str(out_p),
            ],
            check=True,
        )
        with wave.open(str(out_p), "rb") as wf:
            raw_pcm = wf.readframes(wf.getnframes())
        samples = array.array("h")
        samples.frombytes(raw_pcm)
        if sys.byteorder != "little":
            samples.byteswap()
        return samples
    finally:
        in_p.unlink(missing_ok=True)
        out_p.unlink(missing_ok=True)


def _write_clean_turn_wav(
    speech_samples: array.array,
    out_wav: Path,
    *,
    silence_after_sec: float = 0.60,
    lead_silence_sec: float = 0.03,
) -> Tuple[float, float]:
    """Apply DC-offset removal + Hann edge fades and append clean turn silence.

    Returns `(speech_duration_sec, total_segment_duration_sec)`.
    """
    n = len(speech_samples)
    if n == 0:
        speech_samples = array.array("h", [0] * int(SAMPLE_RATE * 0.25))
        n = len(speech_samples)

    # Remove DC offset to prevent speaker-switch clicks/pops
    mean_dc = int(round(sum(speech_samples) / float(n)))
    if mean_dc != 0:
        for i in range(n):
            v = speech_samples[i] - mean_dc
            speech_samples[i] = 32767 if v > 32767 else (-32768 if v < -32768 else v)

    # Raised-cosine fade-in (20ms) and fade-out (45ms)
    fi = min(int(SAMPLE_RATE * 0.020), n // 4)
    fo = min(int(SAMPLE_RATE * 0.045), n // 3)
    for i in range(fi):
        w = 0.5 * (1.0 - math.cos(math.pi * (i / float(max(1, fi)))))
        speech_samples[i] = int(round(speech_samples[i] * w))
    for i in range(fo):
        w = 0.5 * (1.0 + math.cos(math.pi * ((i + 1) / float(max(1, fo)))))
        idx = n - fo + i
        speech_samples[idx] = int(round(speech_samples[idx] * w))

    lead_frames = max(0, int(round(float(lead_silence_sec) * SAMPLE_RATE)))
    tail_frames = max(0, int(round(float(silence_after_sec) * SAMPLE_RATE)))

    full_pcm = array.array("h", [0] * lead_frames)
    full_pcm.extend(speech_samples)
    speech_end_frames = len(full_pcm)
    full_pcm.extend([0] * tail_frames)

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    pcm_to_write = array.array("h", full_pcm)
    if sys.byteorder != "little":
        pcm_to_write.byteswap()
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm_to_write.tobytes())

    speech_dur = speech_end_frames / float(SAMPLE_RATE)
    total_dur = len(full_pcm) / float(SAMPLE_RATE)
    return speech_dur, total_dur


def _concat_pcm_wavs_fallback(wav_paths: Sequence[Path], out_wav: Path) -> Path:
    """Pure-Python lossless PCM WAV concatenation when ffmpeg is absent (e.g. lightweight CI)."""
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    fmt_tuple: Optional[Tuple[int, int, int]] = None
    with wave.open(str(out_wav), "wb") as wf_out:
        for wp in wav_paths:
            with wave.open(str(wp), "rb") as wf_in:
                cur_fmt = (wf_in.getnchannels(), wf_in.getsampwidth(), wf_in.getframerate())
                if fmt_tuple is None:
                    fmt_tuple = cur_fmt
                    wf_out.setnchannels(cur_fmt[0])
                    wf_out.setsampwidth(cur_fmt[1])
                    wf_out.setframerate(cur_fmt[2])
                elif cur_fmt != fmt_tuple:
                    raise RuntimeError(f"WAV format mismatch: {cur_fmt} != {fmt_tuple}")
                wf_out.writeframes(wf_in.readframes(wf_in.getnframes()))
    return out_wav


def synthesize_dual_speaker_audiobook(
    script_or_pairs: Union[str, Sequence[Tuple[str, str]]],
    out_dir: Path,
    *,
    turn_silence_sec: float = 0.60,
    max_chars: int = 480,
    max_retries: int = 4,
    base_backoff_sec: float = 1.5,
    env: Optional[Dict[str, str]] = None,
    post_fn: Optional[Callable[..., Any]] = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    text_normalizer: Optional[Callable[[str], str]] = None,
) -> Dict[str, Any]:
    """Synthesize full dual-speaker episode via ElevenLabs and export master_audio.wav + timestamps.

    Returns dict with:
      - `master_wav`: Path (`out_dir / "master_audio.wav"`)
      - `episode_voice_master_wav`: Path (`out_dir / "episode_voice_master.wav"`)
      - `seg_wavs`: List[Path]
      - `seg_durs`: List[float]
      - `seg_texts`: List[str]
      - `turns`: List[Dict[str, Any]] (with exact `start_sec`, `speech_end_sec`, `end_sec`, `duration_sec`)
      - `timestamps_path`: Path (`out_dir / "elevenlabs_timestamps.json"`)
      - `total_duration_sec`: float
      - `voice_label`: str
    """
    import shared_media_core as smc

    cfg_env = load_elevenlabs_config_from_env(env=env)
    turns = parse_dialogue_turns(
        script_or_pairs,
        voice_ajarn=cfg_env["voice_ajarn"],
        voice_phipan=cfg_env["voice_phipan"],
        max_chars=max_chars,
    )
    if not turns:
        raise RuntimeError("ไม่พบบทพูดสำหรับสังเคราะห์เสียง ElevenLabs")

    out_dir = Path(out_dir)
    turns_dir = out_dir / "elevenlabs_turns"
    turns_dir.mkdir(parents=True, exist_ok=True)

    log_bkk(
        f"🎙️ [ElevenLabs Dual-Speaker] เริ่มสังเคราะห์เสียง {len(turns)} เทิร์น "
        f"(model={cfg_env['model_id']}, silence={turn_silence_sec:.2f}s)"
    )

    seg_wavs: List[Path] = []
    seg_durs: List[float] = []
    seg_texts: List[str] = []
    turn_records: List[Dict[str, Any]] = []
    cursor_sec = 0.0

    for idx, turn in enumerate(turns):
        turn_id = int(turn["id"])
        speaker = str(turn["speaker"])
        raw_txt = str(turn["text"])
        tts_txt = text_normalizer(raw_txt) if text_normalizer is not None else raw_txt
        tts_txt = str(tts_txt or raw_txt).strip()

        audio_bytes = request_elevenlabs_tts(
            tts_txt,
            turn["voice_id"],
            cfg_env["api_key"],
            model_id=cfg_env["model_id"],
            output_format=cfg_env["output_format"],
            max_retries=max_retries,
            base_backoff_sec=base_backoff_sec,
            post_fn=post_fn,
            sleep_fn=sleep_fn,
        )
        pcm_samples = _decode_audio_bytes_to_pcm16_mono(audio_bytes, turns_dir, f"turn_{turn_id:03d}")
        is_last = idx == len(turns) - 1
        sil_sec = max(float(turn_silence_sec), 0.80) if is_last else float(turn_silence_sec)

        turn_wav = turns_dir / f"turn_{turn_id:03d}_{speaker}.wav"
        speech_dur, seg_dur = _write_clean_turn_wav(
            pcm_samples,
            turn_wav,
            silence_after_sec=sil_sec,
        )

        start_sec = round(cursor_sec, 4)
        speech_end_sec = round(cursor_sec + speech_dur, 4)
        end_sec = round(cursor_sec + seg_dur, 4)
        cursor_sec += seg_dur

        seg_wavs.append(turn_wav)
        seg_durs.append(round(seg_dur, 4))
        seg_texts.append(raw_txt)
        turn_records.append(
            {
                "id": turn_id,
                "speaker": speaker,
                "role": turn["role"],
                "text": raw_txt,
                "file": str(turn_wav.name),
                "start_sec": start_sec,
                "speech_end_sec": speech_end_sec,
                "end_sec": end_sec,
                "speech_duration_sec": round(speech_dur, 4),
                "silence_after_sec": round(sil_sec, 4),
                "duration_sec": round(seg_dur, 4),
            }
        )
        if turn_id == 1 or turn_id % 10 == 0 or is_last:
            log_bkk(
                f"🔊 [ElevenLabs {turn_id}/{len(turns)}] speaker={speaker} | "
                f"speech={speech_dur:.2f}s + sil={sil_sec:.2f}s -> {seg_dur:.2f}s"
            )

    master_wav = out_dir / "master_audio.wav"
    try:
        smc.concat_wav_files(seg_wavs, master_wav, list_file=turns_dir / "_concat_elevenlabs.txt")
    except FileNotFoundError:
        _concat_pcm_wavs_fallback(seg_wavs, master_wav)
    episode_voice_master = out_dir / "episode_voice_master.wav"
    if master_wav.resolve() != episode_voice_master.resolve():
        shutil.copyfile(master_wav, episode_voice_master)

    total_dur = round(cursor_sec, 4)
    ts_payload = {
        "generated_at": bkk_now_str(),
        "model_id": cfg_env["model_id"],
        "sample_rate": SAMPLE_RATE,
        "turn_silence_sec": float(turn_silence_sec),
        "total_turns": len(turn_records),
        "total_duration_sec": total_dur,
        "master_audio": str(master_wav.name),
        "turns": turn_records,
    }
    ts_path = out_dir / "elevenlabs_timestamps.json"
    ts_path.write_text(json.dumps(ts_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    log_bkk(
        f"✅ [ElevenLabs Complete] {master_wav.name} | {len(turn_records)} เทิร์น | "
        f"ยาวรวม {total_dur:.2f}s ({total_dur / 60.0:.2f} นาที)"
    )
    return {
        "master_wav": master_wav,
        "episode_voice_master_wav": episode_voice_master,
        "seg_wavs": seg_wavs,
        "seg_durs": seg_durs,
        "seg_texts": seg_texts,
        "turns": turn_records,
        "timestamps_path": ts_path,
        "total_duration_sec": total_dur,
        "voice_label": f"ElevenLabs Dual-Speaker (Ajarn + Phipan, {cfg_env['model_id']})",
    }


def _build_cli_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="ElevenLabs Dual-Speaker TTS (แม่/Intro=Ajarn, ลูก=Phipan)")
    p.add_argument("--script", required=True, help="Path to dialogue script (.docx, .txt, .md)")
    p.add_argument("--out-dir", default="_hf_project/audio", help="Directory to export master_audio.wav & timestamps")
    p.add_argument("--turn-silence", type=float, default=0.60, help="Turn silence duration in seconds (default: 0.60)")
    p.add_argument("--max-chars", type=int, default=480, help="Maximum characters per TTS turn chunk")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _build_cli_parser().parse_args(argv)
    import tripitaka_audiobook_engine as _eng

    script_path = Path(args.script).expanduser().resolve()
    if not script_path.exists():
        raise FileNotFoundError(f"ไม่พบไฟล์บทพูด: {script_path}")
    raw_text = _eng.extract_book_text(script_path)
    synthesize_dual_speaker_audiobook(
        raw_text,
        Path(args.out_dir).expanduser().resolve(),
        turn_silence_sec=float(args.turn_silence),
        max_chars=int(args.max_chars),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
