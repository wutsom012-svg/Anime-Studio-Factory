# -*- coding: utf-8 -*-
# Anime-Studio-Factory V9.8-B — DHARMA_60S_PURE Epic Cinema Engine
# - Visual: High-Budget Theatrical Documentary / Epic Film Photography (NOT 2D Anime, NOT flat stock photo, NO Chinese roofs)
# - Images: 12 Shots (2 shots/scene) via Thread-Safe Cloudflare 6-Account Pool + HF_TOKEN + Pollinations Fallback
# - Voice:  Per-Scene Gemini AI TTS (3.8-flash-lite-tts -> 3.8-flash-tts -> 2.5-flash-preview-tts across all 8 keys) -> Exact Scene Boundaries!
# - Subs:   Exact spoken Thai phrases synced via gemini_stt_sync.py + RMS Audio-Valley Fallback (pythainlp word-safe 2 lines)
# - BGM:    assets/bgm/dharma/*.mp3 -> fallback Warm Lowpass Ambient Pad (950Hz)
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
import io
import json
import os
import random
import re
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import requests
from PIL import Image

if "__file__" in globals():
    REPO_ROOT = Path(__file__).resolve().parent.parent
elif Path("/content/Anime-Studio-Factory").exists():
    REPO_ROOT = Path("/content/Anime-Studio-Factory").resolve()
else:
    REPO_ROOT = Path.cwd().resolve()

SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import dharma_hybrid_engine as core

HF_PROJECT_DIR = REPO_ROOT / "_hf_project"
EP01_VERIFIED_PATH = REPO_ROOT / "episodes" / "dharma_pure_ep01.json"
PROMPT1_MD_PATH = REPO_ROOT / "prompts" / "dharma_60s_pure_prompt.md"

# สไตล์ภาพ: ภาพยนตร์สารคดีฟอร์มยักษ์ แสงเงาอลังการ (Teal & Gold Chiaroscuro, 35mm Anamorphic)
# ไม่ใช่ 2D การ์ตูน (เก็บ 2D ไว้เฉพาะ WALK_TON_FRIEND) และไม่ใช่ภาพ Stock Photo แบนๆ จืดๆ
EPIC_CINEMA_DHARMA_STYLE = (
    "cinematic historical documentary film still shot on 35mm anamorphic lens, tranquil ancient Indian forest and sandstone stupa atmosphere at twilight, "
    "serene sacred Bodhi tree grove, warm glowing clay earthen oil lamp light, soft misty deep teal evening sky with gentle amber highlights, "
    "floating golden dust motes, shallow depth of field, rich atmospheric color grading, peaceful minimalist nature composition, vertical 9:16"
)

_CF_DEAD_LOCK = threading.Lock()
_CF_DEAD_INDICES: set = set()


def _get_gemini_keys() -> List[str]:
    raw = os.environ.get("GEMINI_API_KEYS", "") or os.environ.get("GEMINI_API_KEY", "")
    keys = [k.strip() for k in re.split(r"[\s,;]+", raw) if k.strip() and not k.strip().endswith("NOXA")]
    keys = list(dict.fromkeys(keys))
    random.shuffle(keys)
    return keys


def _strip_production_tags(text: str) -> str:
    s = re.sub(r"\[(?:พระสูตรโดยตรง|สรุปความจากพระสูตร|ประยุกต์ปัจจุบัน)\]", "", str(text or ""))
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _normalize_dharma_tts_text(text: str) -> str:
    s = _strip_production_tags(text)
    try:
        from thai_tts_normalizer import normalize_for_tts
        s = normalize_for_tts(s, mode="DHARMA")
    except Exception:
        pass
    fixes = {
        "อัมพลัฏฐิกราหุโลวาทสูตร": "อัม-พะ-ลัด-ถิ-กะ-รา-หุ-โล-วา-ทะ-สูด",
        "จูฬราหุโลวาทสูตร": "จู-ละ-รา-หุ-โล-วา-ทะ-สูด",
        "มูลปริยายสูตร": "มู-ละ-ปะ-ริ-ยา-ยะ-สูด",
        "สัพพาสวสังวรสูตร": "สับ-พา-สะ-วะ-สัง-วอน-สูด",
        "ธรรมทายาทสูตร": "ทำ-มะ-ทา-ยาด-สูด",
        "เนวสัญญานาสัญญายตนะ": "เน-วะ-สัน-ยา-นา-สัน-ยา-ยะ-ตะ-นะ",
        "เนวสัญญานาสัญญายตนสูตร": "เน-วะ-สัน-ยา-นา-สัน-ยา-ยะ-ตะ-นะ",
        "อากิญจัญญายตนะ": "อา-กิน-จัน-ยา-ยะ-ตะ-นะ",
        "วิญญาณัญจายตนะ": "วิน-ยา-นัน-จา-ยะ-ตะ-นะ",
        "อากาสานัญจายตนะ": "อา-กา-สา-นัน-จา-ยะ-ตะ-นะ",
        "อเนกสัญญายตนะ": "อะ-เน-กะ-สัน-ยา-ยะ-ตะ-นะ",
        "อากาสานัญจายตนพรหม": "อา-กา-สา-นัน-จา-ยะ-ตะ-นะ-พรม",
        "วิญญาณัญจายตนพรหม": "วิน-ยา-นัน-จา-ยะ-ตะ-นะ-พรม",
        "อากิญจัญญายตนพรหม": "อา-กิน-จัน-ยา-ยะ-ตะ-นะ-พรม",
        "เนวสัญญานาสัญญายตนพรหม": "เน-วะ-สัน-ยา-นา-สัน-ยา-ยะ-ตะ-นะ-พรม",
        "อาภัสสรพรหม": "อา-พัด-สะ-ระ-พรม",
        "สุภกิณหพรหม": "สุ-พะ-กิน-หะ-พรม",
        "เวหัปผลพรหม": "เว-หับ-ปะ-ผะ-ละ-พรม",
        "อสัญญีสัตว์": "อะ-สัน-ยี-สัด",
        "ปชาบดี": "ปะ-ชา-บอ-ดี",
        "พรหมโลก": "พรม-มะ-โลก",
        "อภิภู": "อะ-พิ-พู",
        "อรูปพรหม": "อะ-รู-ปะ-พรม",
        "สักกายะ": "สัก-กา-ยะ",
        "ธรรมารมณ์": "ทำ-มา-รม",
        "วัฏสงสาร": "วัด-ตะ-สง-สาน",
        "อุกกัฏฐา": "อุก-กัด-ถา",
        "สุภควัน": "สุ-พะ-คะ-วัน",
        "ปุถุชน": "ปุ-ถุ-ชน",
        "เบา ๆ": "เบา เบา",
        "เบาๆ": "เบา เบา",
    }
    for k, v in fixes.items():
        s = s.replace(k, v)
    return re.sub(r"\s+", " ", s).strip()


def _parse_json_obj(raw: str) -> Dict[str, Any]:
    s = str(raw or "").strip()
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", s, flags=re.IGNORECASE)
    if m:
        s = m.group(1).strip()
    i0, i1 = s.find("{"), s.rfind("}")
    cands = [s] + ([s[i0 : i1 + 1]] if (i0 != -1 and i1 > i0) else [])
    for c in cands:
        for att in (c, re.sub(r",\s*([}\]])", r"\1", c)):
            try:
                obj = json.loads(att)
                if isinstance(obj, dict):
                    return obj
            except Exception:
                continue
    raise ValueError("ไม่สามารถแปลง JSON สคริปต์ DHARMA_60S_PURE ได้")


def _generate_script_with_prompt1(topic: str) -> Dict[str, Any]:
    keys = _get_gemini_keys()
    if not keys:
        raise RuntimeError("ไม่พบ GEMINI_API_KEYS สำหรับคิดสคริปต์ DHARMA_60S_PURE")

    rules = PROMPT1_MD_PATH.read_text(encoding="utf-8") if PROMPT1_MD_PATH.exists() else ""
    user_prompt = (
        f"{rules}\n\n"
        f"โจทย์คลิปธรรมะ 60 วินาทีตอนนี้: {topic}\n\n"
        "ตอบกลับเป็น JSON OBJECT เดียวตามโครงสร้างนี้เท่านั้น (6 ซีน, ซีนละ 2 ช็อตในฟิลด์ shots รวม 12 ภาพสไตล์ภาพยนตร์สารคดีฟอร์มยักษ์แสงทอง-ครามอลังการ ห้าม 2D การ์ตูน ห้าม Stock Photo จืดๆ ห้ามวัดจีน ห้ามตัวละครต้น/เพื่อน):\n"
        "{\n"
        '  "episode_id": "DHARMA60_AUTO",\n'
        '  "title": "ชื่อคลิปภาษาไทยที่อบอุ่นชัดเจน",\n'
        '  "principle": "ชื่อหลักธรรมแกนกลางและคำอธิบายสั้นๆ",\n'
        '  "sutta_ref": "ชื่อพระสูตรและรหัส (หากไม่แน่ใจให้ระบุว่า ยังไม่ยืนยัน)",\n'
        '  "audit_status": "HOLD — ร่างสคริปต์สำหรับตรวจทาน",\n'
        '  "scenes": [\n'
        "    {\n"
        '      "id": 1,\n'
        '      "time_range": "0-10s",\n'
        '      "layer": "[ประยุกต์ปัจจุบัน]",\n'
        '      "motion": "zoom_in | pan_left | zoom_out | pan_right | fade_out",\n'
        '      "narration": "บทบรรยายภาษาไทยร่วมสมัย อบอุ่น สงบ (ห้ามมีแท็ก [..] ปน)",\n'
        '      "shots": [\n'
        '        "English epic cinematic documentary film still shot 1 (dramatic golden moonlight/candlelight, ancient Thai/Indian Buddhist atmosphere, NO 2D cartoon, NO Chinese roof, no text)",\n'
        '        "English epic cinematic documentary film still shot 2 (different dramatic camera angle, no text)"\n'
        '      ]\n'
        "    }\n"
        "  ]\n"
        "}\n"
    )
    for mdl in ("gemini-4-helium", "gemini-3.8-flash", "gemini-4-hydrogen", "gemini-2.5-flash", "gemini-3.1-flash-lite"):
        for k_i, key in enumerate(keys[:6], start=1):
            try:
                print(f"🪷 [DHARMA_60S_PURE] กำลังเขียนสคริปต์ตาม Prompt 1 ด้วย {mdl} (Free#{k_i})...", flush=True)
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={key}",
                    json={
                        "contents": [{"parts": [{"text": user_prompt}]}],
                        "generationConfig": {"temperature": 0.45, "responseMimeType": "application/json"},
                    },
                    timeout=45,
                )
                if r.status_code == 404:
                    break
                if r.status_code != 200:
                    continue
                import shared_media_core as _smc
                txt, _ = _smc.extract_gemini_text(r.json())
                data = _parse_json_obj(txt)
                if isinstance(data.get("scenes"), list) and len(data["scenes"]) >= 4:
                    return data
            except Exception:
                continue
    raise RuntimeError("ไม่สามารถสร้างสคริปต์ DHARMA_60S_PURE ได้")


def _probe_duration(p: Path) -> float:
    try:
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(p)],
            text=True,
            timeout=10,
        ).strip()
        return max(1.0, float(out))
    except Exception:
        return 8.0


def _write_raw_audio_to_wav(raw_bytes: bytes, mime: str, out_wav: Path) -> None:
    if "wav" in mime.lower() or raw_bytes[:4] == b"RIFF":
        out_wav.write_bytes(raw_bytes)
        return
    rate_m = re.search(r"rate=(\d+)", mime)
    sr = int(rate_m.group(1)) if rate_m else 24000
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(raw_bytes)


_TTS_COOLDOWN_UNTIL: Dict[str, float] = {}


def _try_gemini_tts_chunk(text_th: str, voice_name: str, keys: List[str], out_wav: Path, style_hint: str) -> bool:
    now_t = time.time()
    ready_keys = [k for k in keys if _TTS_COOLDOWN_UNTIL.get(k, 0.0) <= now_t]
    cool_keys = [k for k in keys if _TTS_COOLDOWN_UNTIL.get(k, 0.0) > now_t]
    ordered_keys = ready_keys + cool_keys

    for mdl in ("gemini-3.8-flash-lite-tts", "gemini-3.8-flash-tts", "gemini-2.5-flash-preview-tts"):
        for k_i, key in enumerate(ordered_keys, start=1):
            k_tag = f"...{key[-4:]}" if len(key) >= 4 else f"#{k_i}"
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={key}",
                    json={
                        "contents": [{"parts": [{"text": text_th}]}],
                        "generationConfig": {
                            "temperature": 0.15,
                            "responseModalities": ["AUDIO"],
                            "speechConfig": {
                                "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice_name}}
                            },
                        },
                    },
                    timeout=32,
                )
                if r.status_code == 404:
                    break
                if r.status_code == 429:
                    _TTS_COOLDOWN_UNTIL[key] = time.time() + 45.0
                    print(f"  ⏳ [REST {mdl} {k_tag}] HTTP 429 -> พักคีย์นี้ 45 วิ แล้วสลับคีย์ถัดไปทันที", flush=True)
                    continue
                if r.status_code != 200:
                    if k_i <= 2:
                        print(f"  ⚠️ [REST {mdl} {k_tag}] HTTP {r.status_code}: {r.text[:75]}", flush=True)
                    continue
                parts = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
                for pt in parts:
                    inl = pt.get("inlineData") or pt.get("inline_data") or {}
                    if inl.get("data"):
                        b = base64.b64decode(inl["data"])
                        if len(b) > 8000:
                            mime = str(inl.get("mimeType") or inl.get("mime_type") or "audio/L16;rate=24000")
                            _write_raw_audio_to_wav(b, mime, out_wav)
                            print(f"  ✅ [Gemini REST TTS] {mdl} ({voice_name} | Key {k_tag} | try {k_i}/{len(ordered_keys)}) สำเร็จ!", flush=True)
                            return True
            except Exception as ex:
                if k_i <= 2:
                    print(f"  ⚠️ [REST {mdl} {k_tag}] {re.sub(r'key=[A-Za-z0-9._-]+', 'key=***', str(ex))[:65]}", flush=True)
                continue

    try:
        from google import genai
        from google.genai import types
        for mdl in ("gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts", "gemini-2.5-flash-preview-tts"):
            for k_i, key in enumerate(ordered_keys[:4], start=1):
                try:
                    client = genai.Client(api_key=key, http_options={"api_version": "v1beta"})
                    part_obj = types.Part(text=text_th)
                    if "3.8" in mdl:
                        try:
                            part_obj = types.Part(
                                text=text_th,
                                speech_metadata=types.SpeechMetadata(speaker="narrator", style=style_hint),
                            )
                        except Exception:
                            part_obj = types.Part(text=text_th)
                    resp = client.models.generate_content(
                        model=mdl,
                        contents=types.Content(parts=[part_obj]),
                        config=types.GenerateContentConfig(
                            temperature=0.15,
                            response_modalities=["AUDIO"],
                            speech_config=types.SpeechConfig(
                                voice_config=types.VoiceConfig(
                                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice_name)
                                )
                            ),
                        ),
                    )
                    for pt in (resp.candidates[0].content.parts or []):
                        if pt.inline_data and pt.inline_data.data:
                            raw = pt.inline_data.data
                            b = base64.b64decode(raw) if isinstance(raw, str) else bytes(raw)
                            if len(b) > 8000:
                                mime = str(getattr(pt.inline_data, "mime_type", "") or "audio/L16;rate=24000")
                                _write_raw_audio_to_wav(b, mime, out_wav)
                                print(f"  ✅ [Gemini SDK TTS] {mdl} ({voice_name} | Key ...{key[-4:]}) สำเร็จ!", flush=True)
                                return True
                except Exception as ex:
                    if "404" in str(ex) or "NOT_FOUND" in str(ex):
                        break
                    continue
    except Exception:
        pass
    return False

def _generate_per_scene_synced_voices(
    scene_texts: List[str],
    audio_dir: Path,
    voice_name: str = "Charon",
    speed: float = 0.97,
) -> Tuple[List[Path], Path, str]:
    audio_dir.mkdir(parents=True, exist_ok=True)
    keys = _get_gemini_keys()
    is_female = voice_name.lower() in ("aoede", "kore", "leda", "zephyr")
    style_hint = (
        "Warm, calm, deeply serene Thai female storyteller speaking gently and naturally like a peaceful Buddhist documentary"
        if is_female
        else "Warm, calm, grounded Thai male storyteller speaking sincerely and smoothly like a refined documentary narrator, natural Thai pacing"
    )
    edge_voice = "th-TH-AcharaNeural" if is_female else "th-TH-NiwatNeural"
    edge_rate = "-4%" if is_female else "-3%"
    edge_pitch = "-2Hz"

    seg_mp3s: List[Path] = []
    gemini_hits = 0

    for idx, raw_t in enumerate(scene_texts, start=1):
        tts_txt = _normalize_dharma_tts_text(raw_t)
        raw_wav = audio_dir / f"_raw_s{idx:02d}.wav"
        out_mp3 = audio_dir / f"s{idx:02d}.wav"

        print(f"🎙️ [ซีน {idx}/{len(scene_texts)}] สร้างเสียงพากย์ ({voice_name}): {tts_txt[:42]}...", flush=True)
        rot_keys = keys[(idx - 1) % len(keys) :] + keys[: (idx - 1) % len(keys)] if keys else []
        ok_gem = _try_gemini_tts_chunk(tts_txt, voice_name, rot_keys, raw_wav, style_hint) if rot_keys else False

        if ok_gem and raw_wav.exists():
            gemini_hits += 1
            af = (
                "silenceremove=start_periods=1:start_duration=0.02:start_threshold=-46dB:start_silence=0.04,"
                "areverse,silenceremove=start_periods=1:start_duration=0.04:start_threshold=-46dB:start_silence=0.14,areverse,"
                f"atempo={speed:.2f},highpass=f=80,afade=t=in:st=0:d=0.015,"
                f"apad=pad_dur={1.00 if idx == len(scene_texts) else 0.45:.2f},loudnorm=I=-15:TP=-1.5:LRA=11"
            )
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-i", str(raw_wav), "-af", af, "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le", str(out_mp3)],
                check=True,
            )
            raw_wav.unlink(missing_ok=True)
        else:
            print(f"  ⚠️ ซีน {idx} Gemini TTS ไม่ว่างทุกคีย์ -> ใช้ Edge Fallback ({edge_voice})", flush=True)
            edge_raw = audio_dir / f"_edge_s{idx:02d}.mp3"
            subprocess.run(
                [sys.executable, "-m", "edge_tts", "--voice", edge_voice, f"--rate={edge_rate}", f"--pitch={edge_pitch}", "--text", tts_txt, "--write-media", str(edge_raw)],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45,
            )
            af_e = f"highpass=f=80,afade=t=in:st=0:d=0.015,apad=pad_dur={1.00 if idx == len(scene_texts) else 0.45:.2f},loudnorm=I=-15:TP=-1.5:LRA=11"
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-i", str(edge_raw), "-af", af_e, "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le", str(out_mp3)],
                check=True,
            )
            edge_raw.unlink(missing_ok=True)
        seg_mp3s.append(out_mp3)
        if idx < len(scene_texts):
            time.sleep(0.8)

    master_mp3 = audio_dir / "episode_voice_master.wav"
    lst = audio_dir / "_concat_master.txt"
    lst.write_text("\n".join(f"file '{p.resolve()}'" for p in seg_mp3s), encoding="utf-8")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le", str(master_mp3)],
        check=True,
    )
    engine_lbl = f"Gemini AI ({voice_name} {gemini_hits}/{len(scene_texts)} ซีน)" if gemini_hits > 0 else f"Edge ({edge_voice})"
    print(f"🎯 [V9.8-B Voice Ready] {engine_lbl} | ความยาวรวม {_probe_duration(master_mp3):.2f}s (ขอบซีนตรงเสียง 100%!)", flush=True)
    return seg_mp3s, master_mp3, engine_lbl


_DHARMA_COMPOUND_WORDS = [
    "พระผู้มีพระภาค", "มูลปริยายสูตร", "สัพพาสวสังวรสูตร", "ธรรมทายาทสูตร",
    "เนวสัญญานาสัญญายตนะ", "อากิญจัญญายตนะ", "วิญญาณัญจายตนะ", "อากาสานัญจายตนะ",
    "พระอริยะ", "พระอรหันต์", "ภิกษุทั้งหลาย", "ธาตุดิน", "ธาตุน้ำ", "ธาตุไฟ", "ธาตุลม",
    "สำคัญมั่นหมาย", "สิ่งทั้งปวง", "ธรรมทั้งปวง", "ความเป็นจริง", "ความไม่รู้แจ้ง",
    "ไม่ได้สดับ", "ไม่เคยสดับ", "ไม่ได้กำหนดรู้", "ไม่กำหนดรู้", "ในทำนองเดียวกัน",
    "โคนไม้พญารัง", "เมืองอุกกัฏฐา", "ป่าสุภควัน", "เพื่อแสดงธรรม", "เหล่าภิกษุ",
    "ยึดมั่นถือมั่น", "ตัวเราของเรา", "ตามความจริง", "สิ่งรอบตัว", "ความยึดติด", "พระพุทธองค์",
    "สภาพแวดล้อม", "ความเข้าใจ", "ความรู้สึก", "อย่างแท้จริง", "รากเหง้า", "รากฐาน", "สัตบุรุษ",
]

_NO_DANGLING_END_WORDS = {
    "โปรด", "เชิญ", "และ", "แต่", "ว่า", "ใน", "โดย", "เพื่อ", "ที่", "ของ", "กับ", "แก่",
    "แห่ง", "อัน", "เป็น", "ย่อม", "ครั้น", "แม้", "ก็", "จึง", "เพราะ", "การ", "ความ",
    "ผู้", "ตาม", "ยัง", "จะ", "ได้", "ไม่", "มิ", "หรือ", "ซึ่ง", "เกิด", "กลับ", "เข้า",
    "อย่าง", "ทรง", "เริ่ม", "คือ", "จาก", "ถึง", "ด้วย", "ให้", "ไป", "มา", "ทว่า",
}


def _thai_spoken_weight(text: str) -> float:
    # คำนวณน้ำหนักเวลาพูดจากข้อความหลังแปลงคำอ่านบาลีจริง + บวกน้ำหนักเว้นวรรค (จังหวะหยุดหายใจของ TTS)
    norm = _normalize_dharma_tts_text(text)
    space_count = len(re.findall(r"\s+", norm.strip()))
    hyphen_count = norm.count("-")
    s = re.sub(r"[\s,.;:!?\"'()\[\]—–-]+", "", norm)
    s = re.sub(r"[ก-ฮ][\u0e31-\u0e3a]?์", "", s)
    s = re.sub(r"[\u0e47-\u0e4e]", "", s)
    w = space_count * 3.2 + hyphen_count * 0.45
    for ch in s:
        if "\u0e31" <= ch <= "\u0e3a":
            w += 0.45
        elif ch in ("า", "ี", "ื", "ู", "เ", "แ", "โ", "ใ", "ไ"):
            w += 0.70
        else:
            w += 1.0
    return max(3.0, w)


def _split_thai_tokens_safe(text: str, max_piece: int = 24) -> List[str]:
    protected = str(text or "")
    placeholders: Dict[str, str] = {}
    for idx, cw in enumerate(sorted(_DHARMA_COMPOUND_WORDS, key=len, reverse=True)):
        if cw in protected:
            key = f"§C{idx}§"
            placeholders[key] = cw
            protected = protected.replace(cw, key)

    segments = re.split(r"(§C\d+§)", protected)
    raw_toks: List[str] = []
    for seg in segments:
        if not seg:
            continue
        if seg in placeholders:
            raw_toks.append(placeholders[seg])
            continue
        try:
            from pythainlp.tokenize import word_tokenize
            raw_toks.extend(t for t in word_tokenize(seg, engine="newmm") if t)
        except Exception:
            raw_toks.extend(t for t in re.split(r"(\s+)", seg) if t)

    safe: List[str] = []
    for tk in raw_toks:
        if len(tk) <= max_piece:
            safe.append(tk)
        else:
            j = 0
            while j < len(tk):
                end = min(len(tk), j + max_piece)
                while end < len(tk) and ("\u0e30" <= tk[end] <= "\u0e3a" or "\u0e47" <= tk[end] <= "\u0e4e"):
                    end += 1
                safe.append(tk[j:end])
                j = end
    return safe


def _best_split_point(text: str, target_pos: int, max_left: int = 54) -> int:
    s = str(text or "")
    n = len(s)
    if n <= 10:
        return n
    hi_cap = min(n - 6, max_left)
    lo_cap = min(hi_cap, max(8, target_pos - max(12, int(n * 0.34))))

    spaces = [m.start() for m in re.finditer(r" ", s)]
    valid_sp = []
    for sp in spaces:
        if lo_cap <= sp <= hi_cap:
            left_part = s[:sp].strip()
            last_w = left_part.split(" ")[-1] if left_part else ""
            pen = 8 if last_w in _NO_DANGLING_END_WORDS else 0
            valid_sp.append((abs(sp - target_pos) + pen, sp))
    if valid_sp:
        valid_sp.sort(key=lambda x: x[0])
        return valid_sp[0][1]

    toks = [t for t in _split_thai_tokens_safe(s, max_piece=24) if t]
    if len(toks) >= 2:
        best_pos, best_score, acc = None, 10**9, 0
        for i in range(1, len(toks)):
            acc += len(toks[i - 1])
            if not (6 <= acc <= hi_cap):
                continue
            prev_w = toks[i - 1].strip()
            pen = 14 if prev_w in _NO_DANGLING_END_WORDS else 0
            score = abs(acc - target_pos) + pen
            if score < best_score:
                best_score, best_pos = score, acc
        if best_pos is not None:
            return best_pos
    pos = min(hi_cap, max(6, target_pos))
    while pos < n and ("\u0e30" <= s[pos] <= "\u0e3a" or "\u0e47" <= s[pos] <= "\u0e4e"):
        pos += 1
    return pos


def _split_text_for_shots(text: str, n_shots: int) -> List[str]:
    # แบ่งบทพูดของ 1 ซีนเป็น exact n_shots ท่อนสมดุล (1 ภาพ = 1 ซับ)
    clean = re.sub(r"\s+", " ", _strip_production_tags(text)).strip()
    if not clean:
        return [""] * max(1, n_shots)
    n_shots = max(1, int(n_shots))
    if n_shots == 1 or len(clean) <= 22:
        return [clean]

    parts: List[str] = []
    rem = clean
    for k in range(n_shots - 1):
        left_n = n_shots - k
        if len(rem) <= 14:
            break
        target = int(round(len(rem) / float(left_n)))
        cut_i = _best_split_point(rem, target, max_left=max(target + 14, int(len(rem) * 0.65)))
        head = rem[:cut_i].strip()
        tail = rem[cut_i:].strip()
        if not head or not tail:
            break
        parts.append(head)
        rem = tail
    if rem.strip():
        parts.append(rem.strip())
    return parts


def _build_shot_locked_timings_and_subs(
    audio_path: Path,
    narration_text: str,
    scene_start: float,
    scene_dur: float,
    n_shots: int,
) -> Tuple[List[Tuple[float, float]], List[Dict[str, Any]]]:
    # V11.3 Shot-Locked Subtitles (1 ภาพ = 1 ซับ เปลี่ยนพร้อมกันตรงจังหวะเสียงพากย์ 100%)
    n_shots = max(1, int(n_shots))
    parts = _split_text_for_shots(narration_text, n_shots)
    n_eff = len(parts)

    speak_s = 0.02
    speak_e = max(0.6, scene_dur - 0.42)
    rms_smooth = None
    try:
        pr = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(audio_path), "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
            capture_output=True, timeout=15,
        )
        if pr.returncode == 0 and len(pr.stdout) > 4000:
            y = np.frombuffer(pr.stdout, dtype=np.float32)
            hop = 320
            nf = len(y) // hop
            raw_rms = np.sqrt(np.mean(y[: nf * hop].reshape(nf, hop) ** 2, axis=1) + 1e-12)
            if len(raw_rms) >= 5:
                rms_smooth = np.convolve(raw_rms, np.ones(5, dtype=np.float32) / 5.0, mode="same")
            else:
                rms_smooth = raw_rms
            peak = float(np.percentile(raw_rms, 95)) or 0.05
            act = np.where(raw_rms > peak * 0.08)[0]
            if len(act) >= 3:
                speak_s = max(0.0, float(act[0]) * 0.02)
                speak_e = min(scene_dur - 0.05, float(act[-1]) * 0.02 + 0.14)
    except Exception:
        rms_smooth = None

    internal_cuts: List[float] = []
    if n_eff >= 2:
        active_span = max(1.0, speak_e - speak_s)
        weights = [_thai_spoken_weight(p) for p in parts]
        tot_w = sum(weights) or 1.0
        prev_cut = speak_s
        acc = 0.0
        for idx_w, w in enumerate(weights[:-1]):
            acc += w
            raw_t = speak_s + active_span * (acc / tot_w)
            best_t = raw_t
            if rms_smooth is not None and len(rms_smooth) > 30:
                min_t = max(prev_cut + 1.2, speak_s + 1.2)
                max_t = speak_e - 1.1 * (n_eff - 1 - idx_w)
                lo = max(int(min_t * 50), int((raw_t - 0.90) * 50))
                hi = min(len(rms_smooth) - 2, int(max_t * 50), int((raw_t + 0.90) * 50))
                if hi > lo:
                    window = rms_smooth[lo:hi]
                    min_idx = int(np.argmin(window))
                    med = float(np.median(rms_smooth)) or 0.01
                    if float(window[min_idx]) < med * 0.78:
                        best_t = (lo + min_idx) * 0.02
            best_t = max(prev_cut + 1.1, min(speak_e - 0.9, best_t))
            internal_cuts.append(best_t)
            prev_cut = best_t

    boundaries = [0.0] + internal_cuts + [scene_dur]
    shot_spans: List[Tuple[float, float]] = []
    subs: List[Dict[str, Any]] = []

    for i in range(n_eff):
        sh_st = round(scene_start + boundaries[i], 3)
        sh_en = round(scene_start + boundaries[i + 1], 3)
        shot_spans.append((sh_st, sh_en))
        if parts[i].strip():
            sub_en = round(sh_en, 3)
            subs.append({
                "start": sh_st,
                "end": max(round(sh_st + 0.5, 3), sub_en),
                "text": parts[i].strip(),
            })

    while len(shot_spans) < n_shots:
        last_st, last_en = shot_spans.pop()
        mid_t = round((last_st + last_en) / 2.0, 3)
        shot_spans.append((last_st, mid_t))
        shot_spans.append((mid_t, last_en))

    return shot_spans[:n_shots], subs


def _format_two_line_thai(text: str) -> str:
    # V11.3 Clean 1–2 Lines: <=22 ตัวอักษรอยู่ 1 บรรทัด | >22 ตัวอักษรแบ่ง 2 บรรทัดสมดุล ไม่ตกบรรทัดที่ 3!
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    if not s:
        return ""
    if len(s) <= 22:
        return f'<span class="sub-line">{s}</span>'
    cut_i = _best_split_point(s, len(s) // 2, max_left=max(26, int(len(s) * 0.58)))
    l1 = s[:cut_i].strip()
    l2 = s[cut_i:].strip()
    if l1 and l2:
        return f'<span class="sub-line">{l1}</span><span class="sub-line">{l2}</span>'
    return f'<span class="sub-line">{s}</span>'

def _fit_cover_rgb(im: Image.Image, target_w: int, target_h: int) -> Image.Image:
    scale = max(target_w / float(im.width), target_h / float(im.height))
    nw, nh = max(target_w, int(round(im.width * scale))), max(target_h, int(round(im.height * scale)))
    rs = im.resize((nw, nh), Image.LANCZOS)
    x0, y0 = (nw - target_w) // 2, (nh - target_h) // 2
    return rs.crop((x0, y0, x0 + target_w, y0 + target_h))


def _generate_epic_cinema_shot(prompt_en: str, out_jpg: Path, shot_global_idx: int) -> bool:
    """เจนภาพสไตล์ภาพยนตร์สารคดีฟอร์มยักษ์ (ไม่ใช่ 2D) ผ่าน CF Pool 6 บัญชีแบบ Thread-Safe แยกบัญชีไม่ชนกัน + ตัดบัญชีตายอัตโนมัติ"""
    cleaned = re.sub(
        r"\b(2d\s+anime|anime|cartoon|ghibli|shinkai|cel[- ]shading|chibi|stock photo|minimalist wooden desk)\b",
        "",
        str(prompt_en or ""),
        flags=re.IGNORECASE,
    ).strip(" ,.")
    full_prompt = f"{cleaned}, {EPIC_CINEMA_DHARMA_STYLE}"

    cf_pool = list(core.CF_POOL)
    if cf_pool:
        n_acc = len(cf_pool)
        start_idx = (shot_global_idx - 1) % n_acc
        cur_p = full_prompt[:1000]
        max_cf_tries = min(2, n_acc) if (os.environ.get('HF_TOKEN') or core.HF_TOKEN) else n_acc
        for step in range(max_cf_tries):
            acc_idx = (start_idx + step) % n_acc
            with _CF_DEAD_LOCK:
                if acc_idx in _CF_DEAD_INDICES:
                    continue
            aid, tok = cf_pool[acc_idx]
            try:
                r = requests.post(
                    f"https://api.cloudflare.com/client/v4/accounts/{aid}/ai/run/@cf/black-forest-labs/flux-1-schnell",
                    headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
                    json={"prompt": cur_p, "steps": 4},
                    timeout=35,
                )
                if r.status_code == 200:
                    ct = r.headers.get("content-type", "").lower()
                    img_bytes = None
                    if "application/json" in ct:
                        b64 = (r.json().get("result") or {}).get("image")
                        if b64:
                            img_bytes = base64.b64decode(b64)
                    elif ct.startswith("image/") or len(r.content) > 12000:
                        img_bytes = r.content
                    if img_bytes and len(img_bytes) > 8000:
                        im = _fit_cover_rgb(Image.open(io.BytesIO(img_bytes)).convert("RGB"), 1080, 1920)
                        im.save(out_jpg, format="JPEG", quality=88, optimize=True)
                        print(f"🎬 [CF Pool Acc#{acc_idx+1}/{n_acc}] ช็อต #{shot_global_idx:02d} สำเร็จ ({out_jpg.stat().st_size // 1024} KB)", flush=True)
                        return True
                elif r.status_code in (401, 403, 429):
                    with _CF_DEAD_LOCK:
                        _CF_DEAD_INDICES.add(acc_idx)
                    print(f"⚡ [CF Pool Acc#{acc_idx+1}] HTTP {r.status_code} -> มาร์กข้ามและสลับบัญชีถัดไปทันที!", flush=True)
                elif r.status_code == 400:
                    cur_p = "Tranquil ancient Indian forest clearing with sacred Bodhi tree at twilight, soft glowing clay oil lamp on stone step, calm dark water reflection, misty indigo evening sky, cinematic film still, vertical 9:16"
                    print(f"🧹 [CF Pool Acc#{acc_idx+1}] HTTP 400 -> ล้างพรอมพ์ปลอดภัยแล้วลองบัญชีถัดไป", flush=True)
            except Exception as ex:
                print(f"⚠️ [CF Pool Acc#{acc_idx+1}] ช็อต #{shot_global_idx:02d}: {str(ex)[:70]}", flush=True)

    hf_tok = str(os.environ.get("HF_TOKEN") or core.HF_TOKEN or "").strip()
    if hf_tok:
        try:
            r_hf = requests.post(
                "https://router.huggingface.co/hf-inference/models/black-forest-labs/FLUX.1-schnell",
                headers={"Authorization": f"Bearer {hf_tok}", "Content-Type": "application/json"},
                json={"inputs": full_prompt[:900], "parameters": {"num_inference_steps": 4}},
                timeout=65,
            )
            if r_hf.status_code == 200 and len(r_hf.content) > 12000 and r_hf.headers.get("content-type", "").startswith("image"):
                im = _fit_cover_rgb(Image.open(io.BytesIO(r_hf.content)).convert("RGB"), 1080, 1920)
                im.save(out_jpg, format="JPEG", quality=88, optimize=True)
                print(f"🤗 [HF FLUX Fallback] ช็อต #{shot_global_idx:02d} สำเร็จ!", flush=True)
                return True
        except Exception as ex:
            print(f"⚠️ [HF FLUX #{shot_global_idx:02d}] {str(ex)[:70]}", flush=True)

    tmp_png = out_jpg.with_suffix(".png")
    try:
        core.VISUAL_STYLE = "dharma_cinematic_realistic"
        res = core.generate_hybrid_scene_image(full_prompt, tmp_png, seed=310 + shot_global_idx * 17, mood="warm")
        if tmp_png.exists() and tmp_png.stat().st_size > 5000:
            im = _fit_cover_rgb(Image.open(tmp_png).convert("RGB"), 1080, 1920)
            im.save(out_jpg, format="JPEG", quality=88, optimize=True)
            tmp_png.unlink(missing_ok=True)
            return True
        if isinstance(res, Image.Image):
            _fit_cover_rgb(res.convert("RGB"), 1080, 1920).save(out_jpg, format="JPEG", quality=88, optimize=True)
            return True
    except Exception as ex:
        print(f"⚠️ [Fallback Image #{shot_global_idx}] {str(ex)[:90]}", flush=True)
    return False


def _synthesize_warm_pad_bgm(dur_sec: float, out_wav: Path) -> None:
    sr = 24000
    n = max(sr, int(sr * (dur_sec + 1.5)))
    t = np.linspace(0.0, n / float(sr), n, endpoint=False, dtype=np.float32)
    sig = (
        0.30 * np.sin(2 * np.pi * 73.42 * t)
        + 0.25 * np.sin(2 * np.pi * 110.00 * t)
        + 0.22 * np.sin(2 * np.pi * 146.83 * t)
        + 0.16 * np.sin(2 * np.pi * 164.81 * t)
        + 0.12 * np.sin(2 * np.pi * 220.00 * t)
    ) * (0.68 + 0.32 * np.sin(2 * np.pi * 0.09 * t)) * 0.20
    pcm = np.clip(sig * 32767.0, -32767, 32767).astype(np.int16)
    raw = out_wav.with_name("_pad_raw.wav")
    with wave.open(str(raw), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-af", "lowpass=f=950,aecho=0.8:0.88:60|120:0.30|0.18", "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(out_wav)],
        check=True,
    )
    raw.unlink(missing_ok=True)


def _build_master_audio_wav(out_dir: Path, audio_dir: Path, total_dur: float, bgm_vol: float = 0.16) -> Path:
    master_wav = out_dir / "master_audio.wav"
    voice_src = audio_dir / "episode_voice_master.wav"

    bgm_path: Optional[Path] = None
    chosen_txt = out_dir / "chosen_bgm.txt"
    cand_bgm = chosen_txt.read_text(encoding="utf-8", errors="ignore").strip() if chosen_txt.exists() else os.environ.get("CHOSEN_BGM_PATH", "").strip()
    if cand_bgm:
        bp = Path(cand_bgm)
        if not bp.is_absolute():
            bp = REPO_ROOT / bp
        if bp.exists() and bp.stat().st_size > 15000:
            bgm_path = bp

    if bgm_path is None:
        dharma_bgm_dir = REPO_ROOT / "assets" / "bgm" / "dharma"
        if dharma_bgm_dir.exists():
            mp3s = [p for p in sorted(dharma_bgm_dir.iterdir()) if p.is_file() and p.suffix.lower() in (".mp3", ".wav", ".ogg") and p.stat().st_size > 20000]
            if mp3s:
                bgm_path = random.choice(mp3s)

    if bgm_path is None:
        pad_bgm = out_dir / "_warm_pad_bgm.wav"
        _synthesize_warm_pad_bgm(max(10.0, total_dur + 1.0), pad_bgm)
        bgm_path = pad_bgm

    if voice_src.exists() and bgm_path and bgm_path.exists():
        fade_out_st = max(0.5, float(total_dur) - 2.0)
        fc = (
            f"[0:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,volume=1.08[v];"
            f"[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
            f"volume={bgm_vol:.2f},afade=t=in:st=0:d=1.5,afade=t=out:st={fade_out_st:.2f}:d=2.0[b];"
            f"[v][b]amix=inputs=2:duration=first:dropout_transition=2:normalize=0,alimiter=limit=0.95[out]"
        )
        r = subprocess.run(
            ["ffmpeg", "-y", "-i", str(voice_src), "-stream_loop", "-1", "-i", str(bgm_path),
             "-filter_complex", fc, "-map", "[out]", "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(master_wav)],
            capture_output=True, text=True,
        )
        if r.returncode == 0 and master_wav.exists() and master_wav.stat().st_size > 4000:
            print(f"🔊 [Master WAV] มิกซ์เสียงพากย์ + BGM ({bgm_path.name}, vol={bgm_vol}) -> {master_wav.name}", flush=True)
            return master_wav

    subprocess.run(
        ["ffmpeg", "-y", "-i", str(voice_src), "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(master_wav)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    return master_wav


def _log_to_dharma_sheet(script: Dict[str, Any], voice_lbl: str) -> None:
    from datetime import datetime, timedelta, timezone
    gas_url = os.environ.get("DHARMA_GAS_URL", "").strip()
    if not gas_url:
        print("⚠️ [Sheet Log] ไม่พบ DHARMA_GAS_URL ใน GitHub Secrets -> ข้ามการบันทึกชีต", flush=True)
        return

    ep_code = str(script.get("episode_id") or "").strip()
    if not ep_code or ep_code.upper() in ("DHARMA60_AUTO", "DHARMA60_EP"):
        ep_code = "PURE-" + datetime.now(timezone(timedelta(hours=7))).strftime("%m%d-%H%M")
        script["episode_id"] = ep_code

    try:
        spoken = "\n".join(_strip_production_tags(sc.get("narration", "")) for sc in (script.get("scenes") or []))
        title_s = str(script.get("title") or ep_code).strip()
        payload = {
            "action": "log_dharma_episode",
            "episode_code": ep_code,
            "status": "ผลิตแล้ว" if "SCRIPT_ONLY" not in voice_lbl else "รอผู้รู้รีเช็ก",
            "story_mode": str(script.get("story_mode") or "DHARMA_60S_PURE"),
            "idea": title_s,
            "title": title_s,
            "sutta_ref": str(script.get("sutta_ref") or ""),
            "dharma_principle": str(script.get("principle") or ""),
            "continuity_summary": title_s,
            "spoken_script": spoken,
            "voices_cast": voice_lbl,
            "review_status": "ผ่าน ✅" if "PASS" in str(script.get("audit_status", "")) else "รอตรวจ",
            "script_json": json.dumps(script, ensure_ascii=False)[:40000],
        }
        r = requests.post(gas_url, json=payload, timeout=30)
        body_preview = (r.text or "").replace("\n", " ")[:260]
        print(f"📊 [Sheet Log] ตอน {ep_code} -> HTTP {r.status_code} | GAS={body_preview}", flush=True)
        if r.status_code == 200:
            try:
                j = r.json()
                if j.get("ok"):
                    print(f"✅ [Sheet Log OK] บันทึกลงแท็บ {j.get('sheet', 'คิวผลิตจริง')} แถวที่ {j.get('row', '?')} ({j.get('mode', 'saved')})!", flush=True)
                else:
                    print(f"❌ [Sheet Log Error] GAS ตีกลับ: {j.get('error', body_preview)}", flush=True)
            except Exception:
                pass
    except Exception as ex:
        print(f"⚠️ [Sheet Log] ยิงเข้า GAS ไม่สำเร็จ: {str(ex)[:140]}", flush=True)


def build_pure_dharma_bundle(script: Dict[str, Any], out_dir: Path) -> Path:
    try:
        from beat_analyzer import pick_and_lock_episode_bgm
    except Exception:
        pick_and_lock_episode_bgm = None

    out_dir.mkdir(parents=True, exist_ok=True)
    audio_dir = out_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    print(f"🔑 [DHARMA_60S_PURE V9.8-B Epic Cinema] Cloudflare Pool: {len(core.CF_POOL)} บัญชี | HF Fallback: {'พร้อม' if core.HF_TOKEN else 'ไม่มี'}", flush=True)

    scenes = script.get("scenes") or []
    texts = [_strip_production_tags(sc.get("narration", "")) for sc in scenes]
    voice_name = str(os.environ.get("DHARMA_VOICE_NAME") or script.get("voice_preset") or "").strip()
    if not voice_name:
        try:
            from dharma_drive_sync import fetch_sheet_control_settings as _get_scfg
            _v_ov = str(_get_scfg().get("voice_override") or "").strip()
            if _v_ov and _v_ov.upper() not in ("AUTO", "DEFAULT", "NONE"):
                voice_name = _v_ov
        except Exception:
            pass
    voice_name = voice_name or "Charon"

    seg_mp3s, master_mp3, voice_lbl = _generate_per_scene_synced_voices(texts, audio_dir, voice_name=voice_name, speed=0.97)

    shot_jobs: List[Tuple[int, int, int, str, str]] = []
    motions_cycle = ["zoom_in", "pan_left", "zoom_out", "pan_right"]
    g_idx = 0
    for sc_i, sc in enumerate(scenes, start=1):
        raw_shots = sc.get("shots")
        if isinstance(raw_shots, list) and len([x for x in raw_shots if str(x).strip()]) >= 1:
            max_sh = max(2, min(4, int(os.environ.get('MAX_SHOTS_PER_SCENE') or 4)))
            prompts = [str(x).strip() for x in raw_shots if str(x).strip()][:max_sh]
        else:
            base_p = str(sc.get("bg_prompt") or "serene golden Buddhist temple pavilion at twilight").strip()
            prompts = [
                f"Epic wide cinematic establishing view of {base_p}",
                f"Atmospheric dramatic close-up detail of {base_p}, glowing golden candlelight and mist",
            ]
        for sub_i, pr in enumerate(prompts, start=1):
            g_idx += 1
            mo = str(sc.get("motion") or motions_cycle[(g_idx - 1) % 4]).strip().lower()
            if sub_i >= 2:
                mo = motions_cycle[(g_idx - 1) % 4]
            shot_jobs.append((g_idx, sc_i, sub_i, pr, mo))

    shot_ok: Dict[int, bool] = {}
    print(f"⚡ [V9.8-B Parallel CF Pool] กำลังเจน {len(shot_jobs)} ภาพสไตล์สารคดีฟอร์มยักษ์ (6 เธรดแยกบัญชีไม่ชนกัน)...", flush=True)
    with ThreadPoolExecutor(max_workers=min(6, max(1, len(shot_jobs)))) as pool:
        futs = {
            pool.submit(_generate_epic_cinema_shot, pr, out_dir / f"shot_{gi:02d}.jpg", gi): gi
            for (gi, _, _, pr, _) in shot_jobs
        }
        for fut in as_completed(futs):
            gi = futs[fut]
            try:
                shot_ok[gi] = bool(fut.result())
            except Exception:
                shot_ok[gi] = False

    timings: List[Dict[str, Any]] = []
    shot_html_blocks: List[str] = []
    sub_html_blocks: List[str] = []
    t_cur = 0.0
    ok_img_count = 0

    for sc_i, (sc, ap) in enumerate(zip(scenes, seg_mp3s), start=1):
        dur = _probe_duration(ap) if ap.exists() else max(6.0, len(texts[sc_i - 1]) / 10.5)
        st_sc = round(t_cur, 3)
        en_sc = round(t_cur + dur, 3)
        timings.append({"id": sc_i, "start": st_sc, "end": en_sc, "dur": round(dur, 3), "audio": f"audio/s{sc_i:02d}.wav"})

        sc_shots = [j for j in shot_jobs if j[1] == sc_i]
        n_sh = len(sc_shots)
        shot_spans, sc_subs = _build_shot_locked_timings_and_subs(ap, texts[sc_i - 1], st_sc, dur, n_sh)

        for (gi, _, _, _, mo), (sh_st, sh_en) in zip(sc_shots, shot_spans):
            img_file = out_dir / f"shot_{gi:02d}.jpg"
            if shot_ok.get(gi, False) and img_file.exists():
                ok_img_count += 1
                bg_css = f"background-image:url('data:image/jpeg;base64,{base64.b64encode(img_file.read_bytes()).decode('ascii')}');"
            else:
                bg_css = "background:radial-gradient(circle at 50% 35%, #24304c 0%, #0a0e1a 100%);"

            shot_html_blocks.append(
                f'<section class="pure-shot" id="sh-{gi}" data-start="{sh_st}" data-end="{sh_en}" data-motion="{mo}">\n'
                f'  <div class="kb-bg" style="{bg_css}"></div>\n'
                f'</section>'
            )

        for sub_idx, sb in enumerate(sc_subs, start=1):
            formatted = _format_two_line_thai(sb["text"])
            sb_st, sb_en = sb["start"], sb["end"]
            sub_html_blocks.append(
                f'<div class="sub-cue" id="sub-{sc_i}-{sub_idx}" data-start="{sb_st}" data-end="{sb_en}">'
                f'<div class="sub-text">{formatted}</div></div>'
            )

        t_cur += dur

    print(f"✅ [V9.8-B Epic Cinema] เจนภาพสำเร็จ {ok_img_count}/{len(shot_jobs)} ช็อต | ซับตรงปาก {len(sub_html_blocks)} ท่อน!", flush=True)

    total_dur = round(t_cur, 3)
    title_txt = str(script.get("title") or "ธรรมะ 60 วินาที")

    html_doc = f"""<!doctype html>
<html lang="th">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=1080,height=1920,initial-scale=1" />
<title>{title_txt}</title>
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link href="https://fonts.googleapis.com/css2?family=Kanit:wght@600;700&family=Noto+Sans+Thai:wght@600;700&display=swap" rel="stylesheet" />
<script src="https://cdnjs.cloudflare.com/ajax/libs/gsap/3.12.5/gsap.min.js"></script>
<style>
  * {{ box-sizing:border-box; margin:0; padding:0; }}
  html, body {{ width:1080px; height:1920px; overflow:hidden; background:#090b12; font-family:'Kanit','Noto Sans Thai',sans-serif; }}
  .pure-shot {{ position:fixed; inset:0; width:1080px; height:1920px; opacity:0; visibility:hidden; }}
  .kb-bg {{ position:absolute; inset:-6%; width:112%; height:112%; background-size:cover; background-position:center; will-change:transform; }}
  #cinematic-vignette {{ position:fixed; inset:0; background:radial-gradient(ellipse at 50% 42%, rgba(0,0,0,0) 48%, rgba(8,10,18,0.45) 100%), linear-gradient(180deg, rgba(8,10,18,0.28) 0%, rgba(8,10,18,0) 24%, rgba(8,10,18,0.08) 64%, rgba(8,10,18,0.82) 100%); pointer-events:none; z-index:30; }}
  #golden-motes {{ position:fixed; inset:0; width:1080px; height:1920px; pointer-events:none; z-index:45; }}
  #sub-stage {{ position:fixed; left:150px; right:150px; bottom:480px; height:220px; display:flex; align-items:flex-end; justify-content:center; text-align:center; z-index:75; pointer-events:none; }}
  .sub-cue {{ position:absolute; left:0; right:0; bottom:0; opacity:0; visibility:hidden; }}
  .sub-text {{
      display:inline-flex; flex-direction:column; align-items:center; gap:6px; max-width:780px;
      font-size:44px; font-weight:700; line-height:1.36; color:#fffdf7; letter-spacing:0.3px;
      padding:0 12px;
      background:transparent; backdrop-filter:none; -webkit-backdrop-filter:none;
      paint-order:stroke fill;
      -webkit-text-stroke:7px rgba(8,10,16,0.96);
      text-shadow:0 3px 10px rgba(0,0,0,0.96), 0 6px 26px rgba(0,0,0,0.88);
    }}
    .sub-line {{ display:block; white-space:nowrap; }}
</style>
</head>
<body>
  <div id="ep_stage" data-composition-id="ep_stage" data-start="0" data-duration="{total_dur}" style="position:fixed;inset:0;width:1080px;height:1920px;overflow:hidden;">
    {"".join(shot_html_blocks)}
    <div id="cinematic-vignette"></div>
    <svg id="golden-motes" viewBox="0 0 1080 1920" preserveAspectRatio="none"></svg>
    <div id="sub-stage">
      {"".join(sub_html_blocks)}
    </div>
  </div>
  <script>
    (function () {{
      var shots = Array.from(document.querySelectorAll(".pure-shot"));
      var subs = Array.from(document.querySelectorAll(".sub-cue"));
      subs.forEach(function (sb) {{
        var box = sb.querySelector(".sub-text");
        if (!box) return;
        var lines = Array.from(box.querySelectorAll(".sub-line"));
        var fs = 44;
        var maxW = 740;
        while (fs > 28) {{
          var overflow = lines.some(function (ln) {{ return ln.scrollWidth > maxW; }});
          if (!overflow) break;
          fs -= 2;
          box.style.fontSize = fs + "px";
        }}
      }});
      var totalDur = {total_dur};
      var svg = document.getElementById("golden-motes");
      var ns = "http://www.w3.org/2000/svg";
      var motes = [];
      function rnd(s) {{ var x = Math.sin(s * 12.9898 + 78.233) * 43758.5453; return x - Math.floor(x); }}
      for (var i = 0; i < 28; i++) {{
        var c = document.createElementNS(ns, "circle");
        c.setAttribute("r", (2.0 + rnd(i + 1) * 4.5).toFixed(1));
        c.setAttribute("fill", i % 3 === 0 ? "#fef3c7" : "#fcd34d");
        svg.appendChild(c);
        motes.push({{ el: c, x0: rnd(i + 11) * 1080, y0: rnd(i + 31) * 1920, spd: 14 + rnd(i + 51) * 24, op: 0.20 + rnd(i + 71) * 0.42, s: i + 1 }});
      }}
      function renderFrame(t) {{
        for (var i = 0; i < shots.length; i++) {{
          var sc = shots[i];
          var st = Number(sc.dataset.start || 0);
          var en = Number(sc.dataset.end || 1);
          var dur = Math.max(0.5, en - st);
          var fade = 0.45;
          var op = 0;
          if (t >= st - fade && t <= en + fade) {{
            if (t < st) op = Math.max(0, (t - (st - fade)) / fade);
            else if (t > en && i < shots.length - 1) op = Math.max(0, 1 - (t - en) / fade);
            else op = 1;
          }}
          if (i === shots.length - 1 && t > en - 0.55) {{
            op = Math.max(0, 1 - Math.max(0, t - (en - 0.55)) / 0.55);
          }}
          sc.style.opacity = op.toFixed(3);
          sc.style.visibility = op > 0.005 ? "visible" : "hidden";

          var p = Math.max(0, Math.min(1, (t - st) / dur));
          var kb = sc.querySelector(".kb-bg");
          var mo = sc.dataset.motion || "zoom_in";
          var scale = 1.0, tx = 0, ty = 0;
          if (mo === "zoom_in") {{ scale = 1.01 + p * 0.095; }}
          else if (mo === "zoom_out") {{ scale = 1.105 - p * 0.095; }}
          else if (mo === "pan_left") {{ scale = 1.08; tx = 28 - p * 56; }}
          else if (mo === "pan_right") {{ scale = 1.08; tx = -28 + p * 56; }}
          else {{ scale = 1.04 + p * 0.05; }}
          if (kb) kb.style.transform = "translate3d(" + tx.toFixed(1) + "px," + ty.toFixed(1) + "px,0) scale(" + scale.toFixed(4) + ")";
        }}

        for (var k = 0; k < subs.length; k++) {{
        var sb = subs[k];
        var sst = Number(sb.dataset.start || 0);
        var sen = Number(sb.dataset.end || 0);
        var isLastSub = (k === subs.length - 1);
        var active = (t >= sst && (isLastSub ? t <= sen : t < sen));
        var sop = active ? 1 : 0;
        if (isLastSub && active && t > sen - 0.35) {{
          sop = Math.max(0, (sen - t) / 0.35);
        }}
        sb.style.opacity = sop.toFixed(3);
        sb.style.visibility = sop > 0.01 ? "visible" : "hidden";
        sb.style.transform = "none";
      }}

        for (var m = 0; m < motes.length; m++) {{
          var mt = motes[m];
          var cx = (mt.x0 + Math.sin(t * 0.6 + mt.s) * 26 + 1080) % 1080;
          var cy = (mt.y0 - t * mt.spd + 19200) % 1920;
          mt.el.setAttribute("cx", cx.toFixed(1));
          mt.el.setAttribute("cy", cy.toFixed(1));
          mt.el.setAttribute("opacity", (mt.op * (0.65 + 0.35 * Math.sin(t * 1.4 + mt.s))).toFixed(3));
        }}
      }}
      window.__timelines = window.__timelines || {{}};
      var _state = {{ t: 0 }};
      if (window.gsap) {{
        var _tl = window.gsap.timeline({{ paused: true }});
        _tl.to(_state, {{
          t: totalDur,
          duration: totalDur,
          ease: "none",
          onUpdate: function () {{ renderFrame(_state.t); }}
        }}, 0);
        window.__timelines["ep_stage"] = _tl;
      }} else {{
        var _curT = 0;
        window.__timelines["ep_stage"] = {{
          pause: function (v) {{ if (typeof v === "number") {{ _curT = v; renderFrame(_curT); }} return this; }},
          play: function () {{ return this; }},
          duration: function () {{ return totalDur; }},
          totalDuration: function () {{ return totalDur; }},
          time: function (v) {{ if (typeof v === "number") {{ _curT = v; renderFrame(_curT); return this; }} return _curT; }},
          totalTime: function (v) {{ if (typeof v === "number") {{ _curT = v; renderFrame(_curT); return this; }} return _curT; }},
          seek: function (v) {{ _curT = Number(v) || 0; renderFrame(_curT); return this; }},
          progress: function (p) {{ if (typeof p === "number") {{ _curT = p * totalDur; renderFrame(_curT); return this; }} return totalDur > 0 ? (_curT / totalDur) : 0; }}
        }};
      }}
      window.__renderAt = renderFrame;
      renderFrame(0);
    }})();
  </script>
</body>
</html>
"""
    html_path = out_dir / "index.html"
    html_path.write_text(html_doc, encoding="utf-8")

    os.environ["COMIC_ACTION_FX"] = "false"
    os.environ["ENABLE_V92_MOTION_FX"] = "false"
    if pick_and_lock_episode_bgm:
        try:
            pick_and_lock_episode_bgm(out_dir, category="dharma", html_path=None, fx_mode="dharma")
        except Exception:
            pass

    master_wav_path = _build_master_audio_wav(out_dir, audio_dir, total_dur, bgm_vol=0.16)
    ep_code = str(script.get("episode_id") or "").strip()
    if not ep_code or ep_code.upper() in ("DHARMA60_AUTO", "DHARMA60_EP"):
        from datetime import datetime as _dt, timedelta as _td, timezone as _tz
        ep_code = "PURE-" + _dt.now(_tz(_td(hours=7))).strftime("%m%d-%H%M")
        script["episode_id"] = ep_code
    meta_obj = {
        "episode_id": ep_code,
        "episode_code": ep_code,
        "title": title_txt,
        "dharma_principle": str(script.get("principle") or ""),
        "sutta_ref": str(script.get("sutta_ref") or ""),
        "hashtags": "#ธรรมะ60วิ #ข้อคิดชีวิต #ธรรมะ #พัฒนาตนเอง",
        "story_mode": str(script.get("story_mode") or "DHARMA_60S_PURE"),
        "duration": total_dur,
        "duration_sec": total_dur,
        "total_duration": total_dur,
        "fps": int(os.environ.get("FPS", "24") or "24"),
        "audio_wav": str(master_wav_path.resolve()),
        "final_mp4": str((REPO_ROOT / f"dharma_{ep_code.lower()}.mp4").resolve()),
        "width": 1080,
        "height": 1920,
        "audio_master": "audio/episode_voice_master.wav",
        "scenes": timings,
    }
    (out_dir / "meta.json").write_text(json.dumps(meta_obj, ensure_ascii=False, indent=2), encoding="utf-8")

    _log_to_dharma_sheet(script, voice_lbl)
    print(f"🪷✨ [DHARMA_60S_PURE V9.8-B] สำเร็จครบ (ภาพ {ok_img_count}/{len(shot_jobs)} ช็อต | {voice_lbl} | {total_dur:.1f}s) -> {html_path}", flush=True)
    return html_path


def main() -> None:
    ep_query = (os.environ.get("EP_QUERY") or os.environ.get("INPUT_EP_QUERY") or "").strip().upper()
    custom_prompt = (os.environ.get("CUSTOM_PROMPT") or os.environ.get("INPUT_CUSTOM_PROMPT") or "").strip()
    exec_stage = (os.environ.get("EXECUTION_STAGE") or os.environ.get("INPUT_EXECUTION_STAGE") or "FULL_VIDEO").strip().upper()

    if (ep_query in ("EP01", "EP01_VERIFIED", "EP.1", "1") or (not ep_query and not custom_prompt)) and EP01_VERIFIED_PATH.exists():
        print("📜 [DHARMA_60S_PURE] โหลดสคริปต์ EP.1 ฉบับผ่าน Audit 6/6 + 12 ช็อตภาพยนตร์สารคดีแสงทอง-คราม...", flush=True)
        script = json.loads(EP01_VERIFIED_PATH.read_text(encoding="utf-8"))
    else:
        topic = custom_prompt or f"ตอนรหัส {ep_query} — หลักธรรมประยุกต์ชีวิตประจำวัน"
        script = _generate_script_with_prompt1(topic)

    if exec_stage == "SCRIPT_ONLY_REVIEW":
        _log_to_dharma_sheet(script, "Draft (SCRIPT_ONLY_REVIEW)")
        meta_p = HF_PROJECT_DIR / "meta.json"
        if meta_p.exists():
            meta_p.unlink()
        print("⏸️ [SCRIPT_ONLY_REVIEW] ส่งร่างสคริปต์ลงชีตเรียบร้อยแล้ว หยุดรอผู้ตรวจทานก่อนเรนเดอร์ครับ", flush=True)
        return

    build_pure_dharma_bundle(script, HF_PROJECT_DIR)


if __name__ == "__main__":
    main()
