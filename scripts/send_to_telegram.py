import json
import os
import re
import subprocess
import time
from pathlib import Path

import requests

EP_NUMBER = str(os.getenv("EP_NUMBER", "") or "").strip()
ASPECT_RATIO = str(os.getenv("ASPECT_RATIO", "9:16") or "9:16").strip()
VOICE_TONE = str(os.getenv("VOICE_TONE", "") or "").strip()
TELEGRAM_TARGET = str(os.getenv("TELEGRAM_TARGET", "AUTO") or "AUTO").strip()
CUSTOM_CAPTION = str(os.getenv("CUSTOM_CAPTION", "") or "").strip()
VIDEO_FILE_HINT = str(os.getenv("VIDEO_FILE", "") or "").strip()

ANIME_BOT_TOKEN = str(os.getenv("ANIME_BOT_TOKEN", "") or "").strip()
ANIME_CHAT_ID = str(os.getenv("ANIME_CHAT_ID", "") or "").strip()
YOUTUBE_BOT_TOKEN = str(os.getenv("YOUTUBE_BOT_TOKEN", "") or "").strip()
YOUTUBE_CHAT_ID = str(os.getenv("YOUTUBE_CHAT_ID", "") or "").strip()
PHYSICS_BOT_TOKEN = str(os.getenv("PHYSICS_BOT_TOKEN", "") or "").strip()
PHYSICS_CHAT_ID = str(os.getenv("PHYSICS_CHAT_ID", "") or "").strip()

DHARMA_KEYWORDS = (
    "พระพุทธ", "พระสูตร", "พระไตรปิฎก", "ธรรมะ", "พระสงฆ์",
    "พระราหุล", "อชาตศัตรู", "กุศล", "อกุศล", "มิจฉา", "สามัญผล",
    "นิพพาน", "สมาธิ", "ปัญญา", "สติ", "ศีล", "กรรม", "โอวาทปาติโมกข์",
    "มาฆบูชา", "วิสาขบูชา", "อาสาฬหบูชา", "จาตุรงคสันนิบาต", "ชาดก", "อัมพลัฏฐิกา",
)


def find_latest_mp4():
    if VIDEO_FILE_HINT:
        p = Path(VIDEO_FILE_HINT)
        if p.exists() and p.stat().st_size > 20_000:
            return p
    now = time.time()
    cands = []
    for p in Path(".").rglob("*.mp4"):
        if any(part in p.parts for part in (".git", "node_modules", "_v292_tmp", "_phys_tmp")):
            continue
        if p.name.endswith("_tgcomp.mp4") or p.name.endswith("_v292mix.mp4"):
            continue
        try:
            st = p.stat()
            if st.st_size > 40_000 and (now - st.st_mtime) < 3600:
                cands.append((st.st_mtime, p))
        except Exception:
            pass
    if not cands:
        return None
    cands.sort(key=lambda x: x[0], reverse=True)
    return cands[0][1]


def ffprobe_duration(p: Path) -> float:
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(p)],
            capture_output=True, text=True, timeout=20,
        )
        return max(1.0, float(r.stdout.strip()))
    except Exception:
        return 60.0



def ffprobe_video_meta(p: Path):
    w, h, dur = 0, 0, 0
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", str(p)],
            capture_output=True, text=True, timeout=20,
        )
        parts = r.stdout.strip().split("x")
        if len(parts) == 2:
            w, h = int(parts[0]), int(parts[1])
    except Exception:
        pass
    dur = int(round(ffprobe_duration(p)))
    return w, h, dur


def compress_if_over_limit(mp4_path: Path, max_mb: float = 48.5) -> Path:
    size_mb = mp4_path.stat().st_size / (1024 * 1024)
    if size_mb <= max_mb:
        return mp4_path
    print(f"📦 ไฟล์ใหญ่ {size_mb:.1f} MB (เกินลิมิต Telegram 50 MB) -> บีบอัดอัตโนมัติ...", flush=True)
    dur = ffprobe_duration(mp4_path)
    target_total_kbps = int((44.0 * 8192.0) / dur)
    audio_kbps = 128
    video_kbps = max(450, target_total_kbps - audio_kbps)
    comp_path = mp4_path.with_name(mp4_path.stem + "_tgcomp.mp4")
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-i", str(mp4_path),
        "-c:v", "libx264", "-preset", "fast",
        "-b:v", f"{video_kbps}k", "-maxrate", f"{int(video_kbps * 1.15)}k", "-bufsize", f"{video_kbps * 2}k",
        "-c:a", "aac", "-b:a", f"{audio_kbps}k",
        "-movflags", "+faststart",
        str(comp_path),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
    if r.returncode == 0 and comp_path.exists() and comp_path.stat().st_size > 40_000:
        new_mb = comp_path.stat().st_size / (1024 * 1024)
        print(f"✅ บีบอัดสำเร็จ: {size_mb:.1f} MB -> {new_mb:.1f} MB", flush=True)
        return comp_path
    return mp4_path


def detect_is_dharma() -> bool:
    ep_up = EP_NUMBER.upper()
    if ep_up.startswith("CLIP"):
        return True
    plan_file = Path("v292_audio_plan.json")
    text_blob = EP_NUMBER + "\n"
    if plan_file.exists():
        try:
            plan = json.loads(plan_file.read_text(encoding="utf-8"))
            if str(plan.get("theme", "")).upper() == "DHARMA_GOLD":
                return True
            text_blob += str(plan.get("sample_text", "")) + "\n"
        except Exception:
            pass
    now = time.time()
    for hp in Path(".").rglob("*.html"):
        if any(part in hp.parts for part in (".git", "node_modules", "_v292_tmp", "_phys_tmp")):
            continue
        try:
            if (now - hp.stat().st_mtime) < 3600:
                text_blob += hp.read_text(encoding="utf-8", errors="ignore")[:6000]
        except Exception:
            pass
    hits = sum(1 for kw in DHARMA_KEYWORDS if kw in text_blob)
    return hits >= 2


def resolve_destination():
    tgt = TELEGRAM_TARGET.upper()
    if tgt.startswith("PHYSICS"):
        route = "PHYSICS"
    elif tgt.startswith("YOUTUBE_DHARMA"):
        route = "YOUTUBE_DHARMA"
    elif tgt.startswith("ANIME"):
        route = "ANIME"
    else:
        route = "YOUTUBE_DHARMA" if detect_is_dharma() else "ANIME"

    if route == "PHYSICS":
        if PHYSICS_BOT_TOKEN and PHYSICS_CHAT_ID:
            return PHYSICS_BOT_TOKEN, PHYSICS_CHAT_ID, "เกมฟิสิกส์ (Physics Series)"
        print("⚠️ ยังไม่ได้ใส่ Secret TG_PHYSICS_BOT_TOKEN หรือ TG_PHYSICS_CHAT_ID -> ส่งสำรองเข้ากลุ่ม Animerender แทน", flush=True)

    if route == "YOUTUBE_DHARMA":
        if YOUTUBE_BOT_TOKEN and YOUTUBE_CHAT_ID:
            return YOUTUBE_BOT_TOKEN, YOUTUBE_CHAT_ID, "ซีรีย์ยาวลงยูทูป (พระพุทธเจ้า/ธรรมะ)"
        print("⚠️ ยังไม่ได้ใส่ Secret TG_YOUTUBE_BOT_TOKEN หรือ TG_YOUTUBE_CHAT_ID -> ส่งสำรองเข้ากลุ่ม Animerender แทน", flush=True)

    assert ANIME_BOT_TOKEN and ANIME_CHAT_ID, "❌ ไม่พบ Telegram Bot Token หรือ Chat ID สำหรับส่งวิดีโอ"
    return ANIME_BOT_TOKEN, ANIME_CHAT_ID, "Animerender (อนิเมะ/นิยาย)"


def main():
    mp4_path = find_latest_mp4()
    assert mp4_path is not None, "❌ ไม่พบไฟล์ MP4 ล่าสุดสำหรับส่งเข้า Telegram"

    send_path = compress_if_over_limit(mp4_path)
    bot_token, chat_id, group_label = resolve_destination()

    if CUSTOM_CAPTION:
        caption = CUSTOM_CAPTION
    else:
        short_tone = VOICE_TONE.split("(")[0].strip() if VOICE_TONE else "DEFAULT"
        ep_show = EP_NUMBER or mp4_path.stem
        caption = f"🎬 เรนเดอร์ {ep_show} ({ASPECT_RATIO} | {short_tone}) เสร็จแล้ว!\n📂 กลุ่ม: {group_label}"

    tg_host = ".".join(["api", "telegram", "org"])
    url = "https" + "://" + tg_host + f"/bot{bot_token}/sendVideo"
    print(f"📤 กำลังส่ง {send_path.name} ({send_path.stat().st_size / (1024*1024):.1f} MB) -> {group_label}...", flush=True)

    vw, vh, vdur = ffprobe_video_meta(send_path)
    print(f"📐 Video meta: {vw}x{vh} | {vdur}s", flush=True)
    try:
        with open(send_path, "rb") as vf:
            resp = requests.post(
                url,
                data={
                    "chat_id": chat_id,
                    "caption": caption,
                    "supports_streaming": "true",
                    **({"width": str(vw), "height": str(vh)} if vw > 0 and vh > 0 else {}),
                    **({"duration": str(vdur)} if vdur > 0 else {}),
                },
                files={"video": (mp4_path.name, vf, "video/mp4")},
                timeout=180,
            )
        if resp.status_code == 200 and resp.json().get("ok"):
            print(f"✅ ส่งวิดีโอเข้ากลุ่ม [{group_label}] สำเร็จ!", flush=True)
        else:
            safe_txt = re.sub(r"bot[0-9A-Za-z:_-]+", "bot***", resp.text[:300])
            raise RuntimeError(f"Telegram API error (HTTP {resp.status_code}): {safe_txt}")
    finally:
        if send_path != mp4_path:
            send_path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
