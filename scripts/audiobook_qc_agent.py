# -*- coding: utf-8 -*-
# Anime-Studio-Factory V13.1 — Pre-Render AI QC Agent (Audio Acoustic QC + Gemini Vision Contact-Sheet QC)
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
import io
import json
import re
import time
import wave
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFont

API_BASE_GEMINI = "https://generativelanguage.googleapis.com/v1beta/models"


def _analyze_wav_health(wav_path: Path, text: str) -> Tuple[bool, str, float]:
    if not wav_path.exists() or wav_path.stat().st_size < 2500:
        return False, "ไฟล์เสียงหายหรือเล็กเกินไป", 0.0
    try:
        with wave.open(str(wav_path), "rb") as wf:
            fr = wf.getframerate() or 44100
            n_frames = wf.getnframes()
            sw = wf.getsampwidth()
            ch = wf.getnchannels() or 1
            raw = wf.readframes(n_frames)
        dur = n_frames / float(fr)
        if dur < 0.4:
            return False, f"เสียงสั้นผิดปกติ ({dur:.2f}s)", dur
        if sw == 2 and raw:
            samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            if ch > 1:
                samples = samples.reshape(-1, ch).mean(axis=1)
            rms = float(np.sqrt(np.mean(samples * samples) + 1e-12))
            rms_db = 20.0 * float(np.log10(rms + 1e-12))
            if rms_db < -42.0:
                return False, f"เสียงเงียบผิดปกติ (RMS {rms_db:.1f} dB)", dur
            frame_sz = max(1, int(fr * 0.05))
            n_win = len(samples) // frame_sz
            if n_win >= 10:
                blk = samples[: n_win * frame_sz].reshape(n_win, frame_sz)
                blk_rms = np.sqrt(np.mean(blk * blk, axis=1) + 1e-12)
                silent_ratio = float(np.mean(blk_rms < 0.004))
                if silent_ratio > 0.72 and dur > 3.0:
                    return False, f"ช่วงเงียบเกิน {silent_ratio * 100:.0f}% ({dur:.1f}s)", dur

        clean_len = len(re.sub(r"\s+", "", str(text or "")))
        if clean_len >= 25:
            min_exp = max(1.0, clean_len / 30.0)
            max_exp = max(25.0, clean_len / 1.8)
            if dur < min_exp:
                return False, f"เสียงอ่านขาดห้วน ({dur:.1f}s จาก {clean_len} ตัวอักษร)", dur
            if dur > max_exp:
                return False, f"เสียงยาวผิดปกติ/มีเสียงหลอน ({dur:.1f}s จาก {clean_len} ตัวอักษร)", dur
        return True, "OK", dur
    except Exception as ex:
        return False, f"อ่าน WAV ไม่ได้: {str(ex)[:60]}", 0.0


def qc_and_repair_audio_segments(
    seg_wavs: List[Path],
    seg_durs: List[float],
    seg_texts: List[str],
    resynth_fn: Optional[Callable[[int], Tuple[Path, float]]] = None,
    max_retries: int = 2,
) -> Dict[str, Any]:
    total = len(seg_wavs)
    failed_initial = []
    repaired = []
    still_bad = []

    for i in range(total):
        ok, reason, _ = _analyze_wav_health(seg_wavs[i], seg_texts[i] if i < len(seg_texts) else "")
        if ok:
            continue
        failed_initial.append({"idx": i + 1, "reason": reason})
        print(f"🔎 [Audio QC] ท่อน #{i + 1:03d} ไม่ผ่าน: {reason}", flush=True)
        fixed = False
        if resynth_fn is not None:
            for att in range(1, max_retries + 1):
                try:
                    print(f"🔧 [Audio QC Repair] ซ่อมเสียงท่อน #{i + 1:03d} รอบ {att}/{max_retries}...", flush=True)
                    new_wav, new_dur = resynth_fn(i)
                    ok2, reason2, _ = _analyze_wav_health(new_wav, seg_texts[i] if i < len(seg_texts) else "")
                    seg_wavs[i] = new_wav
                    seg_durs[i] = new_dur
                    if ok2:
                        repaired.append(i + 1)
                        fixed = True
                        print(f"✅ [Audio QC Repair] ท่อน #{i + 1:03d} ผ่านแล้ว ({new_dur:.1f}s)", flush=True)
                        break
                    reason = reason2
                except Exception as ex:
                    reason = str(ex)[:70]
        if not fixed:
            still_bad.append({"idx": i + 1, "reason": reason})

    summary = {
        "total_segments": total,
        "initial_failed": len(failed_initial),
        "repaired": repaired,
        "still_bad": still_bad,
    }
    print(
        f"🎙️ [Audio QC Summary] ทั้งหมด {total} ท่อน | ผ่านทันที {total - len(failed_initial)} | ซ่อมผ่าน {len(repaired)} | ยังมีปัญหา {len(still_bad)}",
        flush=True,
    )
    return summary


def _make_contact_sheet_b64(tile_items: List[Tuple[int, Path]], is_landscape: bool) -> str:
    cols = 1 if len(tile_items) == 1 else 2
    rows = (len(tile_items) + cols - 1) // cols
    tw, th = (640, 360) if is_landscape else (360, 640)
    pad = 8
    canvas = Image.new("RGB", (cols * tw + (cols + 1) * pad, rows * th + (rows + 1) * pad), (24, 24, 28))
    dr = ImageDraw.Draw(canvas)

    for pos, (shot_no, img_p) in enumerate(tile_items):
        r_i, c_i = divmod(pos, cols)
        x0 = pad + c_i * (tw + pad)
        y0 = pad + r_i * (th + pad)
        try:
            im = Image.open(img_p).convert("RGB").resize((tw, th), Image.LANCZOS)
            canvas.paste(im, (x0, y0))
        except Exception:
            dr.rectangle((x0, y0, x0 + tw, y0 + th), fill=(60, 20, 20))
        _lbl_font = None
        for _fp in (
            Path(__file__).resolve().parent.parent / "_fonts" / "Kanit-Bold.ttf",
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
            Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
        ):
            if _fp.exists():
                try:
                    _lbl_font = ImageFont.truetype(str(_fp), 28)
                    break
                except Exception:
                    pass
        dr.rectangle((x0 + 6, y0 + 6, x0 + 96, y0 + 44), fill=(16, 16, 20), outline=(255, 232, 110), width=2)
        dr.text((x0 + 14, y0 + 8), f"#{shot_no}", fill=(255, 240, 120), font=_lbl_font)

    buf = io.BytesIO()
    canvas.save(buf, format="JPEG", quality=88, optimize=True)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _extract_candidate_text(payload: Dict[str, Any]) -> Tuple[str, str]:
    cands = payload.get("candidates") or []
    if not cands:
        fb = payload.get("promptFeedback") or {}
        br = str(fb.get("blockReason") or "").strip()
        return "", (f"blocked:{br}" if br else "empty_candidates")
    c0 = cands[0] or {}
    finish = str(c0.get("finishReason") or "").strip()
    parts = (c0.get("content") or {}).get("parts") or []
    texts: List[str] = []
    for pt in parts:
        if not isinstance(pt, dict):
            continue
        if pt.get("thought") is True:
            continue
        t = pt.get("text")
        if isinstance(t, str) and t.strip():
            texts.append(t)
    return "\n".join(texts).strip(), finish


def _parse_json_strict(raw_t: str) -> Tuple[Any, bool]:
    txt = str(raw_t or "").strip()
    if not txt:
        return None, False
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt, flags=re.IGNORECASE).strip()
    try:
        return json.loads(cleaned), True
    except Exception:
        pass
    dec = json.JSONDecoder()
    for m in re.finditer(r"[\[{]", cleaned):
        try:
            obj, _end = dec.raw_decode(cleaned[m.start():])
            if isinstance(obj, (list, dict)):
                return obj, True
        except Exception:
            continue
    return None, False


def _extract_json_payload(raw_t: str) -> Any:
    obj, ok = _parse_json_strict(raw_t)
    return obj if ok else []


def _compose_flux_prompt(base_fix: str, attire_guard: str, style_suffix: str, max_len: int = 910) -> str:
    clean_base = re.sub(r"\s+", " ", str(base_fix or "")).strip(" ,.")
    clean_att = re.sub(r"\s+", " ", str(attire_guard or "")).strip(" ,.")
    clean_sty = re.sub(r"\s+", " ", str(style_suffix or "")).strip(" ,.")
    tail_parts = [p for p in (clean_att, clean_sty) if p]
    if "no text" not in clean_sty.lower():
        tail_parts.append("no text, no watermark")
    tail = ", ".join(tail_parts)
    if len(tail) >= max_len - 40:
        tail = tail[:max_len - 40].rsplit(" ", 1)[0].strip(" ,.")
    budget = max(40, max_len - len(tail) - 2)
    if len(clean_base) > budget:
        clean_base = clean_base[:budget].rsplit(" ", 1)[0].strip(" ,.")
    return f"{clean_base}, {tail}"[:max_len].strip(" ,.")


def _redact_err(msg: Any) -> str:
    s = str(msg or "")
    s = re.sub(r"key=[A-Za-z0-9._-]+", "key=***", s)
    s = re.sub(r"AIza[A-Za-z0-9_-]{20,}", "AIza***", s)
    return s[:120]


def _vision_inspect_grid(
    tile_items: List[Tuple[int, Path]],
    excerpts_by_shot: Dict[int, str],
    is_book: bool,
    is_landscape: bool,
    keys: List[str],
    dead_pairs: set,
    batch_idx: int,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    b64_grid = _make_contact_sheet_b64(tile_items, is_landscape=is_landscape)
    shot_nums = [sn for sn, _ in tile_items]
    ctx_lines = "\n".join(
        f"- Shot #{sn}: {excerpts_by_shot.get(sn, '(calm ambient transition)')[:160]}"
        for sn in shot_nums
    )
    if is_book:
        style_rule = (
            "1) STYLE: Must look like a soft warm muted wax-crayon / oil-pastel storybook illustration on textured cream paper. "
            "REJECT if it looks like a real photograph, photorealistic human photo, glossy 3D CGI, dark horror, or harsh neon.\n"
            "2) PEOPLE, MODESTY & ANATOMY: People are ALLOWED when they fit the narration. "
            "Inspect hands, arms, legs, feet, and faces at ANY distance (wide, medium, or close-up): "
            "REJECT bare back/shoulders, strapless or revealing clothes, melted/distorted faces, extra or missing limbs/fingers, "
            "twisted/merged legs or feet, or unnatural gripping hands.\n"
        )
    else:
        style_rule = (
            "1) STYLE: Must look like a soft warm muted wax-crayon / oil-pastel storybook illustration of a serene ancient Buddhist setting "
            "(Indian/Thai forest monastery, Bodhi tree, sandstone stupa, lotus pond, clay oil lamps) on textured cream paper. "
            "REJECT if it looks like a real photograph, photorealistic CGI, glossy digital art, Chinese red lanterns, modern clothes, dark horror, or harsh neon.\n"
            "2) PEOPLE, MODESTY & ANATOMY: People/monks are ALLOWED when fitting the narration. "
            "Inspect hands, arms, legs, feet, and faces at ANY distance (wide, medium, or close-up): "
            "REJECT distorted faces, extra or missing limbs/fingers, twisted/merged legs or feet, "
            "unnatural gripping hands, bare back/shoulders, or inappropriate/revealing clothing.\n"
        )

    prompt = (
        f"You are a strict Art Director QA inspecting a high-detail labeled contact sheet containing shots {shot_nums}.\n"
        f"Check EVERY numbered panel carefully against ALL rules:\n"
        f"{style_rule}"
        f"3) PROPS, FRAMING & PERSPECTIVE: REJECT unexplained or random objects held in a character's hand "
        f"(e.g., mystery black stick, remote, tube, phone, melted tool that does not match the narration), "
        f"meaningless/floating blobs, merged objects, broken perspective, or awkwardly cropped heads/bodies.\n"
        f"4) CLEANLINESS: REJECT garbled text, gibberish letters, logos, or watermarks.\n"
        f"5) RELEVANCE: REJECT if the scene clashes badly with the Thai narration excerpt below.\n\n"
        f"Thai narration per shot:\n{ctx_lines}\n\n"
        f"Return ONLY a JSON array for shots that FAILED (return [] ONLY if ALL panels truly pass every rule!).\n"
        f"Each failed item must be:\n"
        f'{{"shot": <number>, "reason": "<short Thai/English reason>", "fix_prompt": "<better English warm wax-crayon storybook scene prompt; people allowed if dressed modestly in full-coverage attire, calm medium/wide framing, empty relaxed hands or hands resting out of sight>"}}'
    )

    models = ("gemini-4-helium", "gemini-3.8-flash", "gemini-2.5-flash", "gemini-3.1-flash-lite")
    rot_keys = keys[batch_idx % len(keys):] + keys[:batch_idx % len(keys)] if keys else []
    if not rot_keys:
        return [], {"ok": False, "model": "", "error": "no_keys"}

    last_err = "all_attempts_failed"
    for mdl in models:
        transient_fails = 0
        for key in rot_keys:
            if (mdl, key) in dead_pairs:
                continue
            if transient_fails >= 2:
                last_err = f"{mdl}:transient_limit"
                break
            try:
                r = requests.post(
                    f"{API_BASE_GEMINI}/{mdl}:generateContent?key={key}",
                    json={
                        "contents": [{
                            "parts": [
                                {"text": prompt},
                                {"inlineData": {"mimeType": "image/jpeg", "data": b64_grid}},
                            ]
                        }],
                        "generationConfig": {
                            "temperature": 0.2,
                            "maxOutputTokens": 4096,
                            "responseMimeType": "application/json",
                        },
                    },
                    timeout=45,
                )
                if r.status_code == 404:
                    last_err = f"{mdl}:HTTP404"
                    for k_all in keys:
                        dead_pairs.add((mdl, k_all))
                    break
                if r.status_code in (429, 403):
                    last_err = f"{mdl}:HTTP{r.status_code}"
                    dead_pairs.add((mdl, key))
                    time.sleep(0.6)
                    continue
                if r.status_code in (500, 502, 503, 504):
                    transient_fails += 1
                    last_err = f"{mdl}:HTTP{r.status_code}"
                    time.sleep(0.6)
                    continue
                if r.status_code != 200:
                    last_err = f"{mdl}:HTTP{r.status_code}"
                    continue

                raw_t, finish = _extract_candidate_text(r.json())
                if not raw_t:
                    last_err = f"{mdl}:{finish or 'empty_text'}"
                    continue
                if finish == "MAX_TOKENS":
                    last_err = f"{mdl}:MAX_TOKENS"
                    continue
                parsed, parse_ok = _parse_json_strict(raw_t)
                if not parse_ok:
                    last_err = f"{mdl}:bad_json"
                    continue
                if isinstance(parsed, dict):
                    if "shot" in parsed:
                        parsed = [parsed]
                    else:
                        extracted = None
                        for dk in ("failed", "issues", "shots", "panels"):
                            if isinstance(parsed.get(dk), list):
                                extracted = parsed[dk]
                                break
                        if extracted is None:
                            last_err = f"{mdl}:unexpected_dict_keys"
                            continue
                        parsed = extracted
                if not isinstance(parsed, list):
                    last_err = f"{mdl}:non_list_json"
                    continue

                valid_set = set(shot_nums)
                cleaned: List[Dict[str, Any]] = []
                for it in parsed:
                    if not isinstance(it, dict):
                        continue
                    try:
                        sn = int(re.sub(r"[^\d]", "", str(it.get("shot", ""))))
                    except Exception:
                        continue
                    if sn in valid_set:
                        cleaned.append({
                            "shot": sn,
                            "reason": str(it.get("reason") or "QC rejected")[:120],
                            "fix_prompt": str(it.get("fix_prompt") or "").strip(),
                        })
                return cleaned, {"ok": True, "model": mdl, "error": ""}
            except Exception as ex:
                transient_fails += 1
                last_err = f"{mdl}:{type(ex).__name__}:{_redact_err(ex)}"
                continue
    return [], {"ok": False, "model": "", "error": last_err}


def qc_and_repair_shots_vision(
    shot_jpgs: List[Path],
    buckets: List[str],
    style_suffix: str,
    safe_fallback_p: str,
    is_book: bool,
    width: int,
    height: int,
    keys: List[str],
    smc: Any,
    max_rounds: int = 2,
    max_repairs_per_round: int = 12,
) -> Dict[str, Any]:
    if not keys or not shot_jpgs:
        print("ℹ️ [Vision QC] ข้าม (ไม่มี Gemini Key หรือไม่มีภาพ)", flush=True)
        return {
            "enabled": False,
            "status": "SKIPPED",
            "checked": 0,
            "grids_total": 0,
            "grids_ok": 0,
            "grids_failed": 0,
            "repaired_count": 0,
            "repaired_shots": [],
            "uninspected_shots": [],
            "still_bad": [],
            "api_errors": [],
            "models_used": [],
        }

    excerpts_by_shot = {i + 1: (buckets[i] if i < len(buckets) else "") for i in range(len(shot_jpgs))}
    dead_pairs: set = set()
    to_check = list(range(1, len(shot_jpgs) + 1))
    repaired_history: List[Dict[str, Any]] = []
    api_errors: List[str] = []
    models_used: List[str] = []
    uninspected_shots: List[int] = []
    still_bad: List[Dict[str, Any]] = []
    init_grids_total = 0
    init_grids_ok = 0
    init_grids_failed = 0
    recheck_grids_ok = 0
    recheck_grids_failed = 0

    for rnd in range(1, max_rounds + 1):
        if not to_check:
            break
        grid_size = 4
        batches = [to_check[gi:gi + grid_size] for gi in range(0, len(to_check), grid_size)]
        print(f"👁️ [Vision QC รอบ {rnd}/{max_rounds}] ตรวจภาพ {len(to_check)} ช็อต ({len(batches)} กริด)...", flush=True)
        failed_all: List[Dict[str, Any]] = []
        rnd_ok = 0
        rnd_fail = 0

        for b_i, batch_nums in enumerate(batches, start=1):
            tiles = [(sn, shot_jpgs[sn - 1]) for sn in batch_nums if shot_jpgs[sn - 1].exists()]
            if not tiles:
                continue
            issues, meta = _vision_inspect_grid(
                tiles,
                excerpts_by_shot,
                is_book=is_book,
                is_landscape=(width >= height),
                keys=keys,
                dead_pairs=dead_pairs,
                batch_idx=(rnd * 10 + (b_i - 1)),
            )
            if meta.get("ok"):
                rnd_ok += 1
                mdl = str(meta.get("model") or "")
                if mdl and mdl not in models_used:
                    models_used.append(mdl)
                if issues:
                    print(f"🚨 [Vision QC R{rnd} Grid {b_i}/{len(batches)} {batch_nums}] {mdl} -> พบไม่ผ่าน {len(issues)} ภาพ", flush=True)
                    failed_all.extend(issues)
                else:
                    print(f"✅ [Vision QC R{rnd} Grid {b_i}/{len(batches)} {batch_nums}] {mdl} -> ผ่านครบ", flush=True)
            else:
                rnd_fail += 1
                err_txt = str(meta.get("error") or "unknown")
                api_errors.append(f"R{rnd}G{b_i}:{err_txt}")
                print(f"⚠️ [Vision QC R{rnd} Grid {b_i}/{len(batches)} {batch_nums}] API ล้มเหลว ({err_txt}) — ไม่นับว่าผ่าน!", flush=True)
                if rnd == 1:
                    uninspected_shots.extend(batch_nums)

        if rnd == 1:
            init_grids_total = len(batches)
            init_grids_ok = rnd_ok
            init_grids_failed = rnd_fail
        else:
            recheck_grids_ok += rnd_ok
            recheck_grids_failed += rnd_fail

        if rnd_ok == 0 and rnd_fail > 0:
            print(f"❌ [Vision QC รอบ {rnd}] ตรวจไม่สำเร็จทุกกริด ({rnd_fail}/{len(batches)}) -> หยุดรอบนี้ (ไม่ถือว่าผ่าน QC)", flush=True)
            break
        if not failed_all:
            if rnd_fail == 0:
                print(f"✅ [Vision QC รอบ {rnd}] ผ่านครบทุกช็อตที่ตรวจจริง! ({rnd_ok}/{len(batches)} กริด)", flush=True)
            else:
                print(f"⚠️ [Vision QC รอบ {rnd}] ไม่พบภาพพังในกริดที่ตรวจได้ ({rnd_ok}/{len(batches)} กริด), แต่มี {rnd_fail} กริดตรวจไม่สำเร็จ", flush=True)
            break

        if rnd == max_rounds:
            still_bad = list(failed_all)
            break

        failed_capped = failed_all[:max_repairs_per_round]
        if len(failed_all) > max_repairs_per_round:
            still_bad = list(failed_all[max_repairs_per_round:])
        print(f"🔧 [Vision QC รอบ {rnd}] พบภาพไม่ผ่าน {len(failed_all)} ช็อต -> เจนซ่อมใหม่ {len(failed_capped)} ช็อต", flush=True)
        for it in failed_capped:
            print(f"  • Shot #{it['shot']:02d}: {it['reason']}", flush=True)

        next_check: List[int] = []
        attire_guard = (
            "if people appear they wear modest comfortable full-sleeve casual clothing, natural medium or wide framing, empty relaxed hands or hands resting out of sight"
            if is_book else
            "if people appear they wear modest full-coverage traditional robes, natural medium or wide framing"
        )
        with ThreadPoolExecutor(max_workers=min(4, max(1, len(failed_capped)))) as pool:
            futs = {}
            for it in failed_capped:
                sn = it["shot"]
                base_fix = it["fix_prompt"] or safe_fallback_p
                full_fix = _compose_flux_prompt(base_fix, attire_guard, style_suffix, max_len=910)
                out_p = shot_jpgs[sn - 1]
                futs[pool.submit(smc.generate_flux_image_failfast, full_fix, out_p, (width, height), sn + rnd * 100, 40, safe_fallback_p)] = (sn, it["reason"])
            for fut in as_completed(futs):
                sn, rsn = futs[fut]
                try:
                    ok_reg = bool(fut.result())
                    repaired_history.append({"round": rnd, "shot": sn, "reason": rsn, "regenerated": ok_reg})
                    if ok_reg:
                        next_check.append(sn)
                except Exception as ex:
                    print(f"⚠️ [Vision QC Repair #{sn:02d}] เจนใหม่ไม่สำเร็จ: {_redact_err(ex)}", flush=True)
        to_check = sorted(set(next_check))

    if init_grids_ok == 0:
        status = "API_FAILED"
    elif init_grids_failed > 0 or recheck_grids_failed > 0:
        status = "PARTIAL"
    else:
        status = "OK"

    summary = {
        "enabled": True,
        "status": status,
        "checked": len(shot_jpgs) - len(set(uninspected_shots)),
        "total_shots": len(shot_jpgs),
        "grids_total": init_grids_total,
        "grids_ok": init_grids_ok,
        "grids_failed": init_grids_failed,
        "recheck_grids_ok": recheck_grids_ok,
        "recheck_grids_failed": recheck_grids_failed,
        "repaired_count": len(repaired_history),
        "repaired_shots": repaired_history,
        "uninspected_shots": sorted(set(uninspected_shots)),
        "still_bad": still_bad,
        "models_used": models_used,
        "api_errors": api_errors[:10],
    }
    print(
        f"👁️ [Vision QC Summary] status={status} | กริดรอบแรก {init_grids_ok}/{init_grids_total} "
        f"| ตรวจจริง {summary['checked']}/{len(shot_jpgs)} ภาพ | เจนซ่อม {len(repaired_history)} ครั้ง "
        f"| ค้างตรวจไม่ได้ {len(summary['uninspected_shots'])} ภาพ | ค้างไม่ผ่าน {len(still_bad)} ภาพ {[x['shot'] for x in still_bad] if still_bad else ''} | โมเดล {models_used or 'none'}",
        flush=True,
    )
    return summary
