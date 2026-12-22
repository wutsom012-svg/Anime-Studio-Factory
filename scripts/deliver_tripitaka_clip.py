# -*- coding: utf-8 -*-
# Anime-Studio-Factory V10.2 — Deliver Tripitaka MP4 to Drive (02_พระไตรปิฎก_SuttaCentral) & Dedicated Telegram Channel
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

    # ใช้บอท + แชทไอดีแยกเฉพาะช่องพระไตรปิฎกก่อน (ถ้ายังไม่ได้ตั้ง Secret ใหม่ ค่อยถอยไปใช้ช่องหลัก)
    tg_trip_tok = os.environ.get("TG_TRIPITAKA_BOT_TOKEN", "").strip()
    tg_trip_chat = os.environ.get("TG_TRIPITAKA_CHAT_ID", "").strip()
    if tg_trip_tok and tg_trip_chat:
        bot_tok, chat_id = tg_trip_tok, tg_trip_chat
        channel_lbl = "ช่องพระไตรปิฎกแยก (TG_TRIPITAKA)"
    else:
        bot_tok = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        channel_lbl = "ช่องหลัก (Fallback: ยังไม่ได้ตั้ง TG_TRIPITAKA)"

    allow_tg = bool(cfg.get("send_telegram", True)) or bool(tg_trip_tok and tg_trip_chat)
    if not allow_tg:
        print("⏸️ ข้ามการส่ง Telegram (ถูกตั้งค่าปิดไว้ในชีต)", flush=True)
        return

    if bot_tok and chat_id:
        lines = [
            f"📖 {title}",
            f"🪷 หลักธรรม: {principle[:220]}",
            f"📚 อ้างอิง: {sutta[:260]}",
        ]
        if drive_url:
            lines.append(f"☁️ Drive (02_พระไตรปิฎก_SuttaCentral): {drive_url}")
        lines.append("#พระไตรปิฎก #สารคดีธรรมะ #SuttaCentral")
        cap = "\n".join(lines)[:1000]
        print(f"📨 กำลังส่งคลิป {ep_code}.mp4 เข้า {channel_lbl}...", flush=True)
        with open(mp4_cand, "rb") as vf:
            r = requests.post(
                f"https://api.telegram.org/bot{bot_tok}/sendVideo",
                data={"chat_id": chat_id, "caption": cap, "supports_streaming": "true"},
                files={"video": (f"{ep_code}.mp4", vf, "video/mp4")},
                timeout=180,
            )
        print(f"📨 Telegram ({channel_lbl}) sendVideo HTTP {r.status_code}: {r.text[:140]}", flush=True)
    else:
        print("⚠️ ไม่พบ Bot Token หรือ Chat ID สำหรับส่ง Telegram", flush=True)


if __name__ == "__main__":
    main()
