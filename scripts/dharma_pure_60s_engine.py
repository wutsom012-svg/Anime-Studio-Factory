# -*- coding: utf-8 -*-
# Anime-Studio-Factory V9.6 — DHARMA_60S_PURE Engine (scripts/dharma_pure_60s_engine.py)
# ต่อสายตรงเข้าเครื่องจริงของ Repo:
#   - Image: dharma_hybrid_engine.generate_hybrid_scene_image (Cloudflare 6 บัญชี steps=4 + HF_TOKEN + Pollinations)
#   - Voice: Single-Shot Gemini 3.8 TTS (บทไทยล้วนตาม AGENTS.md + ล็อก Charon temp=0.15 + Edge Niwat fallback)
#   - BGM:   assets/bgm/dharma/*.mp3 -> fallback dharma_hybrid_engine.synthesize_soft_dharma_bgm
#   - Zero Ton/Friend 2D Cutout contamination 100%
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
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
        '      "subtitle": "ซับบรรทัดที่ 1\\nซับบรรทัดที่ 2 (ไม่เกิน 2 บรรทัด)",\n'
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
                    timeout=45,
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
    speed: float = 1.00,
) -> bool:
    audio_dir.mkdir(parents=True, exist_ok=True)
    clean_texts = []
    for t in scene_texts:
        s = _strip_production_tags(t)
        try:
            from thai_tts_normalizer import normalize_for_tts
            s = normalize_for_tts(s, mode="DHARMA")
        except Exception:
            pass
        clean_texts.append(s)

    joined_pure_thai = "\n\n".join(clean_texts)
    keys = _get_gemini_keys()
    raw_bytes: Optional[bytes] = None
    mime_used = "audio/L16;rate=24000"

    tts_models = ("gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts", "gemini-2.5-flash-preview-tts")
    for mdl in tts_models:
        if raw_bytes:
            break
        for k_i, key in enumerate(keys[:4], start=1):
            try:
                print(f"🎙️ [V9.6 Dharma Voice] Single-Shot -> {mdl} (เสียงล็อก: {voice_name} | temp=0.15 | K#{k_i}/4)...", flush=True)
                payload = {
                    "contents": [{"parts": [{"text": joined_pure_thai}]}],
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
                    f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={key}",
                    json=payload,
                    timeout=35,
                )
                if r.status_code != 200:
                    print(f"  ⚠️ {mdl} K#{k_i} HTTP {r.status_code}: {r.text[:80]}", flush=True)
                    continue
                parts = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
                for pt in parts:
                    inl = pt.get("inlineData") or pt.get("inline_data") or {}
                    if inl.get("data"):
                        cand_b = base64.b64decode(inl["data"])
                        if len(cand_b) > 12000:
                            raw_bytes = cand_b
                            mime_used = str(inl.get("mimeType") or inl.get("mime_type") or mime_used)
                            print(f"  ✅ ได้เสียงธรรมะ {voice_name} สำเร็จด้วย {mdl} K#{k_i} ({len(raw_bytes):,} bytes)!", flush=True)
                            break
                if raw_bytes:
                    break
            except Exception as ex:
                safe_e = re.sub(r"key=[A-Za-z0-9._-]+", "key=***", str(ex))[:70]
                print(f"  ⚠️ {mdl} K#{k_i} err: {safe_e}", flush=True)
                continue

    master_mp3 = audio_dir / "episode_voice_master.mp3"

    if raw_bytes:
        raw_wav = audio_dir / "_master_raw.wav"
        if "wav" in mime_used.lower() or raw_bytes[:4] == b"RIFF":
            raw_wav.write_bytes(raw_bytes)
        else:
            rate_m = re.search(r"rate=(\d+)", mime_used)
            sr = int(rate_m.group(1)) if rate_m else 24000
            with wave.open(str(raw_wav), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(raw_bytes)
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", str(raw_wav),
                "-af", f"atempo={speed:.2f},highpass=f=75,equalizer=f=170:width_type=o:width=1.4:g=2.5,loudnorm=I=-16:TP=-1.5:LRA=11",
                "-ar", "44100", "-ac", "1", "-b:a", "192k", str(master_mp3),
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        raw_wav.unlink(missing_ok=True)

        total_dur = _probe_duration(master_mp3)
        silences = _detect_silences_local(master_mp3, total_dur)
        bounds = _align_scene_boundaries_local(clean_texts, total_dur, silences)
        for idx, (st, en) in enumerate(bounds, start=1):
            _cut_audio_segment_local(master_mp3, st, en, audio_dir / f"s{idx:02d}.mp3")
        print(f"🎯 [V9.6 Dharma Voice] ตัดแบ่งเสียงคนเดียว ({voice_name}) ครบ {len(bounds)} ซีน ({total_dur:.2f}s)!", flush=True)
        return True

    print("⚠️ [V9.6 Dharma Voice] Gemini TTS ไม่ว่าง -> ใช้ Edge-TTS เสียงผู้ชายสุขุม (th-TH-NiwatNeural) แทน!", flush=True)
    seg_files: List[Path] = []
    for idx, txt in enumerate(clean_texts, start=1):
        seg_raw = audio_dir / f"_edge_{idx:02d}.mp3"
        seg_out = audio_dir / f"s{idx:02d}.mp3"
        subprocess.run(
            [sys.executable, "-m", "edge_tts", "--voice", "th-TH-NiwatNeural", "--rate=-5%", "--pitch=-6Hz", "--text", txt, "--write-media", str(seg_raw)],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45,
        )
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(seg_raw), "-af", "highpass=f=75,equalizer=f=160:width_type=o:width=1.5:g=3.0,apad=pad_dur=0.65,loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "44100", "-ac", "1", "-b:a", "192k", str(seg_out)],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        seg_raw.unlink(missing_ok=True)
        seg_files.append(seg_out)

    lst = audio_dir / "_edge_concat.txt"
    lst.write_text("\n".join(f"file '{p.resolve()}'" for p in seg_files), encoding="utf-8")
    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c:a", "libmp3lame", "-b:a", "192k", str(master_mp3)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    print(f"✅ [V9.6 Edge Niwat Fallback] สร้างเสียงธรรมะสุขุมครบ {len(seg_files)} ซีน ({_probe_duration(master_mp3):.1f}s)!", flush=True)
    return True


def _generate_scene_image_via_repo_core(prompt_en: str, out_jpg: Path, scene_idx: int) -> bool:
    core.VISUAL_STYLE = "dharma_cinematic_realistic"
    tmp_png = out_jpg.with_suffix(".png")
    safe_prompt = (
        f"photorealistic serene cinematic film still, warm golden hour lighting, minimalist Buddhist calm aesthetic, "
        f"35mm shallow depth of field, NO text, NO watermark, NO cartoon characters: {prompt_en}, vertical 9:16"
    )
    try:
        res = core.generate_hybrid_scene_image(safe_prompt, tmp_png, seed=210 + scene_idx * 19, mood="warm")
        if tmp_png.exists() and tmp_png.stat().st_size > 5000:
            im = Image.open(tmp_png).convert("RGB")
            im.save(out_jpg, format="JPEG", quality=92)
            tmp_png.unlink(missing_ok=True)
            return True
        if isinstance(res, Image.Image):
            res.convert("RGB").save(out_jpg, format="JPEG", quality=92)
            return out_jpg.exists() and out_jpg.stat().st_size > 5000
    except Exception as ex:
        print(f"⚠️ [Scene {scene_idx} Image Error] {str(ex)[:120]}", flush=True)
    return False


def _build_master_audio_wav(out_dir: Path, audio_dir: Path, total_dur: float, bgm_vol: float = 0.15) -> Path:
    master_wav = out_dir / "master_audio.wav"
    voice_src = audio_dir / "episode_voice_master.mp3"

    if not voice_src.exists():
        seg_files = sorted(audio_dir.glob("s*.mp3"))
        if seg_files:
            lst = audio_dir / "_concat_list.txt"
            lst.write_text("\n".join(f"file '{p.resolve()}'" for p in seg_files), encoding="utf-8")
            voice_src = audio_dir / "_concat_voice.mp3"
            subprocess.run(
                ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c:a", "libmp3lame", "-b:a", "192k", str(voice_src)],
                check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )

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
        soft_bgm = out_dir / "_soft_dharma_bgm.wav"
        try:
            core.synthesize_soft_dharma_bgm(max(10.0, total_dur + 1.0), soft_bgm)
            if soft_bgm.exists() and soft_bgm.stat().st_size > 8000:
                bgm_path = soft_bgm
        except Exception as ex:
            print(f"⚠️ [Soft BGM] skip: {str(ex)[:80]}", flush=True)

    if voice_src.exists() and bgm_path and bgm_path.exists():
        fade_out_st = max(0.5, float(total_dur) - 1.8)
        fc = (
            f"[0:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,volume=1.05[v];"
            f"[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
            f"volume={bgm_vol:.2f},afade=t=in:st=0:d=1.4,afade=t=out:st={fade_out_st:.2f}:d=1.8[b];"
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
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(voice_src), "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(master_wav)],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        print(f"🔊 [Master WAV] แปลงเสียงพากย์ล้วน -> {master_wav.name}", flush=True)
        return master_wav

    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", f"{max(3.0, total_dur):.2f}", "-c:a", "pcm_s16le", str(master_wav)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    return master_wav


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


def build_pure_dharma_bundle(script: Dict[str, Any], out_dir: Path) -> Path:
    try:
        from beat_analyzer import pick_and_lock_episode_bgm
    except Exception:
        pick_and_lock_episode_bgm = None

    out_dir.mkdir(parents=True, exist_ok=True)
    audio_dir = out_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    print(f"🔑 [DHARMA_60S_PURE V9.6] Cloudflare Pool: {len(core.CF_POOL)} บัญชี | HF Fallback: {'พร้อม' if core.HF_TOKEN else 'ไม่มี'}", flush=True)

    scenes = script.get("scenes") or []
    texts = [_strip_production_tags(sc.get("narration", "")) for sc in scenes]
    voice_name = str(script.get("voice_preset") or os.environ.get("DHARMA_VOICE_NAME") or "Charon").strip()

    _generate_serene_dharma_single_shot_tts(texts, audio_dir, voice_name=voice_name, speed=1.00)

    timings: List[Dict[str, Any]] = []
    t_cur = 0.0
    scene_html_blocks: List[str] = []
    ok_img_count = 0

    # ยิงเจนภาพทุกซีนแบบขนาน (6 เธรด) กระจายลง Cloudflare 6 บัญชีพร้อมกัน!
    img_results: Dict[int, bool] = {}
    print(f"⚡ [Turbo Parallel Flux] ยิงเจนภาพ {len(scenes)} ซีนพร้อมกันแบบขนาน...", flush=True)
    with ThreadPoolExecutor(max_workers=min(6, max(1, len(scenes)))) as _pool:
        _futs = {
            _pool.submit(_generate_scene_image_via_repo_core, str(sc.get("bg_prompt") or "peaceful warm golden morning light"), out_dir / f"scene_{i:02d}.jpg", i): i
            for i, sc in enumerate(scenes, start=1)
        }
        for _fut in as_completed(_futs):
            _i = _futs[_fut]
            try:
                img_results[_i] = bool(_fut.result())
            except Exception:
                img_results[_i] = False

    for idx, sc in enumerate(scenes, start=1):
        ap = audio_dir / f"s{idx:02d}.mp3"
        dur = _probe_duration(ap) if ap.exists() else max(6.0, len(texts[idx - 1]) / 10.5)
        start_s = round(t_cur, 3)
        end_s = round(t_cur + dur, 3)
        timings.append({"id": idx, "start": start_s, "end": end_s, "dur": round(dur, 3), "audio": f"audio/s{idx:02d}.mp3"})
        t_cur += dur

        img_file = out_dir / f"scene_{idx:02d}.jpg"
        ok_img = img_results.get(idx, False) and img_file.exists()
        if ok_img:
            ok_img_count += 1
            bg_css = f"background-image:url('data:image/jpeg;base64,{base64.b64encode(img_file.read_bytes()).decode('ascii')}');"
        else:
            bg_css = "background:radial-gradient(circle at 50% 35%, #5c4024 0%, #1a120b 100%);"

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

    print(f"✅ [DHARMA_60S_PURE] เจนภาพจริงสำเร็จ {ok_img_count}/{len(scenes)} ซีน!", flush=True)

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
  .vignette {{ position:absolute; inset:0; background:linear-gradient(180deg, rgba(10,7,4,0.20) 0%, rgba(10,7,4,0.0) 28%, rgba(10,7,4,0.06) 65%, rgba(10,7,4,0.74) 100%); pointer-events:none; }}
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
        except Exception as _be:
            print(f"⚠️ [BGM Lock] skip: {str(_be)[:80]}", flush=True)

    master_wav_path = _build_master_audio_wav(out_dir, audio_dir, total_dur, bgm_vol=0.15)
    ep_code = str(script.get("episode_id") or "DHARMA60_EP").strip()
    meta_obj = {
        "episode_id": ep_code,
        "episode_code": ep_code,
        "title": title_txt,
        "dharma_principle": str(script.get("principle") or ""),
        "sutta_ref": str(script.get("sutta_ref") or ""),
        "hashtags": "#ธรรมะ60วิ #ข้อคิดชีวิต #ธรรมะ #พัฒนาตนเอง",
        "story_mode": "DHARMA_60S_PURE",
        "duration": total_dur,
        "duration_sec": total_dur,
        "total_duration": total_dur,
        "fps": int(os.environ.get("FPS", "24") or "24"),
        "audio_wav": str(master_wav_path.resolve()),
        "final_mp4": str((REPO_ROOT / f"dharma_{ep_code.lower()}.mp4").resolve()),
        "width": 1080,
        "height": 1920,
        "audio_master": "audio/episode_voice_master.mp3" if (audio_dir / "episode_voice_master.mp3").exists() else "",
        "scenes": timings,
    }
    (out_dir / "meta.json").write_text(json.dumps(meta_obj, ensure_ascii=False, indent=2), encoding="utf-8")

    _log_to_dharma_sheet(script)
    print(f"🪷✨ [DHARMA_60S_PURE V9.6] สำเร็จครบ (ภาพ {ok_img_count}/{len(scenes)} | 0 ต้น | {total_dur:.1f}s) -> {html_path}", flush=True)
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
