#!/usr/bin/env python3
import io
import os
import re
from pathlib import Path

import numpy as np
import requests
from PIL import Image, ImageFilter

RAW_DIR = Path("assets/characters_raw")
OUT_DIR = Path("assets/characters")
RAW_DIR.mkdir(parents=True, exist_ok=True)
OUT_DIR.mkdir(parents=True, exist_ok=True)

VALID_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def _flood_fill_remove_bg(im: Image.Image, tol: int = 44) -> Image.Image:
    rgba = im.convert("RGBA")
    arr = np.array(rgba, dtype=np.int16)
    h, w, _ = arr.shape
    bg_col = np.median(
        np.array([arr[0, 0, :3], arr[0, w - 1, :3], arr[h - 1, 0, :3], arr[h - 1, w - 1, :3]]),
        axis=0,
    )
    is_bg = np.sqrt(np.sum((arr[:, :, :3] - bg_col) ** 2, axis=2)) < tol
    visited = np.zeros((h, w), dtype=bool)
    queue = []
    for x in range(w):
        for y in (0, h - 1):
            if is_bg[y, x] and not visited[y, x]:
                visited[y, x] = True
                queue.append((y, x))
    for y in range(h):
        for x in (0, w - 1):
            if is_bg[y, x] and not visited[y, x]:
                visited[y, x] = True
                queue.append((y, x))
    head = 0
    while head < len(queue):
        cy, cx = queue[head]
        head += 1
        for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
            if 0 <= ny < h and 0 <= nx < w and not visited[ny, nx] and is_bg[ny, nx]:
                visited[ny, nx] = True
                queue.append((ny, nx))
    out = arr.astype(np.uint8)
    out[visited, 3] = 0
    return Image.fromarray(out, "RGBA")


def die_cut_to_sticker(raw_bytes: bytes) -> Image.Image:
    im = Image.open(io.BytesIO(raw_bytes)).convert("RGBA")
    try:
        from rembg import remove
        cut = Image.open(io.BytesIO(remove(raw_bytes))).convert("RGBA")
        print("✂️ ไดคัทพื้นหลังด้วย rembg (AI) สำเร็จ!", flush=True)
    except Exception as e:
        print(f"ℹ️ ไดคัทด้วย Flood-Fill ({str(e)[:60]})", flush=True)
        cut = _flood_fill_remove_bg(im, tol=44)

    arr = np.array(cut)
    arr[arr[:, :, 3] < 28, 3] = 0
    cut = Image.fromarray(arr, "RGBA")
    bbox = cut.getbbox()
    if bbox:
        cut = cut.crop(bbox)

    max_h = 520
    new_w = max(1, int(cut.width * (max_h / max(1, cut.height))))
    cut = cut.resize((new_w, max_h), Image.Resampling.LANCZOS)

    pad = 24
    canvas = Image.new("RGBA", (new_w + pad * 2, max_h + pad * 2), (0, 0, 0, 0))
    canvas.paste(cut, (pad, pad), cut)

    alpha = canvas.split()[3]
    dilated = np.array(alpha.filter(ImageFilter.MaxFilter(15)).filter(ImageFilter.GaussianBlur(1.2)))
    border_img = Image.new("RGBA", canvas.size, (255, 255, 255, 0))
    border_img.putalpha(Image.fromarray(np.where(dilated > 45, 255, 0).astype(np.uint8), "L"))
    return Image.alpha_composite(border_img, canvas)


def _sync_gas_diecut_ready(frame_name: str):
    gas_url = os.environ.get('DHARMA_GAS_URL', '').strip()
    if not gas_url:
        return
    try:
        requests.post(gas_url, json={'action': 'mark_char_status', 'frame_name': frame_name, 'status': 'DIECUT_READY'}, timeout=20)
    except Exception as e:
        print(f'⚠️ GAS sync skipped: {e}', flush=True)

def _notify_telegram(png_path: Path):
    tok = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    cid = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not tok or not cid:
        return
    try:
        with open(png_path, "rb") as f:
            requests.post(
                f"https://api.telegram.org/bot{tok}/sendDocument",
                data={"chat_id": cid, "caption": f"✂️ ไดคัทสติกเกอร์เสร็จแล้ว: assets/characters/{png_path.name}"},
                files={"document": (png_path.name, f, "image/png")},
                timeout=30,
            )
    except Exception as e:
        print(f"⚠️ Telegram notify skipped: {e}", flush=True)


def main():
    files = sorted(p for p in RAW_DIR.iterdir() if p.is_file() and p.suffix.lower() in VALID_EXTS)
    if not files:
        print("ℹ️ ไม่มีไฟล์รูปใหม่ใน assets/characters_raw/", flush=True)
        return

    processed = 0
    for src in files:
        safe_stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", src.stem.strip().lower()).strip("_") or "char"
        dst = OUT_DIR / f"{safe_stem}.png"
        print(f"🎨 กำลังไดคัท {src.name} -> {dst} ...", flush=True)
        sticker = die_cut_to_sticker(src.read_bytes())
        sticker.save(dst, "PNG", optimize=True)
        src.unlink(missing_ok=True)
        print(f"💾 บันทึก {dst} ({sticker.size[0]}x{sticker.size[1]}) และเคลียร์ไฟล์ดิบเรียบร้อย!", flush=True)
        _sync_gas_diecut_ready(safe_stem)
        _notify_telegram(dst)
        processed += 1

    print(f"🏁 ไดคัทสำเร็จทั้งหมด {processed} ตัวละคร (ฟรี 0 บาท!)", flush=True)


if __name__ == "__main__":
    main()
