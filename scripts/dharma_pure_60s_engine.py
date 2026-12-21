# -*- coding: utf-8 -*-
# Anime-Studio-Factory V9.5 — DHARMA_60S_PURE Engine (scripts/dharma_pure_60s_engine.py)
# โหมดธรรมะ 60 วิบริสุทธิ์: ภาพนิ่ง 6 ภาพ + Ken Burns + ละอองแสงทอง + ซับ 2 บรรทัด + เสียงเดียวสุขุม (Charon)
# แยกขาดจากตัวละคร "ต้น/เพื่อน" 100%
from __future__ import annotations

import base64
import json
import os
import random
import re
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

if "__file__" in globals():
    REPO_ROOT = Path(__file__).resolve().parent.parent
elif Path("/content/Anime-Studio-Factory").exists():
    REPO_ROOT = Path("/content/Anime-Studio-Factory").resolve()
else:
    REPO_ROOT = Path.cwd().resolve()

SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

HF_PROJECT_DIR = REPO_ROOT / "_hf_project"
EP01_VERIFIED_PATH = REPO_ROOT / "episodes" / "dharma_pure_ep01.json"
PROMPT1_MD_PATH = REPO_ROOT / "prompts" / "dharma_60s_pure_prompt.md"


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
        "ตอบกลับเป็น JSON OBJECT เดียวตามโครงสร้างนี้เท่านั้น (6 ซีน, ความยาวรวม ~50-60 วินาที, ห้ามมีตัวละครต้น/เพื่อน):\n"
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
        '      "subtitle": "ซับบรรทัดที่ 1\nซับบรรทัดที่ 2 (ไม่เกิน 2 บรรทัด)",\n'
        '      "bg_prompt": "English minimalist warm peaceful vertical 9:16 scenery prompt, no text, no cartoon characters"\n'
        "    }\n"
        "  ]\n"
        "}\n"
    )
    for mdl in ("gemini-2.5-flash", "gemini-3.1-flash-lite"):
        for k_i, key in enumerate(keys[:6], start=1):
            try:
                print(f"🪷 [DHARMA_60S_PURE] กำลังเขียนสคริปต์ตาม Prompt 1 ด้วย {mdl} (Free#{k_i})...", flush=True)
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={key}",
                    json={
                        "contents": [{"parts": [{"text": user_prompt}]}],
                        "generationConfig": {"temperature": 0.45, "responseMimeType": "application/json"},
                    },
                    timeout=55,
                )
                if r.status_code != 200:
                    continue
                txt = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts", [{}])[0].get("text", ""))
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


def _detect_silences_local(audio_path: Path, total_dur: float) -> List[Dict[str, float]]:
    # จับช่วงเงียบ/หายใจในไฟล์เสียงด้วย FFmpeg silencedetect โดยตรง (ไม่ต้องพึ่ง private import)
    silences: List[Dict[str, float]] = []
    for noise_db, min_d in (("-32dB", "0.22"), ("-28dB", "0.15"), ("-24dB", "0.10")):
        try:
            proc = subprocess.run(
                ["ffmpeg", "-i", str(audio_path), "-af", f"silencedetect=noise={noise_db}:d={min_d}", "-f", "null", "-"],
                text=True,
                capture_output=True,
                timeout=30,
            )
            log = proc.stderr or ""
            cur_s: Optional[float] = None
            found: List[Dict[str, float]] = []
            for ln in log.splitlines():
                ms = re.search(r"silence_start:\s*([0-9.]+)", ln)
                if ms:
                    cur_s = float(ms.group(1))
                me = re.search(r"silence_end:\s*([0-9.]+)\s*\|\s*silence_duration:\s*([0-9.]+)", ln)
                if me:
                    en = float(me.group(1))
                    dur = float(me.group(2))
                    st = cur_s if cur_s is not None else max(0.0, en - dur)
                    mid = (st + en) / 2.0
                    if 0.4 < mid < max(0.8, total_dur - 0.4):
                        found.append({"start": st, "end": en, "mid": mid, "dur": dur})
                    cur_s = None
            if len(found) >= 3:
                silences = found
                break
            if len(found) > len(silences):
                silences = found
        except Exception:
            continue
    return silences


def _align_scene_boundaries_local(scene_texts: List[str], total_dur: float, silences: List[Dict[str, float]]) -> List[tuple]:
    # แบ่งช่วงเวลาแต่ละซีนด้วยสัดส่วนตัวอักษร + ดึงจุดตัดเข้าหาช่วงเงียบหายใจที่ใกล้ที่สุด
    n = len(scene_texts)
    if n <= 1:
        return [(0.0, total_dur)]

    weights = [max(8, len(re.sub(r"\s+", "", t))) for t in scene_texts]
    total_w = float(sum(weights))
    targets: List[float] = []
    acc = 0.0
    for w in weights[:-1]:
        acc += w
        targets.append(total_dur * (acc / total_w))

    cuts = [0.0]
    for i, tgt in enumerate(targets):
        prev_cut = cuts[-1]
        remain_scenes = n - 1 - i
        min_t = prev_cut + 1.2
        max_t = total_dur - (remain_scenes * 1.2)
        if max_t <= min_t:
            cuts.append(min(total_dur - 0.2, prev_cut + 1.0))
            continue

        window = max(2.2, (total_dur / n) * 0.42)
        best_t = max(min_t, min(max_t, tgt))
        best_score = 1e9
        for s in silences:
            mid = s["mid"]
            if mid < min_t or mid > max_t:
                continue
            dist = abs(mid - tgt)
            if dist <= window:
                score = dist - min(0.45, s["dur"] * 0.5)
                if score < best_score:
                    best_score = score
                    best_t = mid
        cuts.append(round(best_t, 3))
    cuts.append(round(total_dur, 3))

    return [(cuts[i], cuts[i + 1]) for i in range(n)]


def _cut_audio_segment_local(master_mp3: Path, start_s: float, end_s: float, out_mp3: Path) -> None:
    dur = max(0.25, end_s - start_s)
    fade_out_st = max(0.0, dur - 0.015)
    subprocess.run(
        [
            "ffmpeg", "-y", "-ss", f"{start_s:.3f}", "-to", f"{end_s:.3f}",
            "-i", str(master_mp3),
            "-af", f"afade=t=in:st=0:d=0.015,afade=t=out:st={fade_out_st:.3f}:d=0.015",
            "-ar", "44100", "-ac", "1", "-b:a", "160k", str(out_mp3),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _generate_serene_dharma_single_shot_tts(
    scene_texts: List[str],
    audio_dir: Path,
    voice_name: str = "Charon",
    speed: float = 1.02,
) -> bool:
    audio_dir.mkdir(parents=True, exist_ok=True)
    clean_texts = [_strip_production_tags(t) for t in scene_texts]
    joined_script = "\n\n".join(clean_texts)

    delivery_prompt = (
        "อ่านบทบรรยายธรรมะภาษาไทยต่อไปนี้ด้วยน้ำเสียงผู้ชายไทยวัยผู้ใหญ่ที่สุขุม อบอุ่น นุ่มลึก มีเมตตา "
        "จังหวะการพูดนิ่ง สงบ เนิบนาบพอดีๆ เว้นวรรคหายใจตามบรรทัดว่างอย่างเป็นธรรมชาติ "
        "รักษาโทนเสียงและระดับเสียงให้คงที่เป็นผู้พูดคนเดียวกันตลอดทั้งตอน ห้ามเปลี่ยนน้ำเสียงหรือสลับเพศผู้พูด:\n\n"
        f"{joined_script}"
    )

    keys = _get_gemini_keys()
    raw_pcm_bytes: Optional[bytes] = None
    mime_used = "audio/L16;rate=24000"

    for k_i, key in enumerate(keys, start=1):
        try:
            print(f"🎙️ [Dharma Pure Voice] ยิง Single-Shot Gemini TTS (เสียงล็อก: {voice_name} | temp=0.15 | Free#{k_i}/{len(keys)})...", flush=True)
            payload = {
                "contents": [{"parts": [{"text": delivery_prompt}]}],
                "generationConfig": {
                    "temperature": 0.15,
                    "responseModalities": ["AUDIO"],
                    "speechConfig": {
                        "voiceConfig": {
                            "prebuiltVoiceConfig": {
                                "voiceName": voice_name
                            }
                        }
                    },
                },
            }
            r = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-preview-tts:generateContent?key={key}",
                json=payload,
                timeout=90,
            )
            if r.status_code != 200:
                print(f"  ⚠️ Key#{k_i} HTTP {r.status_code}: {r.text[:90]}", flush=True)
                continue
            parts = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
            for pt in parts:
                inl = pt.get("inlineData") or pt.get("inline_data") or {}
                if inl.get("data"):
                    raw_pcm_bytes = base64.b64decode(inl["data"])
                    mime_used = str(inl.get("mimeType") or inl.get("mime_type") or mime_used)
                    break
            if raw_pcm_bytes and len(raw_pcm_bytes) > 8000:
                print(f"  ✅ ได้ไฟล์เสียงธรรมะ Single-Shot สำเร็จ ({len(raw_pcm_bytes):,} bytes)!", flush=True)
                break
        except Exception as ex:
            print(f"  ⚠️ Key#{k_i} err: {str(ex)[:70]}", flush=True)
            continue

    if not raw_pcm_bytes:
        print("⚠️ [Dharma Pure Voice] Single-Shot ไม่ว่างทุกคีย์ — ถอยไปใช้ Fallback", flush=True)
        return False

    raw_wav = audio_dir / "_master_raw.wav"
    if "wav" in mime_used.lower() or raw_pcm_bytes[:4] == b"RIFF":
        raw_wav.write_bytes(raw_pcm_bytes)
    else:
        rate_m = re.search(r"rate=(\d+)", mime_used)
        sr = int(rate_m.group(1)) if rate_m else 24000
        with wave.open(str(raw_wav), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(raw_pcm_bytes)

    master_mp3 = audio_dir / "episode_voice_master.mp3"
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(raw_wav),
            "-af", f"atempo={speed:.2f},loudnorm=I=-16:TP=-1.5:LRA=11",
            "-ar", "44100", "-ac", "1", "-b:a", "160k", str(master_mp3),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    raw_wav.unlink(missing_ok=True)

    total_dur = _probe_duration(master_mp3)
    silences = _detect_silences_local(master_mp3, total_dur)
    bounds = _align_scene_boundaries_local(clean_texts, total_dur, silences)

    for idx, (st, en) in enumerate(bounds, start=1):
        _cut_audio_segment_local(master_mp3, st, en, audio_dir / f"s{idx:02d}.mp3")

    print(f"🎯 [Dharma Pure Voice] ตัดแบ่งเสียงคนเดียวทั้งตอนลง s01..s{len(bounds):02d}.mp3 สำเร็จ (silences={len(silences)}, รวม {total_dur:.2f}s)!", flush=True)
    return True



def _generate_flux_scene_image(prompt_en: str, out_path: Path) -> bool:
    acc_ids = [x.strip() for x in re.split(r"[\s,;]+", os.environ.get("CF_ACCOUNT_IDS", "") or os.environ.get("CF_ACCOUNT_ID", "")) if x.strip()]
    tokens = [x.strip() for x in re.split(r"[\s,;]+", os.environ.get("CF_API_TOKENS", "") or os.environ.get("CF_API_TOKEN", "")) if x.strip()]

    cf_pairs_raw = os.environ.get("CF_ACCOUNTS", "").strip()
    pairs = []
    if cf_pairs_raw:
        for chunk in re.split(r"[\s,;]+", cf_pairs_raw):
            if ":" in chunk:
                a, t = chunk.split(":", 1)
                if a.strip() and t.strip():
                    pairs.append((a.strip(), t.strip()))
    for a, t in zip(acc_ids, tokens):
        if (a, t) not in pairs:
            pairs.append((a, t))

    if not pairs:
        return False
    random.shuffle(pairs)

    safe_prompt = (
        f"Cinematic 9:16 vertical peaceful film still, soft warm golden atmospheric lighting, minimalist aesthetic, "
        f"ultra clean composition, NO text, NO watermark, NO cartoon stickers: {prompt_en}"
    )
    for aid, tok in pairs[:6]:
        try:
            r = requests.post(
                f"https://api.cloudflare.com/client/v4/accounts/{aid}/ai/run/@cf/black-forest-labs/flux-1-schnell",
                headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
                json={"prompt": safe_prompt, "num_steps": 4},
                timeout=50,
            )
            if r.status_code == 200:
                b64 = (r.json().get("result") or {}).get("image")
                if b64:
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    out_path.write_bytes(base64.b64decode(b64))
                    return True
        except Exception:
            continue
    return False


def _log_to_dharma_sheet(script: Dict[str, Any]) -> None:
    gas_url = os.environ.get("DHARMA_GAS_URL", "").strip()
    if not gas_url:
        return
    try:
        spoken = "\n".join(_strip_production_tags(sc.get("narration", "")) for sc in (script.get("scenes") or []))
        requests.post(
            gas_url,
            json={
                "action": "log_dharma_episode",
                "episode_code": script.get("episode_id", ""),
                "status": "ผลิตแล้ว",
                "story_mode": "DHARMA_60S_PURE",
                "idea": script.get("title", ""),
                "sutta_ref": script.get("sutta_ref", ""),
                "dharma_principle": script.get("principle", ""),
                "spoken_script": spoken,
                "voices_cast": "Charon (ผู้เล่าธรรมะสุขุมเสียงเดียวทั้งตอน)",
                "review_status": "ผ่าน ✅" if "PASS" in str(script.get("audit_status", "")) else "รอตรวจ",
                "script_json": json.dumps(script, ensure_ascii=False)[:40000],
            },
            timeout=25,
        )
        print("📝 [DHARMA_60S_PURE] บันทึกรหัสตอนและสคริปต์ลงแท็บ คิวผลิตจริง ใน Google Sheets แล้ว!", flush=True)
    except Exception as ex:
        print(f"⚠️ [Sheet Log] skip: {str(ex)[:80]}", flush=True)



def _build_master_audio_wav(out_dir: Path, audio_dir: Path, total_dur: float, bgm_vol: float = 0.13) -> Path:
    # สร้าง _hf_project/master_audio.wav (44.1kHz stereo WAV) ตามสเปกของ hf_render_runner.mjs เป๊ะๆ
    master_wav = out_dir / "master_audio.wav"
    voice_src = audio_dir / "episode_voice_master.mp3"

    if not voice_src.exists():
        seg_files = sorted(audio_dir.glob("s*.mp3"))
        if seg_files:
            lst = audio_dir / "_concat_list.txt"
            lst.write_text("\n".join(f"file '{p.resolve()}'" for p in seg_files), encoding="utf-8")
            voice_src = audio_dir / "_concat_voice.mp3"
            subprocess.run(
                ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c:a", "libmp3lame", "-b:a", "160k", str(voice_src)],
                check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )

    bgm_path: Optional[Path] = None
    chosen_txt = out_dir / "chosen_bgm.txt"
    cand_bgm = ""
    if chosen_txt.exists():
        cand_bgm = chosen_txt.read_text(encoding="utf-8", errors="ignore").strip()
    if not cand_bgm:
        cand_bgm = os.environ.get("CHOSEN_BGM_PATH", "").strip()
    if cand_bgm:
        bp = Path(cand_bgm)
        if not bp.is_absolute():
            bp = REPO_ROOT / bp
        if bp.exists():
            bgm_path = bp

    if voice_src.exists() and bgm_path and bgm_path.exists():
        fade_out_st = max(0.5, float(total_dur) - 1.5)
        fc = (
            f"[0:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,volume=1.0[v];"
            f"[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
            f"volume={bgm_vol:.2f},afade=t=in:st=0:d=1.2,afade=t=out:st={fade_out_st:.2f}:d=1.5[b];"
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

    if voice_src.exists():
        r = subprocess.run(
            ["ffmpeg", "-y", "-i", str(voice_src), "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(master_wav)],
            capture_output=True, text=True,
        )
        if r.returncode == 0 and master_wav.exists():
            print(f"🔊 [Master WAV] แปลงเสียงพากย์ล้วน -> {master_wav.name}", flush=True)
            return master_wav

    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", f"{max(3.0, total_dur):.2f}", "-c:a", "pcm_s16le", str(master_wav)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    print(f"⚠️ [Master WAV] สร้างแทร็กเงียบกัน FFmpeg พัง ({total_dur:.1f}s)", flush=True)
    return master_wav


def build_pure_dharma_bundle(script: Dict[str, Any], out_dir: Path) -> Path:
    try:
        from beat_analyzer import pick_and_lock_episode_bgm
    except Exception:
        pick_and_lock_episode_bgm = None

    out_dir.mkdir(parents=True, exist_ok=True)
    audio_dir = out_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    scenes = script.get("scenes") or []
    texts = [_strip_production_tags(sc.get("narration", "")) for sc in scenes]
    voice_name = str(script.get("voice_preset") or os.environ.get("DHARMA_VOICE_NAME") or "Charon").strip()

    ss_ok = _generate_serene_dharma_single_shot_tts(texts, audio_dir, voice_name=voice_name, speed=1.02)
    if not ss_ok:
        try:
            from single_shot_tts import generate_single_shot_episode_audio
            ss_ok = generate_single_shot_episode_audio(texts, audio_dir, gender="MALE", mode="DHARMA")
        except Exception:
            pass

    timings: List[Dict[str, Any]] = []
    t_cur = 0.0
    scene_html_blocks: List[str] = []

    for idx, sc in enumerate(scenes, start=1):
        ap = audio_dir / f"s{idx:02d}.mp3"
        dur = _probe_duration(ap) if ap.exists() else max(6.0, len(texts[idx - 1]) / 10.5)
        start_s = round(t_cur, 3)
        end_s = round(t_cur + dur, 3)
        timings.append({"id": idx, "start": start_s, "end": end_s, "dur": round(dur, 3), "audio": f"audio/s{idx:02d}.mp3"})
        t_cur += dur

        img_file = out_dir / f"scene_{idx:02d}.jpg"
        ok_img = _generate_flux_scene_image(str(sc.get("bg_prompt") or "peaceful warm golden morning light"), img_file)
        bg_css = (
            f"background-image:url('data:image/jpeg;base64,{base64.b64encode(img_file.read_bytes()).decode('ascii')}');"
            if (ok_img and img_file.exists())
            else "background:radial-gradient(circle at 50% 35%, #5c4024 0%, #1a120b 100%);"
        )

        sub_raw = str(sc.get("subtitle") or texts[idx - 1]).strip()
        sub_lines = [ln.strip() for ln in sub_raw.splitlines() if ln.strip()][:2]
        sub_html = "<br/>".join(sub_lines)
        motion = str(sc.get("motion") or "zoom_in").strip().lower()

        scene_html_blocks.append(
            f'<section class="pure-scene" id="sc-{idx}" data-start="{start_s}" data-end="{end_s}" data-motion="{motion}">\n'
            f'  <div class="kb-bg" style="{bg_css}"></div>\n'
            f'  <div class="vignette"></div>\n'
            f'  <div class="sub-wrap"><div class="sub-text">{sub_html}</div></div>\n'
            f'</section>'
        )

    total_dur = round(t_cur, 3)
    title_txt = str(script.get("title") or "ธรรมะ 60 วินาที")

    html_doc = f"""<!doctype html>
<html lang="th">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=1080,height=1920,initial-scale=1" />
<title>{title_txt}</title>
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link href="https://fonts.googleapis.com/css2?family=Noto+Sans+Thai:wght@500;700&display=swap" rel="stylesheet" />
<script src="https://cdnjs.cloudflare.com/ajax/libs/gsap/3.12.5/gsap.min.js"></script>
<style>
  * {{ box-sizing:border-box; margin:0; padding:0; }}
  html, body {{ width:1080px; height:1920px; overflow:hidden; background:#0d0a08; font-family:'Noto Sans Thai','Sarabun',sans-serif; }}
  .pure-scene {{ position:fixed; inset:0; width:1080px; height:1920px; opacity:0; visibility:hidden; transition:none; }}
  .kb-bg {{ position:absolute; inset:-6%; width:112%; height:112%; background-size:cover; background-position:center; will-change:transform; }}
  .vignette {{ position:absolute; inset:0; background:linear-gradient(180deg, rgba(10,7,4,0.22) 0%, rgba(10,7,4,0.0) 30%, rgba(10,7,4,0.05) 66%, rgba(10,7,4,0.72) 100%); pointer-events:none; }}
  .sub-wrap {{ position:absolute; left:68px; right:68px; bottom:245px; text-align:center; z-index:70; pointer-events:none; }}
  .sub-text {{ display:inline-block; font-size:48px; font-weight:700; line-height:1.42; color:#fff8eb; letter-spacing:0.4px; text-shadow:0 4px 16px rgba(0,0,0,0.92), -2px -2px 0 rgba(18,12,6,0.85), 2px -2px 0 rgba(18,12,6,0.85), -2px 2px 0 rgba(18,12,6,0.85), 2px 2px 0 rgba(18,12,6,0.85); }}
  #golden-motes {{ position:fixed; inset:0; width:1080px; height:1920px; pointer-events:none; z-index:45; }}
</style>
</head>
<body>
  <div id="ep_stage" data-composition-id="ep_stage" data-start="0" data-duration="{total_dur}" style="position:fixed;inset:0;width:1080px;height:1920px;overflow:hidden;">
    {"".join(scene_html_blocks)}
    <svg id="golden-motes" viewBox="0 0 1080 1920" preserveAspectRatio="none"></svg>
  </div>
  <script>
    (function () {{
      var scenes = Array.from(document.querySelectorAll(".pure-scene"));
      var totalDur = {total_dur};
      // Timeline registered deterministically below as window.__timelines["ep_stage"]
      var svg = document.getElementById("golden-motes");
      var ns = "http://www.w3.org/2000/svg";
      var motes = [];
      function rnd(s) {{ var x = Math.sin(s * 12.9898 + 78.233) * 43758.5453; return x - Math.floor(x); }}
      for (var i = 0; i < 24; i++) {{
        var c = document.createElementNS(ns, "circle");
        c.setAttribute("r", (2.0 + rnd(i + 1) * 4.2).toFixed(1));
        c.setAttribute("fill", "#fde68a");
        svg.appendChild(c);
        motes.push({{ el: c, x0: rnd(i + 11) * 1080, y0: rnd(i + 31) * 1920, spd: 12 + rnd(i + 51) * 20, op: 0.16 + rnd(i + 71) * 0.34, s: i + 1 }});
      }}
      function renderFrame(t) {{
        for (var i = 0; i < scenes.length; i++) {{
          var sc = scenes[i];
          var st = Number(sc.dataset.start || 0);
          var en = Number(sc.dataset.end || 1);
          var dur = Math.max(0.5, en - st);
          var fade = 0.55;
          var op = 0;
          if (t >= st - fade && t <= en + fade) {{
            if (t < st) op = Math.max(0, (t - (st - fade)) / fade);
            else if (t > en && i < scenes.length - 1) op = Math.max(0, 1 - (t - en) / fade);
            else op = 1;
          }}
          if (i === scenes.length - 1 && t > en - 0.8) {{
            op = Math.max(0, 1 - Math.max(0, t - (en - 0.8)) / 0.8);
          }}
          sc.style.opacity = op.toFixed(3);
          sc.style.visibility = op > 0.005 ? "visible" : "hidden";

          var p = Math.max(0, Math.min(1, (t - st) / dur));
          var kb = sc.querySelector(".kb-bg");
          var mo = sc.dataset.motion || "zoom_in";
          var scale = 1.0, tx = 0, ty = 0;
          if (mo === "zoom_in") {{ scale = 1.00 + p * 0.085; }}
          else if (mo === "zoom_out") {{ scale = 1.085 - p * 0.085; }}
          else if (mo === "pan_left") {{ scale = 1.07; tx = 24 - p * 48; }}
          else if (mo === "pan_right") {{ scale = 1.07; tx = -24 + p * 48; }}
          else {{ scale = 1.03 + p * 0.04; }}
          if (kb) kb.style.transform = "translate3d(" + tx.toFixed(1) + "px," + ty.toFixed(1) + "px,0) scale(" + scale.toFixed(4) + ")";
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
      var _tl = null;
      if (window.gsap) {{
        _tl = window.gsap.timeline({{ paused: true }});
        _tl.to({{ t: 0 }}, {{ t: totalDur, duration: totalDur, ease: "none", onUpdate: function () {{ renderFrame(_tl.time()); }} }}, 0);
        var _oPause = _tl.pause.bind(_tl); _tl.pause = function (v, sup) {{ var r = _oPause(v, sup); renderFrame(_tl.time()); return r; }};
        var _oSeek = _tl.seek.bind(_tl);
        _tl.seek = function (v, sup) {{ var r = _oSeek(v, sup); renderFrame(_tl.time()); return r; }};
        var _oTime = _tl.time.bind(_tl);
        _tl.time = function (v, sup) {{ var r = _oTime(v, sup); if (typeof v === "number") renderFrame(_tl.time()); return r; }};
        var _oProg = _tl.progress.bind(_tl);
        _tl.progress = function (v, sup) {{ var r = _oProg(v, sup); if (typeof v === "number") renderFrame(_tl.time()); return r; }};
        var _oTot = _tl.totalTime.bind(_tl);
        _tl.totalTime = function (v, sup) {{ var r = _oTot(v, sup); if (typeof v === "number") renderFrame(_tl.time()); return r; }};
        window.__timelines["ep_stage"] = _tl;
      }} else {{
        var _curT = 0;
        _tl = {{
          pause: function (v) {{ if (typeof v === "number") {{ _curT = v; renderFrame(_curT); }} return this; }},
          play: function () {{ return this; }},
          duration: function () {{ return totalDur; }},
          totalDuration: function () {{ return totalDur; }},
          time: function (v) {{ if (typeof v === "number") {{ _curT = v; renderFrame(_curT); return this; }} return _curT; }},
          totalTime: function (v) {{ if (typeof v === "number") {{ _curT = v; renderFrame(_curT); return this; }} return _curT; }},
          seek: function (v) {{ _curT = Number(v) || 0; renderFrame(_curT); return this; }},
          progress: function (p) {{ if (typeof p === "number") {{ _curT = p * totalDur; renderFrame(_curT); return this; }} return totalDur > 0 ? (_curT / totalDur) : 0; }}
        }};
        window.__timelines["ep_stage"] = _tl;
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
        except Exception as _be:
            print(f"⚠️ [BGM Lock] skip: {str(_be)[:80]}", flush=True)

    master_wav_path = _build_master_audio_wav(out_dir, audio_dir, total_dur, bgm_vol=0.13)
    meta_obj = {
        "episode_id": script.get("episode_id", "DHARMA60_EP"),
        "title": title_txt,
        "story_mode": "DHARMA_60S_PURE",
        "duration": total_dur,
        "duration_sec": total_dur,
        "total_duration": total_dur,
        "audio_path": str((audio_dir / "episode_voice_master.mp3").resolve()) if (audio_dir / "episode_voice_master.mp3").exists() else "",
        "fps": int(os.environ.get("FPS", "30") or "30"),
        "audio_wav": str(master_wav_path.resolve()),
        "final_mp4": str((REPO_ROOT / "dharma_hf_out.mp4").resolve()),
        "width": 1080,
        "height": 1920,
        "audio_master": "audio/episode_voice_master.mp3" if (audio_dir / "episode_voice_master.mp3").exists() else "",
        "scenes": timings,
    }
    (out_dir / "meta.json").write_text(json.dumps(meta_obj, ensure_ascii=False, indent=2), encoding="utf-8")

    _log_to_dharma_sheet(script)
    print(f"🪷✨ [DHARMA_60S_PURE] ประกอบคลิปธรรมะบริสุทธิ์ (0 ต้น!) สำเร็จ: {len(scenes)} ซีน, {total_dur:.1f}s -> {html_path}", flush=True)
    return html_path


def main() -> None:
    ep_query = (os.environ.get("EP_QUERY") or os.environ.get("INPUT_EP_QUERY") or "").strip().upper()
    custom_prompt = (os.environ.get("CUSTOM_PROMPT") or os.environ.get("INPUT_CUSTOM_PROMPT") or "").strip()
    exec_stage = (os.environ.get("EXECUTION_STAGE") or os.environ.get("INPUT_EXECUTION_STAGE") or "FULL_VIDEO").strip().upper()

    if (ep_query in ("EP01", "EP01_VERIFIED", "EP.1", "1") or (not ep_query and not custom_prompt)) and EP01_VERIFIED_PATH.exists():
        print("📜 [DHARMA_60S_PURE] โหลดสคริปต์ EP.1 ฉบับผ่าน Audit 6/6 เป๊ะๆ (episodes/dharma_pure_ep01.json)...", flush=True)
        script = json.loads(EP01_VERIFIED_PATH.read_text(encoding="utf-8"))
    else:
        topic = custom_prompt or f"ตอนรหัส {ep_query} — หลักธรรมประยุกต์ชีวิตประจำวัน"
        script = _generate_script_with_prompt1(topic)

    if exec_stage == "SCRIPT_ONLY_REVIEW":
        _log_to_dharma_sheet(script)
        meta_p = HF_PROJECT_DIR / "meta.json"
        if meta_p.exists():
            meta_p.unlink()
        print("⏸️ [SCRIPT_ONLY_REVIEW] ส่งร่างสคริปต์ลงชีตเรียบร้อยแล้ว หยุดรอผู้ตรวจทานก่อนเรนเดอร์ครับ", flush=True)
        return

    build_pure_dharma_bundle(script, HF_PROJECT_DIR)


if __name__ == "__main__":
    main()
