# -*- coding: utf-8 -*-
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

def main() -> None:
    if not os.environ.get("DHARMA_GAS_URL", "").strip():
        print("ℹ️ ข้ามการอัปโหลด Drive (ไม่มี DHARMA_GAS_URL)")
        return
    from dharma_drive_sync import upload_mp4_to_drive
    mp4s = sorted(REPO_ROOT.rglob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
    mp4s = [p for p in mp4s if "cooking_queue" not in str(p) and p.stat().st_size > 100_000]
    if mp4s:
        ep_lbl = os.environ.get("EP_NUMBER") or mp4s[0].stem
        upload_mp4_to_drive(f"ANIME_{ep_lbl}", mp4s[0], story_mode="AUTO_ANIME")

if __name__ == "__main__":
    main()
