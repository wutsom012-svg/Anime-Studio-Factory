#!/usr/bin/env python3
import base64
import io
import json
import os
import time
from pathlib import Path

import numpy as np
import requests
from PIL import Image, ImageFilter

OUT_DIR = Path("assets/characters")
OUT_DIR.mkdir(parents=True, exist_ok=True)
FORCE_REGEN = str(os.environ.get("FORCE_REGEN_CHARS", "")).strip().lower() in ("1", "true", "yes")

CAST_PROMPTS = {
    "ton": (
        "Cute 2D Thai anime chibi full-body character illustration of a friendly 26-year-old Thai office guy named Ton, "
        "neat dark brown hair, cozy pastel slate-blue casual shirt, dark trousers, gentle warm smile, expressive sparkling eyes, "
        "clean dark brown hand-drawn ink outlines, soft Studio Ghibli watercolor and pastel shading, "
        "standing front-three-quarter pose, full body visible from head to shoes, "
        "isolated centered on a completely flat pure solid white background (#FFFFFF), no floor shadow, no props, no text, no watermark"
    ),
    "friend": (
        "Cute 2D Thai anime chibi full-body character illustration of a lively expressive young Thai friend guy, "
        "slightly messy dark hair, warm pastel apricot-orange casual sweater, navy pants, cheerful witty grin, expressive eyes, "
        "clean dark brown hand-drawn ink outlines, soft Studio Ghibli watercolor and pastel shading, "
        "standing front-three-quarter pose, full body visible from head to shoes, "
        "isolated centered on a completely flat pure solid white background (#FFFFFF), no floor shadow, no props, no text, no watermark"
    ),
    "nen": (
        "Cute 2D Thai anime chibi full-body character illustration of an adorable young Thai Buddhist novice monk (Samanera), "
        "round gentle shaved head, warm saffron-orange traditional Thai monk robe, peaceful curious smile, rosy cheeks, sparkling innocent eyes, "
        "clean dark brown hand-drawn ink outlines, soft Studio Ghibli watercolor and pastel shading, "
        "standing front-three-quarter pose, full body visible from head to feet, "
        "isolated centered on a completely flat pure solid white background (#FFFFFF), no floor shadow, no props, no text, no watermark"
    ),
    "dharma": (
        "Cute 2D Thai anime chibi full-body character illustration of a kind serene older Thai brother mentor named Phi Dharma, "
        "neat dark hair, minimalist cream linen Thai shirt, soft grey-blue trousers, calm compassionate smile, warm gentle eyes, "
        "clean dark brown hand-drawn ink outlines, soft Studio Ghibli watercolor and pastel shading, "
        "standing front-three-quarter pose, full body visible from head to shoes, "
        "isolated centered on a completely flat pure solid white background (#FFFFFF), no floor shadow, no props, no text, no watermark"
    ),
}

VARIANT_INSTRUCTIONS = {
    "talk": (
        "Using this EXACT same character, identical face, hair, outfit, colors, art style, proportions, and scale: "
        "create the TALKING animation frame. Keep the exact same head position and body size, "
        "but open the mouth cheerfully as if speaking mid-sentence and gently raise one hand in an expressive talking gesture. "
        "Full body visible from head to feet, isolated centered on a completely flat pure solid white background (#FFFFFF), "
        "no white sticker outline, no floor shadow, no text, no watermark."
    ),
    "step": (
        "Using this EXACT same character, identical face, hair, outfit, colors, art style, proportions, and scale: "
        "create the WALKING STRIDE animation frame. Keep the exact same happy closed-mouth smile and head size, "
        "but show the opposite leg stepping forward and arms gently swinging in a cute relaxed walking pose. "
        "Full body visible from head to feet, isolated centered on a completely flat pure solid white background (#FFFFFF), "
        "no white sticker outline, no floor shadow, no text, no watermark."
    ),
}

def _split_keys(raw: str) -> list[str]:
    if not raw:
        return []
    out = []
    for p in str(raw).replace("\r", "\n").replace("\n", ",").split(","):
        k = p.strip().strip('"').strip("'")
        if k and k not in out:
            out.append(k)
    return out

def _get_keys() -> tuple[list[str], list[str]]:
    allow_paid = str(os.environ.get("ALLOW_PAID_IMAGE_GEN", "")).strip().lower() in ("1", "true", "yes")
    paid = (_split_keys(os.environ.get("DHARMA_LLM_KEY", "")) + _split_keys(os.environ.get("GEMINI_PAID_KEY", ""))) if allow_paid else []
    paid = list(dict.fromkeys(paid))
    free = [k for k in _split_keys(os.environ.get("GEMINI_API_KEYS", "")) if k not in paid]
    return paid, free

def _prep_ref_jpeg_b64(png_path: Path) -> str:
    im = Image.open(png_path).convert("RGBA")
    white_bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
    comp = Image.alpha_composite(white_bg, im).convert("RGB")
    buf = io.BytesIO()
    comp.save(buf, format="JPEG", quality=94)
    return base64.b64encode(buf.getvalue()).decode("ascii")

def _gen_with_gemini_image(prompt: str, keys: list[str], ref_png: Path | None = None) -> bytes | None:
    models = [
        ("gemini-2.5-flash-image", "generateContent"),
        ("gemini-2.0-flash-exp-image-generation", "generateContent"),
    ]
    if ref_png is None:
        models.append(("imagen-3.0-generate-002", "predict"))

    ref_b64 = _prep_ref_jpeg_b64(ref_png) if (ref_png and ref_png.exists()) else None

    for key in keys:
        tail = key[-4:] if len(key) >= 4 else "????"
        for mdl, mode in models:
            for attempt in range(2):
                try:
                    if mode == "generateContent":
                        url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={key}"
                        parts = []
                        if ref_b64:
                            parts.append({"inlineData": {"mimeType": "image/jpeg", "data": ref_b64}})
                        parts.append({"text": prompt})
                        r = requests.post(
                            url,
                            json={
                                "contents": [{"parts": parts}],
                                "generationConfig": {"responseModalities": ["IMAGE", "TEXT"]},
                            },
                            timeout=100,
                        )
                        if r.status_code == 200:
                            for c in (r.json().get("candidates") or []):
                                for part in (c.get("content", {}).get("parts") or []):
                                    idata = part.get("inlineData") or part.get("inline_data")
                                    if idata and idata.get("data"):
                                        tag = "img2img" if ref_b64 else "txt2img"
                                        print(f"🎨 [{mdl} | {tag} | ...{tail}] เจนสำเร็จ!", flush=True)
                                        return base64.b64decode(idata["data"])
                        else:
                            print(f"⚠️ [{mdl} | ...{tail}] HTTP {r.status_code}: {r.text[:120]}", flush=True)
                            if r.status_code in (500, 502, 503, 504) and attempt == 0:
                                time.sleep(4)
                                continue
                        break
                    else:
                        url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:predict?key={key}"
                        r = requests.post(
                            url,
                            json={"instances": [{"prompt": prompt}], "parameters": {"sampleCount": 1, "aspectRatio": "3:4"}},
                            timeout=90,
                        )
                        if r.status_code == 200:
                            preds = r.json().get("predictions") or []
                            if preds and preds[0].get("bytesBase64Encoded"):
                                print(f"🎨 [{mdl} | ...{tail}] เจนสำเร็จ!", flush=True)
                                return base64.b64decode(preds[0]["bytesBase64Encoded"])
                        else:
                            print(f"⚠️ [{mdl} | ...{tail}] HTTP {r.status_code}: {r.text[:120]}", flush=True)
                        break
                except Exception as e:
                    print(f"⚠️ [{mdl} | ...{tail}] error: {str(e)[:90]}", flush=True)
                    break
    return None

def _gen_with_cloudflare(prompt: str) -> bytes | None:
    accounts = []
    raw_pool = os.environ.get("CF_ACCOUNTS", "").strip()
    if raw_pool:
        try:
            parsed = json.loads(raw_pool)
            if isinstance(parsed, list):
                accounts.extend(parsed)
        except Exception:
            for line in raw_pool.splitlines():
                if ":" in line:
                    aid, tok = line.split(":", 1)
                    accounts.append({"account_id": aid.strip(), "api_token": tok.strip()})
    if os.environ.get("CF_ACCOUNT_ID") and os.environ.get("CF_API_TOKEN"):
        accounts.append({"account_id": os.environ["CF_ACCOUNT_ID"].strip(), "api_token": os.environ["CF_API_TOKEN"].strip()})
    for idx, acc in enumerate(accounts):
        aid = acc.get("account_id") or acc.get("id")
        tok = acc.get("api_token") or acc.get("token")
        if not aid or not tok:
            continue
        try:
            url = f"https://api.cloudflare.com/client/v4/accounts/{aid}/ai/run/@cf/black-forest-labs/flux-1-schnell"
            r = requests.post(url, headers={"Authorization": f"Bearer {tok}"}, json={"prompt": prompt, "num_steps": 6}, timeout=90)
            if r.status_code == 200:
                if "application/json" in r.headers.get("content-type", ""):
                    b64 = r.json().get("result", {}).get("image")
                    if b64:
                        print(f"🎨 [CF FLUX Acc#{idx+1}] เจนสำเร็จ!", flush=True)
                        return base64.b64decode(b64)
                elif len(r.content) > 5000:
                    print(f"🎨 [CF FLUX Acc#{idx+1}] เจนสำเร็จ!", flush=True)
                    return r.content
        except Exception as e:
            print(f"⚠️ [CF Acc#{idx+1}] error: {str(e)[:80]}", flush=True)
    return None

def _flood_fill_remove_bg(im: Image.Image, tol: int = 44) -> Image.Image:
    rgba = im.convert("RGBA")
    arr = np.array(rgba, dtype=np.int16)
    h, w, _ = arr.shape
    bg_col = np.median(np.array([arr[0, 0, :3], arr[0, w - 1, :3], arr[h - 1, 0, :3], arr[h - 1, w - 1, :3]]), axis=0)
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

def die_cut_and_sticker(raw_bytes: bytes) -> Image.Image:
    im = Image.open(io.BytesIO(raw_bytes)).convert("RGBA")
    try:
        from rembg import remove
        cut = Image.open(io.BytesIO(remove(raw_bytes))).convert("RGBA")
        print("✂️ ไดคัทพื้นหลังด้วย rembg สำเร็จ!", flush=True)
    except Exception as e:
        print(f"ℹ️ ไดคัทด้วย Flood-Fill ({str(e)[:50]})", flush=True)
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

def main():
    paid, free = _get_keys()
    paid_tails = [f"...{k[-4:]}" for k in paid]
    print(f"🔑 [CharGen V6.6] Paid ({len(paid)}): {paid_tails} | Free ({len(free)})", flush=True)
    all_keys = paid + free
    created = 0

    for role, base_prompt in CAST_PROMPTS.items():
        base_path = OUT_DIR / f"{role}.png"
        if not (base_path.exists() and base_path.stat().st_size > 10_000 and not FORCE_REGEN):
            print(f"🎭 กำลังเจนตัวละครหลัก: {role}.png ...", flush=True)
            raw = _gen_with_gemini_image(base_prompt, all_keys) or _gen_with_cloudflare(base_prompt)
            if raw:
                sticker = die_cut_and_sticker(raw)
                sticker.save(base_path, "PNG", optimize=True)
                print(f"💾 บันทึก {base_path} ({sticker.size[0]}x{sticker.size[1]}) สำเร็จ!", flush=True)
                created += 1
            else:
                print(f"⚠️ เจน {role}.png ไม่สำเร็จ", flush=True)
                continue
        else:
            print(f"✅ มีต้นฉบับ {base_path} แล้ว", flush=True)

        # สร้างเฟรมแอนิเมชัน 2 เฟรมต่อตัว (_talk.png และ _step.png) ด้วย Image-to-Image จากต้นฉบับ
        for vname, vprompt in VARIANT_INSTRUCTIONS.items():
            vpath = OUT_DIR / f"{role}_{vname}.png"
            if vpath.exists() and vpath.stat().st_size > 10_000 and not FORCE_REGEN:
                print(f"✅ มีเฟรม {vpath} แล้ว (ข้าม)", flush=True)
                continue
            print(f"🎬 กำลังเจนเฟรม {vname.upper()} (img2img จาก {role}.png): {vpath} ...", flush=True)
            raw_v = _gen_with_gemini_image(vprompt, all_keys, ref_png=base_path)
            if not raw_v:
                print(f"⚠️ เจน {vpath} ไม่สำเร็จ (ระบบจะใช้เฟรมหลักแทนชั่วคราว)", flush=True)
                continue
            v_sticker = die_cut_and_sticker(raw_v)
            v_sticker.save(vpath, "PNG", optimize=True)
            print(f"💾 บันทึกเฟรม {vpath} ({v_sticker.size[0]}x{v_sticker.size[1]}) สำเร็จ!", flush=True)
            created += 1

    print(f"🏁 คลังสไปรต์ตัวละคร V6.6 พร้อมใช้งาน (สร้างใหม่ {created} ไฟล์)", flush=True)

if __name__ == "__main__":
    main()
