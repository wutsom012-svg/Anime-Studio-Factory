# -*- coding: utf-8 -*-
# V9.0 Hybrid Nano Banana Reference-Lock Image Engine (Anime + Dharma Studio)
# - ซีนที่มีตัวละคร/สัตว์อสูรใน assets/chars/{studio}/ -> ยิง Nano Banana พร้อมรูปอ้างอิง (~0.9-1.5฿/ภาพ)
# - ซีนวิว/พร็อพ/ฉากเปล่า -> คืน False ให้ไหลไป Cloudflare FLUX ($0) อัตโนมัติ
# - Budget Hard Cap: ล็อกเพดานสูงสุดต่อตอน ไม่มีทางบิลบานปลาย
import base64
import io
import json
import os
import re
from pathlib import Path
import requests

API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
REPO_ROOT = Path(__file__).resolve().parent.parent
CHARS_ROOT = REPO_ROOT / "assets" / "chars"

_STATE = {"paid_count": 0, "skipped_env": 0, "fallback_flux": 0}

EST_THB_PER_IMAGE = {
    "gemini-3.1-flash-lite-image": 0.90,
    "gemini-2.5-flash-image": 1.30,
    "gemini-3.1-flash-image": 1.60,
    "gemini-3.1-flash-image-preview": 1.60,
    "gemini-3-pro-image": 3.50,
}

ENV_ONLY_CATEGORIES = {"environment", "visual_metaphor", "hero_prop", "background", "empty_walkway"}


def get_paid_image_key() -> str:
    return (
        os.environ.get("GEMINI_IMAGE_PAID_KEY", "").strip()
        or os.environ.get("NANO_BANANA_API_KEY", "").strip()
    )


def get_budget_cap(studio: str = "anime") -> int:
    raw = os.environ.get("MAX_PAID_IMAGES_PER_RUN", "").strip()
    if raw.isdigit():
        return int(raw)
    return 10 if "dharma" not in str(studio).lower() else 8


def is_hybrid_enabled() -> bool:
    # V9.0.2 Strict Free-by-Default: ปิดจ่ายเงินเป็นค่าเริ่มต้นเสมอ (รวมถึง cron) จะเปิดเฉพาะเมื่อติ๊ก checkbox เท่านั้น
    tick = os.environ.get("USE_PAID_NANO_BANANA", "").strip().lower()
    if tick in ("true", "1", "yes", "on"):
        return bool(get_paid_image_key())
    if tick in ("false", "0", "no", "off"):
        return False
    mode = os.environ.get("IMAGE_ENGINE", "FREE_FLUX_ONLY").strip().upper()
    if mode in ("HYBRID_NANO_BANANA", "NANO_BANANA", "PAID"):
        return bool(get_paid_image_key())
    return False


def load_char_manifest(studio: str = "anime") -> list:
    st = "dharma" if "dharma" in str(studio or "").lower() else "anime"
    st_dir = CHARS_ROOT / st
    mf = st_dir / "manifest.json"
    entries = []
    if mf.exists():
        try:
            data = json.loads(mf.read_text(encoding="utf-8"))
            entries = data if isinstance(data, list) else (data.get("characters") or [])
        except Exception as ex:
            print(f"⚠️ [Nano Banana] อ่าน manifest.json ไม่ได้: {ex}", flush=True)

    known_files = {str(e.get("file") or "").strip() for e in entries if isinstance(e, dict)}
    if st_dir.exists():
        for p in sorted(st_dir.iterdir()):
            if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") and p.name not in known_files:
                stem_clean = p.stem.replace("_", " ").replace("-", " ").strip()
                entries.append({
                    "id": p.stem,
                    "name": stem_clean,
                    "file": p.name,
                    "keywords": [p.stem, stem_clean],
                    "visual_note": f"Keep exact face, hair, outfit, and colors of {stem_clean} from reference.",
                })
    return entries


def match_character_refs(prompt: str, narration: str = "", studio: str = "anime", max_refs: int = 3) -> list:
    st = "dharma" if "dharma" in str(studio or "").lower() else "anime"
    st_dir = CHARS_ROOT / st
    if not st_dir.exists():
        return []
    hay = f"{prompt or ''} {narration or ''}".lower()
    matched = []
    for entry in load_char_manifest(st):
        if not isinstance(entry, dict):
            continue
        fname = str(entry.get("file") or "").strip()
        if not fname:
            continue
        fpath = st_dir / fname
        if not fpath.exists() or fpath.stat().st_size < 2000:
            continue
        kws = entry.get("keywords") or []
        if isinstance(kws, str):
            kws = [k.strip() for k in kws.split(",") if k.strip()]
        if any(str(kw).strip().lower() in hay for kw in kws if str(kw).strip()):
            matched.append((entry, fpath))
            if len(matched) >= max_refs:
                break
    return matched


def _save_image_bytes(img_bytes: bytes, out_path: Path, aspect_ratio: str = "9:16") -> bool:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(img_bytes)).convert("RGB")
        w, h = im.size
        target_ratio = (16 / 9) if "16:9" in str(aspect_ratio) else (9 / 16)
        cur_ratio = w / max(1, h)
        if abs(cur_ratio - target_ratio) > 0.08:
            if cur_ratio > target_ratio:
                new_w = int(h * target_ratio)
                left = max(0, (w - new_w) // 2)
                im = im.crop((left, 0, left + new_w, h))
            else:
                new_h = int(w / target_ratio)
                top = max(0, (h - new_h) // 2)
                im = im.crop((0, top, w, top + new_h))
        if out_path.suffix.lower() in (".jpg", ".jpeg"):
            im.save(str(out_path), format="JPEG", quality=92)
        else:
            im.save(str(out_path), format="PNG")
        return out_path.exists() and out_path.stat().st_size > 8000
    except Exception:
        out_path.write_bytes(img_bytes)
        return out_path.exists() and out_path.stat().st_size > 8000


def try_generate_hybrid_image(
    prompt: str,
    out_path,
    studio: str = "anime",
    narration: str = "",
    shot_category: str = "",
    aspect_ratio: str = "9:16",
    force_paid: bool = False,
) -> bool:
    if not is_hybrid_enabled():
        return False

    low_p = str(prompt or "").lower()
    if any(k in low_p for k in ("strictly no people", "completely deserted", "empty walkway")):
        _STATE["skipped_env"] += 1
        return False

    cat_l = str(shot_category or "").strip().lower()
    if (not force_paid) and cat_l in ENV_ONLY_CATEGORIES:
        _STATE["skipped_env"] += 1
        print(f"🆓 [Hybrid Route] shot_category={cat_l} -> ใช้ Cloudflare FLUX (0 บาท)", flush=True)
        return False

    cap = get_budget_cap(studio)
    if _STATE["paid_count"] >= cap:
        _STATE["fallback_flux"] += 1
        print(f"🛑 [Budget Cap {cap}/{cap}] ครบโควตาภาพจ่ายเงินรอบนี้ -> ใช้ Cloudflare FLUX (0 บาท)", flush=True)
        return False

    refs = match_character_refs(prompt, narration=narration, studio=studio, max_refs=3)
    if (not refs) and (not force_paid):
        _STATE["skipped_env"] += 1
        return False

    api_key = get_paid_image_key()
    pref_model = os.environ.get("NANO_BANANA_MODEL", "gemini-3.1-flash-lite-image").strip()
    models_queue = list(dict.fromkeys([
        pref_model,
        "gemini-3.1-flash-lite-image",
        "gemini-3.1-flash-image",
        "gemini-2.5-flash-image",
    ]))

    parts = []
    ref_notes = []
    for idx, (entry, fpath) in enumerate(refs, start=1):
        mime = "image/jpeg" if fpath.suffix.lower() in (".jpg", ".jpeg") else "image/png"
        b64 = base64.b64encode(fpath.read_bytes()).decode("ascii")
        parts.append({"inlineData": {"mimeType": mime, "data": b64}})
        nm = entry.get("name") or entry.get("id") or f"Character {idx}"
        note = entry.get("visual_note") or "Keep exact face, hair, outfit, and colors."
        ref_notes.append(f"Reference Image #{idx} = {nm}: {note}")

    clean_prompt = re.sub(r"[\u0E00-\u0E7F]+", " ", str(prompt or "")).strip()
    ar_tag = "16:9" if "16:9" in str(aspect_ratio) else "9:16"
    ar_desc = "horizontal 16:9 cinematic widescreen" if ar_tag == "16:9" else "vertical 9:16 portrait frame"

    if ref_notes:
        full_prompt = (
            "STRICT CHARACTER CONSISTENCY INSTRUCTION:\n"
            + "\n".join(ref_notes)
            + "\nMatch the exact facial features, hairstyle, age, gender, species, and outfit from the attached reference image(s). "
            "Do NOT change their gender, age, hair color, or clothing. Strictly NO text, NO watermark, NO letters, NO speech bubbles.\n\n"
            f"SCENE TO GENERATE ({ar_desc}):\n{clean_prompt}"
        )
    else:
        full_prompt = f"Strictly NO text, NO watermark, NO letters. Generate ({ar_desc}): {clean_prompt}"

    parts.append({"text": full_prompt})
    p_out = Path(str(out_path))

    for mdl in models_queue:
        for use_img_cfg in (True, False):
            gen_cfg = {"responseModalities": ["IMAGE"]}
            if use_img_cfg:
                gen_cfg["imageConfig"] = {"aspectRatio": ar_tag}
            try:
                resp = requests.post(
                    f"{API_BASE}/{mdl}:generateContent?key={api_key}",
                    json={"contents": [{"parts": parts}], "generationConfig": gen_cfg},
                    timeout=65,
                )
                if resp.status_code == 200:
                    cands = resp.json().get("candidates") or []
                    img_b64 = None
                    for c in cands:
                        for prt in (c.get("content") or {}).get("parts") or []:
                            idata = prt.get("inlineData") or prt.get("inline_data") or {}
                            if idata.get("data") and str(idata.get("mimeType") or idata.get("mime_type") or "").startswith("image/"):
                                img_b64 = idata["data"]
                                break
                        if img_b64:
                            break
                    if img_b64:
                        raw_bytes = base64.b64decode(img_b64)
                        if _save_image_bytes(raw_bytes, p_out, aspect_ratio=ar_tag):
                            _STATE["paid_count"] += 1
                            est_thb = EST_THB_PER_IMAGE.get(mdl, 1.20)
                            tot_thb = _STATE["paid_count"] * est_thb
                            ref_names = ", ".join((e.get("id") or e.get("name") or "ref") for e, _ in refs)
                            print(
                                f"🍌 [V9.0 Nano Banana {_STATE['paid_count']}/{cap} | ~{tot_thb:.1f}฿] {mdl} "
                                f"ล็อกหน้า [{ref_names or 'prompt-only'}] -> {p_out.name}",
                                flush=True,
                            )
                            return True
                    break
                elif resp.status_code == 400 and use_img_cfg:
                    continue
                else:
                    msg = resp.text[:90].replace("\n", " ")
                    print(f"⚠️ [Nano Banana] {mdl} HTTP {resp.status_code}: {msg}", flush=True)
                    break
            except Exception as ex:
                safe_ex = re.sub(r"key=[A-Za-z0-9._-]+", "key=***", str(ex))[:80]
                print(f"⚠️ [Nano Banana] {mdl} err: {safe_ex}", flush=True)
                break

    _STATE["fallback_flux"] += 1
    return False
