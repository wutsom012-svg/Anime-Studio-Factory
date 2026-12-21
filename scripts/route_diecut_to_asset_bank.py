# -*- coding: utf-8 -*-
import re
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

CHAR_DIR = REPO_ROOT / "assets" / "characters"
BANK_ROOT = REPO_ROOT / "assets" / "asset_bank"


def route_all_assets() -> int:
    moved = 0
    if CHAR_DIR.exists():
        for p in sorted(CHAR_DIR.glob("*.png")):
            stem = p.stem.lower()
            if stem.startswith("prop__"):
                dst = BANK_ROOT / "props" / (stem[6:] + ".png")
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, dst)
                moved += 1
            elif "__" in stem:
                actor, pose = stem.split("__", 1)
                dst = BANK_ROOT / "characters" / actor / f"{pose}.png"
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, dst)
                moved += 1
            else:
                m = re.match(r"^([a-z0-9]+)_(idle|step|talk|blink|walk|run|angry|shock|smirk|back|front|closeup|grab|ko)$", stem)
                if m:
                    actor, pose = m.group(1), m.group(2)
                    dst = BANK_ROOT / "characters" / actor / f"{pose}.png"
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(p, dst)
                    moved += 1

    try:
        from drive_asset_bank import build_asset_catalog
        build_asset_catalog(repo_root=REPO_ROOT, out_path=REPO_ROOT / "assets" / "asset_catalog.json")
    except Exception as ex:
        print(f"⚠️ rebuild catalog skip: {ex}", flush=True)
    print(f"📦 [Route Asset Bank] จัดหมวด + รีสแกน asset_catalog.json สำเร็จ ({moved} ไฟล์)", flush=True)
    return moved


if __name__ == "__main__":
    route_all_assets()
