# -*- coding: utf-8 -*-
# Anime-Studio-Factory V10.2-B — Deliver Tripitaka MP4 to Drive & Dedicated Telegram (Exact 9:16 Metadata + Thumbnail)
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Optional, Tuple

import requests

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

from dharma_drive_sync import fetch_sheet_control_settings, upload_mp4_to_drive


def _ffprobe_video_meta(mp4_path: Path, meta: dict) -> Tuple[int, int, int]:
    w = int(meta.get("width") or 720)
    h = int(meta.get("height") or 1280)
    dur = int(round(float(meta.get("total_duration") or 0)))
    try:
        r = subprocess.run(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x",
                str(mp4_path),
            ],
            capture_output=True, text=True, timeout=20,
        )
        parts = r.stdout.strip().split("x")
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            w, h = int(parts[0]), int(parts[1])
    except Exception:
        pass
    try:
        r_d = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(mp4_path),
            ],
            capture_output=True, text=True, timeout=20,
        )
        if r_d.stdout.strip():
            dur = max(1, int(round(float(r_d.stdout.strip()))))
    except Exception:
        pass
    return w, h, max(1, dur)


def _make_tg_thumbnail(mp4_path: Path, w: int, h: int) -> Optional[Path]:
    thumb_path = mp4_path.with_name(mp4_path.stem + "_tgthumb.jpg")
    scale_expr = "scale=-2:320" if h >= w else "scale=320:-2"
    try:
        r = subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-ss", "1.0", "-i", str(mp4_path),
                "-vframes", "1", "-vf", scale_expr, "-q:v", "4",
                str(thumb_path),
            ],
            capture_output=True, text=True, timeout=25,
        )
        if r.returncode == 0 and thumb_path.exists() and 1000 < thumb_path.stat().st_size <= 195_000:
            return thumb_path
    except Exception:
        pass
    return None


def _compress_if_over_limit(mp4_path: Path, dur: int, max_mb: float = 48.5) -> Path:
    size_mb = mp4_path.stat().st_size / (1024 * 1024)
    if size_mb <= max_mb:
        return mp4_path
    print(f"📦 ไฟล์ใหญ่ {size_mb:.1f} MB (เกินลิมิต Telegram 50 MB) -> บีบอัดอัตโนมัติ...", flush=True)
    target_total_kbps = int((44.0 * 8192.0) / max(1, dur))
    audio_kbps = 128
    video_kbps = max(450, target_total_kbps - audio_kbps)
    comp_path = mp4_path.with_name(mp4_path.stem + "_tgcomp.mp4")
    r = subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-i", str(mp4_path),
            "-c:v", "libx264", "-preset", "fast",
            "-b:v", f"{video_kbps}k", "-maxrate", f"{int(video_kbps * 1.15)}k", "-bufsize", f"{video_kbps * 2}k",
            "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2,setsar=1",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", f"{audio_kbps}k",
            "-movflags", "+faststart",
            str(comp_path),
        ],
        capture_output=True, text=True, timeout=240,
    )
    if r.returncode == 0 and comp_path.exists() and comp_path.stat().st_size > 40_000:
        return comp_path
    return mp4_path


def _update_sheet_mp4_link(ep_code: str, title: str, drive_url: str) -> None:
    gas_url = os.environ.get("DHARMA_GAS_URL", "").strip()
    if not gas_url or not drive_url:
        return
    try:
        from datetime import datetime, timedelta, timezone
        ts = datetime.now(timezone(timedelta(hours=7))).strftime("%Y-%m-%d %H:%M +07")
        summary = f"{ts} | {title}\n🎬 MP4 Drive: {drive_url}"
        requests.post(
            gas_url,
            json={
                "action": "mark_done",
                "code": ep_code,
                "episode_code": ep_code,
                "title": title,
                "continuity_summary": summary,
            },
            timeout=25,
        )
        print(f"📝 อัปเดตลิงก์ MP4 Drive ลงคอลัมน์ Log ของตอน {ep_code} เรียบร้อย", flush=True)
    except Exception as ex:
        print(f"⚠️ อัปเดตลิงก์ Drive ลงชีตข้าม: {str(ex)[:80]}", flush=True)


def main() -> None:
    meta_p = REPO_ROOT / "_hf_project" / "meta.json"
    meta = json.loads(meta_p.read_text(encoding="utf-8")) if meta_p.exists() else {}
    ep_code = str(meta.get("episode_code") or meta.get("episode_id") or "TIPITAKA_EP").strip()
    title = str(meta.get("title") or ep_code).strip()
    sutta = str(meta.get("sutta_ref") or "").strip()
    principle = str(meta.get("dharma_principle") or "").strip()

    mp4_cand = Path(str(meta.get("final_mp4") or ""))
    if not mp4_cand.exists():
        cands = sorted(REPO_ROOT.glob("*.mp4"), key=lambda x: x.stat().st_mtime, reverse=True)
        mp4_cand = cands[0] if cands else (REPO_ROOT / "dharma_hf_out.mp4")

    assert mp4_cand.exists(), f"ไม่พบไฟล์ MP4 ที่เรนเดอร์แล้ว: {mp4_cand}"
    cfg = fetch_sheet_control_settings()

    drive_url = ""
    if str(cfg.get("upload_drive_mode", "MP4_AND_IMAGES")).upper() != "OFF":
        drive_url = upload_mp4_to_drive(ep_code, mp4_cand, story_mode="TRIPITAKA_SERIES")
        if drive_url:
            _update_sheet_mp4_link(ep_code, title, drive_url)

    tg_trip_tok = os.environ.get("TG_TRIPITAKA_BOT_TOKEN", "").strip()
    tg_trip_chat = os.environ.get("TG_TRIPITAKA_CHAT_ID", "").strip()
    if tg_trip_tok and tg_trip_chat:
        bot_tok, chat_id = tg_trip_tok, tg_trip_chat
        channel_lbl = "ช่องพระไตรปิฎกแยก (TG_TRIPITAKA)"
    else:
        bot_tok = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        channel_lbl = "ช่องหลัก (Fallback)"

    allow_tg = bool(cfg.get("send_telegram", True)) or bool(tg_trip_tok and tg_trip_chat)
    if not allow_tg:
        print("⏸️ ข้ามการส่ง Telegram (ถูกตั้งค่าปิดไว้ในชีต)", flush=True)
        return

    if not (bot_tok and chat_id):
        print("⚠️ ไม่พบ Bot Token หรือ Chat ID สำหรับส่ง Telegram", flush=True)
        return

    vw, vh, vdur = _ffprobe_video_meta(mp4_cand, meta)
    send_mp4 = _compress_if_over_limit(mp4_cand, vdur)
    thumb_path = _make_tg_thumbnail(send_mp4, vw, vh)
    print(f"📐 [Telegram Meta] {vw}x{vh} | {vdur}s | thumb={'OK' if thumb_path else 'none'}", flush=True)

    lines = [
        f"📖 {title}",
        f"🪷 หลักธรรม: {principle[:220]}",
        f"📚 อ้างอิง: {sutta[:260]}",
    ]
    if drive_url:
        lines.append(f"☁️ Drive (02_พระไตรปิฎก_SuttaCentral): {drive_url}")
    lines.append("#พระไตรปิฎก #สารคดีธรรมะ #SuttaCentral")
    cap = "\n".join(lines)[:1000]

    payload_data = {
        "chat_id": chat_id,
        "caption": cap,
        "supports_streaming": "true",
        "width": str(vw),
        "height": str(vh),
        "duration": str(vdur),
    }

    print(f"📨 กำลังส่งคลิป {ep_code}.mp4 ({vw}x{vh}) เข้า {channel_lbl}...", flush=True)
    try:
        with open(send_mp4, "rb") as vf:
            files_dict = {"video": (f"{ep_code}.mp4", vf, "video/mp4")}
            tf_handle = None
            try:
                if thumb_path and thumb_path.exists():
                    tf_handle = open(thumb_path, "rb")
                    files_dict["thumbnail"] = (thumb_path.name, tf_handle, "image/jpeg")
                r = requests.post(
                    f"https://api.telegram.org/bot{bot_tok}/sendVideo",
                    data=payload_data,
                    files=files_dict,
                    timeout=180,
                )
            finally:
                if tf_handle:
                    tf_handle.close()
        print(f"📨 Telegram ({channel_lbl}) sendVideo HTTP {r.status_code}: {r.text[:160]}", flush=True)
    finally:
        if thumb_path and thumb_path.exists():
            thumb_path.unlink(missing_ok=True)
        if send_mp4 != mp4_cand and send_mp4.exists():
            send_mp4.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
