# -*- coding: utf-8 -*-
# Anime-Studio-Factory V10.3 — TON_FREESTYLE_TALK Engine
# โหมดแยกอิสระ: "💬 พี่ต้น & เพื่อน ฟรีสไตล์ (คุยได้ทุกเรื่อง)"
from __future__ import annotations

import asyncio
import base64
import html as html_lib
import json
import os
import re
import subprocess
import sys
import wave
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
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
HF_W, HF_H, HF_FPS = 720, 1280, 24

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
    "www.ms.crru.ac.th": "เว็บไซต์คณะวิทยาการจัดการ",
}


def normalize_freestyle_tts(text: str) -> str:
    s = str(text or "").strip()
    for k, v in PRONUNCIATION_MAP.items():
        s = s.replace(k, v)
    return re.sub(r"\s+", " ", s).strip()


def _get_gemini_keys() -> List[str]:
    raw = os.environ.get("GEMINI_API_KEYS", "") or os.environ.get("GEMINI_API_KEY", "")
    keys = [k.strip() for k in re.split(r"[\s,;]+", raw) if k.strip() and not k.strip().endswith("NOXA")]
    return list(dict.fromkeys(keys))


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
    cdir = REPO_ROOT / "assets" / "characters"
    if not cdir.exists():
        cdir = REPO_ROOT / "assets" / "characters_github" / "active_rig"
    out: Dict[str, str] = {}
    if not cdir.exists():
        return out
    for stem in ("ton", "ton_talk", "ton_blink", "ton_step", "friend", "friend_talk", "friend_blink", "friend_step"):
        p = cdir / f"{stem}.png"
        if p.exists() and p.stat().st_size > 1500:
            out[stem] = "data:image/png;base64," + base64.b64encode(p.read_bytes()).decode("ascii")
    return out


def _detect_theme(custom_prompt: str) -> str:
    env_t = os.environ.get("FREESTYLE_BG_THEME", "").strip().upper()
    if env_t in ("GREEN_SCREEN", "CLEAN_BLUE_GOLD", "CLEAN_CREAM_MODERN"):
        return env_t
    low = custom_prompt.lower()
    if any(w in low for w in ("ฉากเขียว", "green screen", "greenscreen", "chroma")):
        return "GREEN_SCREEN"
    if any(w in low for w in ("ครีม", "มินิมอล", "cream", "pastel")):
        return "CLEAN_CREAM_MODERN"
    return "CLEAN_BLUE_GOLD"


def generate_freestyle_script(topic: str) -> Dict[str, Any]:
    keys = _get_gemini_keys()
    now_th = datetime.now(timezone(timedelta(hours=7)))
    ep_id = "TONFREE-" + now_th.strftime("%m%d-%H%M")

    if not topic.strip():
        topic = (
            "เอ้ออ พี่ต้นครับ ทำไมต้องคณะวิทยาการจัดการ มรภ.เชียงราย สาขาผู้ประกอบการยุคเศรษฐกิจดิจิทัล (DEE)? "
            "อธิบายแนวทางการเรียนเน้นลงมือทำจริง หลักสูตร บธ.บ. 2568 ห้องสมุด/ห้องคอม และ 4 สายอาชีพหลังเรียนจบ"
        )

    prompt = (
        "คุณคือนักเขียนบทวิดีโอสั้นสไตล์รุ่นพี่รุ่นน้องคุยกันแบบเป็นธรรมชาติ สนุก กระชับ ไม่เป็นทางการจนน่าเบื่อ\n"
        "ตัวละครมี 2 คน:\n"
        "- friend (เพื่อน/รุ่นน้อง): ขี้สงสัย ถามแทนคนดู เริ่มต้นแบบเป็นกันเอง เช่น เอ้ออ พี่ต้นครับ...\n"
        "- ton (พี่ต้น/รุ่นพี่): อบอุ่น ฉลาด ตอบตรงประเด็น อธิบายเรื่องยากให้เข้าใจง่าย\n\n"
        f"โจทย์จากผู้ใช้: {topic}\n\n"
        "กฎการเขียน:\n"
        "1. เขียนบทสนทนาโต้ตอบ 6-8 บรรทัด (สลับ friend กับ ton ความยาวรวมประมาณ 35-55 วินาที)\n"
        "2. ห้ามใส่หัวข้อธรรมะหรือคำว่า ธรรมใกล้ใจ ยกเว้นโจทย์สั่งเอง\n"
        "3. แต่ละบรรทัดระบุการ์ดหัวข้อสั้นๆ (cards) 1-3 ข้อที่จะเด้งขึ้นมาบนหน้าจอให้คนดูอ่านง่ายแทนภาพคน AI\n"
        "4. ภาษาพูดธรรมชาติ กระชับ บรรทัดละไม่เกิน 2 ประโยค\n\n"
        "ตอบเป็น JSON OBJECT เดียวตามโครงสร้างนี้เท่านั้น:\n"
        "{\n"
        f'  "episode_id": "{ep_id}",\n'
        '  "badge": "ป้ายหัวข้อสั้นๆ ด้านบน เช่น MS CRRU • DEE",\n'
        '  "title": "ชื่อคลิปภาษาไทยสั้นๆ",\n'
        '  "turns": [\n'
        "    {\n"
        '      "speaker": "friend หรือ ton",\n'
        '      "text": "บทพูดภาษาไทย",\n'
        '      "section_tag": "แท็กหมวด เช่น แนวทางการเรียนการสอน • LEARNING BY DOING",\n'
        '      "cards": [\n'
        '        {"num": "01", "title": "หัวข้อสั้นๆ", "sub": "คำอธิบาย 1 บรรทัด"}\n'
        "      ]\n"
        "    }\n"
        "  ]\n"
        "}\n"
    )

    for mdl in ("gemini-2.5-flash", "gemini-3.1-flash-lite"):
        for k_i, key in enumerate(keys[:6], start=1):
            try:
                print(f"💬 [TON_FREESTYLE] กำลังคิดบทสนทนาด้วย {mdl} (Key#{k_i})...", flush=True)
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={key}",
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"temperature": 0.65, "responseMimeType": "application/json"},
                    },
                    timeout=50,
                )
                if r.status_code != 200:
                    continue
                txt = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts", [{}])[0].get("text", ""))
                data = _parse_json_obj(txt)
                if isinstance(data.get("turns"), list) and len(data["turns"]) >= 2:
                    data["episode_id"] = ep_id
                    data["story_mode"] = "TON_FREESTYLE_TALK"
                    return data
            except Exception as ex:
                print(f"⚠️ [{mdl} K#{k_i}] {str(ex)[:80]}", flush=True)

    return {
        "episode_id": ep_id,
        "story_mode": "TON_FREESTYLE_TALK",
        "badge": "MS CRRU • DEE",
        "title": "ทำไมต้องเด็ก DEE คณะวิทยาการจัดการ มรภ.เชียงราย?",
        "turns": [
            {
                "speaker": "friend",
                "text": "เอ้ออ พี่ต้นครับ ทำไมต้องคณะวิทยาการจัดการ สาขาผู้ประกอบการยุคเศรษฐกิจดิจิทัลด้วยอ่ะครับ?",
                "section_tag": "ทำไมต้องเด็ก DEE • MS CRRU",
                "cards": [{"num": "01", "title": "ผู้ประกอบการยุคเศรษฐกิจดิจิทัล (DEE)", "sub": "วุฒิ บธ.บ. หลักสูตรปรับปรุง พ.ศ. 2568"}],
            },
            {
                "speaker": "ton",
                "text": "เพราะที่นี่ไม่ได้นั่งเรียนแค่ทฤษฎีครับน้อง แต่ฝึกคิดแบบเจ้าของธุรกิจจริง ครบทั้งการตลาด การเงิน และเครื่องมือดิจิทัลเลย!",
                "section_tag": "แนวทางการเรียนการสอน • LEARNING BY DOING",
                "cards": [
                    {"num": "01", "title": "สร้างทักษะผู้ประกอบการยุคใหม่", "sub": "ฝึกคิด วิเคราะห์ และลงมือทำจริง"},
                    {"num": "02", "title": "บริหารจัดการ & วิเคราะห์เศรษฐกิจดิจิทัล", "sub": "วางแผนกลยุทธ์ธุรกิจอย่างเป็นระบบ"},
                    {"num": "03", "title": "สร้างตัวตน & ต่อยอดธุรกิจออนไลน์", "sub": "ใช้เครื่องมือดิจิทัลปั้นแบรนด์ให้โตจริง"},
                ],
            },
            {
                "speaker": "friend",
                "text": "โห เจ๋งเลยพี่ต้น! แล้วถ้าเรียนจบ DEE ไป จะต่อยอดทำอาชีพอะไรได้บ้างอ่ะครับ?",
                "section_tag": "CAREER PATHS • จบไปทำอะไรได้บ้าง?",
                "cards": [{"num": "01", "title": "เจ้าของธุรกิจ / Startup / ธุรกิจออนไลน์", "sub": "พร้อมเริ่มปั้นแบรนด์ของตัวเอง"}],
            },
            {
                "speaker": "ton",
                "text": "ไปได้กว้างมากครับ ทั้งเจ้าของธุรกิจ สตาร์ทอัพ นักการตลาดดิจิทัล ครีเอเตอร์ นักวิเคราะห์ข้อมูลธุรกิจ ไปจนถึงสายอีคอมเมิร์ซเลย!",
                "section_tag": "CAREER PATHS • จบไปทำอะไรได้บ้าง?",
                "cards": [
                    {"num": "01", "title": "เจ้าของธุรกิจ / Startup / ธุรกิจออนไลน์", "sub": "สร้างธุรกิจและแบรนด์ของตัวเอง"},
                    {"num": "02", "title": "นักการตลาดดิจิทัล & Content Creator", "sub": "วางแคมเปญและปั้นช่องออนไลน์"},
                    {"num": "03", "title": "นักวิเคราะห์ธุรกิจ & ข้อมูลเศรษฐกิจดิจิทัล", "sub": "วิเคราะห์ข้อมูลเพื่อตัดสินใจธุรกิจ"},
                    {"num": "04", "title": "ที่ปรึกษาธุรกิจ & สายงาน E-Commerce", "sub": "ดูแลระบบขายออนไลน์ครบวงจร"},
                ],
            },
        ],
    }


def _tts_gemini_wav(text: str, voice_name: str, out_wav: Path) -> bool:
    keys = _get_gemini_keys()
    if not keys:
        return False
    tts_txt = normalize_freestyle_tts(text)
    for mdl in ("gemini-2.5-flash-preview-tts",):
        for key in keys[:5]:
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={key}",
                    json={
                        "contents": [{"parts": [{"text": f"อ่านออกเสียงภาษาไทยอย่างเป็นธรรมชาติ สดใส ชัดเจน ไม่ต้องเพิ่มคำใดๆ: {tts_txt}"}]}],
                        "generationConfig": {
                            "responseModalities": ["AUDIO"],
                            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice_name}}},
                        },
                    },
                    timeout=45,
                )
                if r.status_code != 200:
                    continue
                parts = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
                for pt in parts:
                    inl = pt.get("inlineData") or {}
                    b64 = inl.get("data")
                    if b64:
                        pcm = base64.b64decode(b64)
                        if len(pcm) > 4000:
                            with wave.open(str(out_wav), "wb") as wf:
                                wf.setnchannels(1)
                                wf.setsampwidth(2)
                                wf.setframerate(24000)
                                wf.writeframes(pcm)
                            return True
            except Exception:
                continue
    return False


def _tts_edge_wav(text: str, speaker: str, out_wav: Path) -> bool:
    import edge_tts

    tts_txt = normalize_freestyle_tts(text)
    voice = "th-TH-NiwatNeural"
    pitch = "+0Hz" if speaker == "ton" else "+14Hz"
    rate = "+6%" if speaker == "ton" else "+10%"
    tmp_mp3 = out_wav.with_suffix(".mp3")

    async def _run():
        comm = edge_tts.Communicate(tts_txt, voice=voice, rate=rate, pitch=pitch)
        await comm.save(str(tmp_mp3))

    asyncio.run(_run())
    if tmp_mp3.exists() and tmp_mp3.stat().st_size > 1000:
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(tmp_mp3), "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", str(out_wav)],
            check=True,
        )
        tmp_mp3.unlink(missing_ok=True)
        return True
    return False


def _synthesize_turn_audio(text: str, speaker: str, out_wav: Path) -> Tuple[float, str]:
    voice_name = "Charon" if speaker == "ton" else "Puck"
    engine = "GeminiTTS"
    if not _tts_gemini_wav(text, voice_name, out_wav):
        engine = "EdgeTTS"
        _tts_edge_wav(text, speaker, out_wav)
    with wave.open(str(out_wav), "rb") as wf:
        dur = wf.getnframes() / float(wf.getframerate() or 24000)
    return max(1.2, dur), engine


def _concat_wavs_with_gaps(wav_list: List[Path], out_wav: Path, gap_sec: float = 0.22) -> List[Tuple[float, float]]:
    sr = 24000
    gap_samples = np.zeros(int(sr * gap_sec), dtype=np.int16)
    all_pcm: List[np.ndarray] = []
    spans: List[Tuple[float, float]] = []
    cur = 0.0
    for idx, wp in enumerate(wav_list):
        with wave.open(str(wp), "rb") as wf:
            raw = wf.readframes(wf.getnframes())
            arr = np.frombuffer(raw, dtype=np.int16)
        dur = len(arr) / float(sr)
        spans.append((cur, cur + dur))
        all_pcm.append(arr)
        cur += dur
        if idx < len(wav_list) - 1:
            all_pcm.append(gap_samples)
            cur += gap_sec
    merged = np.concatenate(all_pcm) if all_pcm else np.zeros(sr, dtype=np.int16)
    raw_out = out_wav.with_name(out_wav.stem + "_raw.wav")
    with wave.open(str(raw_out), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(merged.tobytes())
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error", "-i", str(raw_out),
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
            "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le",
            str(out_wav),
        ],
        check=True,
    )
    raw_out.unlink(missing_ok=True)
    return spans


def _split_sub_lines(text: str, max_chars: int = 24) -> List[str]:
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(clean) <= max_chars:
        return [clean]
    try:
        from pythainlp.tokenize import word_tokenize
        words = word_tokenize(clean, engine="newmm")
    except Exception:
        words = list(clean)
    lines: List[str] = []
    buf = ""
    for w in words:
        if buf and len(buf) + len(w) > max_chars:
            lines.append(buf.strip())
            buf = w
        else:
            buf += w
    if buf.strip():
        lines.append(buf.strip())
    return lines


def build_freestyle_html(
    script: Dict[str, Any],
    spans: List[Tuple[float, float]],
    theme: str,
    chars_b64: Dict[str, str],
) -> str:
    total_dur = max(2.0, (spans[-1][1] if spans else 5.0) + 0.35)
    badge_txt = html_lib.escape(str(script.get("badge") or "TON & FRIEND"))
    title_txt = html_lib.escape(str(script.get("title") or "Ton Freestyle Talk"))

    bg_css = (
        "background: #00FF00;"
        if theme == "GREEN_SCREEN"
        else (
            "background: linear-gradient(180deg, #FBF8F1 0%, #F2ECE0 100%);"
            if theme == "CLEAN_CREAM_MODERN"
            else "background: radial-gradient(circle at 50% 18%, #103263 0%, #081A38 55%, #050F24 100%);"
        )
    )
    card_bg = "rgba(255,255,255,0.92)" if theme == "CLEAN_CREAM_MODERN" else "rgba(12, 34, 72, 0.88)"
    card_txt = "#1E293B" if theme == "CLEAN_CREAM_MODERN" else "#F8FAFC"
    card_sub = "#475569" if theme == "CLEAN_CREAM_MODERN" else "#CBD5E1"
    card_border = "#D97706" if theme == "CLEAN_CREAM_MODERN" else "#FACC15"
    disp_ui = "none" if theme == "GREEN_SCREEN" else "block"
    disp_cards = "none" if theme == "GREEN_SCREEN" else "flex"

    turns_payload = []
    for idx, turn in enumerate(script.get("turns") or []):
        t0, t1 = spans[idx]
        spk = "friend" if str(turn.get("speaker") or "").lower().startswith("f") else "ton"
        turns_payload.append({
            "speaker": spk,
            "start": round(t0, 3),
            "end": round(t1, 3),
            "section_tag": str(turn.get("section_tag") or badge_txt),
            "cards": turn.get("cards") or [],
            "sub_chunks": _split_sub_lines(str(turn.get("text") or ""), max_chars=24),
        })

    data_json = json.dumps({"turns": turns_payload, "chars": chars_b64, "theme": theme}, ensure_ascii=False).replace("</", "<\/")

    tpl = r"""<!DOCTYPE html>
<html lang="th">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=720, height=1280, initial-scale=1" />
<title>__TITLE__</title>
<script src="https://cdnjs.cloudflare.com/ajax/libs/gsap/3.12.5/gsap.min.js"></script>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body {
    width: 720px; height: 1280px; overflow: hidden;
    font-family: "Kanit", "Noto Sans Thai", sans-serif;
    __BG_CSS__
  }
  #stage { position: relative; width: 720px; height: 1280px; overflow: hidden; }
  .grid-bg {
    position: absolute; inset: 0;
    background-image: linear-gradient(rgba(255,255,255,0.04) 1px, transparent 1px),
                      linear-gradient(90deg, rgba(255,255,255,0.04) 1px, transparent 1px);
    background-size: 48px 48px;
    display: __DISP_UI__;
  }
  .top-pill {
    position: absolute; top: 44px; left: 42px;
    background: #FACC15; color: #0B1933;
    font-weight: 800; font-size: 24px;
    padding: 10px 24px; border-radius: 999px;
    box-shadow: 0 8px 24px rgba(0,0,0,0.28);
    display: __DISP_UI__;
  }
  #cards-wrap {
    position: absolute; top: 122px; left: 40px; right: 40px;
    display: __DISP_CARDS__;
    flex-direction: column; gap: 14px;
  }
  .kcard {
    display: flex; align-items: center; gap: 16px;
    background: __CARD_BG__; border: 2px solid __CARD_BORDER__;
    border-radius: 20px; padding: 16px 20px;
    box-shadow: 0 10px 26px rgba(0,0,0,0.28);
  }
  .knum {
    min-width: 48px; height: 48px; border-radius: 14px;
    background: #FACC15; color: #0B1933;
    font-weight: 900; font-size: 22px;
    display: flex; align-items: center; justify-content: center;
  }
  .ktitle { font-size: 24px; font-weight: 800; color: __CARD_TXT__; line-height: 1.2; }
  .ksub { font-size: 18px; font-weight: 500; color: __CARD_SUB__; margin-top: 3px; }
  .actors-stage {
    position: absolute; left: 0; right: 0; bottom: 165px; height: 520px;
    display: flex; justify-content: space-between; align-items: flex-end;
    padding: 0 22px;
  }
  .actor-box {
    width: 325px; height: 490px; position: relative;
    display: flex; flex-direction: column; align-items: center; justify-content: flex-end;
    transform-origin: bottom center;
  }
  .actor-box img {
    max-width: 100%; max-height: 460px; object-fit: contain;
    filter: drop-shadow(0 14px 20px rgba(0,0,0,0.45));
  }
  .name-tag {
    margin-top: -12px; z-index: 5;
    padding: 5px 18px; border-radius: 999px;
    font-size: 20px; font-weight: 800;
    background: rgba(15, 23, 42, 0.88); color: #FACC15;
    border: 2px solid rgba(250, 204, 21, 0.65);
  }
  #subtitle-box {
    position: absolute; left: 36px; right: 36px; bottom: 52px;
    text-align: center; font-size: 32px; font-weight: 800; line-height: 1.32;
    color: #FFFFFF;
    text-shadow: -3px -3px 0 #000, 3px -3px 0 #000, -3px 3px 0 #000, 3px 3px 0 #000, 0 6px 14px rgba(0,0,0,0.85);
    min-height: 92px;
  }
</style>
</head>
<body>
<div id="stage">
  <div class="grid-bg"></div>
  <div id="top-pill" class="top-pill">__BADGE__</div>
  <div id="cards-wrap"></div>
  <div class="actors-stage">
    <div id="actor-friend" class="actor-box">
      <img id="img-friend" src="" alt="friend" />
      <div class="name-tag">เพื่อน</div>
    </div>
    <div id="actor-ton" class="actor-box">
      <img id="img-ton" src="" alt="ton" />
      <div class="name-tag">พี่ต้น</div>
    </div>
  </div>
  <div id="subtitle-box"></div>
</div>
<script>
const DATA = __DATA_JSON__;
const CHARS = DATA.chars || {};
const TURNS = DATA.turns || [];
const TOTAL_DUR = __TOTAL_DUR__;

const imgFriend = document.getElementById("img-friend");
const imgTon = document.getElementById("img-ton");
const boxFriend = document.getElementById("actor-friend");
const boxTon = document.getElementById("actor-ton");
const topPill = document.getElementById("top-pill");
const cardsWrap = document.getElementById("cards-wrap");
const subBox = document.getElementById("subtitle-box");

if (CHARS.friend) imgFriend.src = CHARS.friend;
if (CHARS.ton) imgTon.src = CHARS.ton;

let lastTurnIdx = -1;

function escHtml(v) {
  return String(v == null ? "" : v).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

function renderFrameAt(t) {
  let activeIdx = TURNS.length - 1;
  for (let i = 0; i < TURNS.length; i++) {
    if (t >= TURNS[i].start && t <= TURNS[i].end + 0.24) {
      activeIdx = i;
      break;
    }
  }
  const tr = TURNS[activeIdx];
  if (!tr) return;

  if (activeIdx !== lastTurnIdx) {
    lastTurnIdx = activeIdx;
    topPill.textContent = tr.section_tag || "";
    cardsWrap.innerHTML = (tr.cards || []).slice(0, 4).map((c) => (
      '<div class="kcard"><div class="knum">' + escHtml(c.num || "01") + '</div><div>' +
      '<div class="ktitle">' + escHtml(c.title || "") + '</div>' +
      '<div class="ksub">' + escHtml(c.sub || "") + '</div></div></div>'
    )).join("");
  }

  const speaking = (t >= tr.start && t <= tr.end);
  const mouthOpen = speaking && (Math.floor(t * 7.5) % 2 === 0);
  const blinkNow = (Math.floor(t * 10) % 37 === 0);

  const fKey = (tr.speaker === "friend" && mouthOpen && CHARS.friend_talk)
    ? "friend_talk"
    : (blinkNow && CHARS.friend_blink ? "friend_blink" : "friend");
  const tKey = (tr.speaker === "ton" && mouthOpen && CHARS.ton_talk)
    ? "ton_talk"
    : (blinkNow && CHARS.ton_blink ? "ton_blink" : "ton");

  if (CHARS[fKey]) imgFriend.src = CHARS[fKey];
  if (CHARS[tKey]) imgTon.src = CHARS[tKey];

  const bob = speaking ? Math.sin(t * 14) * 6 : Math.sin(t * 3) * 2;
  if (tr.speaker === "friend") {
    boxFriend.style.transform = "translateY(" + bob.toFixed(1) + "px) scale(1.04)";
    boxFriend.style.opacity = "1";
    boxTon.style.transform = "translateY(0px) scale(0.95)";
    boxTon.style.opacity = "0.78";
  } else {
    boxTon.style.transform = "translateY(" + bob.toFixed(1) + "px) scale(1.04)";
    boxTon.style.opacity = "1";
    boxFriend.style.transform = "translateY(0px) scale(0.95)";
    boxFriend.style.opacity = "0.78";
  }

  const chunks = tr.sub_chunks || [];
  const pairs = [];
  for (let i = 0; i < chunks.length; i += 2) {
    pairs.push(chunks.slice(i, i + 2).join("<br/>"));
  }
  if (pairs.length > 0) {
    const frac = Math.max(0, Math.min(0.999, (t - tr.start) / Math.max(0.2, tr.end - tr.start)));
    const pIdx = Math.min(pairs.length - 1, Math.floor(frac * pairs.length));
    subBox.innerHTML = pairs[pIdx];
  } else {
    subBox.innerHTML = "";
  }
}

let tl;
if (typeof gsap !== "undefined") {
  const state = { time: 0 };
  tl = gsap.timeline({ paused: true });
  tl.to(state, {
    time: TOTAL_DUR,
    duration: TOTAL_DUR,
    ease: "none",
    onUpdate: () => renderFrameAt(state.time),
  });
} else {
  tl = {
    pause(sec) { renderFrameAt(Number(sec) || 0); },
    seek(sec) { renderFrameAt(Number(sec) || 0); },
    time(sec) { if (sec !== undefined) renderFrameAt(Number(sec) || 0); return 0; },
  };
}
renderFrameAt(0);

window.__timelines = window.__timelines || {};
window.__timelines["ep_stage"] = tl;
</script>
</body>
</html>
"""
    replacements = {
        "__TITLE__": title_txt,
        "__BG_CSS__": bg_css,
        "__DISP_UI__": disp_ui,
        "__DISP_CARDS__": disp_cards,
        "__CARD_BG__": card_bg,
        "__CARD_BORDER__": card_border,
        "__CARD_TXT__": card_txt,
        "__CARD_SUB__": card_sub,
        "__BADGE__": badge_txt,
        "__DATA_JSON__": data_json,
        "__TOTAL_DUR__": f"{total_dur:.3f}",
    }
    for k, v in replacements.items():
        tpl = tpl.replace(k, v)
    return tpl


def build_freestyle_bundle(script: Dict[str, Any], out_dir: Path, theme: str = "CLEAN_BLUE_GOLD") -> Dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    ep_code = str(script.get("episode_id") or "TONFREE_EP").strip()
    turns = script.get("turns") or []
    assert turns, "ไม่มีบทสนทนาในสคริปต์ TON_FREESTYLE_TALK"

    turn_wavs: List[Path] = []
    engines: List[str] = []
    for i, tr in enumerate(turns, start=1):
        spk = "friend" if str(tr.get("speaker") or "").lower().startswith("f") else "ton"
        wp = out_dir / f"turn_{i:02d}_{spk}.wav"
        dur, eng = _synthesize_turn_audio(str(tr.get("text") or ""), spk, wp)
        print(f"🎙️ [Turn {i}/{len(turns)}] {spk} ({eng}, {dur:.2f}s): {str(tr.get('text') or '')[:45]}...", flush=True)
        turn_wavs.append(wp)
        engines.append(eng)

    master_wav = out_dir / "master_audio.wav"
    spans = _concat_wavs_with_gaps(turn_wavs, master_wav, gap_sec=0.22)
    total_dur = max(2.0, spans[-1][1] + 0.35)

    chars_b64 = _load_ton_friend_b64()
    html_str = build_freestyle_html(script, spans, theme=theme, chars_b64=chars_b64)
    (out_dir / "index.html").write_text(html_str, encoding="utf-8")

    meta = {
        "episode_id": ep_code,
        "episode_code": ep_code,
        "story_mode": "TON_FREESTYLE_TALK",
        "title": str(script.get("title") or ep_code),
        "width": HF_W,
        "height": HF_H,
        "fps": HF_FPS,
        "total_duration": round(total_dur, 3),
        "audio_wav": str(master_wav),
        "final_mp4": str(REPO_ROOT / f"{ep_code}.mp4"),
        "theme": theme,
        "voice_engines": sorted(set(engines)),
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"✅ [TON_FREESTYLE] สร้าง HyperFrames Bundle พร้อมเรนเดอร์: {ep_code} ({total_dur:.2f}s | theme={theme})", flush=True)
    return meta


def main() -> None:
    custom_prompt = (os.environ.get("CUSTOM_PROMPT") or os.environ.get("INPUT_CUSTOM_PROMPT") or "").strip()
    ep_query = (os.environ.get("EP_QUERY") or os.environ.get("INPUT_EP_QUERY") or "").strip()
    topic = custom_prompt or ep_query
    theme = _detect_theme(topic)
    script = generate_freestyle_script(topic)
    build_freestyle_bundle(script, HF_PROJECT_DIR, theme=theme)


if __name__ == "__main__":
    main()
