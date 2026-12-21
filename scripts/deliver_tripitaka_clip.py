# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import requests

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

from dharma_drive_sync import fetch_sheet_control_settings, upload_mp4_to_drive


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

    bot_tok = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if bot_tok and chat_id and cfg.get("send_telegram", True):
        lines = [
            f"📖 {title}",
            f"🪷 หลักธรรม: {principle[:220]}",
            f"📚 อ้างอิง: {sutta[:260]}",
        ]
        if drive_url:
            lines.append(f"☁️ Drive (02_พระไตรปิฎก_SuttaCentral): {drive_url}")
        lines.append("#พระไตรปิฎก #สารคดีธรรมะ #SuttaCentral")
        cap = "\n".join(lines)[:1000]
        with open(mp4_cand, "rb") as vf:
            r = requests.post(
                f"https://api.telegram.org/bot{bot_tok}/sendVideo",
                data={"chat_id": chat_id, "caption": cap, "supports_streaming": "true"},
                files={"video": (f"{ep_code}.mp4", vf, "video/mp4")},
                timeout=180,
            )
        print(f"📨 Telegram sendVideo HTTP {r.status_code}", flush=True)


if __name__ == "__main__":
    main()
