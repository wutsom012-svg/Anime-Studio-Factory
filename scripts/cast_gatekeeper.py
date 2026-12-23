#!/usr/bin/env python3
import os
from pathlib import Path
import requests

CHAR_DIR = Path("assets/characters")
GH_RIG_DIR = Path("assets/characters_github/active_rig")


def _has_char_png(clean_cid: str) -> bool:
    dirs = [CHAR_DIR]
    if os.environ.get("USE_GITHUB_CHARACTERS", "false").strip().lower() in ("true", "1", "yes", "on"):
        dirs.insert(0, GH_RIG_DIR)
    for d in dirs:
        p = d / f"{clean_cid}.png"
        if p.exists() and p.stat().st_size > 2000:
            return True
    return False


def _default_prompts_for_char(char_id: str, persona: str = "") -> list[dict]:
    desc = persona.strip() or (
        f"Cute 2D Thai anime chibi full-body character named {char_id}, expressive eyes, "
        "cozy casual outfit, clean hand-drawn dark brown ink outlines, soft Studio Ghibli watercolor shading"
    )
    return [
        {
            "frame_name": char_id,
            "prompt": f"{desc}, standing front-three-quarter pose, full body head to shoes, isolated centered on pure flat solid white background (#FFFFFF), NO white sticker outline, NO shadow, NO text.",
        },
        {
            "frame_name": f"{char_id}_talk",
            "prompt": f"Using the EXACT same character ({char_id}) from above, identical face, hair, outfit, colors, and scale: create the TALKING frame with mouth happily open mid-sentence and one hand raised gently. Pure flat solid white background (#FFFFFF), NO white sticker outline, NO shadow, NO text.",
        },
        {
            "frame_name": f"{char_id}_blink",
            "prompt": f"Using the EXACT same character ({char_id}) from above, identical pose, outfit, and scale: ONLY close both eyes gently in a cute natural blinking expression. Pure flat solid white background (#FFFFFF), NO white sticker outline, NO shadow, NO text.",
        },
    ]


def check_and_enqueue_missing_cast(episode_id: str, required_chars: list[str], personas: dict | None = None) -> list[str]:
    # ถ้าตัวละครครบแล้ว -> คืนค่า [] | ถ้าขาด -> ส่งคิวลง GAS + แจ้งเตือน Telegram แล้วคืนรายชื่อที่ขาด
    personas = personas or {}
    missing = []
    for cid in required_chars:
        clean = str(cid or "").strip().lower()
        if not clean or clean in ("narrator", "none"):
            continue
        if not _has_char_png(clean):
            if clean not in missing:
                missing.append(clean)

    if not missing:
        print(f"✅ [Cast Gatekeeper] ตัวละครเดิมครบแล้ว ({required_chars}) -> รันเรนเดอร์ต่อทันที!", flush=True)
        return []

    print(f"🆕 [Cast Gatekeeper] พบตัวละครใหม่ที่ยังไม่มีในคลัง: {missing}", flush=True)
    gas_url = os.environ.get("DHARMA_GAS_URL", "").strip()
    queue_items = []
    order_no = 1
    for cid in missing:
        for item in _default_prompts_for_char(cid, personas.get(cid, "")):
            queue_items.append({
                "episode_id": episode_id,
                "order_no": order_no,
                "char_id": cid,
                "frame_name": item["frame_name"],
                "prompt": item["prompt"],
                "status": "PENDING",
            })
            order_no += 1

    gas_ok = False
    if gas_url:
        try:
            r = requests.post(
                gas_url,
                json={"action": "enqueue_char_prompts", "episode_id": episode_id, "items": queue_items},
                timeout=30,
            )
            gas_ok = r.status_code == 200
            print(f"📋 ส่งคิวตัวละครใหม่ลงชีต GAS ({len(queue_items)} เฟรม): HTTP {r.status_code}", flush=True)
        except Exception as e:
            print(f"⚠️ ส่งลง GAS ไม่สำเร็จ: {e}", flush=True)

    tok = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    cid_tg = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if tok and cid_tg:
        msg = (
            f"🆕 พบตัวละครใหม่ที่ยังไม่มีในคลัง!\n"
            f"🎬 ตอน: {episode_id}\n"
            f"👤 ตัวละครที่ขาด: {', '.join(missing)}\n"
            f"📋 สถานะคิวในชีต: {'ส่งลงชีตแล้ว ✅' if gas_ok else 'ยังไม่ได้เชื่อม GAS ⚠️'} ({len(queue_items)} รูป)\n\n"
            f"👉 เปิดเว็บ gemini.google.com เลือกตอน '{episode_id}' ใน Userscript (Tampermonkey) แล้วกด ▶ รันคิวสร้างตัวละครได้เลย!\n"
            f"✂️ พอรันไดคัทครบแล้ว ค่อยกดรันเรนเดอร์ตอนนี้อีกครั้งครับ (ระบบเก็บสถานะบทไว้เป็น 'รอสร้างตัวละคร' ยังไม่ตัดเป็นผลิตแล้ว)"
        )
        try:
            requests.post(
                f"https://api.telegram.org/bot{tok}/sendMessage",
                json={"chat_id": cid_tg, "text": msg},
                timeout=20,
            )
        except Exception as e:
            print(f"⚠️ แจ้งเตือน Telegram ไม่สำเร็จ: {e}", flush=True)
    return missing
