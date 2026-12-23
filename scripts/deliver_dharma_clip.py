# -*- coding: utf-8 -*-
# Anime-Studio-Factory V12.2 — Unified Dharma Studio Delivery (via shared_media_core + Sheet Controls)
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

from dharma_drive_sync import fetch_sheet_control_settings, resolve_drive_subfolder, upload_mp4_to_drive
from shared_media_core import send_telegram_video


def main() -> None:
    meta_p = REPO_ROOT / "_hf_project" / "meta.json"
    meta = json.loads(meta_p.read_text(encoding="utf-8")) if meta_p.exists() else {}
    story_mode = str(meta.get("story_mode") or os.environ.get("STORY_MODE") or "DHARMA_60S_PURE").strip()
    ep_code = str(meta.get("episode_code") or meta.get("episode_id") or "DHARMA_EP").strip()
    title = str(meta.get("title") or ep_code).strip()

    mp4_cand = Path(str(meta.get("final_mp4") or os.environ.get("DHARMA_MP4") or ""))
    if not mp4_cand.exists():
        cands = [p for p in sorted(REPO_ROOT.glob("*.mp4"), key=lambda x: x.stat().st_mtime, reverse=True) if "video_raw" not in p.name]
        mp4_cand = cands[0] if cands else (REPO_ROOT / "dharma_hf_out.mp4")

    assert mp4_cand.exists(), f"❌ ไม่พบไฟล์ MP4 ที่เรนเดอร์เสร็จแล้ว: {mp4_cand}"
    cfg = fetch_sheet_control_settings()

    ap = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(mp4_cand)],
        capture_output=True, text=True, timeout=15,
    )
    print(f"🔎 [Verify MP4] {mp4_cand.name} ({mp4_cand.stat().st_size / 1048576:.2f} MB) | audio_stream={'OK ✅' if 'audio' in ap.stdout else 'MISSING ❌'}", flush=True)

    drive_url = ""
    sub_folder = resolve_drive_subfolder(story_mode, ep_code)
    if str(cfg.get("upload_drive_mode", "MP4_AND_IMAGES")).upper() != "OFF":
        drive_url = upload_mp4_to_drive(ep_code, mp4_cand, story_mode=story_mode)

    if not bool(cfg.get("send_telegram", True)):
        print("⏸️ ข้ามการส่ง Telegram ตามตั้งค่าในแท็บตั้งค่าการผลิตของชีต", flush=True)
        return

    bot_tok = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    base_cap = str(meta.get("caption") or f"🎬 [{ep_code}] {title}").strip()
    if drive_url and drive_url not in base_cap:
        base_cap = f"{base_cap}\n☁️ Drive ({sub_folder}): {drive_url}"

    send_telegram_video(mp4_cand, base_cap, bot_tok, chat_id, filename=f"{ep_code}.mp4", meta=meta, channel_label="Dharma Telegram")


if __name__ == "__main__":
    main()
