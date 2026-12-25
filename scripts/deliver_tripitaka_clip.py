# -*- coding: utf-8 -*-
# Anime-Studio-Factory V12.2 — Deliver Tripitaka MP4 (via shared_media_core + Unified Drive Subfolder)
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import requests

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

from dharma_drive_sync import fetch_sheet_control_settings, resolve_drive_subfolder, upload_mp4_to_drive
from shared_media_core import send_telegram_video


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
            json={"action": "mark_done", "code": ep_code, "episode_code": ep_code, "title": title, "continuity_summary": summary},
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

    pipeline_mode = str(
        meta.get("pipeline_mode")
        or os.environ.get("PIPELINE_MODE")
        or os.environ.get("INPUT_MODE")
        or ""
    ).strip().upper()
    run_id = str(meta.get("run_id") or os.environ.get("GITHUB_RUN_ID") or "").strip()
    draft_run_id = str(meta.get("draft_run_id") or os.environ.get("DRAFT_RUN_ID") or "").strip()
    audio_source = str(meta.get("audio_source") or os.environ.get("AUDIO_SOURCE") or "").strip()
    is_draft = pipeline_mode == "DRAFT"
    is_final = pipeline_mode == "FINAL"

    drive_url = ""
    story_mode = str(meta.get("story_mode") or "TRIPITAKA_SERIES").strip()
    drive_ep_code = f"{ep_code}_DRAFT_{run_id}" if (is_draft and run_id) else (f"{ep_code}_DRAFT" if is_draft else ep_code)
    sub_folder = resolve_drive_subfolder(story_mode, drive_ep_code)
    if str(cfg.get("upload_drive_mode", "MP4_AND_IMAGES")).upper() != "OFF":
        drive_url = upload_mp4_to_drive(drive_ep_code, mp4_cand, story_mode=story_mode)
        if drive_url and not is_draft:
            _update_sheet_mp4_link(ep_code, title, drive_url)

    # === [V12.4_TG_TARGET_ROUTE START] ===
    tg_target = (os.environ.get("TG_TARGET") or os.environ.get("INPUT_TG_TARGET") or "TRIPITAKA").strip().upper()
    tg_yt_tok = os.environ.get("TG_YOUTUBE_BOT_TOKEN", "").strip()
    tg_yt_chat = os.environ.get("TG_YOUTUBE_CHAT_ID", "").strip()
    tg_trip_tok = os.environ.get("TG_TRIPITAKA_BOT_TOKEN", "").strip()
    tg_trip_chat = os.environ.get("TG_TRIPITAKA_CHAT_ID", "").strip()
    if tg_target == "YOUTUBE" and tg_yt_tok and tg_yt_chat:
        bot_tok, chat_id = tg_yt_tok, tg_yt_chat
        channel_lbl = "ช่องซีรีส์ยาวลงยูทูป (TG_YOUTUBE)"
    elif tg_trip_tok and tg_trip_chat:
        bot_tok, chat_id = tg_trip_tok, tg_trip_chat
        channel_lbl = "ช่องพระไตรปิฎกแยก (TG_TRIPITAKA)"
    else:
        bot_tok = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        channel_lbl = "ช่องหลัก (Fallback)"

    has_dedicated = (tg_target == "YOUTUBE" and bool(tg_yt_tok and tg_yt_chat)) or bool(tg_trip_tok and tg_trip_chat)
    if not bool(cfg.get("send_telegram", True)) and not has_dedicated:
        print("⏸️ ข้ามการส่ง Telegram (ถูกตั้งค่าปิดไว้ในชีต)", flush=True)
        return
    # === [V12.4_TG_TARGET_ROUTE END] ===

    head_prefix = "📝 [DRAFT PREVIEW] " if is_draft else ("🎬 [FINAL] " if is_final else "")
    lines = [f"{head_prefix}📖 {title}", f"🪷 หลักธรรม: {principle[:200]}", f"📚 อ้างอิง: {sutta[:240]}"]
    if is_draft and run_id:
        lines.append(f"🆔 Draft Run ID: {run_id}")
        lines.append("▶️ นำเลข Run ID นี้ไปใส่ช่อง draft_run_id ในโหมด FINAL ได้เลย")
    elif is_final:
        if draft_run_id:
            lines.append(f"🖼️ ภาพ QC จาก Draft Run ID: {draft_run_id}")
        if audio_source:
            lines.append(f"🎙️ Audio Source: {audio_source}")
    if drive_url:
        lines.append(f"☁️ Drive ({sub_folder}): {drive_url}")
    lines.append(str(meta.get("hashtags") or "#พระไตรปิฎก #สารคดีธรรมะ #SuttaCentral"))
    cap = "\n".join(lines)[:1000]

    tg_filename = f"{ep_code}_DRAFT_{run_id}.mp4" if (is_draft and run_id) else (f"{ep_code}_DRAFT.mp4" if is_draft else f"{ep_code}.mp4")
    ok_tg = False
    try:
        ok_tg = send_telegram_video(mp4_cand, cap, bot_tok, chat_id, filename=tg_filename, meta=meta, channel_label=channel_lbl)
    except Exception as _tg_ex:
        print(f"⚠️ ส่งคลิปเข้า Telegram ({channel_lbl}) ล้มเหลว/หมดเวลา: {str(_tg_ex)[:140]}", flush=True)
        ok_tg = False

    if not ok_tg and bot_tok and chat_id:
        if drive_url:
            print(f"ℹ️ อัปโหลดขึ้น Drive สำเร็จแล้ว ({drive_url}) — ส่งข้อความสำรองพร้อมลิงก์ Drive เข้า Telegram แทนโดยไม่ให้ workflow ล้ม", flush=True)
        fallback_msg = cap + "\n\n⚠️ ส่งไฟล์วิดีโอเข้า Telegram ไม่สำเร็จ/หมดเวลา (หรือไฟล์ใหญ่เกิน 50 MB) — โหลดไฟล์เต็มได้จาก Google Drive ด้านบน หรือ GitHub Actions Artifacts ครับ"
        try:
            requests.post(
                f"https://api.telegram.org/bot{bot_tok}/sendMessage",
                data={"chat_id": chat_id, "text": fallback_msg[:4000]},
                timeout=(15, 30),
            )
        except Exception as _ex:
            print(f"⚠️ แจ้งเตือนข้อความสำรองไม่สำเร็จ: {type(_ex).__name__}", flush=True)


if __name__ == "__main__":
    main()
