#!/usr/bin/env python3
import io
import os
import re
from collections import deque
from pathlib import Path

import numpy as np
import requests
from PIL import Image

RAW_DIR = Path("assets/characters_raw")
OUT_DIR = Path("assets/characters")
RAW_DIR.mkdir(parents=True, exist_ok=True)
OUT_DIR.mkdir(parents=True, exist_ok=True)

VALID_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def _edt_1d(f: np.ndarray) -> np.ndarray:
    n = f.shape[0]
    v = np.zeros(n, dtype=np.int32)
    z = np.empty(n + 1, dtype=np.float64)
    k = 0
    v[0] = 0
    z[0] = -np.inf
    z[1] = np.inf
    for q in range(1, n):
        fq = f[q]
        while True:
            r = v[k]
            s = ((fq + q * q) - (f[r] + r * r)) / (2.0 * (q - r))
            if s <= z[k]:
                k -= 1
                if k < 0:
                    k = 0
                    break
            else:
                break
        k += 1
        v[k] = q
        z[k] = s
        z[k + 1] = np.inf
    out = np.empty(n, dtype=np.float64)
    k = 0
    for q in range(n):
        while z[k + 1] < q:
            k += 1
        d = q - v[k]
        out[q] = d * d + f[v[k]]
    return out


def exact_edt_2d(binary_fg: np.ndarray) -> np.ndarray:
    try:
        from scipy.ndimage import distance_transform_edt
        return distance_transform_edt(~binary_fg)
    except Exception:
        h, w = binary_fg.shape
        g = np.where(binary_fg, 0.0, 1e12)
        tmp = np.empty_like(g)
        for x in range(w):
            tmp[:, x] = _edt_1d(g[:, x])
        out = np.empty_like(g)
        for y in range(h):
            out[y, :] = _edt_1d(tmp[y, :])
        return np.sqrt(np.maximum(0.0, out))


def strip_exterior_white_to_ink(im: Image.Image, white_thresh: int = 236) -> Image.Image:
    """ล้างพื้นหลังขาว/ขอบสติกเกอร์หยักเก่าจากขอบนอกเข้าหาเส้นตัดหมึกเข้ม ไม่แตะตาขาว/พื้นรองเท้าด้านใน"""
    rgba = im.convert("RGBA")
    arr = np.array(rgba)
    h, w, _ = arr.shape
    r, g, b, a = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2], arr[:, :, 3]
    is_ext = (a < 220) | ((r >= white_thresh) & (g >= white_thresh) & (b >= white_thresh))
    vis = np.zeros((h, w), dtype=bool)
    q = deque()
    for x in range(w):
        for y in (0, h - 1):
            if is_ext[y, x] and not vis[y, x]:
                vis[y, x] = True
                q.append((y, x))
    for y in range(h):
        for x in (0, w - 1):
            if is_ext[y, x] and not vis[y, x]:
                vis[y, x] = True
                q.append((y, x))
    while q:
        cy, cx = q.popleft()
        for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
            if 0 <= ny < h and 0 <= nx < w and not vis[ny, nx] and is_ext[ny, nx]:
                vis[ny, nx] = True
                q.append((ny, nx))
    out = arr.copy()
    out[vis, 3] = 0
    fg = out[:, :, 3] > 180
    dist_to_bg = exact_edt_2d(~fg)
    edge_white = fg & (dist_to_bg <= 1.6) & (r > 215) & (g > 215) & (b > 215)
    out[edge_white, 3] = 0
    return Image.fromarray(out, "RGBA")


def build_studio_sticker(cut_rgba: Image.Image, target_h: int = 560, border_px: float = 8.0) -> Image.Image:
    """สร้างขอบสติกเกอร์ขาวมนเรียบคมกริบด้วย 2x Supersampling + Exact Euclidean Distance Transform"""
    arr = np.array(cut_rgba.convert("RGBA"))
    a = arr[:, :, 3].astype(np.float32)
    a = np.clip((a - 20.0) / (232.0 - 20.0), 0.0, 1.0) * 255.0
    arr[:, :, 3] = a.astype(np.uint8)
    cut = Image.fromarray(arr, "RGBA")
    bbox = cut.getbbox()
    if bbox:
        cut = cut.crop(bbox)

    work_h = target_h * 2
    work_w = max(2, int(round(cut.width * (work_h / max(1, cut.height)))))
    cut_2x = cut.resize((work_w, work_h), Image.Resampling.LANCZOS)

    b2x = border_px * 2.0
    pad = int(b2x) + 34
    canvas = Image.new("RGBA", (work_w + pad * 2, work_h + pad * 2), (0, 0, 0, 0))
    canvas.paste(cut_2x, (pad, pad), cut_2x)

    c_arr = np.array(canvas)
    fg_mask = c_arr[:, :, 3] >= 120
    dist = exact_edt_2d(fg_mask)

    aa = 2.6
    border_alpha = np.clip((b2x + aa * 0.5 - dist) / aa, 0.0, 1.0)
    shadow_alpha = np.clip((b2x + 11.0 - dist) / 13.0, 0.0, 1.0) * 0.22

    H, W = fg_mask.shape
    shadow_layer = np.zeros((H, W, 4), dtype=np.uint8)
    shadow_layer[:, :, :3] = (18, 22, 32)
    shadow_layer[:, :, 3] = np.round(shadow_alpha * 255.0).astype(np.uint8)

    border_layer = np.zeros((H, W, 4), dtype=np.uint8)
    border_layer[:, :, :3] = (255, 255, 255)
    border_layer[:, :, 3] = np.round(border_alpha * 255.0).astype(np.uint8)

    comp = Image.alpha_composite(Image.fromarray(shadow_layer, "RGBA"), Image.fromarray(border_layer, "RGBA"))
    comp = Image.alpha_composite(comp, canvas)
    return comp.resize((comp.width // 2, comp.height // 2), Image.Resampling.LANCZOS)


def die_cut_to_sticker(raw_bytes: bytes) -> Image.Image:
    im = Image.open(io.BytesIO(raw_bytes)).convert("RGBA")
    arr = np.array(im)
    corners = np.array([arr[0, 0, :3], arr[0, -1, :3], arr[-1, 0, :3], arr[-1, -1, :3]])
    is_pure_white_bg = bool(np.all(corners > 240))

    if is_pure_white_bg:
        cut = strip_exterior_white_to_ink(im, white_thresh=236)
        print("✂️ ไดคัทพื้นหลังขาวคมกริบด้วย Ink-Boundary + Studio EDT 2x!", flush=True)
    else:
        try:
            from rembg import new_session, remove
            sess = new_session("isnet-anime")
            cut = Image.open(io.BytesIO(remove(raw_bytes, session=sess, alpha_matting=True))).convert("RGBA")
            print("✂️ ไดคัทด้วย rembg (isnet-anime + alpha_matting) + Studio EDT 2x!", flush=True)
        except Exception as e:
            print(f"ℹ️ Fallback Flood-Fill ({str(e)[:60]})", flush=True)
            cut = strip_exterior_white_to_ink(im, white_thresh=232)

    return build_studio_sticker(cut, target_h=560, border_px=8.0)


def _sync_gas_diecut_ready(frame_name: str):
    gas_url = os.environ.get("DHARMA_GAS_URL", "").strip()
    if not gas_url:
        return
    try:
        requests.post(gas_url, json={"action": "mark_char_status", "frame_name": frame_name, "status": "DIECUT_READY"}, timeout=20)
    except Exception as e:
        print(f"⚠️ GAS sync skipped: {e}", flush=True)


def _notify_telegram(png_path: Path):
    tok = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    cid = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not tok or not cid:
        return
    try:
        with open(png_path, "rb") as f:
            requests.post(
                f"https://api.telegram.org/bot{tok}/sendDocument",
                data={"chat_id": cid, "caption": f"✂️ ไดคัทคมระดับสตูดิโอเสร็จแล้ว: assets/characters/{png_path.name}"},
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
        print(f"🎨 กำลังไดคัทคม (Studio EDT 2x) {src.name} -> {dst} ...", flush=True)
        sticker = die_cut_to_sticker(src.read_bytes())
        sticker.save(dst, "PNG", optimize=True)
        src.unlink(missing_ok=True)
        print(f"💾 บันทึก {dst} ({sticker.size[0]}x{sticker.size[1]}) เรียบร้อย!", flush=True)
        _sync_gas_diecut_ready(safe_stem)
        _notify_telegram(dst)
        processed += 1

    print(f"🏁 ไดคัทสำเร็จทั้งหมด {processed} ตัวละคร!", flush=True)


if __name__ == "__main__":
    main()
