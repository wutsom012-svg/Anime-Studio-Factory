import ast
import asyncio
import base64
import io
import json
import math
import os
import random
import re
import subprocess
import time
import wave
from pathlib import Path

import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont

# ==============================================================================
# DHARMA HYBRID STUDIO V3.2 — "ธรรมใกล้ใจ"
#   - Image Engine: Cloudflare Workers AI FLUX (CF_ACCOUNTS rotation, 4 steps)
#                   -> Fallback Hugging Face FLUX (HF_TOKEN)
#                   -> Fallback Pollinations Clean Crop -> Procedural Bokeh
#   - Render Modes:
#       1) HYBRID_CF_IMAGE_25D     (สลับตัวละคร 2.5D ปากมุบมิบ + ภาพเจน CF FLUX เต็มจอ Ken Burns)
#       2) FULL_CF_IMAGE_CINEMATIC (ภาพเจน CF FLUX เต็มจอทุกซีน + ซูม/แพน Ken Burns)
#       3) PUPPET_25D_ALL_SCENES   (ตัวละคร 2.5D ปากมุบมิบทุกซีน บนฉาก CF FLUX)
#   - Sheet Pull: ดึงไอเดียจาก Google Sheet ผ่าน DHARMA_GAS_URL (LATEST / NEXT / EP-01)
#   - Script LLM: gemini-4-hydrogen -> fallback gemini-2.5-flash / gemini-flash-latest
#   - Audio: Gemini 3.8 Flash TTS / Edge Wave 5 Presets (-14 LUFS) + Audio-Valley Subtitle Sync
# ==============================================================================

W, H = 720, 1280
FPS = 30
SR = 24000


def _normalize_thai_wf_input(name: str, val: str) -> str:
    s = str(val or "").strip()
    if name == "story_mode":
        if "ธรรมะ 60 วิ" in s or "DHARMA_60S_PURE" in s: return "DHARMA_60S_PURE"
        if "ฟรีสไตล์" in s or "TON_FREESTYLE_TALK" in s: return "TON_FREESTYLE_TALK"
        if "ต้น & เพื่อน เดินคุย" in s or "WALK_TON_FRIEND" in s: return "WALK_TON_FRIEND"
        if "ต้น & เพื่อน คอมิก" in s or "COMIC_TON_FRIEND" in s: return "COMIC_TON_FRIEND"
        if "เณรน้อย" in s or "WALK_NEN_DHARMA" in s: return "WALK_NEN_DHARMA"
        if "ละครธรรมะซีนีมาติก" in s or "CLASSIC_STORY_PREMIUM" in s: return "CLASSIC_STORY_PREMIUM"
        if "สารคดีพระไตรปิฎก" in s or "TRIPITAKA_SERIES" in s: return "TRIPITAKA_SERIES"
        if "ฮุคชีวิตยุคใหม่" in s or "HOOK_TRIPITAKA" in s: return "HOOK_TRIPITAKA"
        if "Shadian" in s or "เย่เสี่ยวเสวี่ย" in s or "SHADIAN_ASSET_DIRECTOR" in s: return "SHADIAN_ASSET_DIRECTOR"
        if "ศิลปะธรรมะเหนือจริง" in s or "SURREAL_DHARMA_ART" in s: return "SURREAL_DHARMA_ART"
        if "สุ่มแนวคลิป" in s or "AUTO_RANDOM" in s: return "AUTO_RANDOM"
    elif name == "script_source":
        if "สุ่ม" in s or "RANDOM" in s.upper(): return "RANDOM"
        if "ชีต" in s or "SHEET" in s.upper(): return "SHEET"
    elif name == "execution_stage":
        if "เขียนบทอย่างเดียว" in s or "SCRIPT_ONLY" in s.upper(): return "SCRIPT_ONLY_REVIEW"
        if "ผลิตคลิปเต็ม" in s or "FULL_VIDEO" in s.upper(): return "FULL_VIDEO"
    elif name == "casting_mode":
        if "ที่มีอยู่แล้ว" in s or "USE_EXISTING" in s.upper(): return "USE_EXISTING_ONLY"
        if "คิดบทก่อน" in s or "SCRIPT_FIRST" in s.upper(): return "SCRIPT_FIRST_CASTING"
    return s


def load_workflow_input(name: str, env_fallback: str, default: str = "") -> str:
    ev_path = os.getenv("GITHUB_EVENT_PATH", "")
    if ev_path and Path(ev_path).exists():
        try:
            ev = json.loads(Path(ev_path).read_text(encoding="utf-8"))
            val = (ev.get("inputs") or {}).get(name)
            if val is not None and str(val).strip() != "":
                return _normalize_thai_wf_input(name, str(val).strip())
        except Exception:
            pass
    return _normalize_thai_wf_input(name, str(os.getenv(env_fallback, default) or default).strip())


EP_QUERY = load_workflow_input("ep_query", "EP_QUERY", "") or load_workflow_input("ep_code", "EP_CODE", "")
DURATION_MODE = load_workflow_input("duration_mode", "DURATION_MODE", "SHORT_90S")
SCRIPT_SOURCE = load_workflow_input("script_source", "SCRIPT_SOURCE", "RANDOM")
CHARACTER_STYLE = load_workflow_input("character_style", "CHARACTER_STYLE", "VECTOR_ANIMATED_25D")
STORY_MODE = load_workflow_input("story_mode", "STORY_MODE", "AUTO_RANDOM")
RENDER_MODE = load_workflow_input("render_mode", "RENDER_MODE", "HYBRID_CF_IMAGE_25D")
VISUAL_STYLE = load_workflow_input("visual_style", "VISUAL_STYLE", "dharma_cinematic_realistic")
VOICE_TONE = load_workflow_input("voice_tone", "VOICE_TONE", "AUTO_BY_STYLE")
HERO_VIDEO = "OFF_25D_ONLY"
DHARMA_GAS_URL = str(os.getenv("DHARMA_GAS_URL", "") or "").strip()

DHARMA_LLM_KEY = str(os.getenv("DHARMA_LLM_KEY") or os.getenv("DHARMA_LLM_API_KEY") or "").strip()
GEMINI_FREE_KEYS_RAW = str(os.getenv("GEMINI_FREE_KEYS", "") or "").strip()
CF_ACCOUNTS_RAW = str(os.getenv("CF_ACCOUNTS", "") or "").strip()
CF_ACCOUNT_ID_SINGLE = str(os.getenv("CF_ACCOUNT_ID", "") or "").strip()
CF_API_TOKEN_SINGLE = str(os.getenv("CF_API_TOKEN", "") or "").strip()
HF_TOKEN = str(os.getenv("HF_TOKEN", "") or "").strip()
BOTNOI_TOKEN = str(os.getenv("BOTNOI_TOKEN", "") or "").strip()
ELEVENLABS_KEY = str(os.getenv("ELEVENLABS_API_KEY", "") or "").strip()
FAL_KEY = str(os.getenv("FAL_KEY", "") or "").strip()
KIE_API_KEY = str(os.getenv("KIE_API_KEY", "") or "").strip()

STYLE_PROMPT_SUFFIX = {
    "dharma_cinematic_realistic": "photorealistic cinematic film still, authentic Thailand atmosphere, warm golden hour natural lighting, serene peaceful Buddhist documentary cinematography, 35mm lens shallow depth of field, soft film grain, NOT anime, NOT cartoon, no text, no watermark, vertical 9:16",
    "warm_anime_25d": "warm cozy 2D Thai anime illustration, soft golden bokeh lighting, Studio Ghibli clean aesthetic, crisp details, no text, no watermark, vertical 9:16",
    "minimal_watercolor": "flat 2D illustration with soft watercolor texture, warm beige and muted teal minimalist palette, gentle natural light, no text, no watermark, vertical 9:16",
    "cinematic_drama": "cinematic 2D anime film still, dramatic rim lighting, atmospheric depth of field, rich color grading, no text, no watermark, vertical 9:16",
    "ancient_indian_buddhist": "serene authentic ancient Indian Buddhist era anime documentary illustration, teakwood pavilion, sacred Bodhi tree, golden natural light, matte natural skin tone, serene austere natural face, strictly NO lipstick, NO pink glossy lips, NO rosy cheeks, NO Chinese lanterns, NO red pillars, no text, no watermark, vertical 9:16",
    "flat_vector_story": "clean modern flat vector editorial illustration, soft cream and pastel tones, crisp composition, no text, no watermark, vertical 9:16",
}


def resolve_tts_engine(tone_str: str):
    t = tone_str.upper()
    if "EDGE" in t:
        return "EDGE_WAVE"
    if "BOTNOI" in t:
        return "BOTNOI"
    if "ELEVENLABS" in t:
        return "ELEVENLABS"
    return "GEMINI_FREE_TTS"


def resolve_render_mode(mode_str: str):
    m = mode_str.upper()
    if "FULL_CF" in m:
        return "FULL_CF_IMAGE_CINEMATIC"
    if "PUPPET_25D_ALL" in m:
        return "PUPPET_25D_ALL_SCENES"
    return "HYBRID_CF_IMAGE_25D"


TTS_ENGINE = resolve_tts_engine(VOICE_TONE)
ACTIVE_RENDER_MODE = resolve_render_mode(RENDER_MODE)
VIDEO_ENGINE = HERO_VIDEO.upper()
LOUDNORM_FILTER = "loudnorm=I=-14:TP=-1:LRA=11"

EDGE_WAVE_PRESETS = {
    "friend_excited": {
        "voice": "th-TH-PremwadeeNeural",
        "rate": "+11%",
        "pitch": "+7Hz",
        "volume": "+5%",
        "ffmpeg_fx": f"highpass=f=100,equalizer=f=3000:width_type=o:width=1.5:g=2.5,acompressor=threshold=-18dB:ratio=3,{LOUDNORM_FILTER}",
    },
    "ton_smug": {
        "voice": "th-TH-NiwatNeural",
        "rate": "+9%",
        "pitch": "+4Hz",
        "volume": "+7%",
        "ffmpeg_fx": f"highpass=f=90,equalizer=f=220:width_type=o:width=1.2:g=2,equalizer=f=3500:width_type=o:width=1.5:g=3,acompressor=threshold=-16dB:ratio=4,{LOUDNORM_FILTER}",
    },
    "narrator_warm": {
        "voice": "th-TH-NiwatNeural",
        "rate": "-4%",
        "pitch": "-8Hz",
        "volume": "+0%",
        "ffmpeg_fx": f"highpass=f=75,equalizer=f=160:width_type=o:width=1.5:g=3.5,equalizer=f=4500:width_type=o:width=2:g=-1.5,acompressor=threshold=-20dB:ratio=2.5,{LOUDNORM_FILTER}",
    },
    "narrator_dramatic": {
        "voice": "th-TH-NiwatNeural",
        "rate": "-9%",
        "pitch": "-13Hz",
        "volume": "+0%",
        "ffmpeg_fx": f"highpass=f=70,equalizer=f=140:width_type=o:width=1.5:g=4,aecho=0.8:0.88:32:0.16,{LOUDNORM_FILTER}",
    },
    "narrator_female_calm": {
        "voice": "th-TH-AcharaNeural",
        "rate": "-5%",
        "pitch": "-4Hz",
        "volume": "+0%",
        "ffmpeg_fx": f"highpass=f=90,equalizer=f=200:width_type=o:width=1.5:g=2.5,acompressor=threshold=-20dB:ratio=2.5,{LOUDNORM_FILTER}",
    },
}

GEMINI_TTS_PRESETS = {
    "narrator_warm": {
        "voice": "Charon",
        "style": "Warm, engaging, conversational Thai storyteller voice with natural human rhythm, clear emotional inflection, not robotic and not sleepy",
    },
    "narrator_dramatic": {
        "voice": "Charon",
        "style": "Expressive Thai narrator with crisp pacing, building emotional tension naturally like a quality Thai documentary or GDH film",
    },
    "narrator_female_calm": {
        "voice": "Aoede",
        "style": "Natural, warm, empathetic young Thai woman speaking sincerely to a close friend at night, conversational and alive",
    },
    "friend_excited": {
        "voice": "Puck",
        "style": "Lively, witty, expressive young Thai friend talking enthusiastically in everyday casual Bangkok Thai, punchy energy and natural reactions",
    },
    "ton_smug": {
        "voice": "Fenrir",
        "style": "Relatable 26-year-old Thai office guy responding naturally to his friend, candid, slightly weary or amused, authentic everyday Thai speech",
    },
}

BOTNOI_SPEAKERS = {
    "friend": os.getenv("BOTNOI_VOICE_FRIEND", "1"),
    "ton": os.getenv("BOTNOI_VOICE_TON", "8"),
    "narrator": os.getenv("BOTNOI_VOICE_NARRATOR", "2"),
}
ELEVENLABS_VOICES = {
    "friend": os.getenv("EL_VOICE_FRIEND", "TX3LPaxmHKxFdv7VOQHJ"),
    "ton": os.getenv("EL_VOICE_TON", "pNInz6obpgDQGcFmaJgB"),
    "narrator": os.getenv("EL_VOICE_NARRATOR", "EXAVITQu4vr4xnSDxMaL"),
}

CHAR_META = {
    "friend": {
        "label": "เพื่อนบ้าน",
        "accent": (56, 189, 248),
        "shirt": (37, 99, 235),
        "shirt_dark": (29, 78, 216),
        "skin": (253, 219, 188),
        "skin_shadow": (235, 188, 152),
        "hair": (30, 41, 59),
        "hair_hi": (71, 85, 105),
    },
    "ton": {
        "label": "ไอ่ต้น",
        "accent": (251, 191, 36),
        "shirt": (180, 83, 9),
        "shirt_dark": (146, 64, 14),
        "skin": (244, 198, 162),
        "skin_shadow": (222, 168, 130),
        "hair": (24, 24, 27),
        "hair_hi": (63, 63, 70),
    },
    "narrator": {
        "label": "ธรรมใกล้ใจ",
        "accent": (52, 211, 153),
        "shirt": (15, 118, 110),
        "shirt_dark": (17, 94, 89),
        "skin": (252, 224, 198),
        "skin_shadow": (232, 194, 162),
        "hair": (41, 37, 36),
        "hair_hi": (87, 83, 78),
    },
}

PILOT_TON_SCRIPT = {
    "episode_code": "PILOT-V32",
    "title": "เฮ้ย! ไอ่ต้นถูกหวยมาเหรอวะ?",
    "sutta_ref": "สิงคาลกสูตร - ทีฆนิกาย เล่ม 11 (DN 31)",
    "disclaimer": "",
    "continuity_summary": "ไอ่ต้นอวดรวยจากเงินพนันจนสุดท้ายหมดตัว",
    "hashtags": "#ธรรมใกล้ใจ #สิงคาลกสูตร #อบายมุข6 #เตือนสติ #ธรรมะใกล้ตัว",
    "scenes": [
        {
            "id": 1,
            "type": "puppet_25d",
            "speaker": "friend",
            "speaker_name": "เพื่อนบ้าน",
            "voice_preset": "friend_excited",
            "side": "left",
            "mood": "shock",
            "text": "เฮ้ย... ไอ่ต้น! [pause] มึงถูกหวยมาเหรอวะ? [pause] อาทิตย์ก่อนยังบ่นไม่มีตังค์อยู่เลย [pause] วันนี้ถอยรถใหม่ ใส่ทองเส้นเบ้อเร่อ!",
            "caption_pop": "ถูกหวย... หรืออะไรกันแน่?",
            "bg_prompt": "warm cozy Thai suburban neighborhood street at golden hour sunset, shiny new car parked beside house, soft bokeh",
        },
        {
            "id": 2,
            "type": "puppet_25d",
            "speaker": "ton",
            "speaker_name": "ไอ่ต้น",
            "voice_preset": "ton_smug",
            "side": "right",
            "mood": "smug",
            "text": "โธ่... ระดับกูไม่พึ่งดวงหรอกเพื่อน [pause] กดมือถือไม่กี่ที เงินก็เด้งเข้าบัญชีแล้ว [pause] ใครจะมัวมานั่งทำงานงกๆ เหมือนมึงล่ะ!",
            "caption_pop": "อวดรวย... แต่เบื้องหลังคือ?",
            "bg_prompt": "trendy Thai cafe wooden table with iced coffee, gold watch and car keys in soft warm sunlight bokeh",
        },
        {
            "id": 3,
            "type": "story_image",
            "speaker": "narrator",
            "speaker_name": "ธรรมใกล้ใจ",
            "voice_preset": "narrator_warm",
            "side": "none",
            "mood": "calm",
            "text": "หลายคนเห็นแค่เปลือก... ที่ดูเหมือนรวยเร็ว [pause] แต่เอาเข้าจริง เงินก้อนนั้นไม่ใช่โชคลาภหรอกครับ [pause] แต่มันคือเงินหมุน... จากการพนัน",
            "caption_pop": "เงินไว = กับดักที่แพงที่สุด",
            "bg_prompt": "cinematic illustration of glowing smartphone on a dark desk showing red downward graph and fading golden coins turning into smoke, moody lighting",
        },
        {
            "id": 4,
            "type": "hero_video",
            "speaker": "narrator",
            "speaker_name": "ธรรมใกล้ใจ",
            "voice_preset": "narrator_dramatic",
            "side": "none",
            "mood": "sad",
            "text": "พอเริ่มเสียหนักเข้า... [pause] จากคนที่เคยอวดรวย ก็กลายเป็นคนนอนไม่หลับ [pause] เงินเก็บหายวับ หนี้ท่วมหัว [pause] แม้แต่คนใกล้ตัว... ก็เริ่มถอยห่าง",
            "caption_pop": "ตอนได้เงียบ... ตอนหมดตัวไม่เหลือใคร",
            "bg_prompt": "stressed young Thai man sitting alone on bed in a dark bedroom at night, cold blue smartphone light on his face, heavy rain outside window, cinematic emotional scene",
            "video_prompt": "Slow cinematic camera push-in on a stressed young Thai man sitting alone in a dark bedroom at night, cold blue smartphone light on his face, rain pouring down the window behind him, atmospheric 2D cinematic anime style, vertical 9:16",
        },
        {
            "id": 5,
            "type": "puppet_25d",
            "speaker": "narrator",
            "speaker_name": "ธรรมใกล้ใจ",
            "voice_preset": "narrator_warm",
            "side": "left",
            "mood": "teach",
            "text": "พระพุทธเจ้าตรัสเตือนโทษของการพนันไว้ใน สิงคาลกสูตร ชัดเจนเลยครับ [pause] ชนะ... ก็ก่อเวร แพ้... ก็เสียดาย [pause] ทรัพย์สินเสื่อมหาย แถมพูดอะไรใครก็ไม่เชื่อถือ",
            "caption_pop": "โทษของการพนัน (สิงคาลกสูตร)",
            "bullet_card": [
                "1. ชนะย่อมก่อเวร - แพ้ย่อมเสียดาย",
                "2. ทรัพย์สินเสื่อมหายเห็นทันตา",
                "3. คำพูดขาดความน่าเชื่อถือ",
                "4. มิตรสหายและคนรอบข้างถอยห่าง",
            ],
            "bg_prompt": "peaceful warm minimalist wooden Thai temple study room with gentle morning sunlight beams and soft cream tones",
        },
        {
            "id": 6,
            "type": "story_image",
            "speaker": "narrator",
            "speaker_name": "ธรรมใกล้ใจ",
            "voice_preset": "narrator_warm",
            "side": "none",
            "mood": "warm",
            "text": "จำไว้นะครับ... [pause] เงินที่ได้มาง่ายเกินจริง มักแลกด้วยความสบายใจที่หายไปทั้งชีวิต [pause] วันนี้ถ้าเห็นใครอวดรวยแปลกๆ ลองตั้งสติดูให้ลึก [pause] แล้วฝากกดติดตาม ธรรมใกล้ใจ ไว้ด้วยนะครับ",
            "caption_pop": "เงินง่ายเกินจริง แลกด้วยความสบายใจทั้งชีวิต",
            "bg_prompt": "serene golden sunrise over misty northern Thailand mountains with a peaceful glowing lotus pond in foreground, warm cream and gold atmosphere",
        },
    ],
}


def write_gh_env_multiline(k: str, v: str):
    gh_env = os.getenv("GITHUB_ENV")
    if gh_env:
        with open(gh_env, "a", encoding="utf-8") as f:
            f.write(f"{k}<<__GH_EOF__\n{v}\n__GH_EOF__\n")


def parse_api_keys(*raw_list):
    seen, out = set(), []
    for raw in raw_list:
        for k in re.split(r"[\s,;]+", raw or ""):
            k = k.strip()
            if len(k) > 12 and k not in seen:
                seen.add(k)
                out.append(k)
    return out


def parse_cf_accounts(cf_accounts_raw: str, single_id: str, single_token: str):
    """แกะบัญชี Cloudflare Workers AI จาก CF_ACCOUNTS (รองรับทุกรูปแบบ) + CF_ACCOUNT_ID/CF_API_TOKEN"""
    accounts, seen = [], set()

    def add(acc_id, tok):
        acc_id = str(acc_id or "").strip()
        tok = str(tok or "").strip()
        if len(acc_id) >= 16 and len(tok) >= 16 and (acc_id, tok) not in seen:
            seen.add((acc_id, tok))
            accounts.append((acc_id, tok))

    raw = (cf_accounts_raw or "").strip()
    if raw:
        if raw.startswith("[") or raw.startswith("{"):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    parsed = [parsed]
                if isinstance(parsed, list):
                    for item in parsed:
                        if isinstance(item, dict):
                            add(
                                item.get("account_id") or item.get("id") or item.get("CF_ACCOUNT_ID"),
                                item.get("api_token") or item.get("token") or item.get("CF_API_TOKEN"),
                            )
                        elif isinstance(item, (list, tuple)) and len(item) >= 2:
                            add(item[0], item[1])
                        elif isinstance(item, str):
                            parts = re.split(r"[:|,=]", item.strip(), maxsplit=1)
                            if len(parts) == 2:
                                add(parts[0], parts[1])
            except Exception:
                pass

        if not accounts:
            for chunk in re.split(r"[\r\n;]+", raw):
                chunk = chunk.strip()
                if not chunk or chunk.startswith("#"):
                    continue
                sub_items = chunk.split(",") if (":" in chunk or "|" in chunk) else [chunk]
                for sub in sub_items:
                    parts = re.split(r"[:|=]", sub.strip(), maxsplit=1)
                    if len(parts) == 2:
                        add(parts[0], parts[1])
                    else:
                        parts_c = [x.strip() for x in chunk.split(",")]
                        if len(parts_c) == 2:
                            add(parts_c[0], parts_c[1])

    add(single_id, single_token)
    return accounts


CF_POOL = parse_cf_accounts(CF_ACCOUNTS_RAW, CF_ACCOUNT_ID_SINGLE, CF_API_TOKEN_SINGLE)
import threading as _cf_th
_CF_POOL_LOCK = _cf_th.Lock()
_CF_DEAD_SET = set()
_CF_ROTATE_IDX = 0


def composite_at(base: Image.Image, fg: Image.Image, x: int, y: int):
    bw, bh = base.size
    fw, fh = fg.size
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(bw, x + fw), min(bh, y + fh)
    if x1 <= x0 or y1 <= y0:
        return
    crop_fg = fg.crop((x0 - x, y0 - y, x1 - x, y1 - y))
    base.alpha_composite(crop_fg, (x0, y0))


def sanitize_display_text(text: str) -> str:
    t = re.sub(r"<[^>]+>", "", str(text or ""))
    t = re.sub(r"\*\*|\*|__", "", t)
    t = re.sub(r"\[pause(?::[0-9.]+)?\]", " ", t, flags=re.IGNORECASE)
    t = t.replace("•", "-").replace("—", "-").replace("–", "-").replace("…", "...")
    t = re.sub(r"\s+", " ", t).strip()
    return t

def find_thai_font(size: int, weight: str = "bold"):
    w = str(weight or "bold").lower()
    if w in ("regular", "normal", "light"):
        candidates = [
            "_fonts/Kanit-Regular.ttf",
            "_fonts/Sarabun-Regular.ttf",
            "_fonts/Prompt-Regular.ttf",
            "_fonts/Kanit-Medium.ttf",
            "/usr/share/fonts/truetype/tlwg/Garuda.ttf",
            "/usr/share/fonts/truetype/tlwg/Loma.ttf",
            "/usr/share/fonts/truetype/tlwg/Waree.ttf",
            "/usr/share/fonts/truetype/tlwg/Kinnari.ttf",
            "_fonts/Kanit-Bold.ttf",
            "/usr/share/fonts/truetype/tlwg/Loma-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
    elif w in ("medium", "semibold"):
        candidates = [
            "_fonts/Kanit-Medium.ttf",
            "_fonts/Sarabun-Medium.ttf",
            "_fonts/Prompt-Medium.ttf",
            "_fonts/Kanit-Regular.ttf",
            "_fonts/Kanit-Bold.ttf",
            "/usr/share/fonts/truetype/tlwg/Garuda.ttf",
            "/usr/share/fonts/truetype/tlwg/Loma.ttf",
            "/usr/share/fonts/truetype/tlwg/Loma-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
    else:
        candidates = [
            "_fonts/Kanit-Bold.ttf",
            "_fonts/Sarabun-Bold.ttf",
            "_fonts/Prompt-Bold.ttf",
            "/usr/share/fonts/truetype/tlwg/Loma-Bold.ttf",
            "/usr/share/fonts/truetype/tlwg/Garuda-Bold.ttf",
            "/usr/share/fonts/truetype/tlwg/Waree-Bold.ttf",
            "/usr/share/fonts/truetype/tlwg/Kinnari-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
    for p in candidates:
        if Path(p).exists() and Path(p).stat().st_size > 20000:
            try:
                f = ImageFont.truetype(p, size)
                if f.getbbox("ก1?!") is not None:
                    return f
            except Exception:
                continue
    return ImageFont.load_default()


# ------------------------------------------------------------------------------
# 1. PULL IDEA FROM SHEET VIA GAS WEB APP
# ------------------------------------------------------------------------------
def fetch_idea_from_gas(query: str):
    if not DHARMA_GAS_URL:
        return None
    q_up = query.upper()
    if q_up in ("LATEST", "LAST"):
        params = {"action": "latest"}
    elif q_up in ("", "NEXT", "AUTO"):
        params = {"action": "next"}
    else:
        params = {"action": "get", "code": query}

    print(f"📡 ดึงไอเดียจาก Google Sheet ผ่าน GAS ({params})...", flush=True)
    r = requests.get(DHARMA_GAS_URL, params=params, timeout=30)
    r.raise_for_status()
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"GAS error: {data.get('error', 'unknown')}")
    ep = data.get("episode", {})
    print(f"✅ ดึงไอเดียสำเร็จ: [{ep.get('code')}] {str(ep.get('idea') or ep.get('title'))[:45]}... (โหมด: {data.get('auto_format')})", flush=True)
    return data


def mark_done_in_gas(gas_data: dict, script: dict):
    if not DHARMA_GAS_URL or not gas_data:
        return
    try:
        ep = gas_data.get("episode", {})
        payload = {
            "action": "mark_done",
            "row_index": gas_data.get("row_index"),
            "code": ep.get("code") or script.get("episode_code", ""),
            "title": script.get("title", ""),
            "continuity_summary": script.get("continuity_summary", ""),
        }
        r = requests.post(
            DHARMA_GAS_URL,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "text/plain;charset=utf-8"},
            timeout=30,
        )
        print(f"📝 อัปเดตสถานะ 'ผลิตแล้ว' กลับลง Google Sheet เรียบร้อย (HTTP {r.status_code})", flush=True)
    except Exception as e:
        print(f"⚠️ อัปเดตสถานะกลับชีตไม่สำเร็จ (คลิปยังส่ง Telegram ปกติ): {e}", flush=True)


def resolve_duration_plan(mode_str: str):
    m = str(mode_str or "").upper()
    if "LONG" in m or "12M" in m or "15M" in m:
        return "LONG_YT_12M", 7, 6   # 7 บท x 6 ซีน = 42 ซีน (~10-16 นาที)
    if "MEDIUM" in m or "4M" in m:
        return "MEDIUM_4M", 3, 6     # 3 บท x 6 ซีน = 18 ซีน (~3.5-6 นาที)
    return "SHORT_90S", 1, 8         # 1 บท x 8 ซีน = 8 ซีน (~1.6 นาที)


TON_CHAR_ANCHOR = (
    "same 26-year-old Thai man with neat short black hair, warm natural skin tone, "
    "wearing modern casual civilian attire (simple muted beige cotton shirt or dark navy overshirt), "
    "NOT monk robes, NOT saffron or maroon cloth"
)


def build_prompt_from_sheet_idea(gas_data: dict, chapter_idx: int = 1, total_chapters: int = 1, prev_chapter_recap: str = "", scenes_per_ch: int = 8) -> str:
    ep = gas_data.get("episode", {})
    d_ref = gas_data.get("dharma_ref") or {}
    auto_fmt = gas_data.get("auto_format", "drama_duo")
    style_hint = STYLE_PROMPT_SUFFIX.get(VISUAL_STYLE, STYLE_PROMPT_SUFFIX["dharma_cinematic_realistic"])
    ref_line = f"{d_ref.get('source', '')} ({d_ref.get('scope', '')})" if d_ref else (ep.get("ref_code") or "เลือกพระสูตรจริงที่ตรงเรื่อง")

    if total_chapters > 1:
        ch_role = (
            "บทเปิดเรื่อง: เปิดเข้าสู่เหตุการณ์ชีวิตจริงของต้นอย่างเป็นธรรมชาติทันที (ห้ามเปิดฮุคแปลกๆ หรือคลิกเบต)" if chapter_idx == 1 else
            "บทปิดท้าย: คลี่คลายปมด้วยข้อคิดภาษาพูดแบบเพื่อนคุย เห็นชีวิตหลังเปลี่ยน (Aftermath) + bullet_card สรุปสั้นๆ 3 ข้อ + ปิดท้ายอบอุ่น" if chapter_idx == total_chapters else
            f"บทกลาง ({chapter_idx}/{total_chapters}): ขยายเหตุการณ์และอารมณ์ให้ลึกขึ้นอย่างเป็นธรรมชาติ"
        )
        arc = f"เขียนต่อเนื่อง {scenes_per_ch} ซีน สำหรับบทที่ {chapter_idx}/{total_chapters} ({ch_role})\nสรุปเหตุการณ์บทก่อนหน้า: {prev_chapter_recap or '(เริ่มเรื่อง)'}\nสลับ type ระหว่าง puppet_25d (friend/ton/narrator) กับ story_image เต็มจอ"
    elif auto_fmt == "solo_mindful":
        arc = (
            "1) story_image (narrator, none, calm, narrator_warm): เปิดเข้าบรรยากาศจริงในชีวิตประจำวันอย่างเป็นธรรมชาติ (ห้ามเปิดฮุคแปลกๆ)\n"
            "2) story_image (narrator, none, calm, narrator_warm): เล่าอาการเหนื่อยหรือฟุ้งซ่านแบบเพื่อนมานั่งคุยข้างๆ\n"
            "3) story_image (narrator, none, sad, narrator_dramatic): เหตุการณ์จริงในชีวิตที่ทำให้ใจหนัก\n"
            "4) story_image (narrator, none, calm, narrator_warm): จุดที่เริ่มหยุดพักและสังเกตใจตัวเอง\n"
            "5) story_image (narrator, none, calm, narrator_warm): เล่ามุมมองธรรมะแบบภาษาพูดเพื่อนคุย ไม่เทศน์\n"
            "6) story_image (narrator, none, teach, narrator_warm): สรุปวิธีวางใจ 3 ข้อง่ายๆ + bullet_card 3 ข้อสั้นๆ\n"
            "7) story_image (narrator, none, warm, narrator_warm): ความรู้สึกโล่งใจเมื่อลองทำตาม\n"
            "8) story_image (narrator, none, warm, narrator_warm): ปิดท้ายอบอุ่นเหมือนพอดแคสต์ก่อนนอน"
        )
    elif auto_fmt == "qa_insight":
        arc = (
            "1) puppet_25d (friend, left, shock, friend_excited): เพื่อนทักคุยเรื่องจริงในชีวิตประจำวันแบบเป็นธรรมชาติ (ห้ามเปิดฮุคแปลกๆ)\n"
            "2) puppet_25d (ton, right, smug, ton_smug): ต้นตอบกลับตามความเชื่อเดิมๆ ของตัวเอง\n"
            "3) story_image (narrator, none, calm, narrator_warm): เล่าภาพชีวิตจริงที่หลายคนเจอเหมือนกัน\n"
            "4) story_image (narrator, none, sad, narrator_dramatic): ผลที่ตามมาเมื่อเผลอคิดแบบนั้นไปนานๆ\n"
            "5) story_image (narrator, none, teach, narrator_warm): ชวนมองมุมใหม่จากหลักธรรมด้วยภาษาพูดเพื่อนคุย + bullet_card 3 ข้อสั้นๆ\n"
            "6) story_image (narrator, none, calm, narrator_warm): เชื่อมกลับเข้าชีวิตประจำวันแบบจับต้องได้\n"
            "7) puppet_25d (friend, left, warm, friend_excited): เพื่อนพยักหน้าเข้าใจและรู้สึกเบาขึ้น\n"
            "8) story_image (narrator, none, warm, narrator_warm): ข้อคิดทิ้งท้ายอบอุ่นแบบพอดแคสต์"
        )
    else:
        arc = (
            "1) puppet_25d (friend, left, shock, friend_excited): เปิดเรื่องเข้าสู่บทสนทนาธรรมชาติ เพื่อนทักต้นเรื่องเหตุการณ์ในชีวิตประจำวัน (ห้ามเปิดฮุคแปลกๆ หรือถามคนดูแบบคลิกเบต)\n"
            "2) puppet_25d (ton, right, smug, ton_smug): ต้นตอบกลับด้วยความมั่นใจหรือนิสัยเดิมๆ ของตัวเอง\n"
            "3) story_image (narrator, none, calm, narrator_warm): เล่าเรื่องชีวิตต้นช่วงแรกที่ดูเหมือนจะโอเค\n"
            "4) story_image (narrator, none, calm, narrator_warm): ขยายเหตุการณ์ให้เห็นรายละเอียดชีวิตต้นมากขึ้น (ยังไม่เข้าธรรมะ)\n"
            "5) story_image (narrator, none, sad, narrator_dramatic): จุดที่เรื่องเริ่มบานปลายและส่งผลกระทบจริง\n"
            "6) story_image (narrator, none, sad, narrator_dramatic): ช่วงเวลาเงียบๆ ที่ต้นเหนื่อยและเริ่มตั้งคำถามกับตัวเอง\n"
            "7) story_image (narrator, none, calm, narrator_warm): ค่อยๆ แตะมุมมองหลักธรรมด้วยภาษาพูดเหมือนเพื่อนสนิทนั่งคุยตอนดึก (ไม่เทศน์)\n"
            "8) story_image (narrator, none, teach, narrator_warm): ย่อยแก่นธรรมเป็นภาษาคนธรรมดาที่ใช้ได้จริง + bullet_card 3 ข้อสั้นกระชับ\n"
            "9) story_image (narrator, none, warm, narrator_warm): ชีวิตต้นหลังลองปรับวิธีคิดและลงมือเปลี่ยนทีละนิด (Aftermath)\n"
            "10) story_image (narrator, none, warm, narrator_warm): ปิดท้ายอบอุ่นเรียบง่ายแบบรายการพอดแคสต์ + ชวนติดตามช่องธรรมใกล้ใจเบาๆ"
        )

    return f"""เขียนบทวิดีโอแนวตั้ง 9:16 ช่อง "ธรรมใกล้ใจ" จำนวน {scenes_per_ch} ซีน (เฉลี่ยซีนละ 10-14 วินาที) เป็น JSON เท่านั้น
รหัส: {ep.get('code', 'EP-01')} | ไอเดีย: {ep.get('idea') or ep.get('title')}
พระสูตร/หลักธรรมอ้างอิง: {ref_line} | โทนภาพ: {style_hint}

โครงสร้างซีน:
{arc}

กฎเหล็ก V4.0 (ต้องทำตามทุกข้ออย่างเคร่งครัด):
1. **ห้ามเปิดฮุคแปลกๆ**: ห้ามใช้คำเปิดแบบคลิกเบตประดิษฐ์ (เช่น "หยุดเลื่อนก่อน!", "คุณเคยสงสัยไหม...", "ฟังทางนี้!") ให้เปิดเข้าฉากชีวิตจริงหรือคำพูดธรรมชาติของเพื่อนกับต้นทันที
2. **บทบรรยายและบทธรรมะต้องเป็น "ภาษาพูดมนุษย์แบบเพื่อนสนิทคุยกันตอนดึก / พอดแคสต์"**:
   - ใช้ประโยคสั้นๆ ลื่นหู เช่น "จริงๆ แล้ว...", "ลองสังเกตดูนะ...", "มันไม่ได้แปลว่าเราต้องฝืน...", "แค่ดึงใจกลับมาตรงนี้ก่อน"
   - **ห้ามใช้ภาษาตำรา/ภาษาหนังสือ/น้ำเสียงเทศน์** ห้ามเขียนประโยคยาวเหยียดแบบ "พระพุทธเจ้าทรงตรัสสั่งสอนไว้ว่าบุคคลผู้มีสติย่อม..." ให้แปลความหมายเป็นภาษาพูดคนยุคใหม่ที่ฟังแล้วเหมือนมนุษย์พูดจริงๆ และห้ามแต่งพุทธพจน์เอง
   - ใส่ [pause] คั่นตามจังหวะหายใจธรรมชาติของคนพูด (ทุกๆ 18-35 ตัวอักษร) ห้ามใส่แท็ก HTML หรือเครื่องหมาย *
3. **ชื่อเรื่อง (`title`)**: สั้น คม อบอุ่น ไม่เกิน 32 ตัวอักษร (จะแสดงเป็นไตเติ้ลเปิดเรื่อง 3 วินาทีแรกเท่านั้น)
4. **การ์ดสรุป (`bullet_card`)**: ใส่เฉพาะซีนหลักธรรม (ซีน `teach`) แค่ 1 ซีนเท่านั้น จำนวน 3 ข้อสั้นกระชับ (ข้อละไม่เกิน 34 ตัวอักษร) และตั้ง `caption_pop` ของซีนนั้นเป็นหัวข้อการ์ดสั้นๆ
5. **ล็อกหน้าตาตัวละครใน `bg_prompt` ทุกซีนที่มีต้น**:
   - ทุกซีนที่มีตัวละครต้นปรากฏตัว ต้องบรรยายลักษณะคงที่เหมือนกันทุกซีนว่า: "{TON_CHAR_ANCHOR}"
   - ห้ามบรรยายให้ต้นใส่ชุดสีส้ม สีแดงเลือดหมู หรือชุดคล้ายจีวรพระเด็ดขาด (แม้ในฉากวัดหรือฉากจบ ให้ใส่ชุดลำลองคนธรรมดาเสมอ)
   - ทุกซีนต้องมี bg_prompt ภาษาอังกฤษแบบภาพถ่ายภาพยนตร์ 35mm ลงท้ายด้วย "no text, vertical 9:16" (ซีน puppet_25d ใส่ "no people" ด้วย)

รูปแบบ JSON:
{{"episode_code":"{ep.get('code', 'EP-01')}","title":"ชื่อตอนสั้นๆ อบอุ่น","sutta_ref":"ชื่อหลักธรรมสั้นๆ","disclaimer":"","continuity_summary":"สรุปเหตุการณ์บทนี้ 1-2 ประโยค","hashtags":"#ธรรมใกล้ใจ ...","scenes":[{{"id":1,"type":"puppet_25d","speaker":"friend","speaker_name":"เพื่อน","voice_preset":"friend_excited","side":"left","mood":"shock","text":"... [pause] ...","caption_pop":"","bullet_card":[],"bg_prompt":"... no text, vertical 9:16","video_prompt":""}}]}}"""


def _enforce_visual_style_prompts(data: dict) -> dict:
    """V4.0: ล้างคำอนิเมะ + ล็อกหน้าตาตัวละครต้นให้คงที่ทุกซีน + กัน AI เจนชุดคล้ายจีวรในฉากคนธรรมดา"""
    if data.get("story_mode") or VISUAL_STYLE != "dharma_cinematic_realistic":
        return data
    for sc in (data.get("scenes") or []):
        bp = str(sc.get("bg_prompt") or "")
        bp = re.sub(
            r"\b(2d\s+)?(thai\s+)?(anime|cartoon|ghibli|cel[- ]shading|illustration|manga|chibi)\b",
            "cinematic photorealistic",
            bp,
            flags=re.IGNORECASE,
        )
        if "no people" not in bp.lower():
            if re.search(r"\b(thai man|thai office worker|young man|man named ton|ton)\b", bp, flags=re.IGNORECASE):
                if "same 26-year-old thai man" not in bp.lower():
                    bp = re.sub(
                        r"\b(a\s+)?(tired\s+|smiling\s+|calm\s+|young\s+)?(thai\s+)?(office\s+worker|man)\b",
                        TON_CHAR_ANCHOR,
                        bp,
                        count=1,
                        flags=re.IGNORECASE,
                    )
            if "not monk" not in bp.lower():
                bp = bp.rstrip(", ") + ", modern casual civilian clothes, NOT monk robes, NOT maroon or saffron robe"
        if "photorealistic" not in bp.lower():
            bp = "photorealistic 35mm cinematic film still, authentic Thailand natural lighting, " + bp
        if "no text" not in bp.lower():
            bp = bp.rstrip(", ") + ", no text, no watermark"
        if "9:16" not in bp:
            bp = bp.rstrip(", ") + ", vertical 9:16"
        sc["bg_prompt"] = bp.strip()
    return data


_LLM_KEY_IDX = 0


_API_KEY_DIAG_PRINTED = False

def _ordered_gemini_keys() -> tuple[list[str], list[str]]:
    global _API_KEY_DIAG_PRINTED
    def _parse_keys(raw: str) -> list[str]:
        if not raw:
            return []
        res = []
        for chunk in str(raw).replace("\r", "\n").replace("\n", ",").split(","):
            k = chunk.strip().strip('"').strip("'")
            if k and k not in res:
                res.append(k)
        return res

    raw_paid = ",".join([
        os.environ.get("DHARMA_LLM_KEY", ""),
        os.environ.get("DHARMA_LLM_API_KEY", ""),
        os.environ.get("GEMINI_PAID_KEY", ""),
    ])
    paid_all = _parse_keys(raw_paid)

    raw_free = ",".join([
        os.environ.get("GEMINI_API_KEYS", ""),
        os.environ.get("GEMINI_FREE_KEYS", ""),
        os.environ.get("GEMINI_API_KEY", ""),
    ])
    free_keys = [k for k in _parse_keys(raw_free) if k not in paid_all]

    # V8.6 STRICT $0 DEFAULT: ห้ามใช้คีย์ Paid โดยเด็ดขาด เว้นแต่ตั้ง ALLOW_PAID_KEY=true เอง
    allow_paid = str(os.environ.get("ALLOW_PAID_KEY", "false")).strip().lower() in ("1", "true", "yes")
    paid_keys = paid_all if allow_paid else []

    if not _API_KEY_DIAG_PRINTED:
        _API_KEY_DIAG_PRINTED = True
        free_tails = ", ".join(f"...{k[-4:]}" for k in free_keys) if free_keys else "NONE"
        paid_msg = ", ".join(f"...{k[-4:]}" for k in paid_keys) if paid_keys else "LOCKED (โหมดฟรี 100% — ไม่ตัดเงิน)"
        print(f"🆓 [API Check] Free ({len(free_keys)}): [{free_tails}]", flush=True)
        print(f"🛡️ [API Check] Paid Key: [{paid_msg}]", flush=True)

    return free_keys, paid_keys


def _extract_json_dict(raw_txt: str) -> dict:
    cleaned = re.sub(r"^```(?:json)?\s*", "", str(raw_txt or "").strip(), flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned.strip())
    fb, lb = cleaned.find("{"), cleaned.rfind("}")
    if fb != -1 and lb > fb:
        cleaned = cleaned[fb : lb + 1]
    data = json.loads(cleaned)
    if not isinstance(data, dict) or not isinstance(data.get("scenes"), list) or not data["scenes"]:
        raise ValueError("JSON ไม่มีรายการ scenes")
    return data


def _build_free_first_key_queue(start_idx: int):
    free_keys, paid_keys = _ordered_gemini_keys()
    nf = len(free_keys)
    ordered = []
    for off in range(nf):
        fi = (start_idx + off) % nf
        ordered.append((free_keys[fi], False, fi + 1, nf))
    for pi, pk in enumerate(paid_keys):
        ordered.append((pk, True, pi + 1, len(paid_keys)))
    return ordered, nf


def call_llm_for_script(full_prompt: str) -> dict:
    _v77_pre = _v77_load_prebuilt_script_json(os.environ.get('EP_QUERY', ''))
    if _v77_pre:
        return _v78_lock_single_style(_v73_apply_voice_and_style_overrides(_enforce_visual_style_prompts(_v77_pre)))
    global _LLM_KEY_IDX
    free_keys, paid_keys = _ordered_gemini_keys()
    if not free_keys and not paid_keys:
        raise RuntimeError("❌ ไม่พบ Gemini API Key (ตั้ง GEMINI_API_KEYS หรือ DHARMA_LLM_KEY)")

    if not paid_keys:
        print("⚠️ คำเตือน: ไม่พบคีย์ Paid (DHARMA_LLM_KEY) — จะใช้ได้เฉพาะคีย์ฟรี", flush=True)

    # V6.8: ให้โอกาสคีย์ฟรีวนลองสูงสุด 6 นาที (300 วิ) ก่อนตัดเข้าคีย์ Paid ตอนท้าย
    FREE_BUDGET_SEC = 0.0 if str(_v73_get_control_cfg().get("key_priority", "")).upper() == "PAID_FIRST" else 360.0
    free_models = [("gemini-4-helium", 45), ("gemini-3.8-flash", 45), ("gemini-3.1-flash-lite", 40), ("gemini-2.5-flash", 45)]
    paid_models = [("gemini-4-hydrogen", 120), ("gemini-3.8-flash", 90), ("gemini-flash-latest", 75)]

    t_start = time.time()
    last_err = ""

    if free_keys:
        nf = len(free_keys)
        max_rounds = min(4, max(1, nf))
        for rnd in range(max_rounds):
            if time.time() - t_start >= FREE_BUDGET_SEC:
                break
            for mdl, req_timeout in free_models:
                elapsed = time.time() - t_start
                remain = FREE_BUDGET_SEC - elapsed
                if remain < 15:
                    print(f"⏱️ ครบโควต้าคีย์ฟรี 6 นาที ({elapsed:.0f} วิ) -> ตัดเข้าคีย์ Paid ตอนท้าย!", flush=True)
                    break
                eff_timeout = max(20, min(req_timeout, int(remain)))
                fi = _LLM_KEY_IDX % nf
                key = free_keys[fi]
                _LLM_KEY_IDX = (fi + 1) % nf
                tag = f"Free#{fi+1}/{nf} R{rnd+1}"
                try:
                    print(f"⏳ [FREE {elapsed:.0f}/{int(FREE_BUDGET_SEC)}s] {mdl} [{tag}] เขียนบท JSON... (timeout {eff_timeout}s)", flush=True)
                    url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={key}"
                    r = requests.post(
                        url,
                        json={
                            "contents": [{"parts": [{"text": full_prompt}]}],
                            "generationConfig": {"temperature": 0.75, "responseMimeType": "application/json"},
                        },
                        timeout=eff_timeout,
                    )
                    if r.status_code == 200:
                        _pts = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
                        txt = "\n".join(
                            p.get("text", "") for p in _pts if isinstance(p, dict) and p.get("thought") is not True and p.get("text")
                        ).strip()
                        data = _extract_json_dict(txt)
                        print(f"🧠 [{mdl} | {tag}] เขียนบทสำเร็จ: {data.get('title', '')} ({len(data['scenes'])} ซีน)", flush=True)
                        return _enforce_visual_style_prompts(data)
                    last_err = f"HTTP {r.status_code}: {r.text[:120]}"
                    print(f"❌ [HTTP {r.status_code} ERROR] {mdl} [{tag}] -> {r.text[:120]}", flush=True)
                    if r.status_code in (429, 503):
                        time.sleep(3)
                except requests.exceptions.Timeout:
                    last_err = f"Timeout {eff_timeout}s"
                    print(f"⏱️ [TIMEOUT {eff_timeout}s] {mdl} [{tag}] คิดนานเกินกำหนด -> ลองตัวถัดไป", flush=True)
                except Exception as e:
                    last_err = str(e)[:120]
                    print(f"💥 [SYSTEM ERROR] {mdl} [{tag}] -> {last_err}", flush=True)

    # เฟสสุดท้าย: ตัดเข้าคีย์ Paid (เฉพาะ Text/JSON ~0.10-0.30 บาท/คลิป)
    for mdl, req_timeout in paid_models:
        for pk in paid_keys:
            tag = f"PAID ...{pk[-4:]}"
            for t_i in range(2):
                try:
                    print(f"💳 [PAID FINAL FALLBACK] {mdl} [{tag}] เขียนบท JSON... (timeout {req_timeout}s)", flush=True)
                    url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={pk}"
                    r = requests.post(
                        url,
                        json={
                            "contents": [{"parts": [{"text": full_prompt}]}],
                            "generationConfig": {"temperature": 0.75, "responseMimeType": "application/json"},
                        },
                        timeout=req_timeout,
                    )
                    if r.status_code == 200:
                        _pts = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
                        txt = "\n".join(
                            p.get("text", "") for p in _pts if isinstance(p, dict) and p.get("thought") is not True and p.get("text")
                        ).strip()
                        data = _extract_json_dict(txt)
                        print(f"🧠 [{mdl} | {tag}] เขียนบทสำเร็จ: {data.get('title', '')} ({len(data['scenes'])} ซีน)", flush=True)
                        return _enforce_visual_style_prompts(data)
                    last_err = f"HTTP {r.status_code}: {r.text[:120]}"
                    print(f"❌ [PAID HTTP {r.status_code} ERROR] {mdl} [{tag}] -> {r.text[:120]}", flush=True)
                    if r.status_code in (500, 502, 503, 504) and t_i == 0:
                        time.sleep(4)
                        continue
                    break
                except requests.exceptions.Timeout:
                    last_err = f"PAID Timeout {req_timeout}s"
                    print(f"⏱️ [PAID TIMEOUT {req_timeout}s] {mdl} [{tag}] -> ข้ามโมเดลถัดไป", flush=True)
                    break
                except Exception as e:
                    last_err = str(e)[:120]
                    print(f"💥 [PAID SYSTEM ERROR] {mdl} [{tag}] -> {last_err}", flush=True)
                    break

    raise RuntimeError(f"❌ เรียก LLM ทุกโมเดลไม่สำเร็จ: {last_err}")


def generate_full_script_by_duration(gas_data: dict) -> dict:
    mode_key, num_ch, sc_per_ch = resolve_duration_plan(DURATION_MODE)
    print(f"🎬 โหมดความยาว: {mode_key} ({num_ch} บท x {sc_per_ch} ซีน = {num_ch * sc_per_ch} ซีน)", flush=True)
    if num_ch == 1:
        return call_llm_for_script(build_prompt_from_sheet_idea(gas_data, 1, 1, "", sc_per_ch))

    master = None
    all_scenes = []
    recap = ""
    for ch in range(1, num_ch + 1):
        print(f"📖 กำลังเขียนบทที่ {ch}/{num_ch}...", flush=True)
        part = call_llm_for_script(build_prompt_from_sheet_idea(gas_data, ch, num_ch, recap, sc_per_ch))
        if master is None:
            master = dict(part)
        recap = part.get("continuity_summary") or recap
        for sc in (part.get("scenes") or []):
            sc_copy = dict(sc)
            sc_copy["id"] = len(all_scenes) + 1
            all_scenes.append(sc_copy)
        time.sleep(1.5)
    master["scenes"] = all_scenes
    master["continuity_summary"] = recap
    return master

# ------------------------------------------------------------------------------
# 2. AUDIO ENGINE + EXACT AUDIO-VALLEY SUBTITLE SYNC
# ------------------------------------------------------------------------------
def make_silence_wav(dur_sec: float, out_wav: Path):
    n = max(1, int(SR * dur_sec))
    pcm = np.zeros(n, dtype=np.int16)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())


def convert_master_wav(in_path: Path, out_wav: Path, extra_fx: str = None):
    af = extra_fx if extra_fx else LOUDNORM_FILTER
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(in_path), "-af", af, "-ac", "1", "-ar", str(SR), "-c:a", "pcm_s16le", str(out_wav)],
        check=True,
    )


def concat_wavs(wav_list, out_wav: Path):
    if len(wav_list) == 1:
        Path(wav_list[0]).replace(out_wav)
        return
    lst = out_wav.with_suffix(".concat.txt")
    lst.write_text("\n".join(f"file '{Path(p).resolve()}'" for p in wav_list), encoding="utf-8")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-ac", "1", "-ar", str(SR), "-c:a", "pcm_s16le", str(out_wav)],
        check=True,
    )
    lst.unlink(missing_ok=True)
    for p in wav_list:
        Path(p).unlink(missing_ok=True)


def split_by_pauses(text: str):
    tokens = re.split(r"(\[pause(?::[0-9.]+)?\])", text, flags=re.IGNORECASE)
    chunks = []
    for tok in tokens:
        if not tok or not tok.strip():
            continue
        m = re.match(r"^\[pause(?::([0-9.]+))?\]$", tok.strip(), flags=re.IGNORECASE)
        if m:
            p_sec = float(m.group(1)) if m.group(1) else 0.34
            if chunks:
                chunks[-1] = (chunks[-1][0], max(chunks[-1][1], p_sec))
        else:
            clean = tok.replace("...", " ").strip()
            if clean:
                chunks.append((clean, 0.0))
    return chunks or [(sanitize_display_text(text), 0.0)]


_TTS_COOLDOWN = {}
_TTS_KEY_IDX = 0


def _tts_gemini_single_chunk(text: str, preset_key: str, out_wav: Path, keys: list) -> bool:
    """โหมดประหยัดเครดิต TTS: วนใช้คีย์ฟรีก่อนทุกตัว -> ใช้คีย์ Paid สำรองเฉพาะตอนคีย์ฟรีทุกตัวติด 429/คูลดาวน์"""
    global _TTS_KEY_IDX
    from google import genai
    from google.genai import types

    cfg = GEMINI_TTS_PRESETS.get(preset_key, GEMINI_TTS_PRESETS["narrator_warm"])
    ordered, nf = _build_free_first_key_queue(_TTS_KEY_IDX)
    if not ordered:
        ordered = [(k, False, i + 1, len(keys)) for i, k in enumerate(keys)]
    if not ordered:
        return False

    for mdl in ("gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts", "gemini-2.5-flash-preview-tts"):
        for round_try in range(2):
            now = time.time()
            tried_any = False
            min_wait = 999.0
            for key, is_paid, knum, ktot in ordered:
                cd_until = _TTS_COOLDOWN.get((mdl, key), 0.0)
                if cd_until > now:
                    min_wait = min(min_wait, cd_until - now)
                    continue
                tried_any = True
                tag = f"PAID-BACKUP ...{key[-4:]}" if is_paid else f"Free#{knum}/{ktot}"
                try:
                    client = genai.Client(api_key=key, http_options={"api_version": "v1beta"})
                    part_obj = types.Part(text=text)
                    if "3.8" in mdl:
                        try:
                            part_obj = types.Part(
                                text=text,
                                speech_metadata=types.SpeechMetadata(speaker=preset_key, style=cfg["style"]),
                            )
                        except Exception:
                            part_obj = types.Part(text=text)
                    resp = client.models.generate_content(
                        model=mdl,
                        contents=types.Content(parts=[part_obj]),
                        config=types.GenerateContentConfig(
                            response_modalities=["AUDIO"],
                            speech_config=types.SpeechConfig(
                                voice_config=types.VoiceConfig(
                                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=cfg["voice"])
                                )
                            ),
                        ),
                    )
                    for part in resp.candidates[0].content.parts:
                        if part.inline_data and part.inline_data.data:
                            raw = part.inline_data.data
                            audio_bytes = base64.b64decode(raw) if isinstance(raw, str) else raw
                            mime = str(getattr(part.inline_data, "mime_type", None) or "audio/L16;rate=24000")
                            raw_wav = out_wav.with_suffix(".gemraw.wav")
                            from shared_media_core import write_raw_audio_to_wav as _write_raw_audio_to_wav
                            _write_raw_audio_to_wav(audio_bytes, mime, raw_wav)
                            body_wav = out_wav.with_suffix(".gembody.wav")
                            pad_wav = out_wav.with_suffix(".gempad.wav")
                            convert_master_wav(raw_wav, body_wav, LOUDNORM_FILTER)
                            raw_wav.unlink(missing_ok=True)
                            make_silence_wav(0.85, pad_wav)
                            concat_wavs([body_wav, pad_wav], out_wav)
                            if (not is_paid) and nf > 0:
                                _TTS_KEY_IDX = knum % nf
                            elif is_paid:
                                print(f"🛡️ [TTS สำรองสำเร็จด้วย {tag}] (คีย์ฟรีทุกตัวติดคูลดาวน์)", flush=True)
                            return True
                except Exception as e:
                    err_s = str(e)
                    if "429" in err_s or "RESOURCE_EXHAUSTED" in err_s:
                        _TTS_COOLDOWN[(mdl, key)] = time.time() + 65.0
                    print(f"⚠️ Gemini TTS ({mdl} [{tag}]) retry: {err_s[:105]}", flush=True)

            if not tried_any and round_try == 0 and min_wait <= 68.0 and ("SHORT" not in DURATION_MODE.upper()):
                wait_s = min(65.0, max(5.0, min_wait + 1.0))
                print(f"⏳ ทุกคีย์ติดคูลดาวน์ TTS -> รอ {wait_s:.0f} วิ เพื่อให้คีย์พร้อมใช้งานต่อ...", flush=True)
                time.sleep(wait_s)
            else:
                break
    return False

async def _edge_save_wave(text: str, cfg: dict, mp3_path: Path):
    import edge_tts
    comm = edge_tts.Communicate(text, cfg["voice"], rate=cfg["rate"], pitch=cfg["pitch"], volume=cfg["volume"])
    await comm.save(str(mp3_path))


def _tts_edge_wave_chunk(text: str, preset_key: str, out_wav: Path):
    cfg = EDGE_WAVE_PRESETS.get(preset_key, EDGE_WAVE_PRESETS["narrator_warm"])
    mp3_path = out_wav.with_suffix(".mp3")
    asyncio.run(_edge_save_wave(text, cfg, mp3_path))
    convert_master_wav(mp3_path, out_wav, cfg["ffmpeg_fx"])
    mp3_path.unlink(missing_ok=True)


def _tts_botnoi_chunk(text: str, speaker_key: str, out_wav: Path):
    assert BOTNOI_TOKEN, "Missing BOTNOI_TOKEN"
    spk_id = BOTNOI_SPEAKERS.get(speaker_key, "2")
    r = requests.post(
        "https://api-voice.botnoi.ai/openapi/v1/generate_audio",
        headers={"Botnoi-Token": BOTNOI_TOKEN, "Content-Type": "application/json"},
        json={"text": text, "speaker": str(spk_id), "volume": 1, "speed": 1.03, "type_media": "mp3", "save_file": "true", "language": "th"},
        timeout=45,
    )
    r.raise_for_status()
    data = r.json()
    audio_url = data.get("audio_url") or data.get("data", {}).get("audio_url")
    if not audio_url:
        raise RuntimeError(f"Botnoi no audio_url: {str(data)[:160]}")
    mp3_path = out_wav.with_suffix(".mp3")
    mp3_path.write_bytes(requests.get(audio_url, timeout=45).content)
    convert_master_wav(mp3_path, out_wav, LOUDNORM_FILTER)
    mp3_path.unlink(missing_ok=True)


def _tts_elevenlabs_chunk(text: str, speaker_key: str, out_wav: Path):
    assert ELEVENLABS_KEY, "Missing ELEVENLABS_API_KEY"
    vid = ELEVENLABS_VOICES.get(speaker_key, ELEVENLABS_VOICES["narrator"])
    r = requests.post(
        f"https://api.elevenlabs.io/v1/text-to-speech/{vid}",
        headers={"xi-api-key": ELEVENLABS_KEY, "Content-Type": "application/json", "Accept": "audio/mpeg"},
        json={
            "text": text,
            "model_id": os.getenv("ELEVENLABS_MODEL", "eleven_multilingual_v2"),
            "voice_settings": {"stability": 0.48, "similarity_boost": 0.78, "style": 0.35},
        },
        timeout=60,
    )
    r.raise_for_status()
    mp3_path = out_wav.with_suffix(".mp3")
    mp3_path.write_bytes(r.content)
    convert_master_wav(mp3_path, out_wav, LOUDNORM_FILTER)
    mp3_path.unlink(missing_ok=True)


def resolve_scene_voice_preset(scene: dict) -> str:
    vt = VOICE_TONE.upper()
    if "DOCUMENTARY_WARM" in vt:
        return "narrator_warm"
    if "CALM_FEMALE" in vt:
        return "narrator_female_calm"
    if "DRAMATIC_DEEP" in vt:
        return "narrator_dramatic"
    speaker_key = scene.get("speaker", "narrator")
    return scene.get("voice_preset") or (
        "friend_excited" if speaker_key == "friend" else
        "ton_smug" if speaker_key == "ton" else
        ("narrator_dramatic" if scene.get("mood") == "sad" else "narrator_warm")
    )


def synthesize_scene_voice(scene: dict, out_wav: Path):
    text = str(scene.get("text") or scene.get("caption_pop") or "ธรรมใกล้ใจ")
    speaker_key = scene.get("speaker", "narrator")
    preset_key = resolve_scene_voice_preset(scene)
    gem_keys, _ = _ordered_gemini_keys()

    if TTS_ENGINE == "GEMINI_FREE_TTS" and gem_keys:
        natural_text = re.sub(r"\s*\[pause(?::[0-9.]+)?\]\s*", ", ", text, flags=re.IGNORECASE).strip(", ")
        print(f"🎙️ [Gemini 3.8 Flash TTS] {preset_key}: {natural_text[:36]}...", flush=True)
        if _tts_gemini_single_chunk(natural_text, preset_key, out_wav, gem_keys):
            return
        print("⚠️ Gemini TTS ไม่ผ่าน -> สลับใช้ EDGE_WAVE อัตโนมัติ", flush=True)

    chunks = split_by_pauses(text)
    part_wavs = []
    for ci, (chunk_txt, pause_sec) in enumerate(chunks):
        c_wav = out_wav.with_name(f"{out_wav.stem}_p{ci}.wav")
        used_paid = False
        try:
            if TTS_ENGINE == "BOTNOI" and BOTNOI_TOKEN:
                _tts_botnoi_chunk(chunk_txt, speaker_key, c_wav)
                used_paid = True
            elif TTS_ENGINE == "ELEVENLABS" and ELEVENLABS_KEY:
                _tts_elevenlabs_chunk(chunk_txt, speaker_key, c_wav)
                used_paid = True
        except Exception as e:
            print(f"⚠️ Paid TTS ({TTS_ENGINE}) failed: {e} -> fallback EDGE_WAVE", flush=True)

        if not used_paid:
            _tts_edge_wave_chunk(chunk_txt, preset_key, c_wav)
        part_wavs.append(c_wav)

        if pause_sec > 0.05:
            s_wav = out_wav.with_name(f"{out_wav.stem}_s{ci}.wav")
            make_silence_wav(pause_sec, s_wav)
            part_wavs.append(s_wav)

    end_pad = out_wav.with_name(f"{out_wav.stem}_endpad.wav")
    make_silence_wav(0.85, end_pad)
    part_wavs.append(end_pad)
    concat_wavs(part_wavs, out_wav)
    print(f"🎙️ [{TTS_ENGINE}/{preset_key}] เสร็จแล้ว", flush=True)


def analyze_audio_and_subtitles(wav_path: Path, raw_text: str):
    with wave.open(str(wav_path), "rb") as wf:
        n_frames = wf.getnframes()
        rate = wf.getframerate()
        raw = wf.readframes(n_frames)
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    dur = max(1.5, len(samples) / float(rate))
    total_vframes = int(math.ceil(dur * FPS))
    spf = max(1, int(rate / FPS))

    rms_list = []
    for fi in range(total_vframes):
        seg = samples[fi * spf : (fi + 1) * spf]
        rms_list.append(float(np.sqrt(np.mean(seg * seg))) if len(seg) else 0.0)

    arr = np.array(rms_list, dtype=np.float32)
    peak = max(0.04, float(np.percentile(arr, 95))) if len(arr) else 0.1

    mouth_states = []
    for fi, rms in enumerate(rms_list):
        norm = rms / peak
        if norm < 0.09:
            st = 0
        elif norm < 0.34:
            st = 1
        else:
            st = 2 if (fi // 2) % 2 == 0 else 1
        mouth_states.append(st)

    try:
        from gemini_stt_sync import align_subtitles_with_gemini_stt
        _stt_tl = align_subtitles_with_gemini_stt(wav_path, raw_text, dur)
        if _stt_tl:
            return dur, mouth_states, [(s, e, sanitize_display_text(t)) for (s, e, t) in _stt_tl if sanitize_display_text(t)]
    except Exception:
        pass

    tokens = re.split(r"(\[pause(?::[0-9.]+)?\])", str(raw_text or ""), flags=re.IGNORECASE)
    phrases = []
    for tok in tokens:
        if not tok or not tok.strip():
            continue
        m = re.match(r"^\[pause(?::([0-9.]+))?\]$", tok.strip(), flags=re.IGNORECASE)
        if m:
            if phrases:
                phrases[-1]["pause_after"] += float(m.group(1)) if m.group(1) else 0.34
        else:
            clean = sanitize_display_text(tok)
            if clean:
                phrases.append({"text": clean, "pause_after": 0.0})

    if not phrases:
        return dur, mouth_states, [(0.0, dur, sanitize_display_text(raw_text))]

    merged = []
    for ph in phrases:
        if merged and len(merged[-1]["text"]) < 18 and (len(merged[-1]["text"]) + 1 + len(ph["text"])) <= 40:
            merged[-1]["text"] += " " + ph["text"]
            merged[-1]["pause_after"] = ph["pause_after"]
        else:
            merged.append(dict(ph))

    final_phrases = []
    for ph in merged:
        txt = ph["text"]
        if len(txt) > 50 and " " in txt:
            words = txt.split(" ")
            mid = len(txt) // 2
            best_i, best_diff, acc = 1, 10**9, 0
            for wi in range(1, len(words)):
                acc += len(words[wi - 1]) + (1 if wi > 1 else 0)
                if abs(acc - mid) < best_diff:
                    best_diff, best_i = abs(acc - mid), wi
            final_phrases.append({"text": " ".join(words[:best_i]).strip(), "pause_after": 0.12})
            final_phrases.append({"text": " ".join(words[best_i:]).strip(), "pause_after": ph["pause_after"]})
        else:
            final_phrases.append(ph)

    active_idx = np.where(arr > peak * 0.08)[0]
    if len(active_idx) >= 2:
        t_start = max(0.0, (int(active_idx[0]) / float(FPS)) - 0.06)
        t_end = min(dur, (int(active_idx[-1]) / float(FPS)) + 0.10)
    else:
        t_start, t_end = 0.0, dur
    active_dur = max(0.5, t_end - t_start)

    weights = []
    for ph in final_phrases:
        base_chars = sum(1 for ch in ph["text"] if not (0x0E31 <= ord(ch) <= 0x0E3A or 0x0E47 <= ord(ch) <= 0x0E4E) and ch.strip())
        weights.append(max(4.0, float(base_chars)) + ph["pause_after"] * 9.0)
    tot_w = sum(weights)

    boundaries = [0.0]
    cum_w = 0.0
    for i in range(len(final_phrases) - 1):
        cum_w += weights[i]
        raw_t = t_start + active_dur * (cum_w / tot_w)
        lo = max(int((boundaries[-1] + 0.35) * FPS), int((raw_t - 0.55) * FPS))
        hi = min(total_vframes - 2, int((raw_t + 0.55) * FPS))
        if hi > lo:
            best_rel = int(np.argmin(arr[lo:hi]))
            snapped_t = (lo + best_rel) / float(FPS)
        else:
            snapped_t = raw_t
        boundaries.append(snapped_t)
    boundaries.append(dur)

    timeline = [(boundaries[i], boundaries[i + 1], final_phrases[i]["text"]) for i in range(len(final_phrases))]
    return dur, mouth_states, timeline


# ------------------------------------------------------------------------------
# 3. HYBRID IMAGE ENGINE: Cloudflare FLUX (4 steps, Multi-Account Rotation)
#    -> Hugging Face FLUX (HF_TOKEN) -> Pollinations Clean -> Procedural Bokeh
# ------------------------------------------------------------------------------
def fit_cover_9_16(im: Image.Image, crop_bottom_ratio: float = 0.0) -> Image.Image:
    im = im.convert("RGBA")
    if crop_bottom_ratio > 0:
        im = im.crop((0, 0, im.width, int(im.height * (1.0 - crop_bottom_ratio))))
    scale = max(W / float(im.width), H / float(im.height))
    nw, nh = max(W, int(round(im.width * scale))), max(H, int(round(im.height * scale)))
    resized = im.resize((nw, nh), Image.LANCZOS)
    cx0, cy0 = (nw - W) // 2, (nh - H) // 2
    return resized.crop((cx0, cy0, cx0 + W, cy0 + H))


def make_procedural_cinematic_bg(seed: int, mood: str) -> Image.Image:
    y = np.linspace(0, 1, H, dtype=np.float32)[:, None]
    x = np.linspace(-1, 1, W, dtype=np.float32)[None, :]
    palettes = {
        "shock": ((42, 32, 68), (242, 168, 108)),
        "smug": ((52, 34, 48), (245, 186, 114)),
        "calm": ((18, 28, 48), (48, 72, 108)),
        "sad": ((10, 16, 30), (34, 46, 72)),
        "teach": ((236, 226, 206), (176, 206, 198)),
        "warm": ((78, 54, 72), (248, 196, 130)),
    }
    c0, c1 = palettes.get(mood, ((24, 34, 56), (92, 134, 178)))
    glow = np.exp(-(x * x * 1.6 + (y - 0.38) ** 2 * 3.5))
    r = np.clip(c0[0] * (1 - y) + c1[0] * y + 36 * glow, 0, 255)
    g = np.clip(c0[1] * (1 - y) + c1[1] * y + 28 * glow, 0, 255)
    b = np.clip(c0[2] * (1 - y) + c1[2] * y + 24 * glow, 0, 255)
    bg = Image.fromarray(np.stack([r, g, b], axis=-1).astype(np.uint8), mode="RGB").convert("RGBA")

    rng = random.Random(seed * 97)
    bokeh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bokeh)
    for _ in range(18):
        bx, by, br = rng.randint(40, W - 40), rng.randint(120, H - 180), rng.randint(24, 95)
        bd.ellipse([bx - br, by - br, bx + br, by + br], fill=(255, 245, 220, rng.randint(18, 46)))
    bokeh = bokeh.filter(ImageFilter.GaussianBlur(radius=14))
    return Image.alpha_composite(bg, bokeh)


def _sanitize_cf_prompt(prompt: str) -> str:
    bad_words = [
        r"\bbedroom\b", r"\bbed\b", r"\bgambling\b", r"\bcasino\b", r"\bdebt\b",
        r"\bkill\b", r"\bdead\b", r"\bblood\b", r"\bgun\b", r"\bdrunk\b",
        r"\bnaked\b", r"\bbare\b", r"\bbody\b", r"\bdespair\b", r"\bdepression\b",
    ]
    clean = prompt
    for pat in bad_words:
        clean = re.sub(pat, "quiet room", clean, flags=re.IGNORECASE)
    return clean + ", wholesome peaceful anime art, safe for all ages"


def _try_cloudflare_flux(prompt: str, out_png: Path, prompt_out: list = None):
    global _CF_ROTATE_IDX
    if not CF_POOL:
        return None
    n = len(CF_POOL)
    cur_prompt = prompt
    with _CF_POOL_LOCK:
        start_idx = _CF_ROTATE_IDX % n
        alive_indices = [
            (start_idx + step) % n
            for step in range(n)
            if ((start_idx + step) % n) not in _CF_DEAD_SET
        ]
    max_cf_tries = min(2, len(alive_indices)) if HF_TOKEN else len(alive_indices)
    for idx in alive_indices[:max_cf_tries]:
        acc_id, token = CF_POOL[idx]
        url = f"https://api.cloudflare.com/client/v4/accounts/{acc_id}/ai/run/@cf/black-forest-labs/flux-1-schnell"
        try:
            r = requests.post(
                url,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json={"prompt": cur_prompt, "steps": 4},
                timeout=35,
            )
            if r.status_code == 200:
                ctype = r.headers.get("content-type", "")
                img_bytes = None
                if "application/json" in ctype:
                    js = r.json()
                    b64 = (js.get("result") or {}).get("image")
                    if b64:
                        img_bytes = base64.b64decode(b64)
                elif ctype.startswith("image/") or len(r.content) > 15000:
                    img_bytes = r.content

                if img_bytes and len(img_bytes) > 8000:
                    with _CF_POOL_LOCK:
                        _CF_ROTATE_IDX = (idx + 1) % n
                    im = Image.open(io.BytesIO(img_bytes))
                    fitted = fit_cover_9_16(im)
                    fitted.save(out_png)
                    print(f"🎨 [Cloudflare FLUX Acc#{idx+1}/{n}] เจนภาพสำเร็จ! ({im.width}x{im.height} -> 720x1280)", flush=True)
                    return fitted
            else:
                if r.status_code == 400 and "NSFW" in r.text:
                    print(f"⚠️ CF Acc#{idx+1} กรอง NSFW เข้มเกิน -> ล้างคำแล้วลองซ้ำอัตโนมัติ", flush=True)
                    cur_prompt = _sanitize_cf_prompt(cur_prompt)
                else:
                    if r.status_code in (401, 403, 429):
                        with _CF_POOL_LOCK: _CF_DEAD_SET.add(idx)
                    print(f"⚠️ CF Acc#{idx+1} HTTP {r.status_code}: {r.text[:100]}", flush=True)
        except Exception as e:
            print(f"⚠️ CF Acc#{idx+1} error: {str(e)[:90]}", flush=True)
    if prompt_out is not None:
        prompt_out[:] = [cur_prompt]
    return None

def _try_hf_flux(prompt: str, out_png: Path):
    if not HF_TOKEN:
        return None
    endpoints = [
        "https://router.huggingface.co/hf-inference/models/black-forest-labs/FLUX.1-schnell",
    ]
    for url in endpoints:
        try:
            r = requests.post(
                url,
                headers={"Authorization": f"Bearer {HF_TOKEN}", "Content-Type": "application/json"},
                json={"inputs": prompt, "parameters": {"num_inference_steps": 4}},
                timeout=60,
            )
            if r.status_code == 200 and len(r.content) > 12000 and r.headers.get("content-type", "").startswith("image"):
                im = Image.open(io.BytesIO(r.content))
                fitted = fit_cover_9_16(im)
                fitted.save(out_png)
                print(f"🤗 [Hugging Face FLUX Fallback] เจนภาพสำเร็จ!", flush=True)
                return fitted
        except Exception as e:
            print(f"⚠️ HF FLUX fallback error: {str(e)[:90]}", flush=True)
    return None


def generate_hybrid_scene_image(prompt: str, out_png: Path, seed: int, mood: str) -> Image.Image:
    style_suffix = STYLE_PROMPT_SUFFIX.get(VISUAL_STYLE, STYLE_PROMPT_SUFFIX["dharma_cinematic_realistic"])
    full_prompt = prompt if ("9:16" in prompt or "16:9" in prompt or prompt.lower().startswith("cohesive ")) else f"{prompt}, {style_suffix}"

    # 1) Cloudflare Workers AI FLUX (4 steps, วนบัญชี, ไร้ลายน้ำ 100%)
    cur_p_box = [full_prompt]
    cf_im = _try_cloudflare_flux(full_prompt, out_png, prompt_out=cur_p_box)
    if cf_im is not None:
        return cf_im
    cur_p = cur_p_box[0] if cur_p_box else full_prompt

    # 2) Hugging Face FLUX (HF_TOKEN)
    hf_im = _try_hf_flux(cur_p, out_png)
    if hf_im is not None:
        return hf_im

    # 3) Pollinations Clean Crop
    q = requests.utils.quote(cur_p)
    for idx, url in enumerate([
        f"https://image.pollinations.ai/prompt/{q}?width=768&height=1360&nologo=true&seed={seed}&model=flux",
        f"https://image.pollinations.ai/prompt/{q}?width=768&height=1360&nologo=true&seed={seed + 7}&model=turbo",
    ]):
        try:
            if idx > 0 or seed > 101:
                time.sleep(2.0)
            r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=35)
            if r.status_code == 200 and len(r.content) > 22000 and r.headers.get("content-type", "").startswith("image"):
                im = Image.open(io.BytesIO(r.content))
                fitted = fit_cover_9_16(im, crop_bottom_ratio=0.10)
                fitted.save(out_png)
                print(f"🖼️ [Pollinations Clean Fallback] seed={seed} สำเร็จ", flush=True)
                return fitted
        except Exception:
            pass

    # 4) Procedural Cinematic Bokeh
    im = make_procedural_cinematic_bg(seed, mood)
    im.save(out_png)
    print(f"🌅 [Procedural Bokeh Fallback] โทน {mood}", flush=True)
    return im


def generate_paid_hero_video(video_prompt: str, out_mp4: Path) -> bool:
    if VIDEO_ENGINE == "FAL_MINIMAX" and FAL_KEY:
        try:
            sub = requests.post(
                "https://queue.fal.run/fal-ai/minimax/video-01-live",
                headers={"Authorization": f"Key {FAL_KEY}", "Content-Type": "application/json"},
                json={"prompt": video_prompt, "prompt_optimizer": True},
                timeout=30,
            )
            sub.raise_for_status()
            req_id = sub.json()["request_id"]
            for _ in range(75):
                time.sleep(4)
                st = requests.get(f"https://queue.fal.run/fal-ai/minimax/requests/{req_id}/status", headers={"Authorization": f"Key {FAL_KEY}"}, timeout=20).json()
                if st.get("status") == "COMPLETED":
                    fin = requests.get(f"https://queue.fal.run/fal-ai/minimax/requests/{req_id}", headers={"Authorization": f"Key {FAL_KEY}"}, timeout=20).json()
                    v_url = fin.get("video", {}).get("url")
                    if v_url:
                        out_mp4.write_bytes(requests.get(v_url, timeout=90).content)
                        return True
                    break
                if st.get("status") in ("FAILED", "CANCELLED"):
                    break
        except Exception as e:
            print(f"⚠️ fal.ai failed: {e}", flush=True)

    elif VIDEO_ENGINE == "KIE_VEO_LITE" and KIE_API_KEY:
        try:
            sub = requests.post(
                "https://api.kie.ai/api/v1/veo/generate",
                headers={"Authorization": f"Bearer {KIE_API_KEY}", "Content-Type": "application/json"},
                json={"prompt": video_prompt, "model": "veo3_fast", "aspectRatio": "9:16"},
                timeout=30,
            )
            sub.raise_for_status()
            task_id = sub.json().get("data", {}).get("taskId")
            if task_id:
                for _ in range(75):
                    time.sleep(4)
                    st = requests.get(f"https://api.kie.ai/api/v1/veo/record-info?taskId={task_id}", headers={"Authorization": f"Bearer {KIE_API_KEY}"}, timeout=20).json()
                    d = st.get("data", {})
                    if d.get("successFlag") == 1:
                        urls = d.get("response", {}).get("resultUrls", [])
                        if urls:
                            out_mp4.write_bytes(requests.get(urls[0], timeout=90).content)
                            return True
                        break
                    if d.get("successFlag") in (2, 3):
                        break
        except Exception as e:
            print(f"⚠️ Kie.ai failed: {e}", flush=True)
    return False


# ------------------------------------------------------------------------------
# 4. 2x SSAA 2.5D POP-OUT PUPPETS + FULL-IMAGE KEN BURNS + SYNCED SUBTITLE UI
# ------------------------------------------------------------------------------
def add_sticker_popout_effect(rgba_img: Image.Image, border_px: int = 9, accent=(255, 255, 255)) -> Image.Image:
    pad = border_px + 22
    cw, ch = rgba_img.width + pad * 2, rgba_img.height + pad * 2
    canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    alpha = rgba_img.split()[3]

    glow_alpha = alpha.filter(ImageFilter.GaussianBlur(radius=14))
    glow = Image.new("RGBA", rgba_img.size, (*accent, 110))
    glow.putalpha(glow_alpha.point(lambda p: int(p * 0.45)))
    canvas.alpha_composite(glow, (pad, pad))

    shadow_alpha = alpha.filter(ImageFilter.GaussianBlur(radius=12))
    shadow = Image.new("RGBA", rgba_img.size, (8, 10, 20, 175))
    shadow.putalpha(shadow_alpha.point(lambda p: int(p * 0.72)))
    canvas.alpha_composite(shadow, (pad + 10, pad + 18))

    dilated = alpha.filter(ImageFilter.MaxFilter(size=border_px * 2 + 1)).filter(ImageFilter.GaussianBlur(radius=1.2))
    dilated = dilated.point(lambda p: 255 if p > 110 else int(p * 2.2))
    outline = Image.new("RGBA", rgba_img.size, (255, 255, 255, 250))
    outline.putalpha(dilated)
    canvas.alpha_composite(outline, (pad, pad))
    canvas.alpha_composite(rgba_img, (pad, pad))
    return canvas


_RIG_CACHE_MAP = None


def _clean_rig_edges(rgba: Image.Image) -> Image.Image:
    """ตัดพื้นเขียว + ลบขอบเขียวเรือง (Green Halo) รอบเส้นผมให้เนียนกริบ"""
    arr = np.array(rgba.convert("RGBA"), dtype=np.int16)
    h, w = arr.shape[:2]
    r, g, b, a = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2], arr[:, :, 3]

    corners = [arr[2, 2], arr[2, max(0, w - 3)], arr[max(0, h - 3), 2], arr[max(0, h - 3), max(0, w - 3)]]
    if any(c[3] > 200 and c[1] > 175 and (c[1] - c[0]) > 55 and (c[1] - c[2]) > 55 for c in corners):
        green_bg = (g > 150) & ((g - r) > 45) & ((g - b) > 45)
        a[green_bg] = 0

    green_fringe = (a > 0) & (g > 90) & ((g - np.maximum(r, b)) > 28)
    a[green_fringe] = 0
    spill = (a > 0) & (g > np.maximum(r, b))
    g[spill] = np.maximum(r[spill], b[spill])

    out = np.stack([np.clip(r, 0, 255), np.clip(g, 0, 255), np.clip(b, 0, 255), np.clip(a, 0, 255)], axis=-1).astype(np.uint8)
    return Image.fromarray(out, mode="RGBA")


def _resolve_custom_rig_file(speaker_key: str, mouth_state: int):
    global _RIG_CACHE_MAP
    rig_dir = Path("assets/dharma_rigs")
    if _RIG_CACHE_MAP is None:
        _RIG_CACHE_MAP = {}
        found_files = []
        if rig_dir.exists():
            for p in sorted(rig_dir.iterdir()):
                if p.is_file() and p.suffix.lower() in (".png", ".webp", ".jpg", ".jpeg"):
                    found_files.append(p)
        print(f"🎭 ตรวจสอบ assets/dharma_rigs/: พบ {len(found_files)} ไฟล์ -> {[p.name for p in found_files]}", flush=True)
        for spk in ("friend", "ton", "narrator"):
            _RIG_CACHE_MAP[spk] = {}
            for ms in (0, 1, 2):
                chosen = None
                for p in found_files:
                    clean_stem = re.sub(r"\.(png|webp|jpg|jpeg)$", "", p.stem, flags=re.IGNORECASE).lower()
                    if clean_stem == f"{spk}_{ms}":
                        chosen = p
                        break
                if chosen is None:
                    for p in found_files:
                        clean_stem = re.sub(r"\.(png|webp|jpg|jpeg)$", "", p.stem, flags=re.IGNORECASE).lower()
                        if clean_stem in (f"{spk}_0", spk):
                            chosen = p
                            break
                if chosen is None:
                    for p in found_files:
                        if spk in p.stem.lower():
                            chosen = p
                            break
                _RIG_CACHE_MAP[spk][ms] = chosen
        print(
            "🎭 จับคู่ตัวละคร PNG: "
            + ", ".join(f"{k}={(_RIG_CACHE_MAP[k][0].name if _RIG_CACHE_MAP[k][0] else 'ไม่มี(ใช้ตัววาด)')}" for k in ("friend", "ton", "narrator")),
            flush=True,
        )
    return (_RIG_CACHE_MAP.get(speaker_key) or {}).get(mouth_state)


def build_puppet_frame(speaker_key: str, mood: str, mouth_state: int, blink: bool = False) -> Image.Image:
    meta = CHAR_META.get(speaker_key, CHAR_META["narrator"])
    use_custom_png = ("CUSTOM" in str(CHARACTER_STYLE).upper()) or ("PNG" in str(CHARACTER_STYLE).upper())
    custom_rig = _resolve_custom_rig_file(speaker_key, mouth_state) if use_custom_png else None
    if custom_rig is not None and custom_rig.exists():
        raw = _clean_rig_edges(Image.open(custom_rig).convert("RGBA"))
        bbox = raw.getbbox()
        if bbox:
            raw = raw.crop(bbox)
        raw.thumbnail((260, 312), Image.LANCZOS)
        return add_sticker_popout_effect(raw, border_px=6, accent=meta["accent"])
    S = 3
    cw, ch = 440 * S, 540 * S
    img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx, ink, lw = cw // 2, (28, 25, 23, 255), 6 * S

    d.ellipse([cx - 122*S, 68*S, cx + 122*S, 286*S], fill=(*meta["hair"], 255), outline=ink, width=lw)
    d.rounded_rectangle([cx - 128*S, 322*S, cx + 128*S, 520*S], radius=76*S, fill=(*meta["shirt"], 255), outline=ink, width=lw)
    d.pieslice([cx - 120*S, 326*S, cx + 124*S, 516*S], start=330, end=85, fill=(*meta["shirt_dark"], 150))

    if speaker_key == "narrator":
        d.polygon([(cx - 46*S, 324*S), (cx, 396*S), (cx + 46*S, 324*S)], fill=(254, 249, 239, 255), outline=ink)
        d.line([(cx - 46*S, 324*S), (cx, 396*S), (cx + 46*S, 324*S)], fill=ink, width=4*S)
        d.line([(cx, 396*S), (cx, 495*S)], fill=(254, 249, 239, 170), width=4*S)
    else:
        d.polygon([(cx - 40*S, 324*S), (cx, 378*S), (cx + 40*S, 324*S)], fill=(255, 255, 255, 240), outline=ink)
        d.line([(cx - 40*S, 324*S), (cx, 378*S), (cx + 40*S, 324*S)], fill=ink, width=4*S)

    if speaker_key == "ton" and mood == "smug":
        d.arc([cx - 68*S, 306*S, cx + 68*S, 424*S], start=12, end=168, fill=(217, 119, 6, 255), width=18*S)
        d.arc([cx - 66*S, 306*S, cx + 66*S, 420*S], start=14, end=166, fill=(250, 204, 21, 255), width=12*S)
        d.ellipse([cx - 16*S, 404*S, cx + 16*S, 436*S], fill=(250, 204, 21, 255), outline=ink, width=4*S)
        d.ellipse([cx - 8*S, 410*S, cx, 418*S], fill=(255, 255, 255, 210))

    d.rounded_rectangle([cx - 28*S, 274*S, cx + 28*S, 344*S], radius=16*S, fill=(*meta["skin"], 255), outline=ink, width=5*S)
    d.pieslice([cx - 32*S, 260*S, cx + 32*S, 316*S], start=0, end=180, fill=(*meta["skin_shadow"], 220))

    for side_dir in (-1, 1):
        ex0 = cx + side_dir * 98*S
        d.ellipse([ex0 - 22*S, 174*S, ex0 + 22*S, 228*S], fill=(*meta["skin"], 255), outline=ink, width=5*S)
        d.arc([ex0 - 11*S, 186*S, ex0 + 11*S, 216*S], start=260 if side_dir > 0 else 80, end=100 if side_dir > 0 else 280, fill=(*meta["skin_shadow"], 255), width=4*S)

    d.ellipse([cx - 102*S, 84*S, cx + 102*S, 298*S], fill=(*meta["skin"], 255), outline=ink, width=lw)
    d.arc([cx - 96*S, 92*S, cx + 96*S, 292*S], start=15, end=110, fill=(*meta["skin_shadow"], 130), width=14*S)
    d.pieslice([cx - 108*S, 62*S, cx + 108*S, 216*S], start=178, end=362, fill=(*meta["hair"], 255), outline=ink, width=lw)

    if speaker_key == "friend":
        d.polygon([(cx - 82*S, 128*S), (cx - 46*S, 158*S), (cx - 18*S, 122*S), (cx + 12*S, 154*S), (cx + 48*S, 118*S), (cx + 88*S, 140*S), (cx + 98*S, 108*S), (cx - 96*S, 108*S)], fill=(*meta["hair"], 255))
        d.polygon([(cx - 48*S, 76*S), (cx - 8*S, 36*S), (cx + 26*S, 76*S)], fill=(*meta["hair"], 255), outline=ink)
    elif speaker_key == "ton":
        d.polygon([(cx - 96*S, 120*S), (cx - 24*S, 38*S), (cx + 68*S, 54*S), (cx + 102*S, 124*S)], fill=(*meta["hair"], 255), outline=ink)
        d.line([(cx - 96*S, 120*S), (cx - 24*S, 38*S), (cx + 68*S, 54*S), (cx + 102*S, 124*S)], fill=ink, width=5*S)
    else:
        d.polygon([(cx - 96*S, 134*S), (cx - 26*S, 118*S), (cx - 6*S, 146*S), (cx + 20*S, 116*S), (cx + 96*S, 136*S), (cx + 96*S, 100*S), (cx - 96*S, 100*S)], fill=(*meta["hair"], 255))

    d.arc([cx - 72*S, 78*S, cx + 72*S, 142*S], start=205, end=330, fill=(*meta["hair_hi"], 190), width=10*S)
    d.ellipse([cx - 80*S, 206*S, cx - 44*S, 226*S], fill=(248, 113, 113, 85))
    d.ellipse([cx + 44*S, 206*S, cx + 80*S, 226*S], fill=(248, 113, 113, 85))
    d.arc([cx - 6*S, 186*S, cx + 8*S, 206*S], start=280, end=80, fill=(*meta["skin_shadow"], 255), width=4*S)

    if speaker_key == "ton" and mood == "smug":
        d.rounded_rectangle([cx - 82*S, 152*S, cx - 10*S, 202*S], radius=14*S, fill=(15, 23, 42, 248), outline=(250, 204, 21, 255), width=5*S)
        d.rounded_rectangle([cx + 10*S, 152*S, cx + 82*S, 202*S], radius=14*S, fill=(15, 23, 42, 248), outline=(250, 204, 21, 255), width=5*S)
        d.line([(cx - 10*S, 172*S), (cx + 10*S, 172*S)], fill=(250, 204, 21, 255), width=5*S)
        d.line([(cx - 68*S, 162*S), (cx - 44*S, 190*S)], fill=(255, 255, 255, 165), width=6*S)
        d.line([(cx + 22*S, 162*S), (cx + 46*S, 190*S)], fill=(255, 255, 255, 165), width=6*S)
    elif blink:
        for ex in (cx - 42*S, cx + 42*S):
            d.arc([ex - 18*S, 156*S, ex + 18*S, 178*S], start=15, end=165, fill=ink, width=5*S)
    else:
        for ex in (cx - 42*S, cx + 42*S):
            er = 18*S if mood == "shock" else 14*S
            d.ellipse([ex - er, 168*S - er, ex + er, 168*S + er], fill=(255, 255, 255, 255), outline=ink, width=4*S)
            pr = 9*S if mood != "shock" else 7*S
            d.ellipse([ex - pr, 168*S - pr, ex + pr, 168*S + pr], fill=(30, 27, 24, 255))
            d.ellipse([ex - pr + 3*S, 168*S - pr + 3*S, ex - pr + 9*S, 168*S - pr + 9*S], fill=(255, 255, 255, 255))
            d.ellipse([ex + 2*S, 168*S + 3*S, ex + 6*S, 168*S + 7*S], fill=(255, 255, 255, 190))

    if speaker_key == "narrator":
        gcol = (146, 64, 14, 245)
        d.ellipse([cx - 74*S, 138*S, cx - 12*S, 200*S], outline=gcol, width=5*S)
        d.ellipse([cx + 12*S, 138*S, cx + 74*S, 200*S], outline=gcol, width=5*S)
        d.line([(cx - 12*S, 168*S), (cx + 12*S, 168*S)], fill=gcol, width=5*S)
        d.arc([cx - 64*S, 148*S, cx - 22*S, 190*S], start=210, end=260, fill=(255, 255, 255, 160), width=4*S)
        d.arc([cx + 22*S, 148*S, cx + 64*S, 190*S], start=210, end=260, fill=(255, 255, 255, 160), width=4*S)

    if mood == "shock":
        d.arc([cx - 64*S, 126*S, cx - 18*S, 150*S], start=190, end=350, fill=ink, width=5*S)
        d.arc([cx + 18*S, 126*S, cx + 64*S, 150*S], start=190, end=350, fill=ink, width=5*S)
    elif mood == "smug":
        d.line([(cx - 62*S, 138*S), (cx - 18*S, 146*S)], fill=ink, width=5*S)
        d.arc([cx + 18*S, 128*S, cx + 64*S, 150*S], start=190, end=345, fill=ink, width=5*S)
    else:
        d.arc([cx - 62*S, 136*S, cx - 20*S, 152*S], start=195, end=345, fill=ink, width=5*S)
        d.arc([cx + 20*S, 136*S, cx + 62*S, 152*S], start=195, end=345, fill=ink, width=5*S)

    my = 238*S
    if mouth_state == 0:
        if mood == "smug":
            d.arc([cx - 24*S, my - 12*S, cx + 32*S, my + 14*S], start=10, end=155, fill=ink, width=5*S)
        elif mood == "shock":
            d.ellipse([cx - 10*S, my - 6*S, cx + 10*S, my + 10*S], fill=(185, 28, 28, 255), outline=ink, width=4*S)
        else:
            d.arc([cx - 24*S, my - 10*S, cx + 24*S, my + 12*S], start=15, end=165, fill=ink, width=5*S)
    elif mouth_state == 1:
        d.ellipse([cx - 16*S, my - 9*S, cx + 16*S, my + 15*S], fill=(185, 28, 28, 255), outline=ink, width=4*S)
        d.ellipse([cx - 9*S, my + 3*S, cx + 9*S, my + 13*S], fill=(248, 113, 113, 255))
    else:
        d.rounded_rectangle([cx - 26*S, my - 11*S, cx + 26*S, my + 24*S], radius=14*S, fill=(153, 27, 27, 255), outline=ink, width=5*S)
        d.rounded_rectangle([cx - 19*S, my - 9*S, cx + 19*S, my - 1*S], radius=3*S, fill=(255, 255, 255, 255))
        d.ellipse([cx - 14*S, my + 8*S, cx + 14*S, my + 22*S], fill=(248, 113, 113, 255))

    smooth = img.resize((260, 312), Image.LANCZOS)
    return add_sticker_popout_effect(smooth, border_px=6, accent=meta["accent"])


def wrap_thai_text(text: str, font, max_w: int, draw: ImageDraw.ImageDraw):
    words = text.split(" ")
    lines, cur = [], ""
    for w in words:
        cand = (cur + " " + w).strip() if cur else w
        if draw.textlength(cand, font=font) <= max_w:
            cur = cand
        else:
            if cur:
                lines.append(cur)
            if draw.textlength(w, font=font) <= max_w:
                cur = w
            else:
                chunk = ""
                for ch in w:
                    if draw.textlength(chunk + ch, font=font) <= max_w:
                        chunk += ch
                    else:
                        if chunk:
                            lines.append(chunk)
                        chunk = ch
                cur = chunk
    if cur:
        lines.append(cur)
    return lines


def get_active_subtitle(timeline, frame_t: float) -> str:
    for s_t, e_t, txt in timeline:
        if s_t <= frame_t < e_t:
            return txt
    return timeline[-1][2] if timeline else ""


SAFE_LEFT = 42
SAFE_RIGHT_RAIL = 604  # เว้นขอบขวา 116px กันปุ่มกดใจ/คอมเมนต์/แชร์ 100%
_SCRIM_CACHE = None
_GRAIN_CACHE = None


def _get_safe_scrim():
    """V4.0 Cinematic Gradient Vignette: ไล่เฉดดำนุ่มๆ ด้านล่างและขอบบน ให้ซับลอยอ่านชัดโดยไม่ต้องมีกล่องดำ"""
    global _SCRIM_CACHE
    if _SCRIM_CACHE is None:
        y = np.linspace(0.0, 1.0, H, dtype=np.float32)[:, None]
        alpha = np.zeros((H, W), dtype=np.float32)
        top_mask = np.clip((0.20 - y) / 0.20, 0.0, 1.0)
        alpha = np.maximum(alpha, (top_mask ** 1.7) * 112.0)
        bot_mask = np.clip((y - 0.56) / 0.44, 0.0, 1.0)
        alpha = np.maximum(alpha, (bot_mask ** 1.42) * 212.0)
        arr = np.zeros((H, W, 4), dtype=np.uint8)
        arr[:, :, 0] = 10
        arr[:, :, 1] = 12
        arr[:, :, 2] = 18
        arr[:, :, 3] = np.clip(alpha, 0, 255).astype(np.uint8)
        _SCRIM_CACHE = Image.fromarray(arr, mode="RGBA")
    return _SCRIM_CACHE


def _get_film_grain_frames():
    """V4.0 Organic 35mm Film Grain (ใช้แทนเส้นฝนปลอมที่เคยตกในห้องนอน)"""
    global _GRAIN_CACHE
    if _GRAIN_CACHE is None:
        _GRAIN_CACHE = []
        rng = np.random.default_rng(42)
        for _ in range(4):
            n = rng.normal(128, 34, size=(H // 2, W // 2)).clip(0, 255).astype(np.uint8)
            rgba = np.zeros((H // 2, W // 2, 4), dtype=np.uint8)
            rgba[:, :, 0] = n
            rgba[:, :, 1] = n
            rgba[:, :, 2] = n
            rgba[:, :, 3] = 13
            _GRAIN_CACHE.append(Image.fromarray(rgba, mode="RGBA").resize((W, H), Image.BILINEAR))
    return _GRAIN_CACHE


def _apply_mood_grade_and_grain(frame: Image.Image, mood: str, fi: int) -> Image.Image:
    """ปรับโทนสีภาพยนตร์ตามอารมณ์ซีน + เกรนฟิล์มบางๆ (ปิดฝนตกในร่มถาวร)"""
    tints = {
        "sad": (16, 26, 46, 34),
        "warm": (255, 204, 138, 16),
        "calm": (20, 28, 42, 16),
        "teach": (248, 232, 198, 16),
    }
    tint = tints.get(mood)
    if tint:
        frame = Image.alpha_composite(frame, Image.new("RGBA", (W, H), tint))
    grains = _get_film_grain_frames()
    return Image.alpha_composite(frame, grains[(fi // 3) % len(grains)])


def _draw_frosted_cream_card(base_frame: Image.Image, box: tuple, radius: int = 22, opacity: float = 1.0) -> Image.Image:
    """การ์ดกระจกฝ้าโทนครีมอบอุ่น (Gaussian Blur ฉากหลังจริง + ขอบทองบางๆ + เงาฟุ้ง)"""
    x0, y0, x1, y1 = [int(v) for v in box]
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(W, x1), min(H, y1)
    cw, ch = x1 - x0, y1 - y0
    if cw <= 4 or ch <= 4 or opacity <= 0.02:
        return base_frame

    pad = 24
    sh = Image.new("RGBA", (cw + pad * 2, ch + pad * 2), (0, 0, 0, 0))
    sh_d = ImageDraw.Draw(sh)
    sh_d.rounded_rectangle([pad, pad + 6, pad + cw, pad + ch + 6], radius=radius, fill=(8, 10, 16, int(88 * opacity)))
    sh = sh.filter(ImageFilter.GaussianBlur(radius=14))
    out = base_frame.copy()
    out.alpha_composite(sh, (x0 - pad, y0 - pad))

    crop = out.crop((x0, y0, x1, y1)).filter(ImageFilter.GaussianBlur(radius=18))
    cream_tint = Image.new("RGBA", (cw, ch), (252, 247, 236, int(214 * opacity)))
    frosted = Image.alpha_composite(crop, cream_tint)

    sheen = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sheen)
    sd.rounded_rectangle([1, 1, cw - 2, ch - 2], radius=radius, outline=(255, 255, 255, int(130 * opacity)), width=2)
    sd.rounded_rectangle([0, 0, cw - 1, ch - 1], radius=radius, outline=(206, 170, 106, int(175 * opacity)), width=1)
    frosted = Image.alpha_composite(frosted, sheen)

    mask = Image.new("L", (cw, ch), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle([0, 0, cw - 1, ch - 1], radius=radius, fill=int(255 * opacity))

    out.paste(frosted, (x0, y0), mask)
    return out


def _draw_shadow_text(d: ImageDraw.ImageDraw, pos, text, font, fill, anchor="mm", shadow_alpha=185):
    x, y = pos
    a_soft = int(shadow_alpha * 0.45)
    a_deep = int(shadow_alpha * 0.88)
    for dx, dy in ((-1, 1), (1, 1), (0, 2), (0, 3)):
        d.text((x + dx, y + dy), text, fill=(8, 10, 16, a_soft if dy == 1 else a_deep), font=font, anchor=anchor)
    d.text((x, y), text, fill=fill, font=font, anchor=anchor)


def draw_overlay_ui(frame: Image.Image, scene: dict, script: dict, frame_t: float, dur: float, sub_timeline, fonts: dict):
    frame = Image.alpha_composite(frame, _get_safe_scrim())
    sid = int(scene.get("id") or 1)
    mood = str(scene.get("mood") or "calm").lower()
    bullets = [sanitize_display_text(b) for b in (scene.get("bullet_card") or []) if str(b).strip()]

    # 1. ไตเติ้ลเปิดเรื่อง 3 วินาทีแรก (Editorial Opening Title — เฉพาะซีน 1 เท่านั้น ไม่มีกล่องดำ)
    if sid == 1 and frame_t <= 3.5:
        if frame_t < 0.45:
            t_alpha = frame_t / 0.45
        elif frame_t <= 2.75:
            t_alpha = 1.0
        else:
            t_alpha = max(0.0, 1.0 - (frame_t - 2.75) / 0.75)
        if t_alpha > 0.02:
            t_ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            td = ImageDraw.Draw(t_ov)
            title_txt = sanitize_display_text(script.get("title") or "ธรรมใกล้ใจ")
            title_font = fonts.get("title_hero", fonts["pop"])
            t_lines = wrap_thai_text(title_txt, title_font, W - 120, td)[:2]
            cy_top = 212 + int((1.0 - min(1.0, frame_t / 0.45)) * 10)
            a_main = int(252 * t_alpha)
            a_gold = int(210 * t_alpha)
            a_sh = int(195 * t_alpha)

            _draw_shadow_text(
                td, (W // 2, cy_top - 34), "ธ ร ร ม ใ ก ล้ ใ จ",
                fonts["brand"], (246, 218, 162, a_gold), shadow_alpha=int(150 * t_alpha)
            )
            td.line([(W // 2 - 44, cy_top - 14), (W // 2 + 44, cy_top - 14)], fill=(232, 194, 124, a_gold), width=2)
            for li, ln in enumerate(t_lines):
                _draw_shadow_text(
                    td, (W // 2, cy_top + 18 + li * 46), ln,
                    title_font, (255, 252, 245, a_main), shadow_alpha=a_sh
                )
            bottom_line_y = cy_top + 18 + len(t_lines) * 46 - 8
            td.line([(W // 2 - 44, bottom_line_y), (W // 2 + 44, bottom_line_y)], fill=(232, 194, 124, a_gold), width=2)
            frame = Image.alpha_composite(frame, t_ov)

    # 2. การ์ดกระจกฝ้าโทนครีม (Frosted Cream Glass Card — แสดงเฉพาะซีนที่มี bullet_card)
    if bullets:
        c_alpha = min(1.0, frame_t / 0.35)
        tmp_d = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
        card_x0, card_x1 = SAFE_LEFT, SAFE_RIGHT_RAIL - 4
        inner_w = (card_x1 - card_x0) - 92
        wrapped_items = []
        for b in bullets[:4]:
            w_lines = wrap_thai_text(b, fonts["bullet"], inner_w, tmp_d)[:2]
            wrapped_items.append(w_lines)

        card_head = sanitize_display_text(scene.get("caption_pop") or "ข้อคิดฝากไว้ในคืนนี้")[:32]
        ref_txt_raw = sanitize_display_text(script.get("sutta_ref", ""))

        header_h = 56
        items_h = sum((34 + (len(wl) - 1) * 28 + 14) for wl in wrapped_items)
        footer_h = 34 if ref_txt_raw else 14
        card_h = 22 + header_h + items_h + footer_h
        card_top = 246

        frame = _draw_frosted_cream_card(frame, (card_x0, card_top, card_x1, card_top + card_h), radius=22, opacity=c_alpha)

        c_ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        cd = ImageDraw.Draw(c_ov)
        cd.text(
            (card_x0 + 28, card_top + 34), card_head,
            fill=(112, 66, 22, int(255 * c_alpha)),
            font=fonts.get("card_title", fonts["pop"]), anchor="lm"
        )
        cd.line(
            [(card_x0 + 26, card_top + 60), (card_x1 - 26, card_top + 60)],
            fill=(206, 170, 106, int(140 * c_alpha)), width=1
        )

        cur_y = card_top + 86
        for bi, w_lines in enumerate(wrapped_items):
            reveal_t = (bi / max(1, len(wrapped_items))) * (dur * 0.52)
            item_alpha = max(0.0, min(1.0, (frame_t - reveal_t) / 0.30)) * c_alpha
            if item_alpha > 0.02:
                num_str = f"{bi + 1:02d}"
                cd.text(
                    (card_x0 + 28, cur_y), num_str,
                    fill=(178, 122, 42, int(245 * item_alpha)),
                    font=fonts.get("bullet_num", fonts["tag"]), anchor="lm"
                )
                for li, ln in enumerate(w_lines):
                    cd.text(
                        (card_x0 + 68, cur_y + li * 28), ln,
                        fill=(38, 34, 30, int(252 * item_alpha)),
                        font=fonts["bullet"], anchor="lm"
                    )
            cur_y += 34 + (len(w_lines) - 1) * 28 + 14

        if ref_txt_raw:
            ref_show = ref_txt_raw if len(ref_txt_raw) <= 44 else (ref_txt_raw[:43] + "...")
            cd.text(
                (card_x0 + 28, card_top + card_h - 22), f"อ้างอิง: {ref_show}",
                fill=(128, 108, 84, int(220 * c_alpha)),
                font=fonts["ref"], anchor="lm"
            )
        frame = Image.alpha_composite(frame, c_ov)

    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)

    # 3. ลายน้ำชื่อช่องบางเบามาก (ซีน 2+ เท่านั้น ไม่มีกล่อง)
    if sid > 1:
        _draw_shadow_text(d, (W // 2, 126), "ธรรมใกล้ใจ", fonts["brand"], (255, 250, 240, 145), shadow_alpha=90)

    # 4. ซับไตเติลลอย Cinematic (ถอดกล่องดำทึบออก 100% — Safe Zone x=42..600, y<=984)
    spk_key = str(scene.get("speaker") or "narrator").lower()
    spk_meta = CHAR_META.get(spk_key, CHAR_META["narrator"])
    active_txt = get_active_subtitle(sub_timeline, frame_t)
    sub_x0, sub_x1 = SAFE_LEFT, SAFE_RIGHT_RAIL - 4
    sub_cx = (sub_x0 + sub_x1) // 2
    vis_lines = wrap_thai_text(active_txt, fonts["sub"], (sub_x1 - sub_x0) - 16, d)[:2] or [""]

    line_step = 42
    sub_bottom_y = 972
    first_line_y = sub_bottom_y - (len(vis_lines) - 1) * line_step

    if spk_key in ("friend", "ton"):
        spk_label = sanitize_display_text(scene.get("speaker_name") or spk_meta["label"])[:14]
        _draw_shadow_text(
            d, (sub_cx, first_line_y - 34), f"— {spk_label} —",
            fonts.get("spk", fonts["tag"]), (248, 214, 146, 240), shadow_alpha=175
        )

    for li, ltxt in enumerate(vis_lines):
        _draw_shadow_text(
            d, (sub_cx, first_line_y + li * line_step), ltxt,
            fonts["sub"], (255, 251, 244, 255), shadow_alpha=215
        )

    # 5. ถ้าเป็นซีน teach แต่ไม่มี bullet_card ให้แสดงเครดิตที่มาเล็กๆ เฉพาะซีนนี้ซีนเดียว
    if (not bullets) and mood == "teach":
        ref = sanitize_display_text(script.get("sutta_ref", ""))
        if ref:
            ref_txt = ref if len(ref) <= 44 else (ref[:43] + "...")
            _draw_shadow_text(d, (sub_cx, 1012), ref_txt, fonts["ref"], (238, 228, 208, 195), shadow_alpha=165)

    return Image.alpha_composite(frame, ov)


def ease_out_back(u: float) -> float:
    c1 = 1.70158
    c3 = c1 + 1.0
    return 1.0 + c3 * ((u - 1.0) ** 3) + c1 * ((u - 1.0) ** 2)


def _render_shot_frame(img: Image.Image, local_prog: float, shot_idx: int, is_montage: bool, sid: int) -> Image.Image:
    # แต่ละช็อตมีการเคลื่อนกล้องเฉพาะตัว (สลับ Push-in / Pull-out / Lateral Drift / Montage Handheld)
    move_type = (sid + shot_idx) % 4
    if is_montage:
        zoom = 1.02 + 0.045 * local_prog
        zw, zh = int(W * zoom), int(H * zoom)
        z = img.resize((zw, zh), Image.BILINEAR)
        jx = int(math.sin(local_prog * math.pi * 2.0 + shot_idx) * 3)
        jy = int(math.cos(local_prog * math.pi * 1.5 + shot_idx) * 2)
        cx = max(0, min(zw - W, (zw - W) // 2 + jx))
        cy = max(0, min(zh - H, (zh - H) // 2 + jy))
        return z.crop((cx, cy, cx + W, cy + H))

    if move_type == 0:
        zoom = 1.02 + 0.07 * local_prog
        zw, zh = int(W * zoom), int(H * zoom)
        z = img.resize((zw, zh), Image.BILINEAR)
        cx, cy = (zw - W) // 2, (zh - H) // 2
    elif move_type == 1:
        zoom = 1.09 - 0.07 * local_prog
        zw, zh = int(W * zoom), int(H * zoom)
        z = img.resize((zw, zh), Image.BILINEAR)
        cx, cy = (zw - W) // 2, (zh - H) // 2
    elif move_type == 2:
        zoom = 1.07
        zw, zh = int(W * zoom), int(H * zoom)
        z = img.resize((zw, zh), Image.BILINEAR)
        cx = int((zw - W) * (0.15 + 0.70 * local_prog))
        cy = (zh - H) // 2
    else:
        zoom = 1.07
        zw, zh = int(W * zoom), int(H * zoom)
        z = img.resize((zw, zh), Image.BILINEAR)
        cx = int((zw - W) * (0.85 - 0.70 * local_prog))
        cy = int((zh - H) * (0.25 + 0.50 * local_prog))
    cx = max(0, min(zw - W, cx))
    cy = max(0, min(zh - H, cy))
    return z.crop((cx, cy, cx + W, cy + H))


def _compose_multishot_frame(bg_list: list, fi: int, total_frames: int, is_montage: bool, sid: int) -> Image.Image:
    n_shots = max(1, len(bg_list))
    if n_shots == 1:
        return _render_shot_frame(bg_list[0], fi / max(1, total_frames - 1), 0, is_montage, sid)

    f_per_shot = total_frames / float(n_shots)
    shot_idx = min(n_shots - 1, int(fi / f_per_shot))
    shot_start = shot_idx * f_per_shot
    local_fi = fi - shot_start
    local_prog = max(0.0, min(1.0, local_fi / max(1.0, f_per_shot)))

    cur_fr = _render_shot_frame(bg_list[shot_idx], local_prog, shot_idx, is_montage, sid)
    xf_frames = 2 if is_montage else 6
    if shot_idx > 0 and local_fi < xf_frames:
        prev_fr = _render_shot_frame(bg_list[shot_idx - 1], 1.0, shot_idx - 1, is_montage, sid)
        alpha = max(0.0, min(1.0, (local_fi + 1.0) / float(xf_frames + 1.0)))
        return Image.blend(prev_fr, cur_fr, alpha)
    return cur_fr


def render_scene_hybrid(scene: dict, script: dict, bg_img: Image.Image, wav_path: Path, out_mp4: Path, fonts: dict, puppet_cache: dict, work_dir: Path):
    dur, mouth_states, sub_timeline = analyze_audio_and_subtitles(wav_path, str(scene.get("text") or ""))
    total_frames = len(mouth_states)
    sc_type = str(scene.get("type") or "puppet_25d").lower()
    mood = scene.get("mood", "calm")
    sid = int(scene.get("id") or 1)

    if ACTIVE_RENDER_MODE == "FULL_CF_IMAGE_CINEMATIC":
        show_puppet = False
    elif ACTIVE_RENDER_MODE == "PUPPET_25D_ALL_SCENES":
        show_puppet = (sc_type != "hero_video")
    else:  # HYBRID_CF_IMAGE_25D
        show_puppet = (sc_type == "puppet_25d") and (scene.get("side") != "none")

    raw_hero = work_dir / f"hero_{sid}.mp4"
    has_paid_vid = False
    if sc_type == "hero_video" and VIDEO_ENGINE in ("FAL_MINIMAX", "KIE_VEO_LITE"):
        v_prompt = scene.get("video_prompt") or scene.get("bg_prompt") or "cinematic emotional 2D anime scene, vertical 9:16"
        has_paid_vid = generate_paid_hero_video(v_prompt, raw_hero)

    tmp_vid = out_mp4.with_name(out_mp4.stem + "_novoice.mp4")
    enc = subprocess.Popen(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
            "-i", "-", "-c:v", "libx264", "-preset", "fast", "-crf", "19", "-pix_fmt", "yuv420p",
            str(tmp_vid),
        ],
        stdin=subprocess.PIPE,
    )

    if has_paid_vid and raw_hero.exists():
        dec = subprocess.Popen(
            [
                "ffmpeg", "-v", "error", "-stream_loop", "-1", "-i", str(raw_hero),
                "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS}",
                "-t", f"{dur:.3f}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
            ],
            stdout=subprocess.PIPE,
        )
        frame_bytes = W * H * 3
        for fi in range(total_frames):
            raw_f = dec.stdout.read(frame_bytes)
            if len(raw_f) < frame_bytes:
                break
            im = Image.frombytes("RGB", (W, H), raw_f).convert("RGBA")
            im = draw_overlay_ui(im, scene, script, fi / float(FPS), dur, sub_timeline, fonts)
            enc.stdin.write(im.convert("RGB").tobytes())
        dec.stdout.close()
        dec.wait()
    else:
        spk = scene.get("speaker", "narrator")
        side = scene.get("side", "center")
        if side == "none":
            side = "center"

        def get_sp(ms, blk):
            ck = (spk, mood, ms, blk)
            if ck not in puppet_cache:
                puppet_cache[ck] = build_puppet_frame(spk, mood, ms, blink=blk)
            return puppet_cache[ck]

        if show_puppet:
            sp_w, sp_h = get_sp(0, False).size
            if side == "left":
                target_x, start_x = 20, -sp_w
            elif side == "right":
                target_x, start_x = SAFE_RIGHT_RAIL - sp_w, W + 40
            else:
                target_x, start_x = (SAFE_RIGHT_RAIL + SAFE_LEFT - sp_w) // 2, (SAFE_RIGHT_RAIL + SAFE_LEFT - sp_w) // 2
            base_y = 868 - sp_h

        pan_dir = 1 if (sid % 2 == 0) else -1

        for fi in range(total_frames):
            ft = fi / float(FPS)
            prog = fi / max(1, total_frames - 1)

            bg_list = bg_img if isinstance(bg_img, list) else [bg_img]
            is_montage = ("MONTAGE" in str(script.get("story_mode") or "").upper()) or (len(bg_list) >= 4)
            frame = _compose_multishot_frame(bg_list, fi, total_frames, is_montage, sid).copy()

            frame = _apply_mood_grade_and_grain(frame, mood, fi)

            if show_puppet:
                u = min(1.0, ft / 0.45)
                ease = ease_out_back(u)
                px = int(start_x + (target_x - start_x) * ease)
                py_intro = int((1.0 - ease) * 85) if side == "center" else 0
                ms = mouth_states[fi]
                is_blink = (fi % 96) in (88, 89, 90, 91)
                sp = get_sp(ms, is_blink)
                tilt_deg = math.sin(ft * 6.5) * (2.2 if ms > 0 else 0.7)
                sp_rot = sp.rotate(tilt_deg, resample=Image.BICUBIC, expand=False)
                talk_bounce = -int(abs(math.sin(ft * 14.5)) * (11 if ms > 0 else 2))
                idle_sway = int(math.sin(ft * 2.8) * 5)
                composite_at(frame, sp_rot, px + idle_sway, base_y + py_intro + talk_bounce)

            frame = draw_overlay_ui(frame, scene, script, ft, dur, sub_timeline, fonts)
            enc.stdin.write(frame.convert("RGB").tobytes())

    enc.stdin.close()
    enc.wait()
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(tmp_vid), "-i", str(wav_path), "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", str(out_mp4)],
        check=True,
    )
    tmp_vid.unlink(missing_ok=True)


def _xfade_batch(mp4s, durs, out_mp4: Path, fade_dur: float = 0.45):
    n = len(mp4s)
    if n == 1:
        Path(mp4s[0]).replace(out_mp4)
        return durs[0]
    inputs = []
    for p in mp4s:
        inputs += ["-i", str(p)]
    v_filters, a_filters = [], []
    for i in range(n):
        v_filters.append(f"[{i}:v]fps={FPS},settb=AVTB,format=yuv420p[v{i}]")
        a_filters.append(f"[{i}:a]aresample={SR},aformat=sample_fmts=fltp:channel_layouts=mono[a{i}]")
    cur_v, cur_a = "v0", "a0"
    acc_dur = durs[0]
    for i in range(1, n):
        fd = min(fade_dur, durs[i - 1] * 0.30, durs[i] * 0.30)
        offset = max(0.1, acc_dur - fd)
        nxt_v = f"vx{i}" if i < n - 1 else "vout"
        nxt_a = f"ax{i}" if i < n - 1 else "aout"
        v_filters.append(f"[{cur_v}][v{i}]xfade=transition=fade:duration={fd:.3f}:offset={offset:.3f}[{nxt_v}]")
        a_filters.append(f"[{cur_a}][a{i}]acrossfade=d={fd:.3f}:c1=tri:c2=tri[{nxt_a}]")
        cur_v, cur_a = nxt_v, nxt_a
        acc_dur = offset + durs[i]
    fc = ";".join(v_filters + a_filters)
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error"] + inputs + [
            "-filter_complex", fc, "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", str(out_mp4),
        ],
        check=True,
    )
    return acc_dur


def merge_scenes_with_xfade(scene_mp4s, durations, out_mp4: Path, fade_dur: float = 0.45):
    n = len(scene_mp4s)
    if n == 0:
        raise RuntimeError("No scenes to merge")
    try:
        if n <= 8:
            acc = _xfade_batch(scene_mp4s, durations, out_mp4, fade_dur)
            print(f"✨ เชื่อม {n} ซีนด้วย Smooth Crossfade สำเร็จ ({acc:.1f}s)", flush=True)
            return acc
        # สำหรับคลิปกลาง/ยาว (>8 ซีน): แบ่งรวมทีละ 6 ซีนกัน RAM เต็ม แล้วค่อยเชื่อมแต่ละชุด
        batch_mp4s, batch_durs = [], []
        for bi in range(0, n, 6):
            b_out = out_mp4.with_name(f"batch_{bi//6:02d}.mp4")
            b_dur = _xfade_batch(scene_mp4s[bi:bi+6], durations[bi:bi+6], b_out, fade_dur)
            batch_mp4s.append(b_out)
            batch_durs.append(b_dur)
        acc = _xfade_batch(batch_mp4s, batch_durs, out_mp4, fade_dur)
        for bp in batch_mp4s:
            bp.unlink(missing_ok=True)
        print(f"✨ เชื่อมคลิปยาว {n} ซีน (แบบ Batch Crossfade) สำเร็จ ({acc:.1f}s)", flush=True)
        return acc
    except Exception as e:
        print(f"⚠️ xfade fallback -> concat: {e}", flush=True)
        lst = out_mp4.with_suffix(".concat.txt")
        lst.write_text("\n".join(f"file '{Path(p).resolve()}'" for p in scene_mp4s), encoding="utf-8")
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out_mp4)],
            check=True,
        )
        return sum(durations)

def synthesize_soft_dharma_bgm(dur_sec: float, out_wav: Path):
    import random as _rand
    repo_root = Path(__file__).resolve().parent.parent
    cands = []
    for d in (repo_root / "assets" / "bgm" / "dharma", repo_root / "assets" / "bgm"):
        if d.exists():
            cands.extend(
                p for p in sorted(d.iterdir())
                if p.is_file() and p.suffix.lower() in (".mp3", ".wav", ".ogg", ".m4a") and p.stat().st_size > 20_000
            )
        if cands:
            break
    if not cands:
        return False
    src = _rand.choice(cands)
    r = subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-stream_loop", "-1", "-i", str(src),
            "-t", f"{max(1.0, float(dur_sec) + 1.0):.3f}",
            "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le",
            str(out_wav),
        ],
        capture_output=True, text=True,
    )
    return r.returncode == 0 and Path(out_wav).exists() and Path(out_wav).stat().st_size > 4000


def parse_script_from_sheet_json(gas_data: dict) -> dict:
    """ดึงก้อนโค้ด JSON บทละครที่ผู้ใช้วางไว้ใน Google Sheet (ช่อง D ไอเดีย หรือ ช่อง F script_json)"""
    ep = gas_data.get("episode", {})
    raw_candidates = [
        ep.get("script_json"),
        ep.get("json_code"),
        ep.get("code_json"),
        ep.get("idea"),
        ep.get("title"),
    ]
    raw_text = ""
    for cand in raw_candidates:
        s = str(cand or "").strip()
        if "{" in s and '"scenes"' in s:
            raw_text = s
            break
    if not raw_text:
        raise ValueError(
            "❌ เลือกโหมด SHEET_JSON แต่ไม่พบก้อนโค้ด JSON ที่มี 'scenes' ในแถวนี้ของชีต "
            "(วางก้อน JSON ลงในช่อง D 'ไอเดีย / พร้อมท์ / เนื้อหา' ได้เลยครับ)"
        )

    cleaned = re.sub(r"^```(?:json)?\s*", "", raw_text.strip(), flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned.strip())
    first_brace = cleaned.find("{")
    last_brace = cleaned.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        cleaned = cleaned[first_brace : last_brace + 1]

    data = json.loads(cleaned)
    scenes = data.get("scenes")
    if not isinstance(scenes, list) or len(scenes) == 0:
        raise ValueError("❌ ก้อน JSON ในชีตไม่มีรายการ scenes ที่ใช้งานได้")

    data.setdefault("episode_code", ep.get("code", "EP-01"))
    data.setdefault("title", ep.get("title") or f"ตอน {data['episode_code']}")
    data.setdefault("sutta_ref", ep.get("ref_code") or "")
    data.setdefault("disclaimer", "")
    data.setdefault("continuity_summary", data.get("title", ""))
    data.setdefault("hashtags", "#ธรรมใกล้ใจ #ข้อคิดเตือนใจ #ธรรมะ")

    default_voice_by_spk = {
        "friend": "friend_excited",
        "ton": "ton_smug",
        "narrator": "narrator_warm",
    }
    for idx, sc in enumerate(scenes, 1):
        sc.setdefault("id", idx)
        sc.setdefault("type", "story_image")
        spk = str(sc.get("speaker") or "narrator").lower()
        sc["speaker"] = spk
        sc.setdefault("speaker_name", {"friend": "เพื่อน", "ton": "ต้น"}.get(spk, "ธรรมใกล้ใจ"))
        sc.setdefault("voice_preset", default_voice_by_spk.get(spk, "narrator_warm"))
        sc.setdefault("side", "left" if spk == "friend" else ("right" if spk == "ton" else "none"))
        sc.setdefault("mood", "calm")
        sc.setdefault("caption_pop", "")
        sc.setdefault("bullet_card", [])
        sc.setdefault("bg_prompt", "peaceful warm Thailand golden hour atmosphere, no text, vertical 9:16")
        sc.setdefault("video_prompt", "")

    print(f"📋 [SHEET_JSON] โหลดก้อนโค้ดบทจากชีตสำเร็จ: {data.get('title')} ({len(scenes)} ซีน)", flush=True)
    return _enforce_visual_style_prompts(data)


RANDOM_DHARMA_POOL = [
    ("ทิฏฐธัมมิกัตถะ 4 & แบ่งทรัพย์ 4 ส่วน", "ต้นหลงซื้อของแบรนด์เนมผ่อน 0% ตามเพื่อนในออฟฟิศ จนเงินเดือนออก 2 วันหมดเกลี้ยง"),
    ("มิตรแท้-มิตรเทียม (สิงคาลกสูตร)", "ต้นให้เพื่อนสนิทยืมเงินก้อนใหญ่แล้วหายเงียบ แต่เห็นลงสตอรี่กินหรูทุกวันจนโกรธนอนไม่หลับ"),
    ("ขันติและสติ (ความอดทน)", "ต้นโดนหัวหน้าตำหนิกลางห้องประชุมทั้งที่ไม่ได้ผิดคนเดียว เกือบเถียงแรงๆ แล้วลาออก"),
    ("อินทรียสังวร (ดูแลประตูใจ)", "ต้นไถโซเชียลเทียบชีวิตตัวเองกับคนอื่นทุกคืน จนรู้สึกตัวเองด้อยค่าและไม่มีความสุขทั้งที่มีงานดี"),
    ("อานาปานสติ (วางความคิดปรุงแต่ง)", "ต้นนอนตี 2 แต่สมองยังวนคิดเรื่องคำพูดเพื่อนร่วมงานเมื่อกลางวัน เหนื่อยใจกว่าตอนทำงานอีก"),
    ("สันโดษ (ความพอดีที่ใจ)", "ต้นได้เลื่อนตำแหน่งและเงินเดือนขึ้น แต่กลับเครียดกว่าเดิมเพราะอยากได้บ้านและรถที่ใหญ่กว่าคนอื่น"),
    ("วจีสุจริต 4 (ระวังคำพูด)", "ต้นเผลอพูดแซวเพื่อนแรงๆ ในวงเหล้าจนเพื่อนเสียใจและห่างเหิน กว่าจะรู้ตัวก็เกือบเสียมิตรภาพ"),
    ("กัลยาณมิตร (คบคนดีเป็นศรีแก่ตัว)", "ต้นหลงเข้าไปอยู่กลุ่มเพื่อนที่ชอบนินทาและชวนลงทุนเสี่ยงๆ จนเกือบหมดตัว ก่อนได้เพื่อนแท้ดึงสติ"),
    ("โลกธรรม 8 (ได้ลาภ-เสื่อมลาภ / สรรเสริญ-นินทา)", "ต้นทำโปรเจกต์ปังจนทุกคนชมไม่หยุด แต่พอพลาดงานเดียวโดนทั้งออฟฟิศเงียบใส่จนใจพัง"),
    ("อิทธิบาท 4 (ฉันทะ วิริยะ จิตตะ วิมังสา)", "ต้นไฟแรงอยากทำอาชีพเสริมแต่ทำได้ 3 วันก็ท้อแล้วเปลี่ยนไปเรื่อยๆ จนไม่สำเร็จสักอย่าง"),
    ("เมตตาและอภัยทาน", "ต้นผูกใจเจ็บเพื่อนเก่าที่เคยหักหลังมาหลายปี ยิ่งแค้นใจตัวเองยิ่งร้อนรุ่มไม่เป็นสุข"),
    ("อัปปมาทะ (ความไม่ประมาท)", "ต้นทำงานหามรุ่งหามค่ำไม่ดูแลสุขภาพและไม่ค่อยกลับไปหาแม่ คิดว่ายังมีเวลาอีกเยอะ จนวันหนึ่งเกิดเรื่องไม่คาดคิด"),
    ("กตัญญูกตเวที", "ต้นอายเพื่อนเวลามีคนเห็นพ่อแม่แต่งตัวบ้านๆ มาหาที่คอนโด ก่อนจะได้เห็นความจริงที่ทำให้จุกอก"),
    ("อุเบกขา (วางใจเป็นกลาง)", "ต้นพยายามควบคุมทุกอย่างและแบกปัญหาของทุกคนไว้คนเดียวจนหมดไฟ"),
    ("ปิยวาจา (พูดดีมีพลัง)", "ต้นติดนิสัยพูดห้วนๆ ใส่คนใกล้ตัวเพราะเหนื่อยจากงาน จนบ้านที่เคยอบอุ่นเริ่มเงียบเหงา"),
    ("สติสัมปชัญญะในชีวิตประจำวัน", "ต้นใช้ชีวิตเร่งรีบทุกวัน กินข้าวไปดูมือถือไป จนจำไม่ได้เลยว่าครั้งสุดท้ายที่ใจสงบคือเมื่อไหร่"),
]


def build_random_ton_story_gas_data() -> dict:
    import random
    from datetime import datetime
    rng = random.SystemRandom()
    dharma_topic, scenario = rng.choice(RANDOM_DHARMA_POOL)
    ep_code = f"RAND-{datetime.now().strftime('%m%d-%H%M')}"
    print(f"🎲 [RANDOM_DHARMA_STORY] สุ่มได้เรื่อง: {dharma_topic} | พล็อต: {scenario}", flush=True)
    return {
        "episode": {
            "code": ep_code,
            "title": f"ชีวิตต้น: {dharma_topic}",
            "idea": (
                f"ตัวละครหลักคือ 'ต้น' (หนุ่มออฟฟิศอายุ 26 ปี ใส่ชุดลำลองคนธรรมดา) และ 'เพื่อน' (เพื่อนสนิทคุยกันเป็นกันเอง) "
                f"พล็อตเรื่อง: {scenario} "
                f"เปิดเรื่องเข้าสู่บทสนทนาหรือชีวิตจริงอย่างเป็นธรรมชาติทันที (ห้ามเปิดฮุคแปลกๆ หรือคลิกเบต) "
                f"เน้นเล่าเรื่องชีวิตต้น 6 ซีนแรกให้ลึกและอินก่อนยังไม่เทศน์ แล้วค่อยๆ แตะหลักธรรม '{dharma_topic}' ในซีน 7-8 "
                f"ด้วยภาษาพูดมนุษย์แบบเพื่อนสนิทนั่งคุยตอนดึก (ไม่ใช้ภาษาตำราหรือน้ำเสียงเทศน์) ปิดท้ายด้วยชีวิตต้นหลังค่อยๆ เปลี่ยนตัวเองในซีน 9-10"
            ),
            "ref_code": dharma_topic,
        },
        "dharma_ref": {"source": dharma_topic, "scope": "ภาษาพูดเข้าใจง่าย ประยุกต์ใช้ในชีวิตจริง"},
        "auto_format": "drama_duo",
    }


CRAYON_STYLE_BIBLE = (
    "hand-drawn crayon and oil pastel anime illustration, rough textured warm cream sketchbook paper, "
    "soft charcoal pencil outlines, muted nostalgic earth and twilight indigo palette, poetic Studio Ghibli indie short film mood, "
    "NO realistic human faces, NO close-up human portraits, NO deformed hands, NO text, NO watermark, vertical 9:16"
)


# === V7.2 + V7.3 Reference Grounding & Thai Control Sheet Helpers ===
def _v73_get_control_cfg() -> dict:
    try:
        from dharma_drive_sync import fetch_sheet_control_settings
        return fetch_sheet_control_settings()
    except Exception:
        return {}

def _v72_fetch_sheet_grounding(ep_query: str = "") -> dict:
    gas_url = os.environ.get("DHARMA_GAS_URL", "").strip()
    if not gas_url:
        return {}
    try:
        sep = "&" if "?" in gas_url else "?"
        q = str(ep_query or "").strip()
        url = f"{gas_url}{sep}action=get&code={requests.utils.quote(q)}" if q else f"{gas_url}{sep}action=next"
        r = requests.get(url, timeout=25)
        if r.status_code == 200:
            data = r.json()
            if data.get("ok") and data.get("found"):
                print(f"📚 [V7.2 Sheet+Ref] โหลดตอน {data.get('episode_code')} | อ้างอิง: {data.get('sutta_ref') or '-'}", flush=True)
                return data
    except Exception as e:
        print(f"⚠️ [V7.2 Sheet+Ref] ดึงข้อมูลไม่สำเร็จ: {str(e)[:90]}", flush=True)
    return {}

def _v72_enrich_seed_with_grounding(seed_idea: str, ep_query: str = "") -> tuple[str, dict]:
    meta = _v72_fetch_sheet_grounding(ep_query)
    if not meta:
        return seed_idea, {}
    parts = [seed_idea.strip()] if str(seed_idea or "").strip() else []
    if meta.get("idea") and meta["idea"] not in str(seed_idea or ""):
        parts.append(f"ข้อมูลตอนจากปฏิทิน: {meta['idea']}")
    if meta.get("dharma_principle"):
        parts.append(f"หลักธรรมหลักที่กำหนด: {meta['dharma_principle']}")
    if meta.get("sutta_ref"):
        parts.append(f"พระสูตร/รหัสอ้างอิงที่กำหนด: {meta['sutta_ref']}")
    if meta.get("ref_grounding"):
        parts.append(
            "=== แหล่งอ้างอิงจริงจากคลังพระไตรปิฎกและงานวิจัย (STRICT GROUNDING: ยึดชื่อพระสูตรและขอบเขตธรรมนี้ 100% ห้ามแต่งเล่มมั่ว) ===\n"
            + str(meta["ref_grounding"])
        )
    return "\n".join(parts), meta

def _v73_apply_voice_and_style_overrides(script_data: dict) -> dict:
    global VISUAL_STYLE
    cfg = _v73_get_control_cfg()
    vs_ov = str(cfg.get("visual_style") or "").strip()
    if vs_ov and vs_ov.upper() not in ("DEFAULT", "AUTO", "NONE") and vs_ov in STYLE_PROMPT_SUFFIX:
        VISUAL_STYLE = vs_ov
        print(f"🎨 [V12.0 Style Override] ใช้สไตล์ภาพจากชีต: {VISUAL_STYLE}", flush=True)
    v_ov = str(cfg.get("voice_override") or "AUTO").strip()
    if v_ov and v_ov.upper() != "AUTO":
        for sc in (script_data.get("scenes") or []):
            sc["voice_preset"] = v_ov
        print(f"🎙️ [V7.3 Voice Override] บังคับใช้เสียงพากย์จากชีต: {v_ov}", flush=True)
    return script_data
# ====================================================================


# === OFFICIAL UPSTREAM PROMPT & CINEMATOGRAPHY LOADER (V7.6 PRECISION) ===
def _extract_md_sections(md_text: str, heading_prefixes: tuple[str, ...], max_per_sec: int = 900) -> str:
    sections = []
    cur_head = None
    cur_buf = []
    for ln in md_text.splitlines():
        if ln.startswith(("# ", "## ", "### ")):
            if cur_head and any(cur_head.startswith(p) for p in heading_prefixes):
                body = "\n".join(cur_buf).strip()
                if body:
                    sections.append(f"{cur_head}\n{body[:max_per_sec]}")
            cur_head = ln.strip()
            cur_buf = []
        else:
            cur_buf.append(ln)
    if cur_head and any(cur_head.startswith(p) for p in heading_prefixes):
        body = "\n".join(cur_buf).strip()
        if body:
            sections.append(f"{cur_head}\n{body[:max_per_sec]}")
    return "\n\n".join(sections)


def _extract_rea_vocab_en(vocab_path: Path) -> str:
    try:
        src = vocab_path.read_text(encoding="utf-8", errors="ignore")
        tree = ast.parse(src)
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name) and t.id == "PAIRS":
                        pairs = ast.literal_eval(node.value)
                        en_words = [en for _, en in pairs]
                        return (
                            "Controlled Camera Vocabulary (from rea-video/aspects/vocab.py — choose varied terms, never repeat same shot twice):\n"
                            "- Shot Sizes: " + ", ".join(en_words[:6]) + "\n"
                            "- Camera Angles: " + ", ".join(en_words[6:12]) + "\n"
                            "- Camera Moves / Feel: " + ", ".join(en_words[12:])
                        )
    except Exception:
        pass
    return ""


def _extract_rea_image_prompting(prompting_yaml_path: Path) -> str:
    try:
        import yaml as _yaml
        data = _yaml.safe_load(prompting_yaml_path.read_text(encoding="utf-8", errors="ignore")) or {}
        models = data.get("models") or {}
        picked = []
        for pref in ("flux-3", "nano-banana", "seedream", "gpt-image", "flux"):
            for k, v in models.items():
                if pref in k.lower() and "video" not in k.lower() and isinstance(v, dict):
                    parts = []
                    for field in ("structure", "camera", "negatives", "pitfalls", "length"):
                        val = v.get(field)
                        if val:
                            sval = "; ".join(str(x) for x in val[:3]) if isinstance(val, list) else str(val).strip()
                            parts.append(f"{field}: {sval[:260]}")
                    if parts:
                        picked.append(f"[{k}] " + " | ".join(parts))
                    if len(picked) >= 2:
                        break
            if len(picked) >= 2:
                break
        if picked:
            return "=== UPSTREAM IMAGE MODEL PROMPTING GUIDE (rea-video/capabilities/prompting.yaml) ===\n" + "\n".join(picked)
    except Exception:
        pass
    return ""


def _load_upstream_director_pack(story_mode_key: str = "") -> tuple[str, str]:
    try:
        import sys as _sys
        _sd = str(Path(__file__).resolve().parent)
        if _sd not in _sys.path:
            _sys.path.insert(0, _sd)
        from vendor_craft_loader import load_3stage_vendor_packs
        s1, s2, _ = load_3stage_vendor_packs(story_mode_key)
        return s1, s2
    except Exception as e:
        print(f"⚠️ vendor_craft_loader fallback: {e}", flush=True)
        return "", ""
# =========================================================================


# === V7.7 Direct-JSON Fast-Track (รับบท JSON จากหน้าเว็บ Gemini / ชีต เรนเดอร์ตรงไม่เสียโควตา AI คิดบทซ้ำ) ===
def _v77_load_prebuilt_script_json(ep_query: str = "") -> dict | None:
    root = Path(__file__).resolve().parent.parent
    q = str(ep_query or os.environ.get("EP_QUERY", "")).strip()
    if not q:
        return None
    safe_q = re.sub(r"[^a-zA-Z0-9ก-๙_-]+", "_", q)
    # 1) เช็กไฟล์ใน scripts_ready/<ep_code>.json บน GitHub Repo ก่อน
    for fname in (f"{q}.json", f"{safe_q}.json"):
        cand = root / "scripts_ready" / fname
        if cand.exists():
            try:
                data = json.loads(cand.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("scenes"), list) and data["scenes"]:
                    print(f"⚡ [V7.7 Fast-Track] โหลดบท JSON สำเร็จรูปจาก {cand.name} ({len(data['scenes'])} ซีน) — ข้าม AI คิดบท เรนเดอร์ทันที!", flush=True)
                    return data
            except Exception as e:
                print(f"⚠️ อ่าน {cand.name} ไม่ได้: {e}", flush=True)
    # 2) เช็กคอลัมน์ K (script_json) ใน Google Sheet เผื่อส่งลงชีตไว้แล้วสั่งผลิตจากชีต
    gas_url = os.environ.get("DHARMA_GAS_URL", "").strip()
    if gas_url:
        try:
            sep = "&" if "?" in gas_url else "?"
            r = requests.get(f"{gas_url}{sep}action=get&code={requests.utils.quote(q)}", timeout=20)
            if r.status_code == 200:
                meta = r.json()
                raw_j = str(meta.get("script_json") or "").strip()
                if raw_j.startswith("{"):
                    data = json.loads(raw_j)
                    if isinstance(data, dict) and isinstance(data.get("scenes"), list) and data["scenes"]:
                        print(f"⚡ [V7.7 Fast-Track] โหลดบท JSON สำเร็จรูปจากชีตตอน {q} ({len(data['scenes'])} ซีน) — ข้าม AI คิดบท เรนเดอร์ทันที!", flush=True)
                        return data
        except Exception:
            pass
    return None
# ======================================================================================================


# === V7.8 STRICT SINGLE-STYLE LOCK (กันภาพกระโดดข้ามแนว 2D / 3D / สีน้ำ ในคลิปเดียว) ===
_V78_STYLE_PREFIX = 'Cohesive 2D theatrical anime film still, Makoto Shinkai warm atmospheric lighting, clean hand-drawn cel shading, consistent character proportions, '
_V78_CONFLICT_RE = re.compile('\\b(photorealistic|hyperrealistic|3d render|unreal engine|octane render|watercolor|oil painting|claymation|live-action|dslr photo)\\b', re.IGNORECASE)

def _v78_lock_single_style(script_data: dict) -> dict:
    if not isinstance(script_data, dict):
        return script_data
    mode = str(script_data.get("story_mode", "")).upper()
    if mode == "SURREAL_DHARMA_ART":
        return script_data
    cfg = STORY_MODE_PRESETS.get(mode, {})
    mode_style = str(cfg.get("style_lock", "") or "").strip()
    is_live_film = any(k in mode_style.lower() for k in ("35mm", "indie film", "film photography", "live-action", "wong kar-wai"))
    if mode.startswith("WALK_"):
        prefix = "Cohesive 2D Studio Ghibli pastel anime background illustration, completely empty deserted scenery, no people, "
        conflict_re = re.compile(r"\b(photorealistic|hyperrealistic|3d render|unreal engine|octane render|dslr photo|live-action|person|people|man|woman|crowd|hands)\b", re.IGNORECASE)
    elif is_live_film:
        prefix = "Cohesive 35mm Thai indie cinema film still (GDH lighting), natural Kodak film grain, consistent realistic anatomy, "
        conflict_re = re.compile(r"\b(anime|manga|cel shading|2d illustration|cartoon|watercolor|chibi|ghibli|shinkai|vector)\b", re.IGNORECASE)
    else:
        prefix = "Cohesive 2D theatrical anime film still, Makoto Shinkai warm atmospheric lighting, clean cel shading, consistent character proportions, "
        conflict_re = re.compile(r"\b(photorealistic|hyperrealistic|3d render|unreal engine|octane render|watercolor|oil painting|claymation|live-action|dslr photo)\b", re.IGNORECASE)

    for sc in script_data.get("scenes") or []:
        if not isinstance(sc, dict):
            continue
        if isinstance(sc.get("bg_prompt"), str) and sc["bg_prompt"].strip():
            cleaned = conflict_re.sub("", sc["bg_prompt"]).strip(" ,.")
            if not cleaned.lower().startswith(prefix[:18].lower()):
                sc["bg_prompt"] = prefix + cleaned
        if isinstance(sc.get("shots"), list):
            new_shots = []
            for sh in sc["shots"]:
                if isinstance(sh, str) and sh.strip():
                    cleaned = conflict_re.sub("", sh).strip(" ,.")
                    if not cleaned.lower().startswith(prefix[:18].lower()):
                        sh = prefix + cleaned
                new_shots.append(sh)
            sc["shots"] = new_shots
    return script_data
# =====================================================================================


# === V8.0 CUSTOM PROMPT & STRICT SHEET DHARMA PULLER ===
def _v80_enrich_seed_from_prompt_and_sheet(seed_idea: str) -> str:
    extras = []
    cp = str(os.environ.get("CUSTOM_PROMPT", "") or "").strip()
    if cp:
        extras.append(f"=== คำสั่ง/พร้อมท์เฉพาะจากผู้ใช้ (CUSTOM PROMPT — บังคับยึดเป็นแกนหลัก) ===\n{cp}")
    _ctrl_cfg = _v73_get_control_cfg()
    _sheet_xp = str(_ctrl_cfg.get("custom_extra_prompt") or "").strip()
    if _sheet_xp and _sheet_xp not in cp:
        extras.append(f"=== คำสั่งเสริมจากแท็บตั้งค่าการผลิตในชีต ===\n{_sheet_xp}")
        print(f"🎛️ [V12.0 Sheet Extra Prompt] แนบพร้อมท์เสริมจากชีต ({len(_sheet_xp)} chars) เรียบร้อย!", flush=True)
    src_mode = str(os.environ.get("SCRIPT_SOURCE", "") or "").upper()
    ep_q = str(os.environ.get("EP_QUERY", "") or "").strip()
    gas_url = str(os.environ.get("DHARMA_GAS_URL", "") or "").strip()
    if src_mode == "SHEET" and gas_url:
        try:
            sep = "&" if "?" in gas_url else "?"
            url = f"{gas_url}{sep}action=get&code={requests.utils.quote(ep_q)}" if ep_q else f"{gas_url}{sep}action=next"
            r = requests.get(url, timeout=20)
            if r.status_code == 200:
                meta = r.json()
                if meta.get("ok") and meta.get("found"):
                    s_parts = []
                    if meta.get("idea"):
                        s_parts.append(f"ไอเดีย/พร้อมท์จากชีต: {meta['idea']}")
                    if meta.get("dharma_principle"):
                        s_parts.append(f"หลักธรรมที่กำหนดในชีต (บังคับใช้): {meta['dharma_principle']}")
                    if meta.get("sutta_ref"):
                        s_parts.append(f"รหัสพระสูตร/อ้างอิงจากชีต (บังคับใช้): {meta['sutta_ref']}")
                    if meta.get("ref_grounding"):
                        s_parts.append(f"แหล่งอ้างอิงจริง:\n{str(meta['ref_grounding'])[:1200]}")
                    if s_parts:
                        extras.append("=== ข้อมูลบังคับจาก Google Sheet ===\n" + "\n".join(s_parts))
                        print(f"📋 [V8.0 Sheet Pull] ดึงหลักธรรม/พระสูตรจากชีตตอน {meta.get('episode_code','')} สำเร็จ!", flush=True)
        except Exception as e:
            print(f"⚠️ [V8.0 Sheet Pull] ข้าม: {e}", flush=True)
    if extras:
        return "\n\n".join(extras) + "\n\n" + str(seed_idea or "")
    return str(seed_idea or "")
# =======================================================

STORY_MODE_PRESETS = {'TRIPITAKA_SERIES': {'name': 'สารคดีพระไตรปิฎกเชิงจิตวิทยาและประวัติศาสตร์ (Netflix Doc Style ยึดพระไตรปิฎก '
                              '100%)',
                      'shots_per_scene': 2,
                      'scenes_count': 7,
                      'allow_bullet_card': True,
                      'style_lock': 'serene authentic ancient Indian Buddhist era anime documentary '
                                    'illustration, teakwood open pavilion, sacred Bodhi tree, soft golden '
                                    'sunlight, matte natural skin tone, serene austere natural face, muted '
                                    'understated natural lip color, strictly NO lipstick, NO pink glossy '
                                    'lips, NO makeup, NO rosy cheeks, NO Chinese lanterns, NO red pillars, '
                                    'NO East Asian pagoda, no text, no watermark, vertical 9:16',
                      'seeds': ['กาลามสูตร (AN 3.65): ทำไมพระพุทธเจ้าจึงตรัสหลัก 10 ข้อเช็กความจริง '
                                'ในเมืองที่เต็มไปด้วยนักปราชญ์และข่าวลือ จนทันสมัยกว่ายุค AI',
                                'สิงคาลกสูตร (DN 31): เด็กหนุ่มที่ไหว้ทิศทั้ง 6 ทุกเช้าโดยไม่รู้ความหมาย '
                                "ถูกพระพุทธเจ้าพลิกพิธีกรรมเป็น 'ระบบดูแลความสัมพันธ์ 6 ด้าน'",
                                'วิตักกสัณฐานสูตร (MN 20): คู่มือหยุดความคิดฟุ้งซ่าน 5 ขั้นตอนจากพระโอษฐ์ '
                                'ที่นักจิตบำบัดยุคใหม่ยังทึ่ง',
                                "ภัทเทกรัตตสูตร (MN 131): ทำไมคำว่า 'ไม่ตามนึกถึงอดีต ไม่พะวงอนาคต' "
                                'ถึงไม่ได้แปลว่าห้ามวางแผนชีวิต?',
                                'อัมพลัฏฐิกราหุโลวาทสูตร (MN 61): กระจก 3 บานที่พระพุทธเจ้าสอนสามเณรราหุล '
                                "ให้เช็กใจ 'ก่อนทำ-ระหว่างทำ-หลังทำ'",
                                'กสิภารทวาชสูตร (Sn 1.4): เมื่อชาวนาถามพระพุทธเจ้าว่า '
                                "'ท่านไม่ไถนาแล้วมากินข้าวได้อย่างไร' คำตอบที่เปลี่ยนคนดูถูกให้ก้มกราบ"],
                      'director_brief': 'เขียนบทสารคดีพระไตรปิฎกสไตล์ Netflix Documentary '
                                        '(เล่าเชิงบริบทประวัติศาสตร์ + จิตวิทยามนุษย์ '
                                        'ไม่ใช่อ่านหนังสือเรียนศีลธรรม):\n'
                                        '- ซีน 1 (Cold Open 0-4 วิ): เปิดด้วยความเข้าใจผิดยอดฮิต '
                                        'หรือฉากความตึงเครียดจริงในพุทธกาลที่ทำให้คนดูหยุดฟังทันที\n'
                                        '- ซีน 2-4 (Human Stakes): '
                                        'พาเห็นมิติความเป็นมนุษย์ของตัวละครในพระสูตรนั้น (ความกลัว '
                                        'ความอับอาย อีโก้ หรือความสับสน) เหมือนฉากหนัง\n'
                                        '- ซีน 5 (The Core Insight): '
                                        'เฉลยพระพุทธพจน์/หลักธรรมอย่างแม่นยำตามพระไตรปิฎกเถรวาท ระบุ '
                                        'dharma_principle และ sutta_ref จริง (ห้ามแต่งเล่มมั่ว)\n'
                                        '- ซีน 6-7 (Modern Tool): '
                                        'แปลหลักธรรมนั้นเป็นเครื่องมือดูแลใจที่คนยุคนี้เอาไปใช้ได้ทันทีวันนี้ '
                                        '+ bullet_card 3 ข้อสั้นคม (ไม่เกิน 9 คำ/ข้อ)\n'
                                        "- ใช้ speaker='narrator', speaker_name='ธรรมใกล้ใจ', "
                                        "voice_preset='narrator_warm'\n"
                                        '- กฎเหล็กภาพพุทธกาล: ห้ามพระพุทธเจ้าพนมมือไหว้ใคร '
                                        'ห้ามพระสงฆ์/พระพุทธเจ้าปากชมพูหรือแก้มแดง ใช้อินเดียโบราณเท่านั้น '
                                        'ห้ามโคมแดงจีน/เจดีย์จีน'},
 'HOOK_TRIPITAKA': {'name': 'ฮุคจิตวิทยาร่วมสมัย <-> หักมุมเข้าเรื่องจริงในพระไตรปิฎก (Parallel Twist)',
                    'shots_per_scene': 2,
                    'scenes_count': 7,
                    'allow_bullet_card': True,
                    'style_lock': 'expressive modern Thai 2D cinematic anime storytelling illustration, rich '
                                  'atmospheric lighting, warm golden and deep indigo contrast, relatable '
                                  'Bangkok contemporary life blending smoothly into calm golden Buddhist '
                                  'wisdom visual metaphors, clean crisp anime art, no text, no watermark, '
                                  'vertical 9:16',
                    'seeds': ['คนที่ด่าเราแรงที่สุด มักเป็นคนที่กลัวเราไม่สะเทือนที่สุด — 2,500 '
                              'ปีก่อนมีพราหมณ์ตั้งใจเดินมาด่าพระพุทธเจ้ากลางวงข้าว '
                              'แล้วเจอประโยคเดียวที่ทำเอาพูดไม่ออก (อักโกสกสูตร SN 7.2)',
                              "ทำไมยิ่งมี 'แผนสำรอง' และของพร้อมทุกอย่าง ใจกลับยิ่งว่างเปล่าเหมือนคนติดคุก? "
                              'เรื่องจริงของเศรษฐีหนุ่มยุคพุทธกาล (พระยสกุลบุตร - มหาขันธกะ)',
                              "จิตวิทยาเพิ่งยืนยันว่า 'ความคิดลบที่ยิ่งพยายามไล่ ยิ่งวิ่งกลับมาแรงกว่าเดิม' "
                              'แต่พระพุทธเจ้าให้ทางแก้ 5 ระดับไว้แล้วใน วิตักกสัณฐานสูตร (MN 20)',
                              'ทำไมคนที่ชนะทุกการเถียง มักจบลงด้วยการอยู่คนเดียว? เทียบเคียงกับ วาจาสุภาษิต '
                              '5 (วาจาสูตร AN 5.198)',
                              "โรค 'ขอเช็กอีกนิดเดียว' ก่อนนอนที่ขโมยเวลาชีวิตวันละ 2 ชั่วโมง กับหลัก "
                              'โภชเนมัตตัญญุตา และ อินทรียสังวร'],
                    'director_brief': "เขียนบทสไตล์ 'Parallel Twist Storytelling (ความย้อนแย้งของคนยุคนี้ "
                                      "<-> เรื่องจริงในพระไตรปิฎก)':\n"
                                      "- ซีน 1 (Pattern Interrupt): ห้ามเกริ่น 'วันนี้เราจะมาเล่า...' "
                                      'เด็ดขาด! เปิดด้วยความย้อนแย้งทางจิตวิทยาหรือข้อสังเกตที่แทงใจใน 3 '
                                      'วิแรก\n'
                                      '- ซีน 2-4 (The Historical Parallel): '
                                      'ตัดเข้าเรื่องจริง/พระสูตรจริงในพระไตรปิฎกแบบเล่าเป็นฉากภาพยนตร์ '
                                      'มีแรงจูงใจและจุดพลิกผัน\n'
                                      '- ซีน 5-6 (The Reframe): '
                                      'เฉลยว่าหลักธรรมนั้นแก้ปมจิตวิทยาของคนทำงานยุคนี้ได้ตรงจุดอย่างไร + '
                                      'bullet_card 3 ข้อจับต้องได้จริง\n'
                                      '- ซีน 7 (Shareable Echo): ปิดด้วย 1 '
                                      'ประโยคสั้นคมที่คนดูอยากกดแชร์ให้เพื่อนหรือเซฟเก็บไว้\n'
                                      '- ระบุ dharma_principle และ sutta_ref จริงจากพระไตรปิฎกชัดเจนทุกตอน'},
 'SURREAL_DHARMA_ART': {'name': 'Surreal Dharma Art (กวีนิพนธ์ภาพยนตร์ A24/Zen + Double Exposure + '
                                'ซับขาวคลีน)',
                        'shots_per_scene': 1,
                        'scenes_count': 6,
                        'allow_bullet_card': False,
                        'style_lock': 'ethereal surreal fine art photography, poetic double exposure '
                                      'aesthetic, deep indigo and warm golden light on pure dark background, '
                                      'blooming lotus petals, drifting dreamy clouds, glowing golden dust, '
                                      'serene contemplative indie art film mood, NO modern people, no text, '
                                      'no watermark, horizontal 16:9 composition',
                        'seeds': ['อนิจจัง: เสียงนาฬิกาไม่ได้กำลังเดินไปข้างหน้า '
                                  'มันกำลังนับถอยหลังให้เราเห็นว่าไม่มีสิ่งใดเป็นของเราอย่างแท้จริง',
                                  'อุเบกขา: พายุไม่ได้ทำให้ก้นมหาสมุทรขุ่นมัว '
                                  'มีเพียงผิวน้ำเท่านั้นที่กระเพื่อม — ใจที่ฝึกดีแล้วก็เช่นกัน',
                                  'สุญญตาในชีวิตประจำวัน: ถ้วยชาที่มีประโยชน์ ไม่ใช่เพราะเนื้อดินเผา '
                                  "แต่เพราะ 'ความว่าง' ที่อยู่ตรงกลางถ้วย",
                                  'ทุกขสัจจะ: กิ่งไม้ที่หักกลางพายุ มักไม่ใช่กิ่งที่อ่อนที่สุด '
                                  'แต่คือกิ่งที่แข็งขืนไม่ยอมลู่ลม',
                                  'สติปัฏฐาน: เราไม่ได้ทุกข์เพราะเรื่องที่เกิดขึ้นเมื่อวาน '
                                  'แต่ทุกข์เพราะเราสร้างมันขึ้นมาใหม่ในหัวซ้ำแล้วซ้ำเล่า'],
                        'director_brief': 'เขียนกวีนิพนธ์ธรรมะระดับภาพยนตร์ศิลปะ (ฟีล A24 / สารคดีเซน — ลึก '
                                          'สงบ แปลกใหม่ ไม่ใช่คำคมดาดเดื่อนบนโซเชียล ห้ามใส่ bullet_card):\n'
                                          "- ใช้ speaker='narrator', speaker_name='ธรรมใกล้ใจ', "
                                          "voice_preset='narrator_warm' คนเดียวตลอดทั้งเรื่อง พูดช้า นุ่มลึก "
                                          'เว้นจังหวะ [pause] ทุก 18-28 ตัวอักษร\n'
                                          '- โครงสร้าง 6 ซีน (~55-65 วิ): '
                                          'เปิดด้วยภาพเปรียบเทียบที่เหนือความคาดหมาย -> ค่อยๆ '
                                          'เปลือยกลไกของจิต (กิเลส/ความยึดมั่น) -> '
                                          'จบด้วยประโยคเดียวที่ทำให้คนดูเงียบลงและหายใจลึกขึ้น\n'
                                          "- ห้ามใช้คำซ้ำซากอย่าง 'จงปล่อยวางเถอะ', 'ชีวิตต้องเดินต่อไป' "
                                          'ให้ใช้ภาษาภาพที่จับต้องได้\n'
                                          '- งานภาพ 1 ช็อต/ซีน (อัตราส่วน horizontal 16:9 composition):\n'
                                          '  * ซีน 1 (Centerpiece หลัก): ภาพวัตถุศิลปะเดี่ยวๆ '
                                          'บนพื้นหลังสีดำสนิท (เช่น ประติมากรรมเศียรพระหินสีคราม, '
                                          'ถ้วยชาเซรามิกแตกลายทองคินสึงิ, นาฬิกาทรายสีทอง) '
                                          'เพื่อตรึงเป็นเลเยอร์ซ้อน Double Exposure\n'
                                          '  * ซีน 2-6 (เลเยอร์ซ้อน): ภาพธรรมชาติเคลื่อนไหวบนพื้นหลังมืด '
                                          '(กลีบดอกบัวร่วง, คลื่นน้ำใต้แสงจันทร์, ควันธูป, ละอองทอง, '
                                          'เงาเมฆ)'},
 'WALK_NEN_DHARMA': {'name': 'เดินคุย 2.5D (เณรน้อยถามซื่อแต่แทงทะลุเกราะผู้ใหญ่ & '
                             'พี่ธรรมตอบด้วยอุปมาเฉียบคม)',
                     'shots_per_scene': 1,
                     'scenes_count': 7,
                     'allow_bullet_card': True,
                     'style_lock': '2D hand-drawn pastel and watercolor Thai temple pathway and peaceful '
                                   'garden background, warm golden morning light, Bodhi tree and soft '
                                   'clouds, Studio Ghibli serene mood, completely empty deserted pathway, '
                                   'vacant peaceful scenery, pure uninhabited background art, clean open '
                                   'foreground road, no text, vertical 9:16',
                     'seeds': ["เณรน้อยถามพี่ธรรมว่า 'ทำไมโยมผู้ใหญ่มีนาฬิกาแพงๆ เต็มข้อมือ "
                               "แต่ทุกคนบ่นว่าไม่มีเวลาเลยครับ' -> อัปปมาทธรรม + ภัทเทกรัตตสูตร (MN 131)",
                               "เณรน้อยสงสัยว่า 'ทำไมคนเราถึงเจ็บกับคอมเมนต์ของคนแปลกหน้าในมือถือ "
                               "มากกว่าคำชมของแม่ที่นั่งอยู่ข้างๆ ครับ' -> โลกธรรม 8 (AN 8.6)",
                               "เณรน้อยถามว่า 'ถ้าความโกรธมันร้อน ทำไมคนถึงชอบเก็บเรื่องให้โกรธมาเล่าซ้ำๆ "
                               "เหมือนกลัวไฟมันดับครับ' -> โกธนาสูตร + ธรรมบท คาถา 5",
                               "เณรน้อยเห็นคนอธิษฐานขอพรยาวเหยียดแล้วถามว่า 'พระพุทธเจ้าเคยแจกพรไหมครับ "
                               "หรือพระองค์สอนให้สร้างเหตุเอง' -> กัมมัสสกตา + มงคลสูตร",
                               "เณรน้อยถามว่า 'ทำไมโยมหลายคนมาวัดเพื่อขอให้ได้ของเพิ่ม "
                               "ทั้งที่หน้าประตูวัดเขียนว่าปล่อยวางครับ' -> ตัณหา vs ฉันทะ"],
                     'director_brief': "เขียนบทสนทนาระหว่าง 'เณรน้อย' กับ 'พี่ธรรม' (ฟีลอบอุ่น น่ารัก "
                                       'แต่คำถามคมเหมือนมีดผ่าตัดใจ):\n'
                                       '- ซีน 1 (Cold Open): เปิดด้วยคำถามไร้เดียงสาของเณรน้อยที่ '
                                       "'แทงทะลุความย้อนแย้งของผู้ใหญ่ยุคนี้' ตั้งแต่ประโยคแรกทันที!\n"
                                       '- ซีน 2-5 (Sharp Metaphor): '
                                       "พี่ธรรมห้ามตอบแบบท่องตำราหรือบรรยายวิชาการ ให้ตอบด้วย 'อุปมาใกล้ตัว "
                                       "1 อย่างที่เห็นภาพชัดทันที' (เช่น ถ่านไฟในมือ, ก้อนหินในรองเท้า, "
                                       'แก้วน้ำขุ่น) แล้วเชื่อมเข้าพระสูตรจริงจากพระไตรปิฎก\n'
                                       '- ซีน 6-7 (Warm Punchline): เณรน้อยสรุปแบบซื่อๆ แต่บาดใจผู้ใหญ่ + '
                                       'bullet_card 3 ข้อสั้นๆ ใช้งานได้จริง\n'
                                       "- บังคับใช้เฉพาะ speaker='nen' (speaker_name='เณรน้อย', "
                                       "voice_preset='friend_excited') และ speaker='dharma' "
                                       "(speaker_name='พี่ธรรม', voice_preset='narrator_warm')"},
 'WALK_TON_FRIEND': {'name': 'เดินคุย 2.5D (ต้น & เพื่อน: บทสนทนาหนังอินดี้ GDH + Subtext แทงใจ + '
                             'หักมุมธรรมะเนียนๆ)',
                     'shots_per_scene': 1,
                     'scenes_count': 7,
                     'allow_bullet_card': True,
                     'style_lock': '2D hand-drawn pastel and watercolor anime side-view street/park/cafe '
                                   'walkway background, Studio Ghibli warm afternoon light, wide horizontal '
                                   'panoramic feel, completely empty deserted street walkway, vacant cozy '
                                   'neighborhood scenery, pure uninhabited background art, clean open '
                                   'foreground road, no text, vertical 9:16',
                     'seeds': ['เพื่อนเพิ่งกดซ่อนสตอรี่รุ่นน้องที่ถอยรถใหม่ '
                               "ปากบอกไม่ได้อิจฉาแต่เผลอกำมือถือแน่น -> หักมุมเรื่อง 'มุทิตา' และ "
                               "'ไม้บรรทัดของคนอื่น'",
                               'ต้นสารภาพว่าเปิดอ่านแชทงานตอนตีสองทุกคืนไม่ใช่เพราะขยัน '
                               "แต่กลัวถ้าเงียบไปแล้วทีมจะรู้ว่าไม่มีเขาก็รอด -> ตบเข้า 'อัตตานุทิฏฐิ / "
                               "ความยึดมั่นในตัวตน'",
                               'เพื่อนกดสั่งของทุกคืนวันศุกร์ตอนเงินออก แกะกล่องเสร็จกลับเหงากว่าเดิมใน 5 '
                               "นาที -> ตบเข้า 'กามตัณหา' ในธัมมจักกัปปวัตตนสูตร",
                               'เพื่อนยังแค้นคนที่เคยหักหลังเมื่อ 3 ปีก่อนจนเล่าวนรอบที่สิบ ต้นทักเบาๆ ว่า '
                               "'คนที่ยังติดคุกเรื่องนั้นอยู่ตอนนี้ มีแค่มึงคนเดียวนะ' -> ตบเข้า 'ธรรมบท "
                               "คาถา 5 (อเวเรน จ สัมมันติ)'",
                               'ต้นปฏิเสธโปรเจกต์ใหญ่ที่ทุกคนแย่งกัน เพื่อนด่าว่าโง่ แต่ต้นถามกลับว่า '
                               "'ครั้งสุดท้ายที่มึงกินข้าวโดยไม่ดูนาฬิกาคือเมื่อไหร่' -> ตบเข้า 'สันโดษ' และ "
                               "'สมชีวิตา'",
                               "เพื่อนพิมพ์ข้อความจะด่าลูกค้าแล้วลบทิ้ง 3 รอบ ต้นขำแล้วชวนคุยเรื่อง 'สติใน 3 "
                               "วินาทีก่อนกดส่ง' -> ตบเข้า 'อัมพลัฏฐิกราหุโลวาทสูตร (MN 61)'"],
                     'director_brief': "เขียนบทสนทนา 2 คน ('เพื่อน' กับ 'ต้น') สไตล์หนังอินดี้ GDH ที่มี "
                                       'Subtext คม สมจริง และเป็นธรรมชาติ 100%:\n'
                                       '- กฎเหล็กห้ามดาดเดื่อน: ห้ามเปิดด้วยคำทักทายเรื่อยเปื่อย '
                                       "('กินหมูปิ้งมั้ย', 'วันนี้เหนื่อยจัง', 'สวัสดีเพื่อน'), "
                                       'ห้ามให้ต้นพูดสั่งสอนเหมือนไลฟ์โค้ชหรือพระเทศน์, '
                                       "ห้ามใช้คำปลอบใจสำเร็จรูป ('สู้ๆ นะ', 'ปล่อยวางเถอะ')\n"
                                       '- ซีน 1 (Cold Open 0-4 วิ): โยนเข้ากลางคำสารภาพ/อาการปากไม่ตรงกับใจ '
                                       'หรือความขัดแย้งที่คนดูหยุดนิ้วทันที\n'
                                       '- ซีน 2-3 (Micro-Specificity): ใส่รายละเอียดจริงที่คนทำงานแอบทำ '
                                       '(เช่น กดปิดแอปธนาคารก่อนยอดโหลด, นั่งนิ่งในรถ 10 นาทีก่อนขึ้นห้อง, '
                                       'ลบแชทที่พิมพ์ค้างไว้ 3 รอบ)\n'
                                       "- ซีน 4-5 (The Quiet Reframe): ให้ต้นหรือเพื่อนโยน 'ประโยคหักมุม 1 "
                                       "ประโยค' "
                                       'ที่เชื่อมเข้าหลักธรรมจริงจากพระไตรปิฎกด้วยภาษาคนธรรมดาจนคนดูร้อง '
                                       "'เออว่ะ จริง!'\n"
                                       '- ซีน 6-7 (Human Ending): จบแบบอบอุ่นกึ่งขำแห้งอย่างเพื่อนสนิท '
                                       'ไม่ต้องบรรลุธรรมทันที + bullet_card 3 ข้อสั้นคม (ไม่เกิน 9 คำ/ข้อ)\n'
                                       "- ใช้เฉพาะ speaker='friend' (speaker_name='เพื่อน', "
                                       "voice_preset='friend_excited') และ speaker='ton' "
                                       "(speaker_name='ต้น', voice_preset='ton_smug')"},
 'CLASSIC_STORY_PREMIUM': {'name': 'Classic Story Premium (หนัง 35mm เปิดปมคม + เรื่องเล่าไต่ระดับ + การ์ด 4 '
                                   'ข้อ)',
                           'shots_per_scene': 2,
                           'scenes_count': 7,
                           'allow_bullet_card': True,
                           'style_lock': 'cinematic 35mm Thai indie film still (GDH movie lighting), warm '
                                         'atmospheric tungsten & natural Bangkok light, shallow depth of '
                                         'field, rich textures, no text, no watermark, vertical 9:16',
                           'seeds': ["อาการ 'เหนื่อยทั้งที่นั่งอยู่เฉยๆ': ทำไมวันหยุดทั้งวันกลับพักไม่หาย "
                                     'เพราะสมองยังเปิดแท็บความกังวลค้างไว้ 12 แท็บ (นิวรณ์ 5 - '
                                     'อุทธัจจกุกกุจจะ)',
                                     "กับดัก 'คนดีที่ใครก็ใช้งานง่าย': "
                                     'วันที่ต้นเพิ่งรู้ตัวว่าความเกรงใจที่ไม่มีขอบเขต '
                                     'กำลังเปลี่ยนความเมตตาให้กลายเป็นความแค้นเงียบๆ',
                                     'เงินเดือนขึ้นแต่ทำไมใจแคบลง: '
                                     'เมื่อมาตรฐานความสุขขยับหนีเราไปทุกครั้งที่ได้สิ่งที่เคยฝัน '
                                     '(ตัณหาและสันโดษ)',
                                     'คำพูดแค่ 5 วินาทีของคนอื่น ทำไมเราเอามาเปิดฉายซ้ำในหัวถึง 3 วัน? '
                                     '(อักโกสกสูตร + สติปัฏฐาน)',
                                     "โรค 'กลัวพลาดทุกโอกาส (FOMO)' "
                                     'จนไม่ได้อยู่กับสิ่งที่อยู่ตรงหน้าเลยสักอย่าง (ภัทเทกรัตตสูตร)'],
                           'director_brief': "เขียนบทโครงสร้าง 'Classic Story Premium' ระดับหนัง 35mm "
                                             'ที่คนดูหยุดนิ้วและกดเซฟเก็บไว้จริง:\n'
                                             "- ซีน 1 (Cold Open - เพื่อน): ห้ามเปิดด้วย 'เฮ้ยต้น "
                                             "วันนี้เป็นไรวะ' แบบจืดๆ! ให้เพื่อนสังเกต 'พฤติกรรมแปลกๆ เล็กๆ' "
                                             "ของต้นแล้วทักตรงจุดทันที (speaker='friend', "
                                             "voice_preset='friend_excited')\n"
                                             '- ซีน 2 (Confession - ต้น): ต้นตอบสั้นๆ '
                                             "แบบคนเก็บอาการแต่แทงใจคนทำงาน (speaker='ton', "
                                             "voice_preset='ton_smug')\n"
                                             "- ซีน 3-5 (Cinematic Escalation - ผู้เล่า): speaker='narrator' "
                                             "(voice_preset='narrator_warm') "
                                             'พาเจาะลึกกลไกทางจิตวิทยา+หลักธรรมจริงจากพระไตรปิฎก พร้อม '
                                             'hero_quote 1 ประโยคพีกกลางเรื่อง\n'
                                             '- ซีน 6 (Actionable Card): สรุปวิธีปฏิบัติจริง 4 ข้อใน '
                                             'bullet_card (สั้นคมไม่เกิน 8 คำต่อข้อ, ไม่ใช่คำสอนลอยๆ) + '
                                             'caption_pop เป็นชื่อหัวข้อการ์ด\n'
                                             '- ซีน 7 (Warm Resolution): ประโยคปิด 1-2 '
                                             'บรรทัดที่ทิ้งความโล่งใจไว้จริง ไม่จบห้วน\n'
                                             '- งานภาพ 2 ช็อต/ซีน สไตล์ภาพยนตร์ 35mm เต็มจอ ไร้สติกเกอร์ '
                                             'ใช้แสงเงา มือ วัตถุ และบรรยากาศเมืองไทยสมจริง'},
 '1_ESSAY_STILL_LIFE': {'name': 'Video Essay / สัญลักษณ์วัตถุนิ่ง (เล่าความจริงของใจผ่านของธรรมดา 1 ชิ้น)',
                        'shots_per_scene': 2,
                        'scenes_count': 6,
                        'style_lock': 'cohesive artistic 35mm still-life cinema or hand-drawn warm pastel '
                                      'anime illustration, poetic natural window light, shallow depth of '
                                      'field, tactile textures, no text, no watermark, vertical 9:16',
                        'seeds': ['แก้วกาแฟที่น้ำแข็งละลายจนจืดบนโต๊ะทำงาน: '
                                  'ของหลายอย่างไม่ได้พังเพราะเราเกลียดมัน แต่พังเพราะเราคิดว่า '
                                  "'เดี๋ยวค่อยหันมาดู'",
                                  "กล่องพัสดุที่ยังไม่ได้แกะกองอยู่มุมห้อง: ทำไมความสุขตอนกดปุ่ม 'สั่งซื้อ' "
                                  'ถึงแรงกว่าตอนได้ของมาอยู่ในมือจริงๆ?',
                                  'แสงไฟหน้ารถที่วิ่งผ่านผ้าม่านตอนตีสอง: '
                                  'กับบทสนทนาในหัวที่เราซ้อมเถียงชนะเขาไปแล้วสิบรอบ '
                                  'ทั้งที่เขาหลับสบายไปนานแล้ว',
                                  'หูฟังที่พันกันยุ่งในกระเป๋า: ยิ่งเรารีบกระชากออกด้วยความหงุดหงิด '
                                  'ปมมันยิ่งแน่น — ปัญหาชีวิตก็ทำงานแบบเดียวกัน'],
                        'director_brief': 'เขียนบทสไตล์ Video Essay ชั้นดี (ฟีลพอดแคสต์ยามดึก/The Nerdwriter '
                                          'แบบไทย + แทรกแก่นธรรมะเนียนๆ):\n'
                                          "- ใช้ speaker='narrator', voice_preset='narrator_warm' "
                                          'คนเดียวทั้งเรื่อง น้ำเสียงเหมือนเพื่อนฉลาดๆ ที่คุยกันเงียบๆ '
                                          'ตอนกลางคืน\n'
                                          "- เริ่มจากการสังเกต 'วัตถุธรรมดา 1 ชิ้น' ในซีน 1-2 "
                                          'อย่างละเอียดจนคนดูเห็นภาพ -> ซีน 3-4 '
                                          'เชื่อมเข้าความจริงของจิตใจมนุษย์และหลักธรรมจริงจากพระไตรปิฎก -> '
                                          'ซีน 5-6 จบด้วยประโยค Payoff '
                                          'คมลึกที่ทำให้คนดูมองวัตถุชิ้นนั้นเปลี่ยนไปตลอดกาล\n'
                                          '- ห้ามใช้คำสั่งสอนตรงๆ ให้คนดูตกตะกอนเองจากภาพเปรียบเทียบ',
                        'allow_bullet_card': False},
 '2_EAVESDROP_CINEMA': {'name': 'แอบฟังคนคุย โลเคชันเดียว (มุมกล้องหนังอินดี้ + บทสนทนาธรรมชาติไร้คำเทศน์)',
                        'shots_per_scene': 2,
                        'scenes_count': 7,
                        'style_lock': 'atmospheric Thai indie cinema night scene (Wong Kar-wai meets GDH), '
                                      'warm tungsten streetlamp & deep twilight tones, multi-angle framing '
                                      "(over-the-shoulder, god's-eye top-down table view, silhouettes, "
                                      'close-up of drinks/hands), no text, no watermark, vertical 9:16',
                        'seeds': ["ร้านข้าวต้มริมทางตอนเที่ยงคืน: เพื่อนถามว่า 'ถ้าย้อนเวลากลับไปได้ "
                                  "มึงจะเลือกงานนี้มั้ย' แล้วความเงียบ 3 วิกลับตอบดังกว่าคำพูด",
                                  'ระเบียงคอนโดหลังฝนตก: คนหนึ่งยังส่องสตอรี่แฟนเก่าทุกคืน อีกคนถามแค่ว่า '
                                  "'มึงอยากรู้ว่าเขาสบายดี หรือมึงอยากเห็นเขาเสียดายมึง'",
                                  'โต๊ะม้าหินหน้าเซเว่นตอนตีหนึ่ง: '
                                  'สองเพื่อนคุยกันเรื่องเพื่อนร่วมรุ่นที่ไปไกลกว่าหมดแล้ว '
                                  'ก่อนจะพบว่าต่างคนต่างเหนื่อยในแบบของตัวเอง'],
                        'director_brief': "เขียนบทสไตล์ 'แอบฟังคนสองคนคุยกันจริงในโลเคชันเดียวตลอดคลิป' "
                                          '(ห้ามใช้ narrator แทรกเด็ดขาด!):\n'
                                          "- ใช้เฉพาะ speaker='friend' (เพื่อน) และ speaker='ton' (ต้น) "
                                          'คุยโต้ตอบกันด้วยภาษาพูดจริง มีจังหวะหยุด มีความลังเล มี Subtext\n'
                                          '- ห้ามใครคนใดคนหนึ่งกลายเป็นกูรูสั่งสอน! '
                                          'ให้ทั้งคู่ต่างมีความเปราะบาง แต่มี 1 ประโยคเรียบง่ายในซีน 5-6 '
                                          'ที่สะท้อนหลักธรรมจริง (เช่น อุปาทาน, อนิจจัง, สันโดษ) '
                                          'แล้วปลดล็อกความหนักใจของทั้งคู่\n'
                                          '- งานภาพ 2 ช็อต/ซีน: สลับมุมกล้องในโลเคชันเดิม '
                                          '(มุมพระเจ้ามองลงโต๊ะ, มุมข้ามไหล่, มุมหลังเงาซิลูเอตต์, '
                                          'โคลสอัพมือ/แก้วน้ำ/ควันร้อน) เลี่ยงโคลสอัพหน้าตรงซ้ำๆ '
                                          'เพื่อกันหน้าเพี้ยน',
                        'allow_bullet_card': False},
 '3_RAW_DIARY_POV': {'name': 'บันทึกเสียงบุคคลที่ 1 (ดิบ จริง ซื่อสัตย์ต่อความรู้สึก + จบด้วยแสงอุ่นๆ)',
                     'shots_per_scene': 2,
                     'scenes_count': 6,
                     'style_lock': 'intimate first-person POV 35mm film photography, authentic Bangkok '
                                   'everyday light, quiet nostalgic analog grain, hands/streets/window '
                                   'reflections from eye-level POV, no text, no watermark, vertical 9:16',
                     'seeds': ['บันทึกคืนวันอาทิตย์ 21:40 น.: อาการหวิวๆ ในอกก่อนวันจันทร์ '
                               'ทั้งที่ไม่ได้เกลียดงาน แต่แค่รู้สึกว่าเวลาที่เป็นของเราจริงๆ มันสั้นเกินไป',
                               'บันทึกวันที่เลิกพยายามให้ทุกคนชอบ: มันเงียบลงนิดหน่อย '
                               'โต๊ะกินข้าวว่างขึ้นนิดหน่อย แต่เป็นครั้งแรกในรอบหลายปีที่หายใจได้เต็มปอด',
                               'บันทึกวันที่พ่อแม่เริ่มถามคำถามเดิมซ้ำสองครั้ง: '
                               'วันที่เพิ่งเข้าใจคำว่าอนิจจัง ไม่ใช่จากหนังสือ '
                               'แต่จากรอยย่นบนหลังมือคนที่บ้าน'],
                     'director_brief': "เขียนบทสไตล์ 'บันทึกเสียง (Voice Memo) ของคนธรรมดา' ใช้สรรพนาม 'เรา' "
                                       'เล่าตรง ซื่อสัตย์ ไม่อวยตัวเอง ไม่ประดิษฐ์คำสวยหรูเกินจริง:\n'
                                       "- ใช้ speaker='narrator', voice_preset='narrator_warm' "
                                       'คนเดียวทั้งเรื่อง\n'
                                       '- ซีน 1: เปิดด้วยเวลา/สถานที่จริง + ความรู้สึกดิบๆ '
                                       'ที่หลายคนเป็นแต่ไม่กล้าพูด\n'
                                       '- ซีน 2-4: เล่ารายละเอียดเล็กๆ ที่เห็นกับตา (POV) แล้วค่อยๆ '
                                       'สังเกตใจตัวเองตามหลักสติปัฏฐาน (เห็นความคิดเป็นแค่แขกที่ผ่านมา)\n'
                                       '- ซีน 5-6: จบแบบมนุษย์จริงที่มีความหวังอุ่นๆ เล็กๆ 1 จุด '
                                       '(ไม่โลกสวยเว่อร์ แต่ทำให้คนดูรู้สึกไม่โดดเดี่ยว)\n'
                                       '- งานภาพ 2 ช็อต/ซีน เป็นมุมมองสายตาบุคคลที่ 1 (First-person POV) '
                                       'ทั้งเรื่อง',
                     'allow_bullet_card': False},
 '4_RAPID_FRAME_MONTAGE': {'name': 'มอนทาจต่อเนื่อง (3 ช็อต/ซีน จังหวะภาพตัดไว-หยุดนิ่ง สะเทือนอารมณ์)',
                           'shots_per_scene': 3,
                           'scenes_count': 6,
                           'style_lock': 'dynamic cohesive 35mm cinema montage frames, sharp visual contrast '
                                         'between chaotic fast modern life and sudden serene stillness, rich '
                                         'atmospheric lighting, no text, no watermark, vertical 9:16',
                           'seeds': ['60 วินาทีของเช้าวันจันทร์: จากเสียงปลุกที่เร่งรีบทุกวินาที -> สู่ 3 '
                                     'วินาทีของการหยุดมองแสงแดดบนชานชาลา (อานาปานสติ)',
                                     'กายวิภาคของความโกรธ 10 วินาที: แจ้งเตือนเด้ง -> ชีพจรเต้นแรง -> '
                                     'นิ้วจ่อแป้นพิมพ์ -> คว่ำหน้าจอมือถือลงแล้วหายใจออก (สติสัมปชัญญะ)',
                                     'ชีวิตคนที่แบกทุกอย่างไว้คนเดียว: ถุงของพะรุงพะรัง -> แท็บงานล้นจอ -> '
                                     'เสียงแจ้งเตือนไม่หยุด -> ปิดไฟห้องแล้ววางของทั้งหมดลง (อุปาทาน)'],
                           'director_brief': 'เขียนบทสไตล์ Visual Montage '
                                             'จังหวะตัดต่อเร่งเร้าแล้วหักเบรกสู่นิ่งสงบ (Contrast Rhythm):\n'
                                             "- ใช้ speaker='narrator', voice_preset='narrator_warm' "
                                             'บทพูดสั้น คม มีจังหวะจะโคนเหมือนบทกวีสมัยใหม่ (ซีน 1-3 '
                                             'จังหวะไวกระชับ -> ซีน 4-6 ช้าลงลึกขึ้น)\n'
                                             '- ทุกซีนต้องออกแบบ 3 ช็อตต่อเนื่อง (shots 3 ข้อ) '
                                             'ที่เชื่อมกันด้วย Movement หรือ Match-Cut (เช่น ช็อต 1 '
                                             'วัตถุสั่น -> ช็อต 2 มือเกร็ง -> ช็อต 3 ภาพกว้างหยุดนิ่ง)\n'
                                             '- ปิดท้ายด้วย 1 ประโยคธรรมะสั้นๆ ที่สะเทือนใจและจบสมบูรณ์',
                           'allow_bullet_card': False},
 '5_OFFICE_CHAOS_SERIES': {'name': 'ซีรีส์ ออฟฟิศป่วนใจ (ตลกร้ายมนุษย์เงินเดือน + ตบธรรมะแสบๆ คันๆ)',
                           'shots_per_scene': 2,
                           'scenes_count': 7,
                           'style_lock': 'expressive modern Thai sitcom anime film still, vibrant Bangkok '
                                         'office lighting, dynamic comedic camera angles (wide chaotic '
                                         "office, god's-eye messy desk, over-the-shoulder chat screen), no "
                                         'text, no watermark, vertical 9:16',
                           'seeds': ["ประชุมด่วนบ่ายสี่โมงครึ่งวันศุกร์ ของหัวหน้าสายเป๊ะที่พูดว่า 'ขอแค่ 5 "
                                     "นาที' แต่ลากยาวถึงทุ่มครึ่ง -> ตบเข้า 'ขันติ (ความอดทน)' และ "
                                     "'การแยกงานออกจากคุณค่าชีวิต'",
                                     'เพื่อนร่วมงานที่บ่นจะลาออกทุกวันจันทร์มา 4 ปี '
                                     'แต่ยังอยู่ครบรับโบนัสทุกปี -> ตบเข้า '
                                     "'ความต่างระหว่างความบ่นกับการตัดสินใจ (ปธาน/ความเพียร)'",
                                     'วันเงินเดือนออก: 9 โมงสั่งกาแฟแก้วละ 160 บ่าย 3 ชวนกันหารข้าวกล่อง -> '
                                     "ตบเข้า 'หลักแบ่งทรัพย์ 4 ส่วน (โภควิภาค 4)'",
                                     "สงครามแชทกลุ่มออฟฟิศที่ทุกคนพิมพ์ 'ได้ค่ะ/ครับ ^^' แต่ในใจกรีดร้อง -> "
                                     "ตบเข้า 'การดูแลใจไม่ให้ติดเชื้ออารมณ์คนอื่น (โลกธรรม 8)'"],
                           'director_brief': "เขียนบทซิตคอมตลกร้าย 'ออฟฟิศป่วนใจ' "
                                             'ที่มนุษย์เงินเดือนดูแล้วขำทั้งน้ำตาแล้วกดส่งเข้ากลุ่มเพื่อนทันที:\n'
                                             "- ตัวละคร: ต้น (speaker='ton', speaker_name='ต้น', "
                                             "voice_preset='ton_smug'), เมย์ (speaker='friend', "
                                             "speaker_name='เมย์', voice_preset='friend_excited'), "
                                             "และเสียงในหัว (speaker='narrator', speaker_name='เสียงในหัว', "
                                             "voice_preset='narrator_warm')\n"
                                             '- แยกซีนชัดเจนตามคนพูด ห้ามเอาคำพูดผู้ชายปนผู้หญิง\n'
                                             '- ซีน 1-4: ปั่นสถานการณ์ออฟฟิศสุดเรียลแบบตลกร้าย '
                                             'จังหวะรับ-ส่งไว คม ฮา\n'
                                             '- ซีน 5-7: เสียงในหัวตบเข้าข้อคิดธรรมะแบบแสบๆ คันๆ แต่อบอุ่น '
                                             '(ไม่เทศน์จืด) + bullet_card 3 ข้อเอาตัวรอดในออฟฟิศแบบใจไม่พัง',
                           'allow_bullet_card': True}}


def _call_llm_raw_text(prompt: str) -> str:
    global _LLM_KEY_IDX
    free_keys, paid_keys = _ordered_gemini_keys()
    if not free_keys and not paid_keys:
        return ""

    # V6.8: Pass 1 ให้เวลาคีย์ฟรีสูงสุด 300 วิ (6 นาที) ก่อนตัดเข้าคีย์ Paid ตอนท้าย
    FREE_BUDGET_SEC = 0.0 if str(_v73_get_control_cfg().get("key_priority", "")).upper() == "PAID_FIRST" else 360.0
    t_start = time.time()
    if free_keys:
        nf = len(free_keys)
        max_rounds = min(4, max(1, nf))
        for rnd in range(max_rounds):
            if time.time() - t_start >= FREE_BUDGET_SEC:
                break
            for mdl, req_timeout in [("gemini-4-helium", 45), ("gemini-3.8-flash", 45), ("gemini-3.1-flash-lite", 40), ("gemini-2.5-flash", 45)]:
                elapsed = time.time() - t_start
                remain = FREE_BUDGET_SEC - elapsed
                if remain < 15:
                    print(f"⏱️ Pass1 ครบโควต้าฟรี 6 นาที ({elapsed:.0f} วิ) -> ตัดเข้าคีย์ Paid!", flush=True)
                    break
                eff_timeout = max(20, min(req_timeout, int(remain)))
                fi = _LLM_KEY_IDX % nf
                key = free_keys[fi]
                _LLM_KEY_IDX = (fi + 1) % nf
                tag = f"Free#{fi+1}/{nf} R{rnd+1}"
                try:
                    print(f"🎬 [Pass 1 FREE {elapsed:.0f}/300s | {mdl} [{tag}]] กำลังคิดบท... (timeout {eff_timeout}s)", flush=True)
                    url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={key}"
                    r = requests.post(
                        url,
                        json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.92}},
                        timeout=eff_timeout,
                    )
                    if r.status_code == 200:
                        _pts = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
                        txt = "\n".join(
                            p.get("text", "") for p in _pts if isinstance(p, dict) and p.get("thought") is not True and p.get("text")
                        ).strip()
                        if len(txt) > 120:
                            print(f"✨ [Pass 1 สำเร็จ] ได้บทต้นฉบับจาก {mdl} [{tag}] ({len(txt)} ตัวอักษร)", flush=True)
                            return txt
                    else:
                        print(f"❌ [Pass 1 HTTP {r.status_code} ERROR] {mdl} [{tag}]", flush=True)
                        if r.status_code in (429, 503):
                            time.sleep(3)
                except requests.exceptions.Timeout:
                    print(f"⏱️ [Pass 1 TIMEOUT {eff_timeout}s] {mdl} [{tag}] -> ลองตัวถัดไป", flush=True)
                except Exception as e:
                    print(f"💥 [Pass 1 SYSTEM ERROR] {mdl} [{tag}] -> {str(e)[:80]}", flush=True)

    for mdl, req_timeout in [("gemini-4-hydrogen", 120), ("gemini-3.8-flash", 90), ("gemini-flash-latest", 75)]:
        for pk in paid_keys:
            tag = f"PAID ...{pk[-4:]}"
            try:
                print(f"💳 [Pass 1 PAID FINAL | {mdl} [{tag}]] กำลังคิดบท... (timeout {req_timeout}s)", flush=True)
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={pk}"
                r = requests.post(
                    url,
                    json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.92}},
                    timeout=req_timeout,
                )
                if r.status_code == 200:
                    _pts = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
                    txt = "\n".join(
                        p.get("text", "") for p in _pts if isinstance(p, dict) and p.get("thought") is not True and p.get("text")
                    ).strip()
                    if len(txt) > 120:
                        print(f"✨ [Pass 1 สำเร็จด้วย {tag}] ({len(txt)} ตัวอักษร)", flush=True)
                        return txt
                else:
                    print(f"❌ [Pass 1 PAID HTTP {r.status_code} ERROR] {mdl} [{tag}]", flush=True)
            except requests.exceptions.Timeout:
                print(f"⏱️ [Pass 1 PAID TIMEOUT {req_timeout}s] {mdl} [{tag}] -> ข้ามโมเดลถัดไป", flush=True)
            except Exception as e:
                print(f"💥 [Pass 1 PAID SYSTEM ERROR] {mdl} [{tag}] -> {str(e)[:80]}", flush=True)
    return "" 


def _v85_filmagent_judge_polish(script_data: dict, story_mode_key: str, style_lock: str, shots_n: int) -> dict:
    if not isinstance(script_data, dict) or not (script_data.get("scenes") or []):
        return script_data
    if str(os.environ.get("ENABLE_PASS3_JUDGE", "false")).strip().lower() not in ("1", "true", "yes"):
        print("⚡ [V12.0 2-Pass Fast Mode] ใช้ร่าง Pass 2 จาก Helium ตรงๆ (ข้าม Pass 3 ประหยัดโควตา 33%)", flush=True)
        return script_data
    # ถ้าเป็นบทสำเร็จรูปจาก V7.7 Fast-Track (ผู้ใช้ตรวจเองแล้ว) ข้าม Pass 3 เพื่อรักษาโควตา 0 Token
    if _v77_load_prebuilt_script_json(os.environ.get("EP_QUERY", "")):
        return script_data
    try:
        import sys as _sys
        _sd = str(Path(__file__).resolve().parent)
        if _sd not in _sys.path:
            _sys.path.insert(0, _sd)
        from vendor_craft_loader import load_3stage_vendor_packs
        _, _, judge_rules = load_3stage_vendor_packs(story_mode_key)
        if not judge_rules:
            return script_data
        orig_scenes = script_data.get("scenes") or []
        is_walk = str(story_mode_key or "").upper().startswith("WALK_")
        walk_guard = (
            "โหมด WALK_: ห้ามมีคน/มือ/ใบหน้าใน shots หรือ bg_prompt เด็ดขาด (ฉากหลัง 2D โล่งไร้คนเท่านั้น)"
            if is_walk else
            "ห้ามซ้ำขนาด/มุมกล้องติดกัน 2 ช็อต และต้องเอาวัตถุ/เหตุการณ์จริงในบทมาอยู่ในภาพ (ห้ามภาพวอลเปเปอร์กว้างๆ ซ้ำซาก)"
        )
        judge_prompt = (
            "คุณคือทีมกองถ่าย Debate-Judge (Director + Cinematographer + Retention Editor) ตรวจและอัปเกรด JSON บท+ภาพด้านล่างให้ระดับหนังโรง:\n\n"
            + judge_rules
            + "\n\nภารกิจตรวจแก้ (UPGRADE — ห้ามลดจำนวนซีน, คงโครงสร้าง JSON เดิม 100%):\n"
            + "1. บทพูดไทย (text): ถ้าซีน 1 เปิดจืดหรือเป็นคำทักทายเรื่อยเปื่อย -> เขียนใหม่ให้หยุดนิ้วใน 0-3 วิ! ถ้าซีนไหนเป็นภาษาไลฟ์โค้ช/คำเทศน์แข็งๆ -> แปลงเป็นภาษาพูดมนุษย์จริงที่มีรายละเอียดชีวิต (Micro-Specificity) และคง [pause] + speaker + voice_preset เดิมครบ\n"
            + f"2. พร้อมท์ภาพ FLUX (shots จำนวน {shots_n} ข้อ/ซีน): ลบคำ AI slop boost (เช่น masterpiece, ultra detailed, 8k, hyperrealistic) ออกให้หมด แล้วแทนด้วยคำบรรยาย [Camera Size & Angle] + [Concrete Subject/Action/Prop] + [Specific Light/Lens/Atmosphere] ตามสไตล์ `{style_lock}`\n"
            + f"3. {walk_guard}\n"
            + "4. คงจำนวนซีนเท่าเดิม, คง dharma_principle, sutta_ref, bullet_card, hero_quote ให้ครบและคมกว่าเดิม\n\n"
            + "JSON ร่างที่ต้องตรวจแก้:\n"
            + json.dumps(script_data, ensure_ascii=False)
            + "\n\nตอบกลับเป็น JSON ที่อัปเกรดเสร็จแล้วเท่านั้น:"
        )
        print("🎬 [Pass 3: FilmAgent Debate-Judge] กำลังตรวจแก้บท + อัปเกรดมุมกล้อง/พรอมพ์ภาพ...", flush=True)
        polished = call_llm_for_script(judge_prompt)
        if isinstance(polished, dict) and isinstance(polished.get("scenes"), list) and len(polished["scenes"]) >= max(4, len(orig_scenes) - 1):
            polished["story_mode"] = story_mode_key
            polished.setdefault("episode_code", script_data.get("episode_code", ""))
            polished.setdefault("dharma_principle", script_data.get("dharma_principle", ""))
            polished.setdefault("sutta_ref", script_data.get("sutta_ref", ""))
            print(f"✨ [Pass 3 Debate-Judge ผ่าน!] อัปเกรดสำเร็จ: {polished.get('title', '')} ({len(polished['scenes'])} ซีน)", flush=True)
            return polished
    except Exception as e:
        print(f"⚠️ [Pass 3 Debate-Judge ข้ามไปใช้ร่าง Pass 2]: {str(e)[:120]}", flush=True)
    return script_data



# === [V9.2-G SCRIPT_DICT_COERCER START] ===
def _v92g_ensure_script_dict(data, story_mode_key: str = "WALK_TON_FRIEND") -> dict:
    import json as _json, re as _re
    if isinstance(data, dict):
        return data
    if isinstance(data, list) and data and isinstance(data[0], dict):
        return data[0] if ("scenes" in data[0] or "shots" in data[0]) else {"scenes": data}

    raw = str(data or "").strip()
    if not raw:
        raise ValueError("[V9.2-G] Empty script payload from LLM")

    m_fence = _re.search(r"```(?:json)?\s*([\s\S]*?)```", raw, flags=_re.IGNORECASE)
    if m_fence:
        raw = m_fence.group(1).strip()

    candidates = [raw]
    i0 = raw.find("{")
    i1 = raw.rfind("}")
    if i0 != -1 and i1 > i0:
        candidates.append(raw[i0 : i1 + 1])

    for cand in candidates:
        for attempt in (cand, _re.sub(r",\s*([}\]])", r"\1", cand)):
            try:
                obj = _json.loads(attempt)
                if isinstance(obj, str):
                    obj = _json.loads(obj)
                if isinstance(obj, dict):
                    print(f"🩹 [V9.2-G Dict Guard] แปลงสตริง JSON ({len(raw):,} chars) -> dict สำเร็จ!", flush=True)
                    return obj
                if isinstance(obj, list) and obj and isinstance(obj[0], dict):
                    return obj[0] if ("scenes" in obj[0] or "shots" in obj[0]) else {"scenes": obj}
            except Exception:
                continue

    if i0 != -1:
        sub = raw[i0:]
        for m in reversed(list(_re.finditer(r"\}", sub))):
            prefix = sub[: m.end()]
            for suffix in ("", "]}", "]} }", "}}", "]}}"):
                try:
                    fixed = _re.sub(r",\s*([}\]])", r"\1", prefix + suffix)
                    obj = _json.loads(fixed)
                    if isinstance(obj, dict):
                        print(f"🩹 [V9.2-G JSON Repair] ซ่อม JSON ที่ถูกตัดท้าย ({len(raw):,} -> {len(fixed):,} chars) สำเร็จ!", flush=True)
                        return obj
                except Exception:
                    continue

    raise ValueError(f"[V9.2-G] แปลงบทเป็น dict ไม่ได้ (len={len(raw)}, head={raw[:120]!r})")
# === [V9.2-G SCRIPT_DICT_COERCER END] ===

def generate_cinematic_v5_script(story_mode_key: str, custom_idea: str = "", ep_code: str = "") -> dict:
    import random
    from datetime import datetime
    # [V8.8.1 TM_BRIDGE_BYPASS] ถ้ามีบท JSON สำเร็จรูปจาก Tampermonkey ในชีต -> ข้าม Pass 1/2/3 (0 LLM API Call!)
    _tm_pre = _v77_load_prebuilt_script_json(ep_code or os.environ.get("EP_QUERY", ""))
    if _tm_pre:
        _tm_pre.setdefault("story_mode", story_mode_key)
        return _v78_lock_single_style(_v73_apply_voice_and_style_overrides(_tm_pre))

    rng = random.SystemRandom()
    if story_mode_key not in STORY_MODE_PRESETS:
        story_mode_key = "CLASSIC_STORY_PREMIUM" if "CLASSIC_STORY_PREMIUM" in STORY_MODE_PRESETS else rng.choice(list(STORY_MODE_PRESETS.keys()))

    cfg = STORY_MODE_PRESETS[story_mode_key]
    seed_idea = custom_idea.strip() if (custom_idea and len(custom_idea.strip()) > 12) else rng.choice(cfg["seeds"])
    if not ep_code:
        prefix = "PREM" if "PREMIUM" in story_mode_key else ("OFF" if "OFFICE" in story_mode_key else "V62")
        ep_code = f"{prefix}-{datetime.now().strftime('%m%d-%H%M')}"

    shots_n = cfg["shots_per_scene"]
    scenes_n = cfg["scenes_count"]
    allow_card = bool(cfg.get("allow_bullet_card", False))
    print(f"🎬 [V6.2 Cinema: {story_mode_key}] {cfg['name']} | {scenes_n} ซีน x {shots_n} ช็อต | Card={allow_card}", flush=True)
    print(f"💡 ไอเดียตั้งต้น: {seed_idea}", flush=True)

    card_rule_p1 = (
        "3. ในซีนสรุป (ซีนที่ 6 หรือ 7) ต้องออกแบบการ์ดสรุป 4 ข้อสั้นๆ คมๆ (bullet_card) ที่คนดูอยากกดเซฟเก็บไว้ใช้จริง พร้อมหัวข้อการ์ด (caption_pop)\n"
        if allow_card else
        "3. เลือกประโยคพีกที่สุดของเรื่อง 1-2 ประโยค (สั้นไม่เกิน 22 ตัวอักษร) เพื่อขึ้นเป็นตัวอักษรใหญ่กลางจอ (hero_quote) และไม่ต้องใส่ bullet_card\n"
    )
    card_rule_p2 = (
        "5. ตั้ง type='story_image' ทุกซีน, ในซีนสรุป (ซีน 6 หรือ 7) ให้ใส่ bullet_card เป็นอาร์เรย์ 4 ข้อสั้นๆ และ caption_pop เป็นหัวข้อการ์ด (ซีนอื่นปล่อย bullet_card เป็น [])"
        if allow_card else
        "5. ตั้ง type='story_image', bullet_card=[], sutta_ref='', title สั้นเท่ไม่เกิน 26 ตัวอักษร"
    )

    _up_dir_txt, _up_cam_txt = _load_upstream_director_pack(story_mode_key)
    if _up_dir_txt:
        cfg = dict(cfg)
        cfg["director_brief"] = str(cfg.get("director_brief", "")) + "\n\n=== UPSTREAM DIRECTOR RULES (vendor/) ===\n" + _up_dir_txt
    _pass2_cam_block = ("=== UPSTREAM CAMERA / LIGHTING / COMPOSITION (vendor/) ===\n" + _up_cam_txt + "\n\n") if _up_cam_txt else ""

    seed_idea = _v80_enrich_seed_from_prompt_and_sheet(seed_idea)
    pass1_prompt = (
        "คุณคือผู้กำกับและนักเขียนบทหนังสั้นระดับรางวัล (GDH x Netflix Documentary — ไม่ใช่ AI เขียนสคริปต์สำเร็จรูป)\n"
        + f"โจทย์ตั้งต้นวันนี้: {seed_idea}\n"
        + f"โหมดการเล่าเรื่อง: {cfg['name']}\n\n"
        + f"แนวทางกำกับเฉพาะโหมดนี้:\n{cfg['director_brief']}\n\n"
        + "กฎเหล็ก Anti-ดาดเดื่อน (STRICT HIGH-RETENTION CRAFT):\n"
        + "1. ห้ามเปิดคลิปด้วยคำทักทายเรื่อยเปื่อยหรือประโยคซ้ำซากเด็ดขาด (ห้าม: 'กินข้าวหรือยัง', 'แวะหมูปิ้งมั้ย', 'วันนี้เหนื่อยจัง', 'เคยเป็นไหม', 'วันนี้เราจะมาเล่าเรื่อง...') — วินาที 0-3 ต้องเปิดด้วยความขัดแย้ง คำสารภาพ ความย้อนแย้ง หรือรายละเอียดชีวิตจริงที่หยุดนิ้วคนดูทันที!\n"
        + "2. ห้ามเขียนภาษาไลฟ์โค้ชหรือคำเทศน์สำเร็จรูป (ห้าม: 'สู้ๆ นะ', 'จงรักตัวเอง', 'ปล่อยวางแล้วจะมีความสุข') — ให้ใช้รายละเอียดจริงที่คนยุคนี้แอบทำ (Micro-Behavior Specificity) แล้วค่อยหักมุมด้วยแก่นธรรมะจากพระไตรปิฎกแบบพูดภาษาคนธรรมดา\n"
        + "3. ความสดใหม่ (Fresh Angle): หากเป็นโหมดสุ่ม ให้คิดมุมเล่า/รายละเอียดเหตุการณ์ใหม่ที่คาดไม่ถึงและสมจริง อย่ารีไซเคิลพล็อตซ้ำเดิม\n"
        + "4. จังหวะกระชับระดับคลิปไวรัล (55-75 วินาที): บทพูดแต่ละซีนต้องสั้น คม แน่น (ประมาณ 1-2 ประโยค หรือ 70-130 ตัวอักษร/ซีน) เพื่อให้ซับไตเติลอ่านสบายไม่เกิน 2 บรรทัดและคนดูดูจนจบ 100%\n"
        + f"{card_rule_p1}"
        + ("5. กฎงานภาพโหมดเดิน (WALK): ทุกช็อตต้องบรรยายเฉพาะ ทิวทัศน์/ทางเดิน/ต้นไม้/ตึก/แสงแดด ที่ว่างเปล่าไร้ผู้คน 100% ห้ามบรรยายคน มือ หรือการเดินในพรอมพ์ภาพเด็ดขาด\n" if story_mode_key.startswith("WALK_") else "5. กฎงานภาพแบบยืดหยุ่น: คุมสไตล์ภาพเดียวกันทั้งคลิป (ภาพประกอบบทบรรยาย/อารมณ์/พระสงฆ์/คนเศร้า เจนหน้าคนได้เต็มที่ ส่วนตัวละครหลักที่โผล่ซ้ำหลายซีนให้เน้นมุมข้าง/มุมหลัง/มือ/แสงเงาเพื่อกันหน้าเพี้ยน)\n")
        + f"6. วางแผน {scenes_n} ซีน ซีนละ {shots_n} ช็อตที่ต่อเรื่องกันอย่างละมุน พร้อมระบุชื่อหลักธรรม (dharma_principle) และพระสูตรอ้างอิงจริง (sutta_ref)\n\n"
        + "เขียนร่างบทภาพยนตร์ภาษาไทยพูดจริง + ลำดับช็อตออกมาให้คมและลึกที่สุด:"
    )

    draft_screenplay = _call_llm_raw_text(pass1_prompt)
    source_material = draft_screenplay if draft_screenplay else f"ไอเดีย: {seed_idea}\nแนวทาง: {cfg['director_brief']}"

    pass2_prompt = (
        _pass2_cam_block
        + "คุณคือ Motion Director แปลงบทภาพยนตร์ด้านล่างนี้เป็น JSON 100% สำหรับเรนเดอร์วิดีโอ\n\n"
        + f"รหัสตอน: {ep_code}\n"
        + f"โหมด: {story_mode_key}\n"
        + f"แนวทางสไตล์ภาพ: {cfg['style_lock']}\n"
        + f"จำนวนซีน: {scenes_n} ซีน | จำนวนช็อตต่อซีน (shots): {shots_n} ช็อตภาษาอังกฤษต่อทุกซีน\n\n"
        + f"บทต้นฉบับ:\n{source_material}\n\n"
        + "กฎจัดรูป JSON (เข้มงวด 100%):\n"
        + ("1. คงภาษาพูดคุยธรรมชาติ จังหวะไวและคม คุมความยาว text ซีนละ 65-125 ตัวอักษร ใส่ [pause] เฉพาะจังหวะจบประโยคยาว (ทุก 45-65 ตัวอักษร) ห้ามใส่ HTML หรือ *\n" if story_mode_key.startswith("WALK_") else "1. คงภาษาพูดธรรมชาติและความคม คุมความยาว text ซีนละ 70-135 ตัวอักษร ใส่ [pause] คั่นทุก 24-38 ตัวอักษร ห้ามใส่ HTML หรือ *\n")
        + ("2. แยก speaker ให้ตรงตัวละครโหมดเณรน้อย: เณรน้อยใช้ speaker='nen', speaker_name='เณรน้อย', voice_preset='friend_excited' | พี่ธรรมใช้ speaker='dharma', speaker_name='พี่ธรรม', voice_preset='narrator_warm' ห้ามปนบท 2 คนในซีนเดียว\n" if story_mode_key == "WALK_NEN_DHARMA" else "2. แยก speaker ให้ตรงเพศ/ตัวละคร: 'friend' (เพื่อน/เมย์ ใช้ voice_preset='friend_excited'), 'ton' (ต้น ใช้ voice_preset='ton_smug'), 'narrator' (ผู้เล่า ใช้ voice_preset='narrator_warm') ห้ามปนบท 2 คนในซีนเดียว\n")
        + "3. เลือกซีนพีก 1-2 ซีนใส่ hero_quote (สั้นคมไม่เกิน 22 ตัวอักษร) ซีนอื่นปล่อย hero_quote เป็น ''\n"
        + (f"4. ทุกซีนต้องมี shots จำนวน {shots_n} ข้อ คุมสไตล์ภาพเดียวกันทั้งเรื่อง และลงท้ายด้วย ', no text, no watermark, horizontal 16:9 composition'\n" if story_mode_key == "SURREAL_DHARMA_ART" else f"4. ทุกซีนต้องมี shots จำนวน {shots_n} ข้อ คุมสไตล์ภาพเดียวกันทั้งเรื่อง และลงท้ายด้วย ', no text, no watermark, vertical 9:16'\n")
        + f"{card_rule_p2}"
        + "   (ถ้ามี bullet_card แต่ละข้อต้องสั้นกระชับไม่เกิน 36 ตัวอักษร เพื่อให้การ์ดอ่านง่ายและไม่ล้นกรอบ)\n"
        + "6. title สั้นคมชวนหยุดนิ้วไม่เกิน 26 ตัวอักษร และต้องใส่ dharma_principle (ชื่อหลักธรรมสำคัญ) + sutta_ref (ชื่อพระสูตร/พระไตรปิฎกอ้างอิงจริง ห้ามแต่งเล่มมั่ว ห้ามเว้นว่าง) ทุกตอนเพื่อให้ผู้รู้ตรวจเช็กย้อนหลังได้\n\n"
        + "ตอบเป็น JSON รูปแบบนี้เท่านั้น:\n"
        + f'{{"episode_code":"{ep_code}","story_mode":"{story_mode_key}","title":"...","dharma_principle":"ชื่อหลักธรรมสำคัญของตอนนี้","sutta_ref":"ชื่อพระสูตร/รหัสสากลจริง เช่น อักโกสกสูตร (SN 7.2)","disclaimer":"","continuity_summary":"...","hashtags":"#ธรรมใกล้ใจ #ข้อคิดชีวิต #หนังสั้น",'
        + '"scenes":[{"id":1,"type":"story_image","speaker":"friend","speaker_name":"เพื่อน","voice_preset":"friend_excited","side":"none","mood":"warm","text":"... [pause] ...","hero_quote":"","caption_pop":"","bullet_card":[],"bg_prompt":"...","shots":["shot 1 ...","shot 2 ..."],"video_prompt":""}]}'
    )

    data = call_llm_for_script(pass2_prompt)
    data = _v92g_ensure_script_dict(data, story_mode_key)
    data["story_mode"] = story_mode_key
    for sc in (data.get("scenes") or []):
        sc["type"] = "story_image"
        sc.setdefault("hero_quote", "")
        if not allow_card:
            sc["bullet_card"] = []
        shots = sc.get("shots")
        raw_shots = shots[:shots_n] if (isinstance(shots, list) and shots) else [sc.get("bg_prompt") or cfg["style_lock"]]
        cleaned_shots = []
        for sp in raw_shots:
            s = str(sp or "").strip()
            if not s:
                continue
            if "no text" not in s.lower():
                s += ", no text, no watermark"
            if story_mode_key == "SURREAL_DHARMA_ART":
                if "16:9" not in s:
                    s += ", horizontal 16:9 composition"
            elif "9:16" not in s:
                s += ", vertical 9:16"
            cleaned_shots.append(s)
        sc["shots"] = cleaned_shots or [cfg["style_lock"]]
        sc["bg_prompt"] = sc["shots"][0]
    data = _v85_filmagent_judge_polish(data, story_mode_key, cfg["style_lock"], shots_n)
    for _sc in (data.get("scenes") or []):
        _sc["type"] = "story_image"
        _shs = [str(x).strip() for x in (_sc.get("shots") or []) if str(x).strip()][:shots_n]
        if _shs:
            _sc["shots"] = _shs
            _sc["bg_prompt"] = _shs[0]
    data = _v78_lock_single_style(data)
    data = _v73_apply_voice_and_style_overrides(data)
    return data


def _parse_story_mode_key(raw_mode: str) -> str:
    u = str(raw_mode or "CLASSIC_STORY_PREMIUM").upper()
    if "SURREAL" in u:
        return "SURREAL_DHARMA_ART"
    if "WALK_NEN" in u or "NEN_DHARMA" in u:
        return "WALK_NEN_DHARMA"
    if "WALK_TON" in u or "WALK_AND_TALK" in u:
        return "WALK_TON_FRIEND"
    if "CLASSIC_STORY_PREMIUM" in u or "PREMIUM" in u:
        return "CLASSIC_STORY_PREMIUM"
    if "LEGACY" in u or "CLASSIC_25D" in u:
        return "LEGACY_CLASSIC"
    for k in STORY_MODE_PRESETS:
        if k in u:
            return k
    return "AUTO_ROTATE_ALL"


def resolve_script_by_source(gas_data: dict, direct_idea: str = "") -> dict:
    src_mode = str(SCRIPT_SOURCE or "RANDOM").upper()
    sm_key = _parse_story_mode_key(STORY_MODE)

    # 1) โหมดใช้ก้อน JSON ตรงจากชีต
    if "JSON" in src_mode:
        return parse_script_from_sheet_json(gas_data)

    # 2) ถ้าพิมพ์ไอเดียเองในช่อง ep_code -> ใช้ไอเดียนั้นทันที ไม่ต้องสุ่มทับ
    if direct_idea.strip():
        if sm_key != "LEGACY_CLASSIC":
            return generate_cinematic_v5_script(sm_key, custom_idea=direct_idea.strip(), ep_code="DIRECT")
        fake_gas = {"auto_format": "drama_duo", "episode": {"code": "DIRECT", "idea": direct_idea.strip(), "style": "ละครเพื่อนคุย"}}
        return generate_full_script_by_duration(fake_gas)

    # 3) โหมดสุ่มเรื่องอัตโนมัติ (ไม่แตะ Google Sheet)
    if "RANDOM" in src_mode:
        if sm_key != "LEGACY_CLASSIC":
            return generate_cinematic_v5_script(sm_key)
        rand_gas = build_random_ton_story_gas_data()
        if "SHORT" in str(DURATION_MODE).upper():
            return call_llm_for_script(build_prompt_from_sheet_idea(rand_gas, 1, 1, "", 10))
        return generate_full_script_by_duration(rand_gas)

    # 4) โหมดดึงไอเดียจาก Google Sheet (SHEET_IDEA / AUTO_API)
    if sm_key != "LEGACY_CLASSIC":
        ep = (gas_data or {}).get("episode") or {}
        return generate_cinematic_v5_script(
            sm_key,
            custom_idea=str(ep.get("idea") or ep.get("title") or ""),
            ep_code=str(ep.get("code") or ""),
        )
    return generate_full_script_by_duration(gas_data)


def main():
    work_dir = Path("_dharma_work")
    work_dir.mkdir(exist_ok=True)

    print(f"🔑 Cloudflare Pool: {len(CF_POOL)} บัญชี | HF Fallback: {'พร้อม' if HF_TOKEN else 'ไม่มี'}", flush=True)

    global ACTIVE_RENDER_MODE
    sm_key = _parse_story_mode_key(STORY_MODE)
    ACTIVE_RENDER_MODE = "HYBRID_CF_IMAGE_25D" if sm_key == "LEGACY_CLASSIC" else "FULL_CF_IMAGE_CINEMATIC"

    gas_data = None
    src_upper = str(SCRIPT_SOURCE or "RANDOM").upper()
    is_code_or_kw = (EP_QUERY.upper() in ("", "LATEST", "LAST", "NEXT", "AUTO")) or bool(re.match(r"^[A-Za-z0-9_-]{2,28}$", EP_QUERY))

    if EP_QUERY and not is_code_or_kw:
        print(f"✍️ ใช้ไอเดียที่พิมพ์เอง: {EP_QUERY}", flush=True)
        script = resolve_script_by_source({}, direct_idea=EP_QUERY)
    elif ("RANDOM" in src_upper) and ("JSON" not in src_upper):
        script = resolve_script_by_source({})
    elif is_code_or_kw and DHARMA_GAS_URL:
        gas_data = fetch_idea_from_gas(EP_QUERY)
        script = resolve_script_by_source(gas_data)
    else:
        script = resolve_script_by_source({})

    print(
        f"🪷 Dharma V5.1 | {script.get('title', 'ธรรมใกล้ใจ')} | "
        f"Mode={ACTIVE_RENDER_MODE} | Style={VISUAL_STYLE} | Voice={VOICE_TONE} ({TTS_ENGINE})",
        flush=True,
    )

    fonts = {
        "brand": find_thai_font(16, weight="regular"),
        "title_hero": find_thai_font(34, weight="bold"),
        "card_title": find_thai_font(23, weight="bold"),
        "pop": find_thai_font(26, weight="bold"),
        "bullet_num": find_thai_font(20, weight="bold"),
        "bullet": find_thai_font(21, weight="regular"),
        "sub": find_thai_font(27, weight="medium"),
        "spk": find_thai_font(18, weight="medium"),
        "tag": find_thai_font(18, weight="medium"),
        "ref": find_thai_font(15, weight="regular"),
    }
    puppet_cache = {}
    scene_mp4s = []
    scene_durs = []
    total_dur = 0.0

    for idx, sc in enumerate(script.get("scenes") or []):
        sid = int(sc.get("id") or (idx + 1))
        sc["id"] = sid
        sc["bg_prompt"] = (
            sc.get("bg_prompt")
            or sc.get("video_prompt")
            or sc.get("image_prompt")
            or "warm cozy Thai neighborhood scene"
        )
        wav_path = work_dir / f"voice_{sid:02d}.wav"
        bg_path = work_dir / f"bg_{sid:02d}.png"
        sc_mp4 = work_dir / f"scene_{sid:02d}.mp4"

        synthesize_scene_voice(sc, wav_path)
        dur, _, _ = analyze_audio_and_subtitles(wav_path, str(sc.get("text") or ""))
        total_dur += dur
        shot_prompts = [str(sp).strip() for sp in (sc.get("shots") or []) if str(sp).strip()] or [sc["bg_prompt"]]
        bg_img = []
        for shot_i, sp in enumerate(shot_prompts):
            shot_path = work_dir / f"bg_{sid:02d}_s{shot_i+1:02d}.png"
            print(f"🎞️ [ซีน {sid} | ช็อต {shot_i+1}/{len(shot_prompts)}] เจนภาพต่อเนื่อง...", flush=True)
            bg_img.append(generate_hybrid_scene_image(sp, shot_path, seed=100 + sid * 13 + shot_i, mood=sc.get("mood", "calm")))

        render_scene_hybrid(sc, script, bg_img, wav_path, sc_mp4, fonts, puppet_cache, work_dir)
        scene_mp4s.append(sc_mp4)
        scene_durs.append(dur)

    merged_raw = work_dir / "merged_raw.mp4"
    total_dur = merge_scenes_with_xfade(scene_mp4s, scene_durs, merged_raw, fade_dur=0.45)

    bgm_wav = work_dir / "dharma_bgm.wav"
    synthesize_soft_dharma_bgm(total_dur, bgm_wav)
    safe_code = re.sub(r"[^a-zA-Z0-9_-]", "", str(script.get("episode_code") or "v32")).lower() or "v32"
    final_mp4 = Path(f"dharma_{safe_code}.mp4")
    if bgm_wav.exists() and bgm_wav.stat().st_size > 4000:
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-i", str(merged_raw), "-i", str(bgm_wav),
                "-filter_complex", "[0:a]volume=1.08[v];[1:a]volume=0.16[b];[v][b]amix=inputs=2:duration=first:dropout_transition=2[aout]",
                "-map", "0:v", "-map", "[aout]",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                str(final_mp4),
            ],
            check=True,
        )
    else:
        print("ℹ️ [Dharma Hybrid] ไม่พบไฟล์ BGM จริงใน assets/bgm/ -> คงเสียงพากย์ล้วน (ไม่สร้าง sine drone)", flush=True)
        shutil.copyfile(merged_raw, final_mp4)

    if gas_data:
        mark_done_in_gas(gas_data, script)

    disc = f"\n⚠️ {script['disclaimer']}" if script.get("disclaimer") else ""
    caption = (
        f"🪷 [{script.get('episode_code', '')}] {script.get('title', 'ธรรมใกล้ใจ')}\n\n"
        f"📖 อ้างอิง: {script.get('sutta_ref', '')}{disc}\n"
        f"🎬 โหมด: {ACTIVE_RENDER_MODE} | 🎨 {VISUAL_STYLE}\n\n"
        f"{script.get('hashtags', '#ธรรมใกล้ใจ')}"
    )
    write_gh_env_multiline("DHARMA_MP4", str(final_mp4))
    write_gh_env_multiline("DHARMA_CAPTION", caption)
    print(f"✅ Done Dharma V5.1: {final_mp4} ({final_mp4.stat().st_size / 1048576:.1f} MB | {total_dur:.1f}s)", flush=True)



# === [V8.9.7 DHARMA_SYNC START] ===
import sys as _v897_sys
from pathlib import Path as _v897_Path
if str(_v897_Path(__file__).resolve().parent) not in _v897_sys.path:
    _v897_sys.path.insert(0, str(_v897_Path(__file__).resolve().parent))
from thai_tts_normalizer import normalize_for_tts as _v897_norm_tts
from v896_free_router import parallel_race_text as _v897_parallel_race, pick_local_bgm as _v897_pick_local_bgm

_v897_orig_call_llm_for_script = call_llm_for_script
def call_llm_for_script(*args, **kwargs):
    import inspect as _insp, json as _json
    try:
        _ba = _insp.signature(_v897_orig_call_llm_for_script).bind_partial(*args, **kwargs)
        _ba.apply_defaults()
        _am = _ba.arguments
        _pr = next((_am[k] for k in _am if any(w in k.lower() for w in ("prompt", "text", "msg", "user"))), "")
        _sys_i = next((_am[k] for k in _am if "system" in k.lower()), "")
        _temp = next((_am[k] for k in _am if "temp" in k.lower()), 0.7)
        if isinstance(_pr, str) and len(_pr.strip()) >= 20:
            _raw, _ = _v897_parallel_race(_pr, expect_json=True, temperature=float(_temp or 0.7), system_instruction=str(_sys_i or ""), tag="Dharma")
            if _raw:
                _parsed = _v92g_ensure_script_dict(_raw)
                if isinstance(_parsed, dict) and isinstance(_parsed.get("scenes"), list) and _parsed["scenes"]:
                    return _enforce_visual_style_prompts(_parsed)
    except Exception as _le:
        print(f"⚠️ [V8.9.7 Dharma LLM fallback] {str(_le)[:90]}", flush=True)
    return _v897_orig_call_llm_for_script(*args, **kwargs)


def _v897_dharma_est_f0(audio_path: str) -> float:
    import array, subprocess
    try:
        pr = subprocess.run(["ffmpeg", "-v", "error", "-i", str(audio_path), "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True, timeout=20)
        if pr.returncode != 0 or len(pr.stdout) < 4000:
            return 0.0
        pcm = array.array("h")
        pcm.frombytes(pr.stdout)
        import numpy as _np
        arr = _np.asarray(pcm, dtype=_np.float32) / 32768.0
        rms_all = float(_np.sqrt(_np.mean(arr * arr)) + 1e-9)
        f0s = []
        for st in range(0, len(arr) - 320, 160):
            fr = arr[st : st + 320]
            if float(_np.sqrt(_np.mean(fr * fr))) < rms_all * 0.35:
                continue
            fr = fr - _np.mean(fr)
            c = _np.correlate(fr, fr, mode="full")[319:]
            if c[0] <= 1e-9:
                continue
            c = c / c[0]
            seg = c[25:115]
            pk = int(_np.argmax(seg))
            if float(seg[pk]) >= 0.45:
                f0s.append(8000.0 / (25 + pk))
        return float(_np.median(f0s)) if f0s else 0.0
    except Exception:
        return 0.0


def _v897_dharma_postprocess_tts(audio_path, spoken_text: str, voice_hint: str = "") -> None:
    import subprocess as _sp, sys as _sys
    p = _v897_Path(str(audio_path)) if audio_path else None
    if not p or not p.exists() or p.stat().st_size < 1500:
        return
    vh = str(voice_hint or "").lower()
    is_explicit_female_or_child = any(k in vh for k in ("female", "หญิง", "aoede", "kore", "leda", "zephyr", "premwadee", "achara", "nen", "เณร", "friend"))
    is_explicit_male = (not is_explicit_female_or_child) and any(k in vh for k in ("male", "ชาย", "fenrir", "charon", "puck", "orus", "niwat", "ton", "dharma", "narrator", "ต้น", "ธรรม"))
    replaced = False
    if is_explicit_male and spoken_text.strip():
        f0 = _v897_dharma_est_f0(str(p))
        if f0 > 162.0:
            print(f"🛡️ [V8.9.7 Dharma Male Guard] เสียงหญิงหลุดใน {p.name} (F0={f0:.1f}Hz) -> สลับ NiwatNeural (+6%)!", flush=True)
            tmp_e = p.with_name(p.stem + "_v897_niwat.mp3")
            try:
                clean_s = spoken_text.replace("[pause]", " , ").strip()
                rr = _sp.run([_sys.executable, "-m", "edge_tts", "--voice", "th-TH-NiwatNeural", "--rate=+6%", "--pitch=-2Hz", "--text", clean_s, "--write-media", str(tmp_e)], capture_output=True, text=True, timeout=45)
                if rr.returncode == 0 and tmp_e.exists() and tmp_e.stat().st_size > 1500:
                    tmp_e.replace(p)
                    replaced = True
            except Exception:
                pass
            finally:
                if tmp_e.exists():
                    try:
                        tmp_e.unlink()
                    except Exception:
                        pass

    tmp_p = p.with_name(p.stem + "_v897_trim" + p.suffix)
    codec = "pcm_s16le" if p.suffix.lower() == ".wav" else "libmp3lame"
    af = "silenceremove=start_periods=1:start_silence=0.04:start_threshold=-46dB,areverse,silenceremove=start_periods=1:start_silence=0.12:start_threshold=-46dB,areverse"
    if not replaced:
        af += ",atempo=1.04"
    af += ",apad=pad_dur=0.24"
    try:
        ff = _sp.run(["ffmpeg", "-y", "-v", "error", "-i", str(p), "-af", af, "-c:a", codec, str(tmp_p)], capture_output=True, text=True, timeout=30)
        if ff.returncode == 0 and tmp_p.exists() and tmp_p.stat().st_size > 1500:
            tmp_p.replace(p)
    except Exception:
        pass
    finally:
        if tmp_p.exists():
            try:
                tmp_p.unlink()
            except Exception:
                pass


_v897_orig__edge_save_wave = _edge_save_wave
async def _edge_save_wave(*args, **kwargs):
    import inspect as _insp
    _sig = _insp.signature(_v897_orig__edge_save_wave)
    _ba = _sig.bind_partial(*args, **kwargs)
    _ba.apply_defaults()
    _tx_key = next((k for k in _ba.arguments if any(w in k.lower() for w in ("text", "narr", "script", "line"))), None)
    _orig_tx = ""
    if _tx_key and isinstance(_ba.arguments[_tx_key], str):
        _orig_tx = _ba.arguments[_tx_key]
        _ba.arguments[_tx_key] = _v897_norm_tts(_orig_tx, mode="DHARMA")
    _res = await _v897_orig__edge_save_wave(*_ba.args, **_ba.kwargs)
    try:
        _ap = next((_ba.arguments[k] for k in _ba.arguments if any(w in k.lower() for w in ("out", "path", "mp3", "wav", "file", "dest"))), None)
        _vh = " ".join(str(_ba.arguments[k]) for k in _ba.arguments if any(w in k.lower() for w in ("voice", "speaker", "gender", "preset")))
        if not _ap and isinstance(_res, (str, _v897_Path)):
            _ap = _res
        _v897_dharma_postprocess_tts(_ap, _ba.arguments.get(_tx_key, _orig_tx) if _tx_key else "", _vh)
    except Exception as _te:
        print(f"⚠️ [V8.9.7 Dharma TTS post] {str(_te)[:90]}", flush=True)
    return _res


_v897_orig_synthesize_soft_dharma_bgm = synthesize_soft_dharma_bgm
def synthesize_soft_dharma_bgm(*args, **kwargs):
    import inspect as _insp
    try:
        _ba = _insp.signature(_v897_orig_synthesize_soft_dharma_bgm).bind_partial(*args, **kwargs)
        _ba.apply_defaults()
        _am = _ba.arguments
        _ap = next((_am[k] for k in _am if any(w in k.lower() for w in ("out", "path", "file", "dest", "wav", "mp3"))), None)
        _dur = next((_am[k] for k in _am if any(w in k.lower() for w in ("dur", "sec", "len"))), 60.0)
        if _ap and _v897_pick_local_bgm(_ap, float(_dur or 60.0), category="dharma"):
            return str(_ap)
    except Exception as _be:
        print(f"⚠️ [V8.9.7 Dharma BGM fallback] {str(_be)[:90]}", flush=True)
    return _v897_orig_synthesize_soft_dharma_bgm(*args, **kwargs)


_v897_gemtts__tts_gemini_single_chunk = _tts_gemini_single_chunk
def _tts_gemini_single_chunk(*args, **kwargs):
    import inspect as _insp
    _ba = _insp.signature(_v897_gemtts__tts_gemini_single_chunk).bind_partial(*args, **kwargs)
    _ba.apply_defaults()
    _tk = next((k for k in _ba.arguments if any(w in k.lower() for w in ("text", "narr", "script", "line"))), None)
    _orig_t = ""
    if _tk and isinstance(_ba.arguments[_tk], str):
        _orig_t = _ba.arguments[_tk]
        _ba.arguments[_tk] = _v897_norm_tts(_orig_t, mode="DHARMA")
    _res = _v897_gemtts__tts_gemini_single_chunk(*_ba.args, **_ba.kwargs)
    try:
        _ap = next((_ba.arguments[k] for k in _ba.arguments if any(w in k.lower() for w in ("out", "path", "mp3", "wav", "file", "dest"))), None)
        _vh = " ".join(str(_ba.arguments[k]) for k in _ba.arguments if any(w in k.lower() for w in ("voice", "speaker", "gender", "preset", "cfg")))
        if not _ap and isinstance(_res, (str, _v897_Path)):
            _ap = _res
        _v897_dharma_postprocess_tts(_ap, _ba.arguments.get(_tk, _orig_t) if _tk else "", _vh)
    except Exception as _ge:
        print(f"⚠️ [V8.9.7b Dharma GeminiTTS post] {str(_ge)[:90]}", flush=True)
    return _res
# === [V8.9.7 DHARMA_SYNC END] ===



# === [V9.0 DHARMA_PURE_THAI_AND_HYBRID START] ===

def _v90_dharma_pure_thai_guard(text: str, keep_pause_tag: bool = True) -> str:
    import re as _re
    if not text:
        return ""
    s = str(text).strip()
    if ":" in s:
        head, tail = s.split(":", 1)
        if len(_re.findall(r"[A-Za-z]", head)) >= 8 and len(_re.findall(r"[\u0E00-\u0E7F]", head)) <= 2 and len(_re.findall(r"[\u0E00-\u0E7F]", tail)) >= 4:
            s = tail.strip()
    if keep_pause_tag:
        s = _re.sub(r"\[pause\]", " §§§ ", s, flags=_re.IGNORECASE)
    s = _re.sub(r"[\(\[\*][A-Za-z0-9\s,.;:'\"\-_/!]+[\)\]\*]", " ", s)
    try:
        import sys as _sys
        from pathlib import Path as _Path
        _sc_dir = str(_Path(__file__).resolve().parent)
        if _sc_dir not in _sys.path:
            _sys.path.insert(0, _sc_dir)
        from thai_tts_normalizer import normalize_for_tts as _norm_tts
        s = _norm_tts(s, mode="DHARMA")
    except Exception:
        pass
    s = _re.sub(r"[A-Za-z]{2,}", " ", s)
    if keep_pause_tag:
        s = s.replace("§§§", "[pause]")
    return _re.sub(r"\s{2,}", " ", s).strip(" :;-")


def _v90_dharma_probe_dur(audio_path: str) -> float:
    import subprocess as _sp
    try:
        r = _sp.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(audio_path)], capture_output=True, text=True, timeout=15)
        return float(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else 0.0
    except Exception:
        return 0.0


_v90_orig_norm_tts = _v897_norm_tts
def _v897_norm_tts(text: str, mode: str = "DHARMA") -> str:
    cleaned = _v90_dharma_pure_thai_guard(text, keep_pause_tag=True)
    return _v90_orig_norm_tts(cleaned, mode=mode)

_v90_orig_dharma_post = _v897_dharma_postprocess_tts
def _v897_dharma_postprocess_tts(audio_path, spoken_text: str, voice_hint: str = "") -> None:
    import subprocess as _sp, sys as _sys
    from pathlib import Path as _Path
    p = _Path(str(audio_path)) if audio_path else None
    if p and p.exists() and p.stat().st_size > 1500 and spoken_text:
        clean_th = _v90_dharma_pure_thai_guard(spoken_text, keep_pause_tag=False)
        dur = _v90_dharma_probe_dur(str(p))
        max_allowed = min(19.0, max(13.0, len(clean_th) / 4.2))
        if dur > max_allowed:
            print(f"🚨 [V9.0 Dharma Over-Length Guard] เสียง {p.name} ยาวผิดปกติ ({dur:.1f}s > {max_allowed:.1f}s) -> เจนใหม่สะอาดด้วย Edge TTS!", flush=True)
            vh = str(voice_hint or "").lower()
            is_fem = any(k in vh for k in ("female", "หญิง", "aoede", "kore", "premwadee", "achara", "friend"))
            voice_id = "th-TH-PremwadeeNeural" if is_fem else "th-TH-NiwatNeural"
            tmp_fix = p.with_name(p.stem + "_v90_fix.mp3")
            try:
                rr = _sp.run([_sys.executable, "-m", "edge_tts", "--voice", voice_id, "--rate=+6%", "--text", clean_th, "--write-media", str(tmp_fix)], capture_output=True, text=True, timeout=45)
                if rr.returncode == 0 and tmp_fix.exists() and tmp_fix.stat().st_size > 1500:
                    tmp_fix.replace(p)
            except Exception:
                pass
            finally:
                if tmp_fix.exists():
                    try:
                        tmp_fix.unlink()
                    except Exception:
                        pass
    return _v90_orig_dharma_post(audio_path, spoken_text, voice_hint)

import functools as _v90_ft
_v90_orig_img_generate_hybrid_scene_image = generate_hybrid_scene_image
@_v90_ft.wraps(_v90_orig_img_generate_hybrid_scene_image)
def generate_hybrid_scene_image(*args, **kwargs):
    import inspect as _insp, os as _os, sys as _sys
    from pathlib import Path as _Path
    try:
        if str(_Path(__file__).resolve().parent) not in _sys.path:
            _sys.path.insert(0, str(_Path(__file__).resolve().parent))
        from nano_banana_hybrid import try_generate_hybrid_image as _v90_try_nb
        _ba = _insp.signature(_v90_orig_img_generate_hybrid_scene_image).bind_partial(*args, **kwargs)
        _ba.apply_defaults()
        _am = _ba.arguments
        _pr = next((_am[k] for k in _am if any(w in k.lower() for w in ("prompt", "desc"))), "")
        _ap = next((_am[k] for k in _am if any(w in k.lower() for w in ("out", "path", "img", "file", "dest", "png", "jpg"))), None)
        _ar = next((_am[k] for k in _am if any(w in k.lower() for w in ("aspect", "ratio"))), _os.environ.get("ASPECT_RATIO", "9:16"))
        _cat = next((_am[k] for k in _am if any(w in k.lower() for w in ("cat", "shot_type", "kind"))), "")
        _nar = next((_am[k] for k in _am if any(w in k.lower() for w in ("narr", "caption", "spoken"))), "")
        for _v in _am.values():
            if isinstance(_v, dict):
                _cat = _cat or _v.get("shot_category", "")
                _nar = _nar or _v.get("narration", "") or _v.get("text", "")
        if _pr and _ap and _v90_try_nb(str(_pr), _ap, studio="dharma", narration=str(_nar or ""), shot_category=str(_cat or ""), aspect_ratio=str(_ar or "9:16")):
            if _Path(str(_ap)).exists():
                return fit_cover_9_16(Image.open(str(_ap)))
    except Exception as _nbe:
        print(f"⚠️ [V9.0 Nano Banana hook fallback -> FLUX] {str(_nbe)[:90]}", flush=True)
    return _v90_orig_img_generate_hybrid_scene_image(*args, **kwargs)
# === [V9.0 DHARMA_PURE_THAI_AND_HYBRID END] ===






# === [V9.0.3 DHARMA_NSFW_GUARD START] ===
def _v903_dharma_sanitize_prompt(prompt: str, strict: bool = False) -> str:
    import re as _re
    s = str(prompt or "")
    reps = {
        r"\bblood\w*\b": "warm sunset glow",
        r"\bkill\w*\b|\bmurder\w*\b|\bdead\b|\bdeath\b|\bcorpse\w*\b": "fading shadow",
        r"\bnaked\b|\bnude\b|\bbare\b|\bexposed\b|\bskin\b|\bchest\b": "modest linen clothing",
        r"\bviolent\w*\b|\bbrutal\w*\b|\bsuffering\b|\btortur\w*\b": "quiet emotional contemplation",
    }
    for _pat, _rep in reps.items():
        s = _re.sub(_pat, _rep, s, flags=_re.IGNORECASE)
    if strict:
        s = "Peaceful cinematic Thai temple courtyard in soft golden morning light, warm atmospheric photography, 35mm film grain, vertical 9:16, safe for all ages, no text"
    return _re.sub(r"\s{2,}", " ", s).strip()

if "generate_hybrid_scene_image" in globals():
    import functools as _v903_ft
    _v903_orig_dh_img = generate_hybrid_scene_image
    @_v903_ft.wraps(_v903_orig_dh_img)
    def generate_hybrid_scene_image(*args, **kwargs):
        import inspect as _insp
        _ba = _insp.signature(_v903_orig_dh_img).bind_partial(*args, **kwargs)
        _ba.apply_defaults()
        _pk = next((k for k in _ba.arguments if any(w in k.lower() for w in ("prompt", "desc"))), None)
        if _pk and isinstance(_ba.arguments[_pk], str):
            _ba.arguments[_pk] = _v903_dharma_sanitize_prompt(_ba.arguments[_pk], strict=False)
        _res = _v903_orig_dh_img(*_ba.args, **_ba.kwargs)
        if not _res and _pk and isinstance(_ba.arguments[_pk], str):
            _ba.arguments[_pk] = _v903_dharma_sanitize_prompt(_ba.arguments[_pk], strict=True)
            _res = _v903_orig_dh_img(*_ba.args, **_ba.kwargs)
        return _res
# === [V9.0.3 DHARMA_NSFW_GUARD END] ===

if __name__ == "__main__":
    main()
