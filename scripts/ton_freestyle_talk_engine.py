# -*- coding: utf-8 -*-
# Anime-Studio-Factory V10.5 — TON_FREESTYLE_TALK (Anti-AI-Slop + Direct Script Mode + Grounded Bust-Up Dialogue)
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
import html as html_lib
import io
import json
import os
import random
import re
import subprocess
import sys
import threading
import wave
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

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
HF_W, HF_H, HF_FPS = 720, 1280, 24

COZY_CLEAN_BG_STYLE = (
    "clean minimalist 2D lo-fi anime background illustration, soft pastel sunlight, gentle shallow depth of field blur, "
    "modern clean architecture, warm cozy aesthetic, uncluttered wide composition, "
    "STRICTLY NO people, NO characters, NO faces, NO signs, NO text, NO letters, NO numbers, NO logos, NO temple, NO dome, NO pagoda, vertical 9:16"
)

PRONUNCIATION_MAP = {
    "DEE": "ดี-อี-อี",
    "dee": "ดี-อี-อี",
    "CRRU": "ซี-อาร์-อาร์-ยู",
    "MS CRRU": "เอ็ม-เอส ซี-อาร์-อาร์-ยู",
    "บธ.บ.": "บอ-ทอ-บอ",
    "มรภ.": "มอ-รอ-พอ",
    "Startup": "สตาร์ทอัพ",
    "startup": "สตาร์ทอัพ",
    "E-Commerce": "อี-คอมเมิร์ซ",
    "E-commerce": "อี-คอมเมิร์ซ",
    "Content Creator": "คอนเทนต์ ครีเอเตอร์",
    "Learning by Doing": "เลิร์นนิง บาย ดูอิง",
    "Career Paths": "คาเรียร์ พาธส์",
    "Facebook": "เฟซบุ๊ก",
    "AI": "เอ-ไอ",
    "www.ms.crru.ac.th": "เว็บไซต์คณะวิทยาการจัดการ",
}

_CF_DEAD_LOCK = threading.Lock()
_CF_DEAD_INDICES: set = set()


def normalize_freestyle_tts(text: str) -> str:
    s = str(text or "").strip()
    for k, v in PRONUNCIATION_MAP.items():
        s = s.replace(k, v)
    return re.sub(r"\s+", " ", s).strip()


def _get_gemini_keys() -> List[str]:
    raw = os.environ.get("GEMINI_API_KEYS", "") or os.environ.get("GEMINI_API_KEY", "")
    keys = [k.strip() for k in re.split(r"[\s,;]+", raw) if k.strip() and not k.strip().endswith("NOXA")]
    keys = list(dict.fromkeys(keys))
    random.shuffle(keys)
    return keys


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
    raise ValueError("ไม่สามารถแปลง JSON สคริปต์ TON_FREESTYLE_TALK ได้")


def _load_ton_friend_b64() -> Dict[str, str]:
    use_gh = os.environ.get("USE_GITHUB_CHARACTERS", "false").strip().lower() in ("true", "1", "yes", "on")
    cdir = REPO_ROOT / "assets" / "characters_github" / "active_rig" if (use_gh and (REPO_ROOT / "assets/characters_github/active_rig/ton.png").exists()) else (REPO_ROOT / "assets" / "characters")
    if not cdir.exists():
        cdir = REPO_ROOT / "assets" / "characters"
    out: Dict[str, str] = {}
    if not cdir.exists():
        return out
    for p in sorted(cdir.glob("*.png")):
        if p.stat().st_size > 1500:
            out[p.stem] = "data:image/png;base64," + base64.b64encode(p.read_bytes()).decode("ascii")
    return out


def _detect_bg_mode(custom_prompt: str) -> str:
    low = custom_prompt.lower()
    if any(w in low for w in ("ฉากเขียว", "green screen", "greenscreen", "chroma")):
        return "GREEN_SCREEN"
    return "AI_ANIME_BG"


def parse_direct_dialogue(raw_prompt: str) -> List[Tuple[str, str]]:
    turns: List[Tuple[str, str]] = []
    for ln in str(raw_prompt or "").splitlines():
        s = ln.strip()
        if not s:
            continue
        m = re.match(r"^(?:[-*•]\s*)?(เพื่อน|น้อง|friend|พี่ต้น|ต้น|ton)\s*[:：]\s*(.+)$", s, flags=re.IGNORECASE)
        if m:
            raw_spk = m.group(1).strip().lower()
            spk = "friend" if raw_spk in ("เพื่อน", "น้อง", "friend") else "ton"
            txt = m.group(2).strip().strip('"“”')
            if txt:
                turns.append((spk, txt))
    return turns if len(turns) >= 2 else []


def _enrich_direct_script(turns: List[Tuple[str, str]], ep_id: str, raw_prompt: str) -> Dict[str, Any]:
    keys = _get_gemini_keys()
    lines_preview = "\n".join(f"{i}. [{spk}] {txt}" for i, (spk, txt) in enumerate(turns, start=1))
    prompt = (
        "คุณคือผู้กำกับภาพ (Visual Director) สำหรับคลิปแอนิเมชัน 2D โทน Lo-Fi สบายตา\n"
        "ผู้ใช้เขียนบทพูดมาครบแล้ว ห้ามแก้ข้อความบทพูดแม้แต่คำเดียว!\n"
        "หน้าที่ของคุณคือคิด metadata ภาพสำหรับแต่ละท่อนด้านล่าง:\n"
        "- badge: ป้ายหัวข้อสั้น 2-4 คำ (เช่น MS CRRU • DEE)\n"
        "- title: ชื่อคลิปสั้นๆ\n"
        "- hashtags: แฮชแท็ก 3-4 อัน\n"
        "- scenes: อาร์เรย์จำนวนเท่ากับท่อนบทพูดพอดี แต่ละอันมี mood (question|warm|epiphany|calm|tense), "
        "caption_pop (สั้นๆ ถ้ามี bullet_card), bullet_card (0 หรือ 2-3 ข้อสั้นๆ เฉพาะท่อนที่เป็นข้อมูลสำคัญ), "
        "และ shot_en (พรอมพ์ฉากหลังภาษาอังกฤษ 1 ประโยค เฉพาะสถานที่เรียบๆ สบายตา ห้ามมีคน ห้ามมีป้ายตัวอักษร ห้ามวัดหรือโดม)\n\n"
        f"บทพูดต้นฉบับ ({len(turns)} ท่อน):\n{lines_preview}\n\n"
        "ตอบกลับเป็น JSON OBJECT เดียว:\n"
        '{"badge":"...","title":"...","hashtags":"...","scenes":[{"id":1,"mood":"question","caption_pop":"","bullet_card":[],"shot_en":"..."}]}'
    )

    meta_scenes: List[Dict[str, Any]] = []
    badge, title, hashtags = "พี่ต้น & เพื่อน", turns[0][1][:45], "#พี่ต้นและเพื่อน"

    for mdl in ("gemini-4-hydrogen", "gemini-4-helium", "gemini-3.8-flash", "gemini-2.5-flash", "gemini-3.1-flash-lite"):
        for key in keys[:5]:
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={key}",
                    json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.4, "responseMimeType": "application/json"}},
                    timeout=45,
                )
                if r.status_code == 404:
                    break
                if r.status_code != 200:
                    continue
                txt = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts", [{}])[0].get("text", ""))
                obj = _parse_json_obj(txt)
                if isinstance(obj.get("scenes"), list) and len(obj["scenes"]) >= len(turns):
                    badge = str(obj.get("badge") or badge)
                    title = str(obj.get("title") or title)
                    hashtags = str(obj.get("hashtags") or hashtags)
                    meta_scenes = obj["scenes"]
                    break
            except Exception:
                continue
        if meta_scenes:
            break

    default_bgs = [
        "Sunlit university campus pathway with green trees and soft morning sky bokeh",
        "Cozy sunlit modern cafe wooden desk with coffee cup and notebook, blurred background",
        "Bright modern minimalist studio room with warm afternoon window light",
        "Clean modern library corner with wooden shelves and soft daylight",
    ]

    final_scenes: List[Dict[str, Any]] = []
    for i, (spk, txt) in enumerate(turns):
        ms = meta_scenes[i] if i < len(meta_scenes) and isinstance(meta_scenes[i], dict) else {}
        shot_en = str(ms.get("shot_en") or default_bgs[i % len(default_bgs)]).strip()
        final_scenes.append({
            "id": i + 1,
            "speaker": spk,
            "mood": str(ms.get("mood") or ("question" if "?" in txt or "เหรอ" in txt or "ป่ะ" in txt else "warm")).lower(),
            "text": txt,
            "caption_pop": str(ms.get("caption_pop") or ""),
            "bullet_card": [str(b).strip() for b in (ms.get("bullet_card") or []) if str(b).strip()][:3],
            "shots": [shot_en],
        })

    print(f"✍️ [DIRECT_SCRIPT MODE] ใช้บทพูดที่ผู้ใช้พิมพ์เองเป๊ะ 100% ({len(final_scenes)} ท่อน)!", flush=True)
    return {
        "episode_id": ep_id,
        "story_mode": "TON_FREESTYLE_TALK",
        "badge": badge,
        "title": title,
        "hashtags": hashtags,
        "scenes": final_scenes,
    }


def generate_freestyle_script(topic: str) -> Dict[str, Any]:
    now_th = datetime.now(timezone(timedelta(hours=7)))
    ep_id = "TONFREE-" + now_th.strftime("%m%d-%H%M")

    direct_turns = parse_direct_dialogue(topic)
    if direct_turns:
        return _enrich_direct_script(direct_turns, ep_id, topic)

    keys = _get_gemini_keys()
    if not topic.strip():
        topic = (
            "เด็ก ม.6 กังวลว่าอยากมีธุรกิจของตัวเองแต่กลัวเรียนบริหารแล้วน่าเบื่อต้องท่องแต่สไลด์ "
            "พี่ต้นเลยเล่าเรื่องแขนงวิชาผู้ประกอบการยุคเศรษฐกิจดิจิทัล (DEE) คณะวิทยาการจัดการ มรภ.เชียงราย "
            "วุฒิ บธ.บ. หลักสูตรปรับปรุง 2568 เน้นลงมือทำจริง 4 สายอาชีพ และชวนไปดูที่ www.ms.crru.ac.th"
        )

    prompt = (
        "คุณคือครีเอเตอร์ TikTok ตัวท็อปของไทยที่เขียนบทพูดให้คนจริงคุยกันแบบโคตรธรรมชาติ ลื่นหู และมีจังหวะรับ-ส่ง (ไม่ใช่โบรชัวร์และไม่ใช่เสียง AI)\n"
        "ตัวละคร 2 คน:\n"
        "- friend (เพื่อน/รุ่นน้อง): ปากไว ขี้สงสัย ชอบบ่นปัญหาจริงแบบวัยรุ่นไทย (เช่น เอ้ออ พี่ต้น ถามจริงดิ..., เฮ้ย จริงป่ะเนี่ย, แล้วจบไปจะตกงานป่ะ)\n"
        "- ton (พี่ต้น/รุ่นพี่): ใจเย็น กวนนิดๆ พูดตรงๆ ไม่อวยเว่อร์ ชอบหักมุมความเชื่อผิดๆ แล้วอธิบายให้เห็นภาพจริง\n\n"
        f"โจทย์จากผู้ใช้: {topic}\n\n"
        "คำต้องห้ามเด็ดขาด (AI Slop Ban List — ห้ามโผล่แม้แต่คำเดียว!):\n"
        "- ห้ามพูด: คำถามนี้น่าสนใจมาก, น้องรัก, สบายใจได้เลย, ครบเครื่อง, ที่โลกกำลังต้องการ, รุ่งทุกสาย, รับรองไม่ผิดหวังแน่นอน, ในยุคปัจจุบัน, ห้ามพลาด, เท่ๆ เลย, ธรรมใกล้ใจ\n"
        "- ห้ามให้ตัวละครพูดชื่อคณะ+มหาวิทยาลัย+สาขาเต็มยศในประโยคเดียวเด็ดขาด! ให้ทยอยพูดแบบธรรมชาติ\n\n"
        "สูตรโครงสร้างบท 8 ท่อนสั้นๆ (รวม ~45-55 วินาที, ห้ามร่ายยาวเกินท่อนละ 20 คำ!):\n"
        "- ท่อน 1 (friend): เปิดด้วย Pain Point หรือความกลัวจริงๆ ของคนดู (3-4 วิ)\n"
        "- ท่อน 2 (ton): แซวหรือหักมุมความเข้าใจผิดนั้นทันที (4-5 วิ)\n"
        "- ท่อน 3 (friend): สงสัย/ถามจี้ต่อแบบสั้นๆ (2-3 วิ)\n"
        "- ท่อน 4 (ton): เล่าจุดเด่นแรกแบบจับต้องได้จริง ไม่ใช่ศัพท์โบรชัวร์ (5-7 วิ) + ใส่ bullet_card 2 ข้อ\n"
        "- ท่อน 5 (friend): แทรกถามต่อเรื่องความทันสมัยหรือสิ่งที่กังวลข้อสอง (3-4 วิ)\n"
        "- ท่อน 6 (ton): ตอบตรงจุด + ยกตัวอย่างชัดๆ (5-7 วิ) + ใส่ bullet_card 2-3 ข้อ\n"
        "- ท่อน 7 (friend): รีแอ็กชันจริงใจ + ถามทิ้งท้ายสั้นๆ (3-4 วิ)\n"
        "- ท่อน 8 (ton): ปิดจบนุ่มๆ เป็นกันเอง ชวนไปดูข้อมูลต่อแบบไม่ฮาร์ดเซล (4-6 วิ)\n\n"
        "กฎฉากหลัง (shots): ท่อนละ 1 ช็อตภาษาอังกฤษ เน้นฉากเรียบๆ สบายตา (เช่น warm sunlit walkway, cozy wood desk with coffee, bright minimalist room) "
        "ห้ามมีคน ห้ามมีป้ายข้อความ ห้ามมีวัดหรือโดมเด็ดขาด!\n\n"
        "ตอบเป็น JSON OBJECT เดียวตามโครงสร้างนี้เท่านั้น:\n"
        "{\n"
        f'  "episode_id": "{ep_id}",\n'
        '  "badge": "ป้ายหัวข้อสั้นๆ เช่น MS CRRU • DEE",\n'
        '  "title": "ชื่อคลิปสั้นๆ สไตล์ TikTok",\n'
        '  "hashtags": "#แฮชแท็ก3ถึง4อัน",\n'
        '  "scenes": [\n'
        "    {\n"
        '      "id": 1,\n'
        '      "speaker": "friend หรือ ton",\n'
        '      "mood": "question | warm | epiphany | calm | tense",\n'
        '      "text": "บทพูดธรรมชาติสั้นๆ 1 ประโยค (ห้ามคำต้องห้าม AI)",\n'
        '      "caption_pop": "หัวข้อการ์ดสั้นๆ (เฉพาะท่อนที่มี bullet_card)",\n'
        '      "bullet_card": [],\n'
        '      "shots": ["clean minimalist 2D lo-fi background scenery without people or text or signs"]\n'
        "    }\n"
        "  ]\n"
        "}\n"
    )

    for mdl in ("gemini-4-hydrogen", "gemini-4-helium", "gemini-3.8-flash", "gemini-2.5-flash", "gemini-3.1-flash-lite"):
        for k_i, key in enumerate(keys[:6], start=1):
            try:
                print(f"💬 [TON_FREESTYLE V10.5] กำลังเขียนบทสไตล์คนจริงด้วย {mdl} (Key#{k_i})...", flush=True)
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={key}",
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"temperature": 0.72, "responseMimeType": "application/json"},
                    },
                    timeout=55,
                )
                if r.status_code == 404:
                    break
                if r.status_code != 200:
                    continue
                txt = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts", [{}])[0].get("text", ""))
                data = _parse_json_obj(txt)
                if isinstance(data.get("scenes"), list) and len(data["scenes"]) >= 4:
                    data["episode_id"] = ep_id
                    data["story_mode"] = "TON_FREESTYLE_TALK"
                    return data
            except Exception as ex:
                print(f"⚠️ [{mdl} K#{k_i}] {str(ex)[:80]}", flush=True)

    return _enrich_direct_script(
        [
            ("friend", "เอ้ออ พี่ต้น ถามจริงเหอะ อยากมีธุรกิจของตัวเอง แต่กลัวเรียนบริหารแล้วต้องมานั่งท่องแต่สไลด์จนหลับอ่ะ"),
            ("ton", "เฮ้ย นั่นมันภาพจำเก่าแล้ว! ถ้ามาอยู่สาขาผู้ประกอบการ DEE ที่ราชภัฏเชียงรายนะ เค้าให้ลองทำจริงเลย"),
            ("friend", "จริงดิพี่? แล้วต่างจากบริหารทั่วไปยังไงอ่ะ"),
            ("ton", "ที่นี่ไม่ได้สอนแค่ทฤษฎีแห้งๆ แต่จับทำตั้งแต่คิดไอเดีย วางแผนการตลาด ดูตัวเลขการเงิน ยันใช้เครื่องมือดิจิทัลขายของจริง"),
            ("friend", "แล้วหลักสูตรมันไม่อัปเดตช้าเหรอพี่ โลกออนไลน์มันเปลี่ยนไวจะตาย"),
            ("ton", "เพิ่งปรับปรุงหลักสูตร บธ.บ. ใหม่ปี 2568 เลยครับ เนื้อหาอัปเดตตามยุคดิจิทัลตอนนี้เป๊ะ"),
            ("friend", "เออค่อยน่าเรียนหน่อย แล้วถ้าไม่ได้เปิดร้านเอง จบไปทำอะไรได้บ้างอ่ะ"),
            ("ton", "ได้ทั้งสายการตลาดดิจิทัล ครีเอเตอร์ นักวิเคราะห์ข้อมูลธุรกิจ ยันสายอีคอมเมิร์ซ ลองไปส่องรายละเอียดที่เพจสาขาหรือเว็บคณะได้เลย!"),
        ],
        ep_id,
        topic,
    )


def _wav_rms(wav_path: Path) -> float:
    if not wav_path.exists() or wav_path.stat().st_size < 1000:
        return 0.0
    try:
        with wave.open(str(wav_path), "rb") as wf:
            raw = wf.readframes(wf.getnframes())
            arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
            return float(np.sqrt(np.mean(arr * arr))) if arr.size else 0.0
    except Exception:
        return 0.0


def _probe_duration(p: Path) -> float:
    try:
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(p)],
            text=True, timeout=10,
        ).strip()
        return max(1.0, float(out))
    except Exception:
        return 4.0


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


def _try_gemini_tts(text_th: str, voice_name: str, keys: List[str], out_wav: Path) -> bool:
    for mdl in ("gemini-4-hydrogen", "gemini-4-helium", "gemini-3.8-flash", "gemini-2.5-flash", "gemini-3.1-flash-lite"):
        for key in keys[:5]:
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={key}",
                    json={
                        "contents": [{"parts": [{"text": text_th}]}],
                        "generationConfig": {
                            "temperature": 0.25,
                            "responseModalities": ["AUDIO"],
                            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice_name}}},
                        },
                    },
                    timeout=35,
                )
                if r.status_code == 404:
                    break
                if r.status_code == 404:
                    break
                if r.status_code != 200:
                    continue
                parts = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
                for pt in parts:
                    inl = pt.get("inlineData") or pt.get("inline_data") or {}
                    if inl.get("data"):
                        b = base64.b64decode(inl["data"])
                        if len(b) > 5000:
                            mime = str(inl.get("mimeType") or inl.get("mime_type") or "audio/L16;rate=24000")
                            _write_raw_audio_to_wav(b, mime, out_wav)
                            if _wav_rms(out_wav) > 120.0:
                                return True
            except Exception:
                continue
    return False


def _tts_edge_to_wav(text_th: str, speaker: str, out_wav: Path) -> bool:
    pitch = "+0Hz" if speaker == "ton" else "+14Hz"
    rate = "+8%" if speaker == "ton" else "+12%"
    tmp_mp3 = out_wav.with_suffix(".mp3")
    subprocess.run(
        [
            sys.executable, "-m", "edge_tts",
            "--voice", "th-TH-NiwatNeural",
            f"--rate={rate}", f"--pitch={pitch}",
            "--text", text_th,
            "--write-media", str(tmp_mp3),
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45,
    )
    if tmp_mp3.exists() and tmp_mp3.stat().st_size > 1000:
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(tmp_mp3), "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le", str(out_wav)],
            check=True,
        )
        tmp_mp3.unlink(missing_ok=True)
        return _wav_rms(out_wav) > 100.0
    return False


def _synthesize_scene_voice_verified(text: str, speaker: str, out_wav: Path, keys: List[str], idx: int) -> Tuple[float, str]:
    tts_txt = normalize_freestyle_tts(text)
    voice_name = "Charon" if speaker == "ton" else "Puck"
    raw_wav = out_wav.with_name(out_wav.stem + "_raw.wav")
    rot_keys = keys[(idx - 1) % len(keys) :] + keys[: (idx - 1) % len(keys)] if keys else []

    engine = "GeminiTTS"
    ok = _try_gemini_tts(tts_txt, voice_name, rot_keys, raw_wav) if rot_keys else False
    if not ok:
        engine = "EdgeTTS"
        ok = _tts_edge_to_wav(tts_txt, speaker, raw_wav)
    assert ok and raw_wav.exists(), f"❌ สร้างเสียงพากย์ซีน {idx} ไม่สำเร็จ"

    af = (
        "silenceremove=start_periods=1:start_silence=0.03:start_threshold=-46dB,"
        "areverse,silenceremove=start_periods=1:start_silence=0.08:start_threshold=-46dB,areverse,"
        "highpass=f=75,apad=pad_dur=0.20,loudnorm=I=-15:TP=-1.5:LRA=11"
    )
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(raw_wav), "-af", af, "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le", str(out_wav)],
        check=True,
    )
    raw_wav.unlink(missing_ok=True)
    rms = _wav_rms(out_wav)
    dur = _probe_duration(out_wav)
    print(f"🎙️ [ท่อน {idx}] {speaker} ({engine}, {dur:.2f}s, RMS={rms:.0f}): {tts_txt[:46]}...", flush=True)
    assert rms > 120.0, f"❌ เสียงท่อน {idx} เงียบ (RMS={rms:.1f})"
    return dur, engine


def _synthesize_cozy_bgm(dur_sec: float, out_wav: Path) -> None:
    sr = 44100
    n = max(sr, int(sr * (dur_sec + 1.5)))
    t = np.linspace(0.0, n / float(sr), n, endpoint=False, dtype=np.float32)
    sway = 0.72 + 0.28 * np.sin(2 * np.pi * 0.25 * t)
    sig = (
        0.26 * np.sin(2 * np.pi * 130.81 * t)
        + 0.22 * np.sin(2 * np.pi * 164.81 * t)
        + 0.20 * np.sin(2 * np.pi * 196.00 * t)
        + 0.14 * np.sin(2 * np.pi * 246.94 * t)
        + 0.10 * np.sin(2 * np.pi * 293.66 * t)
    ) * sway * 0.17
    pcm = np.clip(sig * 32767.0, -32767, 32767).astype(np.int16)
    raw = out_wav.with_name("_bgm_raw.wav")
    with wave.open(str(raw), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-af", "lowpass=f=1050", "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(out_wav)],
        check=True,
    )
    raw.unlink(missing_ok=True)


def _build_master_audio(scene_wavs: List[Path], out_wav: Path, work_dir: Path) -> Tuple[List[float], List[float], float]:
    durs = [_probe_duration(w) for w in scene_wavs]
    starts: List[float] = []
    cur = 0.0
    for d in durs:
        starts.append(cur)
        cur += d
    total_dur = max(2.0, cur + 0.22)

    voice_only = work_dir / "voice_concat.wav"
    lst = work_dir / "concat_list.txt"
    lst.write_text("\n".join(f"file '{w.resolve()}'" for w in scene_wavs), encoding="utf-8")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(voice_only)],
        check=True,
    )

    bgm_path = work_dir / "cozy_bgm.wav"
    _synthesize_cozy_bgm(total_dur, bgm_path)
    fade_out_st = max(0.5, total_dur - 1.4)
    fc = (
        f"[0:a]volume=1.14[v];"
        f"[1:a]volume=0.13,afade=t=in:st=0:d=0.8,afade=t=out:st={fade_out_st:.2f}:d=1.4[b];"
        f"[v][b]amix=inputs=2:duration=first:dropout_transition=2:normalize=0,alimiter=limit=0.95[out]"
    )
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(voice_only), "-i", str(bgm_path), "-filter_complex", fc, "-map", "[out]", "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(out_wav)],
        check=True,
    )
    m_rms = _wav_rms(out_wav)
    print(f"🔊 [Master Audio Verified] {out_wav.name} | {total_dur:.2f}s | RMS={m_rms:.0f}", flush=True)
    assert m_rms > 120.0, f"❌ Master audio เงียบผิดปกติ (RMS={m_rms:.1f})"
    return starts, durs, total_dur


def _fit_cover_rgb(im: Image.Image, target_w: int, target_h: int) -> Image.Image:
    scale = max(target_w / float(im.width), target_h / float(im.height))
    nw, nh = max(target_w, int(round(im.width * scale))), max(target_h, int(round(im.height * scale)))
    rs = im.resize((nw, nh), Image.LANCZOS)
    x0, y0 = (nw - target_w) // 2, (nh - target_h) // 2
    return rs.crop((x0, y0, x0 + target_w, y0 + target_h))


def _generate_clean_bg_shot(prompt_en: str, out_jpg: Path, shot_idx: int) -> bool:
    cleaned = re.sub(
        r"\b(people|person|man|woman|student|students|boy|girl|crowd|face|sign|signage|text|logo|temple|dome|mosque|pagoda|thai|thailand)\b",
        "",
        str(prompt_en or ""),
        flags=re.IGNORECASE,
    ).strip(" ,.")
    if len(cleaned) < 12:
        cleaned = "Sunlit modern campus walkway lined with green trees and soft golden morning sky"
    full_prompt = f"{cleaned}, {COZY_CLEAN_BG_STYLE}"

    cf_pool = list(getattr(core, "CF_POOL", []) or [])
    if cf_pool:
        n_acc = len(cf_pool)
        start_idx = (shot_idx - 1) % n_acc
        cur_p = full_prompt[:920]
        for step in range(n_acc):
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
                    timeout=55,
                )
                if r.status_code == 200:
                    ct = r.headers.get("content-type", "").lower()
                    img_bytes = base64.b64decode((r.json().get("result") or {}).get("image") or "") if "application/json" in ct else r.content
                    if img_bytes and len(img_bytes) > 8000:
                        _fit_cover_rgb(Image.open(io.BytesIO(img_bytes)).convert("RGB"), HF_W, HF_H).save(out_jpg, format="JPEG", quality=90)
                        print(f"🎨 [CF Pool Acc#{acc_idx+1}] ฉากหลัง #{shot_idx:02d} สำเร็จ ({out_jpg.stat().st_size // 1024} KB)", flush=True)
                        return True
                elif r.status_code in (401, 403, 429):
                    with _CF_DEAD_LOCK:
                        _CF_DEAD_INDICES.add(acc_idx)
                elif r.status_code == 400:
                    cur_p = f"Cozy minimalist coffee shop wooden desk with warm sunlight window, {COZY_CLEAN_BG_STYLE}"
            except Exception as ex:
                print(f"⚠️ [CF Acc#{acc_idx+1}] #{shot_idx:02d}: {str(ex)[:65]}", flush=True)

    hf_tok = str(os.environ.get("HF_TOKEN") or getattr(core, "HF_TOKEN", "") or "").strip()
    if hf_tok:
        try:
            r_hf = requests.post(
                "https://router.huggingface.co/hf-inference/models/black-forest-labs/FLUX.1-schnell",
                headers={"Authorization": f"Bearer {hf_tok}", "Content-Type": "application/json"},
                json={"inputs": full_prompt[:880], "parameters": {"num_inference_steps": 4}},
                timeout=65,
            )
            if r_hf.status_code == 200 and len(r_hf.content) > 10000 and r_hf.headers.get("content-type", "").startswith("image"):
                _fit_cover_rgb(Image.open(io.BytesIO(r_hf.content)).convert("RGB"), HF_W, HF_H).save(out_jpg, format="JPEG", quality=90)
                return True
        except Exception:
            pass
    return False


def _split_sub_cues(text: str, start_s: float, dur_s: float) -> List[Dict[str, Any]]:
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if not clean:
        return []
    try:
        from pythainlp.tokenize import word_tokenize
        words = word_tokenize(clean, engine="newmm")
    except Exception:
        words = list(clean)
    lines: List[str] = []
    buf = ""
    for w in words:
        if buf and len(buf) + len(w) > 22:
            lines.append(buf.strip())
            buf = w
        else:
            buf += w
    if buf.strip():
        lines.append(buf.strip())

    pairs = ["<br/>".join(lines[i : i + 2]) for i in range(0, len(lines), 2)] or [clean]
    weights = [max(4, len(re.sub(r"<[^>]+>|\s+", "", p))) for p in pairs]
    tot = float(sum(weights))
    cues: List[Dict[str, Any]] = []
    cur = start_s
    usable = max(0.45, dur_s - 0.16)
    for p, w in zip(pairs, weights):
        seg = usable * (w / tot)
        cues.append({"s": round(cur, 3), "e": round(cur + seg, 3), "html": p})
        cur += seg
    return cues


def build_freestyle_walk_html(
    script: Dict[str, Any],
    timeline_scenes: List[Dict[str, Any]],
    total_dur: float,
    chars_b64: Dict[str, str],
    bg_mode: str = "AI_ANIME_BG",
) -> str:
    title_safe = html_lib.escape(str(script.get("title") or "พี่ต้น & เพื่อน"))
    badge_safe = html_lib.escape(str(script.get("badge") or "พี่ต้น & เพื่อน"))
    is_green = (bg_mode == "GREEN_SCREEN")

    payload_json = json.dumps(
        {
            "title": str(script.get("title") or ""),
            "badge": str(script.get("badge") or ""),
            "total_dur": round(total_dur, 3),
            "is_green": is_green,
            "scenes": timeline_scenes,
        },
        ensure_ascii=False,
    ).replace("</", "<\\/")
    chars_json = json.dumps(chars_b64, ensure_ascii=False).replace("</", "<\\/")

    tpl = r"""<!DOCTYPE html>
<html lang="th">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=720, height=1280, initial-scale=1.0" />
  <title>__TITLE__</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+Thai:wght@500;600;700&family=Kanit:wght@500;600;700&display=swap" rel="stylesheet" />
  <script src="https://cdn.jsdelivr.net/npm/gsap@3/dist/gsap.min.js"></script>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    html, body {
      width: 720px; height: 1280px; overflow: hidden;
      background: __ROOT_BG__;
      font-family: "IBM Plex Sans Thai", "Kanit", sans-serif;
      -webkit-font-smoothing: antialiased;
    }
    #stage { position: relative; width: 720px; height: 1280px; overflow: hidden; background: __ROOT_BG__; }
    #shots-layer { position: absolute; inset: 0; z-index: 1; display: __BG_DISP__; }
    .clip { position: absolute; inset: 0; overflow: hidden; }
    .scene-inner { position: absolute; inset: 0; opacity: 0; visibility: hidden; }
    .shot-img { position: absolute; inset: -6%; width: 112%; height: 112%; object-fit: cover; filter: saturate(1.06) brightness(0.95); }
    #scrim {
      position: absolute; inset: 0; z-index: 8; pointer-events: none; display: __BG_DISP__;
      background:
        linear-gradient(to bottom, rgba(10, 14, 24, 0.42) 0%, rgba(10, 14, 24, 0.0) 16%),
        linear-gradient(to top, rgba(8, 12, 22, 0.92) 0%, rgba(8, 12, 22, 0.60) 22%, rgba(8, 12, 22, 0.0) 44%);
    }
    #top-progress-track {
      position: absolute; top: 52px; left: 38px; right: 38px; height: 4px;
      background: rgba(255, 255, 255, 0.24); z-index: 15; overflow: hidden; border-radius: 4px; display: __BG_DISP__;
    }
    #top-progress-bar { width: 100%; height: 100%; background: linear-gradient(90deg, #facc15, #fef08a); transform-origin: left center; }
    #topic-pill {
      position: absolute; top: 70px; left: 38px; z-index: 16; display: __BG_DISP__;
      padding: 6px 18px; border-radius: 999px;
      background: rgba(15, 23, 42, 0.76); backdrop-filter: blur(10px);
      border: 1.5px solid rgba(250, 204, 21, 0.60);
      color: #fde047; font-size: 18px; font-weight: 700;
    }
    #cards-layer {
      position: absolute; top: 122px; left: 36px; right: 36px; z-index: 22; pointer-events: none; display: __BG_DISP__;
    }
    .glass-card {
      position: absolute; top: 0; left: 0; width: 100%; height: auto;
      padding: 16px 20px 12px; border-radius: 20px;
      background: rgba(253, 250, 244, 0.92);
      backdrop-filter: blur(16px); -webkit-backdrop-filter: blur(16px);
      border: 2px solid rgba(234, 179, 8, 0.78);
      box-shadow: 0 14px 32px rgba(8, 12, 24, 0.34);
      opacity: 0; visibility: hidden;
    }
    .gc-head {
      font-size: 22px; font-weight: 700; color: #0f172a;
      padding-bottom: 8px; border-bottom: 2px solid rgba(234, 179, 8, 0.42); margin-bottom: 10px;
    }
    .gc-item { display: flex; align-items: center; gap: 12px; margin-bottom: 8px; }
    .gc-num {
      min-width: 30px; height: 30px; border-radius: 9px;
      background: #facc15; color: #0f172a; font-size: 15px; font-weight: 800;
      display: flex; align-items: center; justify-content: center; flex-shrink: 0;
    }
    .gc-txt { font-size: 20px; line-height: 1.3; font-weight: 600; color: #1e293b; }
    #walk-stage {
      position: absolute; left: 0; right: 0; bottom: 242px; height: 420px;
      z-index: 20; pointer-events: none;
      display: flex; align-items: flex-end; justify-content: space-between;
      padding: 0 18px;
    }
    .walk-actor { position: relative; width: 325px; height: 410px; transform-origin: center bottom; }
    .walk-actor.face-right .sprite-frame { transform: scaleX(-1); }
    .sprite-stack { position: relative; width: 100%; height: 100%; transform-origin: center bottom; }
    .sprite-frame {
      position: absolute; inset: 0; width: 100%; height: 100%;
      object-fit: contain; object-position: bottom center;
      filter: drop-shadow(0 16px 24px rgba(0,0,0,0.48));
    }
    .emote-pop {
      position: absolute; top: 10px; right: 32px; font-size: 44px;
      opacity: 0; transform: scale(0.4); filter: drop-shadow(0 4px 10px rgba(0,0,0,0.45));
    }
    #sub-layer {
      position: absolute; left: 22px; right: 22px; bottom: 86px; min-height: 145px;
      display: flex; flex-direction: column; justify-content: flex-end; align-items: center;
      text-align: center; z-index: 40; pointer-events: none;
    }
    .sub-block {
      position: absolute; bottom: 0; left: 0; right: 0;
      display: flex; flex-direction: column; align-items: center;
      opacity: 0; visibility: hidden;
    }
    .sub-speaker {
      display: inline-flex; align-items: center;
      padding: 5px 18px; border-radius: 999px; margin-bottom: 8px;
      background: rgba(15, 23, 42, 0.92); color: #fde047;
      border: 1.5px solid rgba(250, 204, 21, 0.7);
      font-size: 20px; font-weight: 700;
    }
    .sub-text {
      font-size: 32px; font-weight: 700; line-height: 1.44; color: #ffffff;
      paint-order: stroke fill;
      -webkit-text-stroke: 5px rgba(10, 14, 24, 0.95);
      text-shadow: 0 4px 14px rgba(0, 0, 0, 0.85);
      background: rgba(10, 14, 24, 0.64); backdrop-filter: blur(8px);
      padding: 10px 22px; border-radius: 18px;
      border: 1px solid rgba(255, 255, 255, 0.18);
      display: inline-block; max-width: 95%;
    }
  </style>
</head>
<body>
  <div id="stage" data-composition-id="ep_stage" data-start="0" data-duration="__DUR__" data-width="720" data-height="1280">
    <div id="shots-layer"></div>
    <div id="scrim"></div>
    <div id="top-progress-track"><div id="top-progress-bar"></div></div>
    <div id="topic-pill">__BADGE__</div>
    <div id="cards-layer"></div>
    <div id="walk-stage"></div>
    <div id="sub-layer"></div>
  </div>
  <script>
    const DATA = __PAYLOAD__;
    const CHAR_PNG_MAP = __CHARS__;
    const shotsLayer = document.getElementById("shots-layer");
    const cardsLayer = document.getElementById("cards-layer");
    const subLayer = document.getElementById("sub-layer");
    const walkStage = document.getElementById("walk-stage");
    const EMOTE_BY_MOOD = { tense: "💢", sad: "💧", calm: "✨", warm: "✨", epiphany: "💡", question: "❓" };

    function renderActorHtml(kind) {
      const baseSrc = CHAR_PNG_MAP[kind] || "";
      const talkSrc = CHAR_PNG_MAP[kind + "_talk"] || "";
      const blinkSrc = CHAR_PNG_MAP[kind + "_blink"] || "";
      let imgs = '<img class="sprite-frame sp-base" src="' + baseSrc + '" style="opacity:1;" />';
      if (talkSrc) imgs += '<img class="sprite-frame sp-talk" src="' + talkSrc + '" style="opacity:0;" />';
      if (blinkSrc) imgs += '<img class="sprite-frame sp-blink" src="' + blinkSrc + '" style="opacity:0;z-index:5;" />';
      return '<div class="actor-bob sprite-stack">' + imgs + '<div class="emote-pop">✨</div></div>';
    }

    const leftActor = document.createElement("div");
    leftActor.className = "walk-actor face-right";
    leftActor.innerHTML = renderActorHtml("friend");
    const rightActor = document.createElement("div");
    rightActor.className = "walk-actor";
    rightActor.innerHTML = renderActorHtml("ton");
    walkStage.appendChild(leftActor);
    walkStage.appendChild(rightActor);

    window.__timelines = window.__timelines || {};
    const tl = gsap.timeline({ paused: true });

    if (!DATA.is_green) {
      tl.fromTo("#top-progress-bar", { scaleX: 0 }, { scaleX: 1, duration: DATA.total_dur, ease: "none" }, 0);
    }

    const talkWindows = [[], []];
    (DATA.scenes || []).forEach((sc) => {
      const s0 = Number(sc.start || 0);
      const s1 = s0 + Number(sc.dur || 0);
      if (sc.speaker === "friend") talkWindows[0].push([s0 - 0.04, s1 + 0.04]);
      if (sc.speaker === "ton") talkWindows[1].push([s0 - 0.04, s1 + 0.04]);
    });
    const isTalkingAt = (ai, t) => talkWindows[ai].some(([a, b]) => t >= a && t <= b);

    [leftActor, rightActor].forEach((act, ai) => {
      const spBlink = act.querySelector(".sp-blink");
      if (spBlink) {
        for (let bt = 1.5 + ai * 1.2; bt < DATA.total_dur - 0.3; bt += 3.3) {
          if (isTalkingAt(ai, bt)) continue;
          tl.set(spBlink, { opacity: 1 }, bt);
          tl.set(spBlink, { opacity: 0 }, bt + 0.13);
        }
      }
    });

    let shotCounter = 0;
    (DATA.scenes || []).forEach((sc, scIdx) => {
      const scStart = Number(sc.start || 0);
      const scDur = Number(sc.dur || 3.5);
      const isLeftSpk = (sc.speaker === "friend");
      const isRightSpk = (sc.speaker === "ton");

      tl.to(leftActor, { scale: isLeftSpk ? 1.07 : 0.90, opacity: isRightSpk ? 0.72 : 1.0, y: isLeftSpk ? -8 : 10, duration: 0.25, ease: "power2.out" }, scStart);
      tl.to(rightActor, { scale: isRightSpk ? 1.07 : 0.90, opacity: isLeftSpk ? 0.72 : 1.0, y: isRightSpk ? -8 : 10, duration: 0.25, ease: "power2.out" }, scStart);

      const talkAct = isLeftSpk ? leftActor : rightActor;
      const bobEl = talkAct.querySelector(".actor-bob");
      const emoteEl = talkAct.querySelector(".emote-pop");
      const spBase = talkAct.querySelector(".sp-base");
      const spTalk = talkAct.querySelector(".sp-talk");

      if (emoteEl && (sc.mood === "question" || sc.mood === "epiphany" || sc.mood === "tense")) {
        tl.set(emoteEl, { textContent: EMOTE_BY_MOOD[sc.mood] || "✨" }, scStart);
        tl.fromTo(emoteEl, { opacity: 0, scale: 0.4, y: 12 }, { opacity: 1, scale: 1.08, y: -4, duration: 0.26, ease: "back.out(2)" }, scStart + 0.05);
        tl.to(emoteEl, { opacity: 0, y: -16, duration: 0.26, ease: "power2.in" }, scStart + Math.min(scDur - 0.15, 1.5));
      }

      const beats = Math.max(2, Math.floor((scDur - 0.15) / 0.22));
      for (let b = 0; b < beats; b++) {
        const bt = scStart + b * 0.22;
        const isOpen = (b % 2 === 0);
        if (spTalk) {
          tl.set(spTalk, { opacity: isOpen ? 1 : 0 }, bt);
          if (spBase) tl.set(spBase, { opacity: isOpen ? 0 : 1 }, bt);
        }
        if (bobEl) {
          tl.to(bobEl, { y: isOpen ? -8 : -1, rotation: isOpen ? -1.2 : 1.0, duration: 0.11, ease: "sine.inOut" }, bt);
        }
      }
      if (spTalk) {
        tl.set(spTalk, { opacity: 0 }, scStart + scDur);
        if (spBase) tl.set(spBase, { opacity: 1 }, scStart + scDur);
      }
      if (bobEl) tl.to(bobEl, { y: 0, rotation: 0, duration: 0.14 }, scStart + scDur);

      if (!DATA.is_green) {
        const shots = sc.shots || [];
        const nSh = Math.max(1, shots.length);
        let acc = 0;
        shots.forEach((src, shIdx) => {
          const clip = document.createElement("div");
          clip.className = "clip";
          const inner = document.createElement("div");
          inner.className = "scene-inner";
          const img = document.createElement("img");
          img.className = "shot-img";
          img.src = src;
          inner.appendChild(img);
          clip.appendChild(inner);
          shotsLayer.appendChild(clip);

          const shDur = scDur / nSh;
          const sStart = scStart + acc;
          const sEnd = sStart + shDur;
          acc += shDur;
          const mv = (shotCounter++) % 4;
          if (mv === 0) tl.fromTo(img, { scale: 1.03, x: 0, y: 0 }, { scale: 1.09, x: -6, y: -4, duration: shDur + 0.35, ease: "sine.inOut" }, sStart);
          else if (mv === 1) tl.fromTo(img, { scale: 1.09, x: 6, y: -4 }, { scale: 1.03, x: -4, y: 4, duration: shDur + 0.35, ease: "sine.inOut" }, sStart);
          else if (mv === 2) tl.fromTo(img, { scale: 1.06, x: -14, y: 0 }, { scale: 1.06, x: 14, y: -3, duration: shDur + 0.35, ease: "sine.inOut" }, sStart);
          else tl.fromTo(img, { scale: 1.06, x: 14, y: -4 }, { scale: 1.04, x: -12, y: 4, duration: shDur + 0.35, ease: "sine.inOut" }, sStart);

          if (scIdx === 0 && shIdx === 0) {
            tl.set(inner, { autoAlpha: 1 }, 0);
          } else {
            tl.fromTo(inner, { autoAlpha: 0 }, { autoAlpha: 1, duration: 0.34, ease: "power2.out" }, Math.max(0, sStart - 0.14));
          }
          const isLastEver = (scIdx === DATA.scenes.length - 1 && shIdx === nSh - 1);
          if (!isLastEver) tl.set(inner, { autoAlpha: 0 }, sEnd + 0.36);
        });

        if (sc.bullet_card && sc.bullet_card.length) {
          const card = document.createElement("div");
          card.className = "glass-card";
          const head = document.createElement("div");
          head.className = "gc-head";
          head.textContent = sc.caption_pop || DATA.badge || "สรุปสั้นๆ";
          card.appendChild(head);
          sc.bullet_card.slice(0, 3).forEach((btxt, bi) => {
            const row = document.createElement("div");
            row.className = "gc-item";
            const num = document.createElement("div");
            num.className = "gc-num";
            num.textContent = String(bi + 1).padStart(2, "0");
            const txt = document.createElement("div");
            txt.className = "gc-txt";
            txt.textContent = btxt;
            row.appendChild(num);
            row.appendChild(txt);
            card.appendChild(row);
          });
          cardsLayer.appendChild(card);
          tl.fromTo(card, { y: 16, scale: 0.96, autoAlpha: 0 }, { y: 0, scale: 1, autoAlpha: 1, duration: 0.32, ease: "power3.out" }, scStart + 0.08);
          tl.to(card, { y: -10, autoAlpha: 0, duration: 0.28, ease: "power2.in" }, Math.max(scStart + 0.7, scStart + scDur - 0.26));
        }
      }

      const spkLabel = isLeftSpk ? "เพื่อน" : "พี่ต้น";
      (sc.subtitles || []).forEach((sub) => {
        const block = document.createElement("div");
        block.className = "sub-block";
        const spkEl = document.createElement("div");
        spkEl.className = "sub-speaker";
        spkEl.textContent = spkLabel;
        const txtEl = document.createElement("div");
        txtEl.className = "sub-text";
        txtEl.innerHTML = sub.html;
        block.appendChild(spkEl);
        block.appendChild(txtEl);
        subLayer.appendChild(block);

        const st = Number(sub.s || 0);
        const et = Number(sub.e || st + 1);
        const sd = Math.max(0.22, et - st);
        const fi = Math.min(0.14, sd * 0.24);
        const fo = Math.min(0.14, sd * 0.22);
        tl.fromTo(block, { y: 10, autoAlpha: 0 }, { y: 0, autoAlpha: 1, duration: fi, ease: "power2.out" }, st);
        tl.to(block, { y: -4, autoAlpha: 0, duration: fo, ease: "power2.in" }, Math.max(st + fi, et - fo));
      });
    });

    tl.to({}, { duration: 0.01 }, DATA.total_dur);
    window.__timelines["ep_stage"] = tl;
    if (!window.__HYPERFRAMES__) tl.play();
  </script>
</body>
</html>
"""
    return (
        tpl.replace("__TITLE__", title_safe)
        .replace("__BADGE__", badge_safe)
        .replace("__DUR__", f"{total_dur:.3f}")
        .replace("__ROOT_BG__", "#00FF00" if is_green else "#0a0e18")
        .replace("__BG_DISP__", "none" if is_green else "block")
        .replace("__PAYLOAD__", payload_json)
        .replace("__CHARS__", chars_json)
    )


def build_freestyle_bundle(script: Dict[str, Any], out_dir: Path, bg_mode: str = "AI_ANIME_BG") -> Dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    assets_dir = out_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    work_dir = REPO_ROOT / "_tonfree_work"
    work_dir.mkdir(parents=True, exist_ok=True)

    ep_code = str(script.get("episode_id") or "TONFREE_EP").strip()
    scenes = script.get("scenes") or []
    assert scenes, "ไม่มีซีนในสคริปต์ TON_FREESTYLE_TALK"
    keys = _get_gemini_keys()

    scene_wavs: List[Path] = []
    engines: List[str] = []
    for idx, sc in enumerate(scenes, start=1):
        spk = "friend" if str(sc.get("speaker") or "").lower().startswith("f") else "ton"
        sc["speaker"] = spk
        wp = work_dir / f"s{idx:02d}_{spk}.wav"
        _, eng = _synthesize_scene_voice_verified(str(sc.get("text") or ""), spk, wp, keys, idx)
        scene_wavs.append(wp)
        engines.append(eng)

    master_wav = out_dir / "master_audio.wav"
    starts, durs, total_dur = _build_master_audio(scene_wavs, master_wav, work_dir)

    shot_jobs: List[Tuple[int, int, str]] = []
    g_i = 0
    for sc_i, sc in enumerate(scenes, start=1):
        raw_shots = sc.get("shots") if isinstance(sc.get("shots"), list) else []
        prompts = [str(p).strip() for p in raw_shots if str(p).strip()][:1] or [
            "Sunlit modern campus walkway lined with green trees and soft golden morning sky"
        ]
        for pr in prompts:
            g_i += 1
            shot_jobs.append((g_i, sc_i, pr))

    shot_files: Dict[int, Path] = {}
    if bg_mode != "GREEN_SCREEN":
        print(f"🎨 [TON_FREESTYLE V10.5] กำลังเจนฉากหลัง Clean Lo-Fi {len(shot_jobs)} ภาพ...", flush=True)
        with ThreadPoolExecutor(max_workers=min(6, max(1, len(shot_jobs)))) as pool:
            futs = {pool.submit(_generate_clean_bg_shot, pr, assets_dir / f"bg_{gi:02d}.jpg", gi): gi for (gi, _, pr) in shot_jobs}
            for fut in as_completed(futs):
                gi = futs[fut]
                try:
                    if fut.result():
                        shot_files[gi] = assets_dir / f"bg_{gi:02d}.jpg"
                except Exception:
                    pass

    timeline_scenes: List[Dict[str, Any]] = []
    for sc_i, (sc, st, du) in enumerate(zip(scenes, starts, durs), start=1):
        sc_shots = []
        for (gi, owner_sc, _) in shot_jobs:
            if owner_sc == sc_i and gi in shot_files and shot_files[gi].exists():
                sc_shots.append("data:image/jpeg;base64," + base64.b64encode(shot_files[gi].read_bytes()).decode("ascii"))
        timeline_scenes.append({
            "id": sc_i,
            "speaker": sc["speaker"],
            "mood": str(sc.get("mood") or "warm").lower(),
            "start": round(st, 3),
            "dur": round(du, 3),
            "caption_pop": str(sc.get("caption_pop") or ""),
            "bullet_card": [str(b).strip() for b in (sc.get("bullet_card") or []) if str(b).strip()],
            "shots": sc_shots,
            "subtitles": _split_sub_cues(str(sc.get("text") or ""), st, du),
        })

    chars_b64 = _load_ton_friend_b64()
    html_str = build_freestyle_walk_html(script, timeline_scenes, total_dur, chars_b64=chars_b64, bg_mode=bg_mode)
    (out_dir / "index.html").write_text(html_str, encoding="utf-8")

    final_mp4_path = REPO_ROOT / f"{ep_code}.mp4"
    caption = (
        f"💬 [{ep_code}] {script.get('title', 'พี่ต้น & เพื่อน')}\n"
        f"✨ โหมด: พี่ต้น & เพื่อน ฟรีสไตล์ V10.5\n\n"
        f"{script.get('hashtags', '#พี่ต้นและเพื่อน')}"
    )

    meta = {
        "episode_id": ep_code,
        "episode_code": ep_code,
        "story_mode": "TON_FREESTYLE_TALK",
        "title": str(script.get("title") or ep_code),
        "hashtags": str(script.get("hashtags") or "#พี่ต้นและเพื่อน"),
        "caption": caption,
        "width": HF_W,
        "height": HF_H,
        "fps": HF_FPS,
        "total_duration": round(total_dur, 3),
        "audio_wav": str(master_wav.resolve()),
        "final_mp4": str(final_mp4_path.resolve()),
        "bg_mode": bg_mode,
        "bg_shots_ok": len(shot_files),
        "voice_engines": sorted(set(engines)),
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        core.write_gh_env_multiline("DHARMA_MP4", str(final_mp4_path.resolve()))
        core.write_gh_env_multiline("DHARMA_CAPTION", caption)
    except Exception:
        pass
    print(f"✅ [TON_FREESTYLE V10.5] พร้อมเรนเดอร์: {ep_code} | {total_dur:.2f}s | ฉากหลัง {len(shot_files)}/{len(shot_jobs)} ภาพ", flush=True)
    return meta


def main() -> None:
    custom_prompt = (os.environ.get("CUSTOM_PROMPT") or os.environ.get("INPUT_CUSTOM_PROMPT") or "").strip()
    ep_query = (os.environ.get("EP_QUERY") or os.environ.get("INPUT_EP_QUERY") or "").strip()
    topic = custom_prompt or ep_query
    bg_mode = _detect_bg_mode(topic)
    script = generate_freestyle_script(topic)
    build_freestyle_bundle(script, HF_PROJECT_DIR, bg_mode=bg_mode)


if __name__ == "__main__":
    main()
