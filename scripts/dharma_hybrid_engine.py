import asyncio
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
# DHARMA HYBRID FACTORY V1.0 — "ธรรมใกล้ใจ"
#   Layer 1 (Free): 9:16 Stylized Backgrounds + Ken Burns Parallax
#   Layer 2 (Code): 2.5D Die-Cut Pop-Out Puppets (White Outline + Shadow)
#                   Slide Left/Right/Center + Audio-Reactive Mouth Flapping
#   Layer 3 (Paid): 1 Cinematic Hero Video Shot (fal.ai / Kie.ai)
#   Voice   (Paid): Botnoi Voice API / ElevenLabs API (+ Edge-TTS Demo fallback)
# ==============================================================================

W, H = 720, 1280
FPS = 30
SR = 24000

MODE = str(os.getenv("DHARMA_MODE", "PILOT_TON_GAMBLING") or "PILOT_TON_GAMBLING").strip().upper()
CUSTOM_TOPIC = str(os.getenv("CUSTOM_TOPIC", "") or "").strip()
TTS_ENGINE = str(os.getenv("TTS_ENGINE", "EDGE_DEMO") or "EDGE_DEMO").strip().upper()
VIDEO_ENGINE = str(os.getenv("VIDEO_ENGINE", "OFF_25D_ONLY") or "OFF_25D_ONLY").strip().upper()
IMAGE_ENGINE = str(os.getenv("IMAGE_ENGINE", "FREE_POLLINATIONS") or "FREE_POLLINATIONS").strip().upper()

# Dedicated Paid Secrets (แยกจากคีย์ฟรีเดิม 100%)
DHARMA_LLM_KEY = str(os.getenv("DHARMA_LLM_API_KEY", "") or "").strip()
BOTNOI_TOKEN = str(os.getenv("BOTNOI_TOKEN", "") or "").strip()
ELEVENLABS_KEY = str(os.getenv("ELEVENLABS_API_KEY", "") or "").strip()
FAL_KEY = str(os.getenv("FAL_KEY", "") or "").strip()
KIE_API_KEY = str(os.getenv("KIE_API_KEY", "") or "").strip()

# Speaker ID mapping (ปรับเปลี่ยน ID นักพากย์ได้ตามชอบ)
BOTNOI_SPEAKERS = {
    "friend": os.getenv("BOTNOI_VOICE_FRIEND", "1"),     # เพื่อนขี้สงสัย
    "ton": os.getenv("BOTNOI_VOICE_TON", "8"),           # ไอ่ต้นอวดรวย
    "narrator": os.getenv("BOTNOI_VOICE_NARRATOR", "2"), # ผู้เล่าเรื่องธรรมใกล้ใจ
}
ELEVENLABS_VOICES = {
    "friend": os.getenv("EL_VOICE_FRIEND", "TX3LPaxmHKxFdv7VOQHJ"),
    "ton": os.getenv("EL_VOICE_TON", "pNInz6obpgDQGcFmaJgB"),
    "narrator": os.getenv("EL_VOICE_NARRATOR", "EXAVITQu4vr4xnSDxMaL"),
}
EDGE_DEMO_VOICES = {
    "friend": "th-TH-PremwadeeNeural",
    "ton": "th-TH-NiwatNeural",
    "narrator": "th-TH-NiwatNeural",
}

CHAR_META = {
    "friend": {
        "label": "เพื่อนบ้าน",
        "accent": (56, 189, 248),
        "shirt": (37, 99, 235),
        "skin": (253, 217, 181),
        "hair": (30, 41, 59),
    },
    "ton": {
        "label": "ไอ่ต้น",
        "accent": (251, 191, 36),
        "shirt": (217, 119, 6),
        "skin": (245, 200, 160),
        "hair": (24, 24, 27),
    },
    "narrator": {
        "label": "ธรรมใกล้ใจ",
        "accent": (52, 211, 153),
        "shirt": (15, 118, 110),
        "skin": (252, 224, 196),
        "hair": (41, 37, 36),
    },
}

PILOT_TON_SCRIPT = {
    "episode_code": "PILOT-01",
    "title": "เฮ้ย! ไอ่ต้นถูกหวยมาเหรอวะ?",
    "sutta_ref": "สิงคาลกสูตร • ทีฆนิกาย ปาฏิกวรรค เล่ม 11 (DN 31)",
    "hashtags": "#ธรรมใกล้ใจ #สิงคาลกสูตร #อบายมุข6 #เตือนสติ #ธรรมะใกล้ตัว",
    "scenes": [
        {
            "id": 1,
            "type": "puppet_25d",
            "speaker": "friend",
            "side": "left",
            "mood": "shock",
            "text": "เฮ้ย! ไอ่ต้นมันถูกหวยมาเหรอวะ วันก่อนยังบ่นไม่มีตังค์ วันนี้ถอยรถใหม่ ใส่ทองเส้นเบ้อเร่อเลย!",
            "caption_pop": "ถูกหวย... หรืออะไรกันแน่?",
            "bg_prompt": "warm cozy Thai suburban village street afternoon golden hour, 2D anime illustration background, soft bokeh depth of field, no people, no text, 9:16 vertical",
        },
        {
            "id": 2,
            "type": "puppet_25d",
            "speaker": "ton",
            "side": "right",
            "mood": "smug",
            "text": "ระดับนี้ไม่พึ่งดวงหรอกเพื่อน กดมือถือไม่กี่นาทีเงินก็เด้งเข้าบัญชีแล้ว ใครจะมัวทำงานงกๆ ล่ะ!",
            "caption_pop": "อวดรวย... แต่เบื้องหลังคือ?",
            "bg_prompt": "modern Thai cafe wooden table with iced coffee and luxury car keys blurred background, warm sunset light, 2D illustration, no people, no text, 9:16 vertical",
        },
        {
            "id": 3,
            "type": "puppet_25d",
            "speaker": "narrator",
            "side": "center",
            "mood": "calm",
            "text": "หลายคนเห็นแค่เปลือกที่ดูรวยเร็ว แต่ความจริงเบื้องหลังเงินก้อนนั้น ไม่ใช่โชคลาภครับ แต่มันคือเงินหมุนจากการพนัน",
            "caption_pop": "เงินไว = กับดักที่แพงที่สุด",
            "bg_prompt": "dramatic dark moody navy room with glowing red falling graph lines and faint phone screen light, stylized 2D illustration, no people, no text, 9:16 vertical",
        },
        {
            "id": 4,
            "type": "hero_video",
            "speaker": "narrator",
            "side": "none",
            "mood": "sad",
            "text": "พอเสียหนักเข้า จากคนเคยอวดรวย ก็กลายเป็นคนนอนไม่หลับ เงินเก็บหายวับ หนี้ท่วมหัว ญาติพี่น้องเริ่มถอยห่าง",
            "caption_pop": "ตอนได้เงียบ... ตอนหมดตัวไม่เหลือใคร",
            "bg_prompt": "cinematic anime scene, stressed young Thai man sitting alone in dark bedroom at night, cold blue smartphone screen lighting his worried face, rain pouring on window, unpaid bills on desk, 9:16 vertical",
            "video_prompt": "Slow cinematic camera push-in on a stressed young Thai man sitting alone in a dark bedroom at night, cold blue smartphone light illuminating his worried face, heavy rain streaming down the window behind him, atmospheric moody anime cinematography, vertical 9:16",
        },
        {
            "id": 5,
            "type": "puppet_25d",
            "speaker": "narrator",
            "side": "left",
            "mood": "teach",
            "text": "พระพุทธเจ้าตรัสเตือนเรื่องโทษของการพนันไว้ในสิงคาลกสูตรชัดเจนเลยครับ ชนะก็ก่อเวร แพ้ก็เสียดาย ทรัพย์สินเสื่อมลง แถมพูดอะไรใครก็ไม่เชื่อถือ",
            "caption_pop": "โทษของการพนัน (สิงคาลกสูตร)",
            "bullet_card": [
                "1. ชนะย่อมก่อเวร • แพ้ย่อมเสียดาย",
                "2. ทรัพย์สินเสื่อมหายเห็นทันตา",
                "3. คำพูดขาดความน่าเชื่อถือ",
                "4. มิตรสหายและคนรอบข้างถอยห่าง",
            ],
            "bg_prompt": "peaceful warm minimalist wooden Thai temple study room with soft morning sunbeams and lotus shadow, calm cream and teal palette, 2D illustration background, no people, no text, 9:16 vertical",
        },
        {
            "id": 6,
            "type": "puppet_25d",
            "speaker": "narrator",
            "side": "center",
            "mood": "warm",
            "text": "เงินที่ได้มาง่ายเกินจริง มักแลกด้วยความสบายใจที่หายไปทั้งชีวิต วันนี้ถ้าเห็นใครอวดรวยแปลกๆ ลองตั้งสติดูให้ลึกนะครับ ฝากกดติดตามธรรมใกล้ใจไว้ด้วยนะ",
            "caption_pop": "เงินง่ายเกินจริง แลกด้วยความสบายใจทั้งชีวิต",
            "bg_prompt": "serene golden sunrise over misty northern Thailand mountains with soft glowing lotus silhouette, warm cream and gold watercolor illustration, no people, no text, 9:16 vertical",
        },
    ],
}


def write_gh_env_multiline(k: str, v: str):
    gh_env = os.getenv("GITHUB_ENV")
    if gh_env:
        with open(gh_env, "a", encoding="utf-8") as f:
            f.write(f"{k}<<__GH_EOF__\n{v}\n__GH_EOF__\n")


def composite_at(base: Image.Image, fg: Image.Image, x: int, y: int):
    """Safe RGBA compositing that supports negative/off-screen coordinates cleanly."""
    bw, bh = base.size
    fw, fh = fg.size
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(bw, x + fw), min(bh, y + fh)
    if x1 <= x0 or y1 <= y0:
        return
    crop_fg = fg.crop((x0 - x, y0 - y, x1 - x, y1 - y))
    base.alpha_composite(crop_fg, (x0, y0))


def find_thai_font(size: int):
    candidates = [
        "/usr/share/fonts/truetype/noto/NotoSansThai-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansThai-Regular.ttf",
        "/usr/share/fonts/truetype/tlwg/Garuda-Bold.ttf",
        "/usr/share/fonts/truetype/tlwg/Loma-Bold.ttf",
        "/usr/share/fonts/truetype/tlwg/Kinnari-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for p in candidates:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


# ------------------------------------------------------------------------------
# 1. PAID LLM SCRIPT GENERATOR (สำหรับโหมด AI_SCRIPT)
# ------------------------------------------------------------------------------
def generate_script_with_paid_llm(topic: str) -> dict:
    if not DHARMA_LLM_KEY:
        print("⚠️ ยังไม่ได้ใส่ DHARMA_LLM_API_KEY -> ใช้สคริปต์ Pilot แทน", flush=True)
        return PILOT_TON_SCRIPT

    prompt = f"""You are the head scriptwriter for the Thai Dharma channel "ธรรมใกล้ใจ".
Create a 6-scene vertical 9:16 short script (~45-55 sec) in relatable Thai storytelling style (ละครสั้นสะท้อนสังคม ภาษาเพื่อนคุย ไม่เทศน์).
Topic: {topic}
Rules:
- Scenes 1-2: Punchy hook dialogue between "friend" (side: left, mood: shock) and "ton" (side: right, mood: smug).
- Scene 3: "narrator" (side: center, mood: calm) reveals the hidden reality/root cause.
- Scene 4: type MUST be "hero_video" (cinematic emotional peak, speaker: "narrator", side: "none") with a rich English "video_prompt".
- Scene 5: "narrator" (side: left, mood: teach) explains the exact Buddhist teaching from Tipitaka with accurate "sutta_ref" and 3-4 concise Thai items in "bullet_card". Never apply monastic Vinaya rules as lay prohibitions.
- Scene 6: "narrator" (side: center, mood: warm) warm closing insight + gentle CTA to follow "ธรรมใกล้ใจ".
Return ONLY valid JSON:
{{
  "episode_code": "DH-AUTO",
  "title": "...",
  "sutta_ref": "ชื่อพระสูตร • เล่ม/รหัส",
  "hashtags": "#ธรรมใกล้ใจ ...",
  "scenes": [
    {{"id":1,"type":"puppet_25d","speaker":"friend","side":"left","mood":"shock","text":"...","caption_pop":"...","bg_prompt":"..."}},
    ...
  ]
}}"""

    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={DHARMA_LLM_KEY}"
    r = requests.post(
        url,
        json={
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.7, "responseMimeType": "application/json"},
        },
        timeout=45,
    )
    r.raise_for_status()
    raw = r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)
    return json.loads(raw)


# ------------------------------------------------------------------------------
# 2. PAID TTS ENGINE (Botnoi Voice / ElevenLabs) + Edge-TTS Demo Fallback
# ------------------------------------------------------------------------------
def convert_to_mono_wav(in_path: Path, out_wav: Path):
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(in_path), "-ac", "1", "-ar", str(SR), "-c:a", "pcm_s16le", str(out_wav)],
        check=True,
    )


def tts_botnoi(text: str, speaker_key: str, out_wav: Path):
    assert BOTNOI_TOKEN, "Missing BOTNOI_TOKEN"
    spk_id = BOTNOI_SPEAKERS.get(speaker_key, "2")
    url = "https://api-voice.botnoi.ai/openapi/v1/generate_audio"
    headers = {"Botnoi-Token": BOTNOI_TOKEN, "Content-Type": "application/json"}
    payload = {
        "text": text,
        "speaker": str(spk_id),
        "volume": 1,
        "speed": 1.05,
        "type_media": "mp3",
        "save_file": "true",
        "language": "th",
    }
    r = requests.post(url, headers=headers, json=payload, timeout=45)
    r.raise_for_status()
    data = r.json()
    audio_url = data.get("audio_url") or data.get("data", {}).get("audio_url")
    if not audio_url:
        raise RuntimeError(f"Botnoi returned no audio_url: {str(data)[:200]}")
    mp3_path = out_wav.with_suffix(".mp3")
    ar = requests.get(audio_url, timeout=45)
    ar.raise_for_status()
    mp3_path.write_bytes(ar.content)
    convert_to_mono_wav(mp3_path, out_wav)
    mp3_path.unlink(missing_ok=True)


def tts_elevenlabs(text: str, speaker_key: str, out_wav: Path):
    assert ELEVENLABS_KEY, "Missing ELEVENLABS_API_KEY"
    vid = ELEVENLABS_VOICES.get(speaker_key, ELEVENLABS_VOICES["narrator"])
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{vid}"
    headers = {"xi-api-key": ELEVENLABS_KEY, "Content-Type": "application/json", "Accept": "audio/mpeg"}
    payload = {
        "text": text,
        "model_id": os.getenv("ELEVENLABS_MODEL", "eleven_multilingual_v2"),
        "voice_settings": {"stability": 0.48, "similarity_boost": 0.78, "style": 0.35},
    }
    r = requests.post(url, headers=headers, json=payload, timeout=60)
    r.raise_for_status()
    mp3_path = out_wav.with_suffix(".mp3")
    mp3_path.write_bytes(r.content)
    convert_to_mono_wav(mp3_path, out_wav)
    mp3_path.unlink(missing_ok=True)


async def _edge_save(text: str, voice: str, rate: str, mp3_path: Path):
    import edge_tts
    comm = edge_tts.Communicate(text, voice, rate=rate)
    await comm.save(str(mp3_path))


def tts_edge_demo(text: str, speaker_key: str, out_wav: Path):
    voice = EDGE_DEMO_VOICES.get(speaker_key, "th-TH-NiwatNeural")
    rate = "+6%" if speaker_key in ("friend", "ton") else "+2%"
    mp3_path = out_wav.with_suffix(".mp3")
    asyncio.run(_edge_save(text, voice, rate, mp3_path))
    convert_to_mono_wav(mp3_path, out_wav)
    mp3_path.unlink(missing_ok=True)


def synthesize_scene_voice(text: str, speaker_key: str, out_wav: Path):
    try:
        if TTS_ENGINE == "BOTNOI" and BOTNOI_TOKEN:
            print(f"🎙️ [Botnoi Paid] {speaker_key}: {text[:32]}...", flush=True)
            tts_botnoi(text, speaker_key, out_wav)
            return
        if TTS_ENGINE == "ELEVENLABS" and ELEVENLABS_KEY:
            print(f"🎙️ [ElevenLabs Paid] {speaker_key}: {text[:32]}...", flush=True)
            tts_elevenlabs(text, speaker_key, out_wav)
            return
    except Exception as e:
        print(f"⚠️ Paid TTS ({TTS_ENGINE}) failed: {e} -> fallback Edge-TTS Demo", flush=True)
    print(f"🎙️ [Edge-TTS Demo] {speaker_key}: {text[:32]}...", flush=True)
    tts_edge_demo(text, speaker_key, out_wav)


def analyze_mouth_envelope(wav_path: Path):
    """วิเคราะห์คลื่นเสียงจริง -> คืนค่า (ความยาววินาที, ลิสต์สถานะปากต่อเฟรม 0=หุบ 1=มุบ 2=มิบ)"""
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

    peak = max(0.05, float(np.percentile(rms_list, 95))) if rms_list else 0.1
    states = []
    for fi, rms in enumerate(rms_list):
        norm = rms / peak
        if norm < 0.10:
            st = 0
        elif norm < 0.36:
            st = 1
        else:
            st = 2 if (fi // 2) % 2 == 0 else 1
        states.append(st)
    return dur, states


# ------------------------------------------------------------------------------
# 3. HYBRID VISUALS: FREE BG + 2.5D POP-OUT PUPPET + PAID HERO VIDEO
# ------------------------------------------------------------------------------
def generate_free_background(prompt: str, out_png: Path, seed: int) -> Image.Image:
    if IMAGE_ENGINE == "FREE_POLLINATIONS":
        try:
            q = requests.utils.quote(prompt)
            url = f"https://image.pollinations.ai/prompt/{q}?width=720&height=1280&nologo=true&seed={seed}&model=flux"
            r = requests.get(url, timeout=45)
            if r.status_code == 200 and len(r.content) > 15000:
                out_png.write_bytes(r.content)
                return Image.open(out_png).convert("RGBA").resize((W, H), Image.LANCZOS)
        except Exception as e:
            print(f"⚠️ Free BG fetch failed ({e}) -> using atmospheric gradient", flush=True)

    y = np.linspace(0, 1, H, dtype=np.float32)[:, None]
    x = np.linspace(-1, 1, W, dtype=np.float32)[None, :]
    palettes = [
        ((38, 30, 52), (242, 179, 120)),
        ((24, 34, 56), (92, 134, 178)),
        ((15, 20, 36), (55, 42, 74)),
        ((245, 238, 224), (195, 218, 210)),
    ]
    c0, c1 = palettes[seed % len(palettes)]
    r = np.clip(c0[0] * (1 - y) + c1[0] * y + 12 * np.exp(-x * x * 2), 0, 255)
    g = np.clip(c0[1] * (1 - y) + c1[1] * y + 10 * np.exp(-x * x * 2), 0, 255)
    b = np.clip(c0[2] * (1 - y) + c1[2] * y + 14 * np.exp(-x * x * 2), 0, 255)
    img = Image.fromarray(np.stack([r, g, b], axis=-1).astype(np.uint8), mode="RGB").convert("RGBA")
    img.save(out_png)
    return img


def generate_paid_hero_video(video_prompt: str, out_mp4: Path) -> bool:
    if VIDEO_ENGINE == "FAL_MINIMAX" and FAL_KEY:
        try:
            print("🎬 [Paid Video: fal.ai MiniMax] Generating Hero Shot...", flush=True)
            sub = requests.post(
                "https://queue.fal.run/fal-ai/minimax/video-01-live",
                headers={"Authorization": f"Key {FAL_KEY}", "Content-Type": "application/json"},
                json={"prompt": video_prompt, "prompt_optimizer": True},
                timeout=30,
            )
            sub.raise_for_status()
            req_id = sub.json()["request_id"]
            status_url = f"https://queue.fal.run/fal-ai/minimax/requests/{req_id}/status"
            res_url = f"https://queue.fal.run/fal-ai/minimax/requests/{req_id}"
            for _ in range(75):
                time.sleep(4)
                st = requests.get(status_url, headers={"Authorization": f"Key {FAL_KEY}"}, timeout=20).json()
                if st.get("status") == "COMPLETED":
                    fin = requests.get(res_url, headers={"Authorization": f"Key {FAL_KEY}"}, timeout=20).json()
                    v_url = fin.get("video", {}).get("url")
                    if v_url:
                        out_mp4.write_bytes(requests.get(v_url, timeout=90).content)
                        print("✅ Paid Hero Video downloaded from fal.ai!", flush=True)
                        return True
                    break
                if st.get("status") in ("FAILED", "CANCELLED"):
                    break
        except Exception as e:
            print(f"⚠️ fal.ai Hero Video failed: {e}", flush=True)

    elif VIDEO_ENGINE == "KIE_VEO_LITE" and KIE_API_KEY:
        try:
            print("🎬 [Paid Video: Kie.ai Veo] Generating Hero Shot...", flush=True)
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
                    st = requests.get(
                        f"https://api.kie.ai/api/v1/veo/record-info?taskId={task_id}",
                        headers={"Authorization": f"Bearer {KIE_API_KEY}"},
                        timeout=20,
                    ).json()
                    d = st.get("data", {})
                    if d.get("successFlag") == 1:
                        urls = d.get("response", {}).get("resultUrls", [])
                        if urls:
                            out_mp4.write_bytes(requests.get(urls[0], timeout=90).content)
                            print("✅ Paid Hero Video downloaded from Kie.ai!", flush=True)
                            return True
                        break
                    if d.get("successFlag") in (2, 3):
                        break
        except Exception as e:
            print(f"⚠️ Kie.ai Hero Video failed: {e}", flush=True)

    return False


def add_sticker_popout_effect(rgba_img: Image.Image, border_px: int = 10) -> Image.Image:
    """แปลง PNG โปร่งแสงเป็นสติกเกอร์นูน 2.5D (ขอบขาวคม + เงาตกกระทบ)"""
    pad = border_px + 24
    cw, ch = rgba_img.width + pad * 2, rgba_img.height + pad * 2
    canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    alpha = rgba_img.split()[3]

    shadow_alpha = alpha.filter(ImageFilter.GaussianBlur(radius=12))
    shadow = Image.new("RGBA", rgba_img.size, (10, 12, 24, 155))
    shadow.putalpha(shadow_alpha.point(lambda p: int(p * 0.65)))
    canvas.alpha_composite(shadow, (pad + 10, pad + 16))

    dilated = alpha.filter(ImageFilter.MaxFilter(size=border_px * 2 + 1))
    outline = Image.new("RGBA", rgba_img.size, (255, 255, 255, 248))
    outline.putalpha(dilated)
    canvas.alpha_composite(outline, (pad, pad))

    canvas.alpha_composite(rgba_img, (pad, pad))
    return canvas


def build_puppet_frame(speaker_key: str, mood: str, mouth_state: int) -> Image.Image:
    """ถ้ามีไฟล์ PNG ตัวละครประจำช่องใน assets/dharma_rigs/{speaker}_{0|1|2}.png จะดึงมาใช้ทันที"""
    custom_rig = Path(f"assets/dharma_rigs/{speaker_key}_{mouth_state}.png")
    if custom_rig.exists():
        raw = Image.open(custom_rig).convert("RGBA")
        raw.thumbnail((430, 560), Image.LANCZOS)
        return add_sticker_popout_effect(raw, border_px=9)

    meta = CHAR_META.get(speaker_key, CHAR_META["narrator"])
    cw, ch = 420, 520
    img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = cw // 2
    ink = (28, 25, 23, 255)

    # Torso & Shirt
    d.rounded_rectangle([cx - 120, 315, cx + 120, 505], radius=68, fill=(*meta["shirt"], 255), outline=ink, width=7)
    d.polygon([(cx - 38, 318), (cx, 372), (cx + 38, 318)], fill=(255, 255, 255, 235), outline=ink)

    # สร้อยทองเส้นโตสำหรับไอ่ต้นตอนอวดรวย
    if speaker_key == "ton" and mood == "smug":
        d.arc([cx - 64, 305, cx + 64, 415], start=10, end=170, fill=(250, 204, 21, 255), width=14)
        d.ellipse([cx - 14, 402, cx + 14, 430], fill=(250, 204, 21, 255), outline=ink, width=4)

    # Neck, Ears, Head, Hair
    d.rounded_rectangle([cx - 28, 268, cx + 28, 336], radius=14, fill=(*meta["skin"], 255), outline=ink, width=6)
    d.ellipse([cx - 122, 168, cx - 82, 222], fill=(*meta["skin"], 255), outline=ink, width=6)
    d.ellipse([cx + 82, 168, cx + 122, 222], fill=(*meta["skin"], 255), outline=ink, width=6)
    d.ellipse([cx - 102, 82, cx + 102, 294], fill=(*meta["skin"], 255), outline=ink, width=7)
    d.pieslice([cx - 106, 62, cx + 106, 222], start=175, end=365, fill=(*meta["hair"], 255), outline=ink, width=7)
    if speaker_key == "friend":
        d.polygon([(cx - 60, 82), (cx - 10, 42), (cx + 22, 84)], fill=(*meta["hair"], 255), outline=ink)
    elif speaker_key == "ton":
        d.polygon([(cx - 88, 96), (cx + 5, 36), (cx + 92, 92)], fill=(*meta["hair"], 255), outline=ink)

    d.ellipse([cx - 78, 204, cx - 44, 226], fill=(248, 113, 113, 95))
    d.ellipse([cx + 44, 204, cx + 78, 226], fill=(248, 113, 113, 95))

    # Eyes / Glasses / Sunglasses
    if speaker_key == "ton" and mood == "smug":
        d.rounded_rectangle([cx - 78, 152, cx - 10, 198], radius=12, fill=(15, 23, 42, 245), outline=(250, 204, 21, 255), width=5)
        d.rounded_rectangle([cx + 10, 152, cx + 78, 198], radius=12, fill=(15, 23, 42, 245), outline=(250, 204, 21, 255), width=5)
        d.line([(cx - 10, 170), (cx + 10, 170)], fill=(250, 204, 21, 255), width=5)
        d.line([(cx - 64, 162), (cx - 42, 186)], fill=(255, 255, 255, 160), width=4)
        d.line([(cx + 24, 162), (cx + 46, 186)], fill=(255, 255, 255, 160), width=4)
    else:
        for ex in (cx - 42, cx + 42):
            er = 17 if mood == "shock" else 13
            d.ellipse([ex - er, 160 - er, ex + er, 160 + er], fill=(255, 255, 255, 255), outline=ink, width=4)
            d.ellipse([ex - 7, 155, ex + 7, 169], fill=ink)
            d.ellipse([ex - 3, 156, ex + 2, 161], fill=(255, 255, 255, 255))
        if speaker_key == "narrator":
            d.ellipse([cx - 72, 134, cx - 12, 194], outline=(120, 53, 15, 235), width=5)
            d.ellipse([cx + 12, 134, cx + 72, 194], outline=(120, 53, 15, 235), width=5)
            d.line([(cx - 12, 164), (cx + 12, 164)], fill=(120, 53, 15, 235), width=5)

    # Eyebrows
    if mood == "shock":
        d.arc([cx - 64, 122, cx - 20, 146], start=190, end=350, fill=ink, width=6)
        d.arc([cx + 20, 122, cx + 64, 146], start=190, end=350, fill=ink, width=6)
    else:
        d.line([(cx - 62, 134), (cx - 22, 132)], fill=ink, width=6)
        d.line([(cx + 22, 132), (cx + 62, 134)], fill=ink, width=6)

    # ปากขยับมุบมิบ 3 เฟรม (0=หุบ, 1=มุบ, 2=มิบ)
    my = 236
    if mouth_state == 0:
        if mood == "smug":
            d.arc([cx - 24, my - 12, cx + 30, my + 12], start=10, end=160, fill=ink, width=6)
        else:
            d.arc([cx - 22, my - 10, cx + 22, my + 12], start=15, end=165, fill=ink, width=6)
    elif mouth_state == 1:
        d.ellipse([cx - 16, my - 10, cx + 16, my + 14], fill=(185, 28, 28, 255), outline=ink, width=5)
        d.ellipse([cx - 9, my + 2, cx + 9, my + 12], fill=(248, 113, 113, 255))
    else:
        d.rounded_rectangle([cx - 26, my - 12, cx + 26, my + 22], radius=14, fill=(153, 27, 27, 255), outline=ink, width=5)
        d.rectangle([cx - 20, my - 10, cx + 20, my - 2], fill=(255, 255, 255, 255))
        d.ellipse([cx - 14, my + 6, cx + 14, my + 20], fill=(248, 113, 113, 255))

    return add_sticker_popout_effect(img, border_px=10)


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


def draw_overlay_ui(frame: Image.Image, scene: dict, script: dict, frame_t: float, dur: float, fonts: dict):
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)

    # แบรนด์มุมซ้ายบน ("ธรรมใกล้ใจ")
    d.rounded_rectangle([26, 36, 224, 82], radius=22, fill=(15, 23, 42, 165), outline=(255, 255, 255, 90), width=2)
    d.text((125, 59), "ธรรมใกล้ใจ", fill=(254, 243, 199, 255), font=fonts["brand"], anchor="mm")

    # แถบ Hook ด้านบน
    pop = scene.get("caption_pop", "")
    if pop:
        alpha_in = min(1.0, frame_t / 0.25)
        y_off = int((1.0 - alpha_in) * -18)
        d.rounded_rectangle([34, 108 + y_off, W - 34, 184 + y_off], radius=20, fill=(15, 23, 42, 200), outline=(251, 191, 36, 220), width=3)
        d.text((W // 2, 146 + y_off), pop, fill=(255, 255, 255, 255), font=fonts["pop"], anchor="mm")

    # การ์ดหลักธรรม (ขึ้นทีละข้อตามจังหวะเสียง)
    bullets = scene.get("bullet_card") or []
    if bullets:
        card_top = 212
        card_h = 46 + len(bullets) * 58
        d.rounded_rectangle([38, card_top, W - 38, card_top + card_h], radius=22, fill=(251, 249, 245, 232), outline=(217, 119, 6, 210), width=3)
        for bi, btxt in enumerate(bullets):
            reveal_t = (bi / max(1, len(bullets))) * (dur * 0.65)
            if frame_t >= reveal_t:
                d.text((64, card_top + 38 + bi * 58), btxt, fill=(30, 41, 59, 255), font=fonts["bullet"], anchor="lm")

    # กล่องซับไตเติลภาษาไทยพร้อมป้ายชื่อคนพูด
    spk = CHAR_META.get(scene.get("speaker", "narrator"), CHAR_META["narrator"])
    lines = wrap_thai_text(scene["text"], fonts["sub"], W - 108, d)
    chunks = [lines[i:i + 2] for i in range(0, len(lines), 2)] or [[""]]
    c_idx = min(len(chunks) - 1, int((frame_t / max(0.1, dur)) * len(chunks)))
    vis_lines = chunks[c_idx]

    sub_h = 44 + len(vis_lines) * 44
    sub_y1 = H - 96
    sub_y0 = sub_y1 - sub_h
    d.rounded_rectangle([32, sub_y0, W - 32, sub_y1], radius=22, fill=(12, 16, 28, 210), outline=(*spk["accent"], 210), width=3)
    d.rounded_rectangle([50, sub_y0 - 20, 210, sub_y0 + 16], radius=14, fill=(*spk["accent"], 255))
    d.text((130, sub_y0 - 2), spk["label"], fill=(15, 23, 42, 255), font=fonts["tag"], anchor="mm")

    for li, ltxt in enumerate(vis_lines):
        d.text((W // 2, sub_y0 + 38 + li * 44), ltxt, fill=(255, 255, 255, 255), font=fonts["sub"], anchor="mm")

    # อ้างอิงพระไตรปิฎกท้ายจอ
    ref = script.get("sutta_ref", "")
    if ref:
        d.text((W // 2, H - 52), f"ที่มา: {ref}", fill=(226, 232, 240, 215), font=fonts["ref"], anchor="mm")

    return Image.alpha_composite(frame, ov)


def render_puppet_scene(scene: dict, script: dict, bg_img: Image.Image, wav_path: Path, out_mp4: Path, fonts: dict, puppet_cache: dict):
    dur, mouth_states = analyze_mouth_envelope(wav_path)
    total_frames = len(mouth_states)
    spk = scene.get("speaker", "narrator")
    mood = scene.get("mood", "calm")
    side = scene.get("side", "center")

    sprites = []
    for ms in (0, 1, 2):
        ck = (spk, mood, ms)
        if ck not in puppet_cache:
            puppet_cache[ck] = build_puppet_frame(spk, mood, ms)
        sprites.append(puppet_cache[ck])

    tmp_vid = out_mp4.with_name(out_mp4.stem + "_novoice.mp4")
    proc = subprocess.Popen(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
            "-i", "-", "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p",
            str(tmp_vid),
        ],
        stdin=subprocess.PIPE,
    )

    sp_w, sp_h = sprites[0].size
    if side == "left":
        target_x, start_x = -25, -sp_w
    elif side == "right":
        target_x, start_x = W - sp_w + 25, W + 40
    else:
        target_x, start_x = (W - sp_w) // 2, (W - sp_w) // 2

    base_y = H - sp_h - (155 if scene.get("bullet_card") else 175)

    for fi in range(total_frames):
        ft = fi / float(FPS)
        prog = fi / max(1, total_frames - 1)

        zoom = 1.0 + 0.07 * prog
        zw, zh = int(W * zoom), int(H * zoom)
        bg_z = bg_img.resize((zw, zh), Image.BILINEAR)
        frame = bg_z.crop(((zw - W) // 2, (zh - H) // 2, (zw - W) // 2 + W, (zh - H) // 2 + H)).copy()

        if side != "none":
            u = min(1.0, ft / 0.42)
            ease = 1.0 - (1.0 - u) ** 3
            px = int(start_x + (target_x - start_x) * ease)
            py_intro = int((1.0 - ease) * 90) if side == "center" else 0
            ms = mouth_states[fi]
            talk_bounce = -int(abs(math.sin(ft * 14.0)) * (10 if ms > 0 else 2))
            idle_sway = int(math.sin(ft * 3.0) * 6)
            composite_at(frame, sprites[ms], px + idle_sway, base_y + py_intro + talk_bounce)

        frame = draw_overlay_ui(frame, scene, script, ft, dur, fonts)
        proc.stdin.write(frame.convert("RGB").tobytes())

    proc.stdin.close()
    proc.wait()
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(tmp_vid), "-i", str(wav_path), "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", str(out_mp4)],
        check=True,
    )
    tmp_vid.unlink(missing_ok=True)


def render_hero_video_scene(scene: dict, script: dict, bg_img: Image.Image, wav_path: Path, out_mp4: Path, fonts: dict, work_dir: Path):
    dur, _ = analyze_mouth_envelope(wav_path)
    raw_hero = work_dir / f"hero_{scene['id']}.mp4"
    has_paid_vid = generate_paid_hero_video(scene.get("video_prompt", scene["bg_prompt"]), raw_hero)
    total_frames = int(math.ceil(dur * FPS))
    tmp_vid = out_mp4.with_name(out_mp4.stem + "_novoice.mp4")

    enc = subprocess.Popen(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
            "-i", "-", "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p",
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
            im = draw_overlay_ui(im, scene, script, fi / float(FPS), dur, fonts)
            enc.stdin.write(im.convert("RGB").tobytes())
        dec.stdout.close()
        dec.wait()
    else:
        drops = [[random.randint(0, W), random.randint(0, H), random.randint(24, 42)] for _ in range(55)]
        for fi in range(total_frames):
            prog = fi / max(1, total_frames - 1)
            zoom = 1.02 + 0.12 * prog
            zw, zh = int(W * zoom), int(H * zoom)
            bg_z = bg_img.resize((zw, zh), Image.BILINEAR)
            frame = bg_z.crop(((zw - W) // 2, (zh - H) // 2, (zw - W) // 2 + W, (zh - H) // 2 + H)).copy()
            rain_ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            rd = ImageDraw.Draw(rain_ov)
            for dp in drops:
                dp[1] = (dp[1] + 28) % H
                dp[0] = (dp[0] - 4) % W
                rd.line([(dp[0], dp[1]), (dp[0] - 5, dp[1] + dp[2])], fill=(186, 230, 253, 95), width=2)
            frame = Image.alpha_composite(frame, rain_ov)
            frame = draw_overlay_ui(frame, scene, script, fi / float(FPS), dur, fonts)
            enc.stdin.write(frame.convert("RGB").tobytes())

    enc.stdin.close()
    enc.wait()
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(tmp_vid), "-i", str(wav_path), "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", str(out_mp4)],
        check=True,
    )
    tmp_vid.unlink(missing_ok=True)


def synthesize_soft_dharma_bgm(dur_sec: float, out_wav: Path):
    n = int(SR * (dur_sec + 1.0))
    t = np.arange(n, dtype=np.float32) / SR
    pad = (
        0.35 * np.sin(2 * np.pi * 130.81 * t)
        + 0.25 * np.sin(2 * np.pi * 196.00 * t)
        + 0.20 * np.sin(2 * np.pi * 246.94 * t)
        + 0.15 * np.sin(2 * np.pi * 329.63 * t)
    ) * (0.65 + 0.35 * np.sin(2 * np.pi * 0.12 * t))
    notes = [523.25, 587.33, 659.25, 783.99, 880.00]
    chime = np.zeros(n, dtype=np.float32)
    for k, pos in enumerate(range(int(SR * 0.5), n - SR, int(SR * 2.4))):
        m = min(int(SR * 2.0), n - pos)
        tt = np.arange(m, dtype=np.float32) / SR
        chime[pos:pos + m] += np.sin(2 * np.pi * notes[k % len(notes)] * tt) * np.exp(-tt * 2.2) * 0.22
    sig = (pad * 0.22 + chime) * 0.16
    pcm = np.clip(sig * 32767.0, -32767, 32767).astype(np.int16)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())


def main():
    work_dir = Path("_dharma_work")
    work_dir.mkdir(exist_ok=True)

    script = generate_script_with_paid_llm(CUSTOM_TOPIC) if (MODE == "AI_SCRIPT" and CUSTOM_TOPIC) else PILOT_TON_SCRIPT
    print(f"🪷 Dharma Hybrid Factory | {script['title']} | TTS={TTS_ENGINE} | Video={VIDEO_ENGINE}", flush=True)

    fonts = {
        "brand": find_thai_font(22),
        "pop": find_thai_font(30),
        "bullet": find_thai_font(24),
        "sub": find_thai_font(28),
        "tag": find_thai_font(20),
        "ref": find_thai_font(19),
    }
    puppet_cache = {}
    scene_mp4s = []
    total_dur = 0.0

    for sc in script["scenes"]:
        sid = sc["id"]
        wav_path = work_dir / f"voice_{sid:02d}.wav"
        bg_path = work_dir / f"bg_{sid:02d}.png"
        sc_mp4 = work_dir / f"scene_{sid:02d}.mp4"

        synthesize_scene_voice(sc["text"], sc.get("speaker", "narrator"), wav_path)
        dur, _ = analyze_mouth_envelope(wav_path)
        total_dur += dur
        bg_img = generate_free_background(sc["bg_prompt"], bg_path, seed=100 + sid)

        if sc.get("type") == "hero_video":
            render_hero_video_scene(sc, script, bg_img, wav_path, sc_mp4, fonts, work_dir)
        else:
            render_puppet_scene(sc, script, bg_img, wav_path, sc_mp4, fonts, puppet_cache)
        scene_mp4s.append(sc_mp4)

    concat_txt = work_dir / "concat.txt"
    concat_txt.write_text("\n".join(f"file '{p.resolve()}'" for p in scene_mp4s), encoding="utf-8")
    merged_raw = work_dir / "merged_raw.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(merged_raw)],
        check=True,
    )

    bgm_wav = work_dir / "dharma_bgm.wav"
    synthesize_soft_dharma_bgm(total_dur, bgm_wav)
    final_mp4 = Path(f"dharma_{script.get('episode_code', 'pilot').lower()}.mp4")
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-i", str(merged_raw), "-i", str(bgm_wav),
            "-filter_complex", "[0:a]volume=1.18[v];[1:a]volume=0.20[b];[v][b]amix=inputs=2:duration=first:dropout_transition=2[aout]",
            "-map", "0:v", "-map", "[aout]",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            str(final_mp4),
        ],
        check=True,
    )

    caption = (
        f"🪷 {script['title']}\n\n"
        f"📖 อ้างอิง: {script.get('sutta_ref', '')}\n"
        f"🎙️ TTS: {TTS_ENGINE} | 🎬 Hero Video: {VIDEO_ENGINE}\n\n"
        f"{script.get('hashtags', '#ธรรมใกล้ใจ')}"
    )
    write_gh_env_multiline("DHARMA_MP4", str(final_mp4))
    write_gh_env_multiline("DHARMA_CAPTION", caption)
    print(f"✅ Done Dharma Hybrid Video: {final_mp4} ({final_mp4.stat().st_size / 1048576:.1f} MB | {total_dur:.1f}s)", flush=True)


if __name__ == "__main__":
    main()
