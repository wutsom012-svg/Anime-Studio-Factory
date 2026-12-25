
# === V7.0 Paid-First Gemini Key Injector ===
def _v7_apply_paid_first_keys():
    import os
    paid = (os.environ.get("DHARMA_LLM_KEY") or "").strip()
    prio = str(os.environ.get("KEY_PRIORITY", "FREE_ONLY")).strip().upper()
    allow_paid = (prio == "PAID_FIRST") or (str(os.environ.get("ALLOW_PAID_KEY", "false")).strip().lower() in ("1", "true", "yes"))
    existing = [k.strip() for k in (os.environ.get("GEMINI_API_KEYS") or "").replace("\n", ",").split(",") if k.strip() and k.strip() != paid]
    if allow_paid and paid:
        ordered = ([paid] + existing) if prio == "PAID_FIRST" else (existing + [paid])
        os.environ["GEMINI_API_KEYS"] = ",".join(ordered)
        print(f"💳 [Paid Opt-In] ใช้โหมด {prio} (ฟรี {len(existing)} + Paid ...{paid[-4:]})", flush=True)
    else:
        os.environ["GEMINI_API_KEYS"] = ",".join(existing)
        if os.environ.get("GEMINI_API_KEY", "").strip() == paid and paid:
            os.environ["GEMINI_API_KEY"] = existing[0] if existing else ""
        print(f"🆓 [V8.6 STRICT FREE-ONLY] ใช้เฉพาะคีย์ฟรี {len(existing)} คีย์ (ล็อกบล็อกคีย์ Paid 100% — 0 บาท!)", flush=True)

_v7_apply_paid_first_keys()
# ===========================================

import os
import re
import sys
import json
import time
import requests

GAS_URL = os.getenv("GAS_URL", "").strip()
RAW_KEYS = os.getenv("GEMINI_API_KEYS", "").strip()
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-4-helium").strip()
EP_OVERRIDE = os.getenv("EP_OVERRIDE", "").strip()
CUSTOM_CONTENT = os.getenv("CUSTOM_CONTENT", "").strip()
TARGET_DURATION = os.getenv("TARGET_DURATION", "ภายใน 1 นาที (8-9 ซีน ~45-55 วิ)").strip()

def write_gh_env(k, v):
    gh_env = os.getenv("GITHUB_ENV")
    if gh_env:
        with open(gh_env, "a", encoding="utf-8") as f:
            f.write(f"{k}={v}\n")

def extract_num(text):
    m = re.search(r"(\d+)", str(text or ""))
    return int(m.group(1)) if m else None

def get_duration_rules(dur_label: str):
    if "3 - 5 นาที" in dur_label or "3-5" in dur_label:
        return (
            "34–40 ซีน (ซอยถี่เปลี่ยนภาพไว)",
            "50–70 ตัวอักษรต่อซีน (แค่ 1 ประโยคกระชับต่อซีน ห้ามติดเป็นพรวน! รวมทั้งตอน ~2,000–2,600 ตัวอักษร)",
            "เล่าเนื้อเรื่องต่อเนื่องละเอียด 3–4 นาที โดยซอยภาพเปลี่ยนทุก 4–5 วินาที ให้ซับอ่านง่ายแค่ 1–2 บรรทัด"
        )
    if "2 - 3 นาที" in dur_label or "2-3" in dur_label:
        return (
            "24–28 ซีน (ซอยถี่เปลี่ยนภาพไว)",
            "45–65 ตัวอักษรต่อซีน (แค่ 1 ประโยคกระชับต่อซีน ห้ามติดเป็นพรวน! รวมทั้งตอน ~1,250–1,650 ตัวอักษร)",
            "เล่าเนื้อเรื่องต่อเนื่อง 2–2.5 นาที เปลี่ยนภาพทุก 4 วินาที ซับสั้น 1–2 บรรทัด"
        )
    if "30 วินาที" in dur_label:
        return (
            "8–9 ซีน (ซอยถี่เปลี่ยนภาพไว)",
            "38–52 ตัวอักษรต่อซีน (1 ประโยคสั้น รวมทั้งตอน ~340–440 ตัวอักษร)",
            "เล่ากระชับเปลี่ยนภาพไวทุก 3.5 วิ จบใน ~30–35 วินาที"
        )
    return (
        "14–16 ซีน (ซอยถี่สไตล์อนิเมะรีแคป!)",
        "42–60 ตัวอักษรต่อซีน (บังคับแค่ 1 ประโยคสั้นกระชับต่อ 1 ซีน ห้ามติดเป็นพรวน 3 บรรทัด! รวมทั้งตอน ~680–860 ตัวอักษร)",
        "คุมความยาวรวม 52–65 วินาทีเต็ม โดยซอยเหตุการณ์เป็น 14–16 ช็อต เปลี่ยนภาพใหม่ทุก 3.5–4.5 วินาที ซับบนจอไม่เกิน 1–2 บรรทัด"
    )

def clean_json_text(raw: str) -> str:
    txt = str(raw or "").strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:json)?\s*", "", txt, flags=re.IGNORECASE)
        txt = re.sub(r"\s*```$", "", txt)
    return txt.strip()


def _build_prev_episode_context(episodes: list, recaps: list, target_num: int) -> str:
    if not target_num or target_num <= 1:
        return "(ตอนที่ 1 — เริ่มต้นเรื่องใหม่)"
    prev_n = target_num - 1
    parts = []

    # 0) Story So Far: สรุปเหตุการณ์ย้อนหลัง 3-4 ตอนก่อนหน้า (EP.N-4 .. EP.N-2) เพื่อไม่ให้ลืมปมเก่า
    earlier_lines = []
    for idx, r in enumerate(recaps or [], start=1):
        rn = extract_num(r.get("chapter_title")) or idx
        if max(1, target_num - 4) <= rn < prev_n:
            s_txt = re.sub(r"\s+", " ", str(r.get("summary") or "")).strip()
            if s_txt:
                earlier_lines.append(f"  • EP.{rn}: {s_txt[:160]}")
    if earlier_lines:
        parts.append("- ภาพรวมเหตุการณ์ก่อนหน้า (Story So Far — จำปมสำคัญไว้ห้ามขัดแย้ง):\n" + "\n".join(earlier_lines[-3:]))

    # 1) เหตุการณ์เต็มของตอนที่แล้ว (EP.N-1) จากแท็บ video_series
    for ep in reversed(episodes or []):
        ep_str = str(ep.get("ep_number", "")).strip().upper()
        if ep_str.startswith("CLIP"):
            continue
        if extract_num(ep_str) == prev_n:
            ep_title = str(ep.get("episode_title") or "").strip()
            if ep_title:
                parts.append(f"- ชื่อตอนก่อนหน้า (EP.{prev_n}): {ep_title}")
            raw_j = str(ep.get("scenes_code_json") or "").strip()
            prev_scenes = []
            if raw_j:
                try:
                    parsed = json.loads(raw_j)
                    prev_scenes = parsed.get("scenes", []) if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
                except Exception:
                    pass
            if prev_scenes:
                tail_lines = []
                for sc in prev_scenes[-3:]:
                    n_txt = str(sc.get("narration") or "").strip()
                    if n_txt:
                        tail_lines.append(f"  [ซีน {sc.get('scene_no', '')}] {n_txt}")
                if tail_lines:
                    parts.append("- เหตุการณ์ 3 ซีนสุดท้ายของตอนก่อนหน้า (ต้องเล่าต่อจากตรงนี้ทันที!):\n" + "\n".join(tail_lines))
                img_refs = [str(sc.get("image_prompt") or "").strip()[:180] for sc in prev_scenes[:2] if str(sc.get("image_prompt") or "").strip()]
                if img_refs:
                    parts.append("- สไตล์/รูปลักษณ์ภาพจากตอนก่อนหน้า (คุมให้เหมือนเดิม):\n  " + "\n  ".join(img_refs))
            else:
                vs = [ln.strip() for ln in str(ep.get("voice_script") or "").splitlines() if ln.strip()]
                if vs:
                    parts.append("- บทท้ายตอนก่อนหน้า:\n  " + "\n  ".join(vs[-3:]))
            break

    # 2) เรื่องย่อตอนก่อนหน้า (EP.N-1)
    for idx, r in enumerate(recaps or [], start=1):
        if (extract_num(r.get("chapter_title")) or idx) == prev_n:
            prev_sum = str(r.get("summary") or "").strip()
            if prev_sum:
                parts.append(f"- สรุปเนื้อเรื่องย่อตอนก่อนหน้า ({r.get('chapter_title', f'EP.{prev_n}')}): {prev_sum[:500]}")
            break
    return "\n".join(parts) if parts else f"(ต่อจากตอนที่ {prev_n})"


def _format_relevant_characters(characters: list, recap_summary: str = "", prev_ctx: str = "", max_chars: int = 20) -> str:
    # V8.9: ไม่ตัดทิ้งแค่ 8 คน! คัดตัวละครที่ชื่อโผล่ในตอนปัจจุบัน/ตอนก่อนหน้าขึ้นมาก่อน + รองรับคอลัมน์ visual_anchor
    if not characters:
        return "- ตามเนื้อเรื่องย่อ"
    haystack = f"{recap_summary or ''} {prev_ctx or ''}"
    featured, others = [], []
    for c in characters:
        if not isinstance(c, dict):
            continue
        nm = str(c.get("name") or "").strip()
        if not nm:
            continue
        if nm in haystack:
            featured.append(c)
        else:
            others.append(c)
    picked = (featured + others)[:max_chars]
    lines = []
    for c in picked:
        nm = str(c.get("name") or "").strip()
        gd = str(c.get("gender") or "-").strip()
        rl = str(c.get("role") or "-").strip()
        tr = str(c.get("traits") or "-").strip()
        va = str(c.get("visual_anchor") or c.get("appearance") or c.get("visual_prompt") or "").strip()
        line = f"- {nm} (เพศ: {gd}, บทบาท: {rl}): {tr}"
        if va:
            line += f" | [LOCK VISUAL EN: {va}]"
        lines.append(line)
    return "\n".join(lines) if lines else "- ตามเนื้อเรื่องย่อ"


def _extract_gemini_non_thought_text(payload: dict) -> str:
    parts = (((payload.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
    return "\n".join(
        p.get("text", "") for p in parts if isinstance(p, dict) and p.get("thought") is not True and p.get("text")
    ).strip()


def _v89_retry_503_rescue(prompt: str, keys: list, api_base: str) -> dict | None:
    # V8.9: ถ้าทุกโมเดลเจอ HTTP 503 ช่วงพีค -> พัก 18 วิแล้วลองใหม่ด้วย gemini-3.1-flash-lite + 2.5-flash
    import time as _time
    if not keys:
        return None
    print("⏳ [V8.9 503-Rescue] เซิร์ฟเวอร์ Google หนาแน่น -> พัก 18 วิแล้วลองใหม่ด้วยสายเบา (2.5-flash-lite)...", flush=True)
    _time.sleep(18)
    for mdl in ("gemini-3.1-flash-lite", "gemini-2.5-flash", "gemini-flash-latest"):
        for idx, key in enumerate(keys[:4], start=1):
            try:
                print(f"🔁 [503-Rescue] ลอง {mdl} key #{idx}/{len(keys)}...", flush=True)
                r = requests.post(
                    f"{api_base}/{mdl}:generateContent?key={key}",
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"temperature": 0.65, "responseMimeType": "application/json"},
                    },
                    timeout=55,
                )
                if r.status_code == 200:
                    raw = _extract_gemini_non_thought_text(r.json())
                    obj = json.loads(clean_json_text(raw))
                    if isinstance(obj, dict) and (obj.get("scenes") or []):
                        print(f"✅ [503-Rescue สำเร็จด้วย {mdl} key #{idx}] {len(obj['scenes'])} ซีน!", flush=True)
                        return obj
                elif r.status_code in (429, 503):
                    print(f"⚠️ [503-Rescue] {mdl} key #{idx} HTTP {r.status_code}", flush=True)
                    _time.sleep(3)
            except Exception as ex:
                safe_ex = re.sub(r"key=[A-Za-z0-9._-]+", "key=***", str(ex))
                print(f"⚠️ [503-Rescue] {mdl} key #{idx}: {safe_ex[:90]}", flush=True)
    return None


def _load_anime_vendor_prompt_pack(max_chars: int = 2800) -> str:
    try:
        import sys as _sys
        from pathlib import Path as _Path
        _sd = str(_Path(__file__).resolve().parent)
        if _sd not in _sys.path:
            _sys.path.insert(0, _sd)
        from vendor_craft_loader import load_3stage_vendor_packs, load_serial_continuity_vendor_pack
        s1, s2, _ = load_3stage_vendor_packs("ANIME_RECAP")
        cont = load_serial_continuity_vendor_pack(max_chars=1200)
        combined = (cont + "\n\n" + s1 + "\n\n" + s2).strip()
        return combined[:max_chars]
    except Exception as e:
        print(f"⚠️ anime vendor loader warning: {e}", flush=True)
        return ""


def _get_time_aware_models(primary_heavy: str = "gemini-4-helium", for_judge: bool = False) -> list:
    from datetime import datetime, timezone, timedelta
    now_th = datetime.now(timezone(timedelta(hours=7)))
    heavy_in = str(primary_heavy or "gemini-4-helium").strip()
    if heavy_in in ("gemini-4-argon", "gemini-4-neon", "gemini-4-carbon", "gemini-2.5-pro", "gemini-3.1-flash-lite"):
        heavy_in = "gemini-4-helium"
    tag = "Judge" if for_judge else "Pass 1"
    if for_judge:
        order = list(dict.fromkeys(["gemini-4-helium", "gemini-3.8-flash", "gemini-3.1-flash-lite", "gemini-2.5-flash"]))
    else:
        order = list(dict.fromkeys(["gemini-4-helium", "gemini-3.8-flash", "gemini-3.1-flash-lite", heavy_in, "gemini-2.5-flash"]))
    print(f"⚡ [V12.0 Helium-24H {tag}] เวลาไทย {now_th.strftime('%H:%M')} น. -> คิวโมเดล: {' -> '.join(order)}", flush=True)
    return order

# === [V8.9.6 PARALLEL_RACE START] ===
_V896_HEAVY_WAIT_SEC = 25.0
_V896_FLASH_DELAY_SEC = 3.0

def _v896_parallel_race_generate(prompt_text: str, keys: list, api_base: str, for_judge: bool = False, temperature: float = 0.7):
    import concurrent.futures as _cf
    import random as _rnd
    import threading as _th
    import time as _time
    from datetime import datetime as _dt, timezone as _tz, timedelta as _td

    if not keys:
        return None, []

    # 1) สุ่มสลับคีย์ทุกรอบ เพื่อกระจายโควตาเท่าๆ กันครบทั้ง 8 คีย์ (ไม่กระจุกคีย์ #1-#3)
    indexed_pool = [(i + 1, k) for i, k in enumerate(keys)]
    _rnd.shuffle(indexed_pool)

    def _pick(pos):
        return indexed_pool[pos % len(indexed_pool)]

    now_th = _dt.now(_tz(_td(hours=7)))
    is_morning = True  # V12.0: Helium-First 24 ชม.
    tag = "Pass 2 Judge" if for_judge else "Pass 1 Storyboard"
    if for_judge:
        p1, p2, p3 = _pick(0), _pick(1), _pick(2)
        used_items = [p1, p2, p3]
        race_plan = [
            ("gemini-4-helium", p1[0], p1[1], 1, 0.0),
            ("gemini-3.8-flash", p2[0], p2[1], 2, 0.0),
            ("gemini-3.1-flash-lite", p3[0], p3[1], 3, _V896_FLASH_DELAY_SEC),
        ]
        wait_cap = 16.0
    else:
        p1, p2, p3 = _pick(0), _pick(1), _pick(2)
        used_items = [p1, p2, p3]
        race_plan = [
            ("gemini-4-helium", p1[0], p1[1], 1, 0.0),
            ("gemini-3.8-flash", p2[0], p2[1], 2, 0.0),
            ("gemini-3.1-flash-lite", p3[0], p3[1], 3, _V896_FLASH_DELAY_SEC),
        ]
        wait_cap = 18.0
    plan_parts = [f"{m}(K#{ki}{f' +{dl:.0f}s' if dl > 0 else ''})" for m, ki, _, _, dl in race_plan]
    print(f"🏎️ [V12.0 Parallel Race {tag}] {now_th.strftime('%H:%M')} น. (Helium-24H) -> {' | '.join(plan_parts)} [รอลุ้นสูงสุด {wait_cap:.0f}s]", flush=True)

    # เรียงคีย์ที่ยังไม่ได้ใช้ (อีก 5-6 คีย์) ขึ้นหน้าสุดเผื่อ fallback หรือ Pass ถัดไป
    used_set = {k for _, k in used_items}
    remaining_keys = [k for _, k in indexed_pool if k not in used_set] + [k for _, k in used_items]

    results = {}
    errors = {}
    lock = _th.Lock()
    state_changed = _th.Event()
    wake_insurance = _th.Event()
    stop_race = _th.Event()
    t0 = _time.monotonic()

    total_prios = {pr for _, _, _, pr, _ in race_plan}
    last_p = max(total_prios)
    heavy_prios = {pr for pr in total_prios if pr < last_p}

    def _call_one(mdl: str, k_idx: int, api_key: str, prio: int, delay: float):
        if delay > 0:
            wake_insurance.wait(timeout=delay)
            if stop_race.is_set():
                return
            with lock:
                if any(p in results for p in heavy_prios):
                    return
        if stop_race.is_set():
            return
        req_timeout = (25 if prio < last_p else 28) if for_judge else (38 if prio < last_p else 45)
        try:
            resp = requests.post(
                f"{api_base}/{mdl}:generateContent?key={api_key}",
                json={
                    "contents": [{"parts": [{"text": prompt_text}]}],
                    "generationConfig": {"temperature": temperature, "responseMimeType": "application/json"},
                },
                timeout=req_timeout,
            )
            dt_sec = _time.monotonic() - t0
            if resp.status_code == 200:
                raw_txt = _extract_gemini_non_thought_text(resp.json())
                parsed_obj = json.loads(clean_json_text(raw_txt))
                if isinstance(parsed_obj, dict) and len(parsed_obj.get("scenes") or []) > 0:
                    with lock:
                        results[prio] = (mdl, k_idx, parsed_obj, dt_sec)
                        if prio == 1:
                            stop_race.set()
                            wake_insurance.set()
                        elif prio == last_p and not stop_race.is_set():
                            print(f"🎒 [V8.9.6 Pocket] {mdl} (key #{k_idx}/{len(keys)}) เสร็จตุนไว้ในกระเป๋าแล้ว ({dt_sec:.1f}s) — รอลุ้นรุ่น 4 ต่ออีกนิด...", flush=True)
                        state_changed.set()
                    return
                err_note = "empty scenes JSON"
            else:
                err_note = f"HTTP {resp.status_code}"
        except Exception as _ex:
            err_note = re.sub(r"key=[A-Za-z0-9._-]+", "key=***", str(_ex))[:60]

        with lock:
            errors[prio] = (mdl, k_idx, err_note)
            if all(p in errors for p in heavy_prios):
                wake_insurance.set()
            state_changed.set()

    ex = _cf.ThreadPoolExecutor(max_workers=len(race_plan))
    for mdl, k_idx, api_key, prio, delay in race_plan:
        ex.submit(_call_one, mdl, k_idx, api_key, prio, delay)

    chosen = None
    helium_ready_at = None
    helium_grace = 6.0

    try:
        while True:
            elapsed = _time.monotonic() - t0
            with lock:
                # 1) ตัวท็อป (4-hydrogen ตอนเช้า / 2.5-flash ตอนดึก) ตอบผ่าน -> ใช้ทันที!
                if 1 in results:
                    chosen = results[1]
                    break
                # 2) gemini-3.8-flash ตอบผ่าน -> ถ้าตัวท็อปพังไปแล้วเอาทันที ไม่งั้นให้เวลาตัวท็อปแซงอีก helium_grace วิ
                if is_morning and 2 in results:
                    if 1 in errors:
                        chosen = results[2]
                        break
                    if helium_ready_at is None:
                        helium_ready_at = elapsed
                    if (elapsed - helium_ready_at) >= helium_grace or elapsed >= wait_cap:
                        chosen = results[2]
                        break
                # 3) ตัวประกัน (3.1-flash-lite) เสร็จรอในกระเป๋าแล้ว:
                if last_p in results:
                    all_heavy_failed = all(p in errors for p in heavy_prios)
                    if all_heavy_failed or elapsed >= wait_cap:
                        chosen = results[last_p]
                        break
                # 4) พังครบทุกเธรด -> ออกไปใช้คีย์ที่เหลืออีก 5 คีย์
                if len(errors) >= len(race_plan):
                    break
                # 5) กันรอเกินเพดานรวม (Judge ไม่เกิน 26s = wait_cap 16 + 10; Pass 1 = wait_cap + 20)
                if elapsed >= wait_cap + (10.0 if for_judge else 20.0):
                    if results:
                        chosen = results[min(results.keys())]
                    break
                state_changed.clear()

            state_changed.wait(timeout=0.15)
    finally:
        stop_race.set()
        wake_insurance.set()
        ex.shutdown(wait=False, cancel_futures=True)

    if chosen:
        w_mdl, w_kidx, w_obj, w_dt = chosen
        n_sc = len(w_obj.get("scenes") or [])
        n_ch = sum(len(str(s.get("narration") or "")) for s in (w_obj.get("scenes") or []))
        print(f"🏆 [V8.9.6 Winner {tag}] ชนะด้วย {w_mdl} (key #{w_kidx}/{len(keys)}) ใน {w_dt:.1f}s -> {n_sc} ซีน, {n_ch} ตัวอักษร!", flush=True)
        return w_obj, remaining_keys

    err_summary = ", ".join(f"{m}(K#{ki}):{em}" for m, ki, em in errors.values())
    print(f"⚠️ [V8.9.6 Parallel Race {tag}] ทุกเธรดยังไม่ผ่าน ({err_summary}) -> ส่งต่อให้คีย์ที่เหลืออีก {max(0, len(keys) - len(used_items))} คีย์!", flush=True)
    return None, remaining_keys
# === [V8.9.6 PARALLEL_RACE END] ===


def _v85_polish_anime_storyboard(result_json: dict, keys: list, api_base: str, target_duration: str = '') -> dict:
    if not isinstance(result_json, dict) or not (result_json.get("scenes") or []):
        return result_json
    try:
        import sys as _sys
        from pathlib import Path as _Path
        _sd = str(_Path(__file__).resolve().parent)
        if _sd not in _sys.path:
            _sys.path.insert(0, _sd)
        from vendor_craft_loader import load_3stage_vendor_packs
        _, _, judge_rules = load_3stage_vendor_packs("ANIME_RECAP")
        if not judge_rules:
            return result_json
        orig_scenes = result_json.get("scenes") or []
        _dur_lbl = str(target_duration or TARGET_DURATION or "").strip()
        _sc_rng, _ch_rng, _dur_rule = get_duration_rules(_dur_lbl)
        polish_prompt = (
            "คุณคือทีม FilmAgent Debate-Judge + Fast-Cut Anime Editor ตรวจและซอยจังหวะสตอรี่บอร์ด 'ซีรีส์เนื้อเรื่องต่อเนื่อง' JSON นี้ให้คมและไว:\n\n"
            + judge_rules
            + "\n\nเช็กลิสต์บังคับแก้ (ห้ามละเมิดเด็ดขาด):\n"
            + f"1. **รักษาความยาวตามที่ผู้ใช้เลือก ({_dur_lbl} -> {_sc_rng}):** {_dur_rule} | แต่ละซีนต้องกระชับ {_ch_rng} ถ้าซีนไหนยาวติดเป็นพรวนให้หั่นแตกเป็น 2 ซีนพร้อมมุมกล้องใหม่ ห้ามลดจำนวนซีนลงต่ำกว่าเป้ารวมเด็ดขาด!\n"
            + "2. **Show, Don't Tell (ห้ามพูดบรรยายเสื้อผ้า/หน้าตาในบทพากย์!):** ตัดคำบรรยายชุด/ทรงผม/สีตาที่ยืดเยื้อออกจาก `narration` ให้หมด (เช่น ตัด 'ในชุดคลุมนักบ่มเพาะสีดำสนิท', 'ในชุดเดรสต่อสู้สีฟ้าถักเปียผมสีดำ') แล้วเก็บคำล็อกลักษณะตัวละครเหล่านั้นไว้เฉพาะใน `image_prompt` เท่านั้น!\n"
            + "3. **โหมดเนื้อเรื่องต่อเนื่อง (ห้ามคลิกเบต/ห้ามขอคอมเมนต์!):** ลบทิ้งทันทีถ้าเจอ 'หยุดดูด่วน', 'ห้ามพลาด', 'พิมพ์บอกกันหน่อย' — ซีน 1 เปิดต่อจากตอนก่อนหน้าทันที ซีนสุดท้ายจบแบบ Cliffhanger เนื้อเรื่องแท้ๆ ห้ามใส่ `?` หรือ `!` ซ้อนกัน\n"
            + "4. **ภาพ FLUX คม ตรงซีน เปลี่ยนมุมกล้องทุกช็อต:** `image_prompt` เป็นภาษาอังกฤษล้วน 100% (ห้ามมีอักษรไทย), ห้ามคำ AI slop (ultra detailed, 8k, masterpiece), ห้ามซ้ำมุมกล้อง 2 ซีนติด, ล็อกหน้าตา/ชุด/สัตว์อสูรให้คงที่ทุกซีนใน `image_prompt` และลงท้าย `, Solo Leveling manhwa anime film still, dramatic rim lighting, crisp cel shading, no text, no watermark, no letters, vertical 9:16`\n"
            + "5. เรียงเลข `scene_no` ใหม่ตั้งแต่ 1 ถึงซีนสุดท้ายให้ต่อเนื่องกัน\n\n"
            + "JSON ร่างที่ต้องตรวจแก้และซอยซีน:\n"
            + json.dumps(result_json, ensure_ascii=False)
            + "\n\nตอบกลับเป็น JSON ที่อัปเกรดเสร็จแล้วเท่านั้น:"
        )
        print(f"🎬 [Anime Pass 2 Judge] กำลังขัดเกลาจังหวะตามเป้า {_dur_lbl} ({_sc_rng}) + ตัดคำบรรยายชุดออกจากเสียงพากย์...", flush=True)
        _j_race, _j_rem = _v896_parallel_race_generate(polish_prompt, keys, api_base, for_judge=True, temperature=0.55)  # [V8.9.6 HOOK_PASS2]
        if isinstance(_j_race, dict) and len(_j_race.get('scenes') or []) >= 6:  # [V8.9.6 HOOK_PASS2]
            _j_race.setdefault('is_video_series', True)  # [V8.9.6 HOOK_PASS2]
            for _rk in ('ep_number', 'chapter_ref', 'episode_title'):  # [V8.9.6 HOOK_PASS2]
                if not _j_race.get(_rk) and isinstance(result_json, dict) and result_json.get(_rk):  # [V8.9.6 HOOK_PASS2]
                    _j_race[_rk] = result_json[_rk]  # [V8.9.6 HOOK_PASS2]
            for _si, _sc in enumerate(_j_race['scenes'], start=1):  # [V8.9.6 HOOK_PASS2]
                _sc['scene_no'] = _si  # [V8.9.6 HOOK_PASS2]
                _sc['highlight'] = ''  # [V8.9.6 HOOK_PASS2]
            _j_race['voice_script'] = '\n'.join(str(_s.get('narration') or '').strip() for _s in _j_race['scenes'] if str(_s.get('narration') or '').strip())  # [V8.9.6 HOOK_PASS2]
            return _j_race  # [V8.9.6 HOOK_PASS2]
        for mdl in _get_time_aware_models(MODEL_NAME, for_judge=True):
            consec_slow = 0
            for idx, key in enumerate(keys, start=1):
                try:
                    url = f"{api_base}/{mdl}:generateContent?key={key}"
                    r = requests.post(
                        url,
                        json={
                            "contents": [{"parts": [{"text": polish_prompt}]}],
                            "generationConfig": {"temperature": 0.65, "responseMimeType": "application/json"},
                        },
                        timeout=25,
                    )
                    if r.status_code == 200:
                        consec_slow = 0
                        raw = _extract_gemini_non_thought_text(r.json())
                        upgraded = json.loads(clean_json_text(raw))
                        up_scenes = upgraded.get("scenes") if isinstance(upgraded, dict) else None
                        if isinstance(up_scenes, list) and len(up_scenes) >= len(orig_scenes):
                            for i_s, sc_obj in enumerate(up_scenes, start=1):
                                if isinstance(sc_obj, dict):
                                    sc_obj["scene_no"] = i_s
                            tot_c = sum(len(str(s.get("narration") or "")) for s in up_scenes)
                            avg_c = tot_c / max(1, len(up_scenes))
                            print(f"✨ [Fast-Cut Judge สำเร็จด้วย {mdl} key #{idx}] ซอยเป็น {len(up_scenes)} ซีน, รวม {tot_c} ตัวอักษร (เฉลี่ย {avg_c:.0f} ตัว/ซีน)!", flush=True)
                            return upgraded
                    elif r.status_code == 503:
                        consec_slow += 1
                        print(f"⚠️ Judge {mdl} key #{idx}: HTTP 503 ({consec_slow}/2)", flush=True)
                        if consec_slow >= 2:
                            print(f"⏭️ [Fast-Cut Judge] {mdl} ติด HTTP 503/timeout ครบ 2 คีย์ติด -> ข้ามไปโมเดลถัดไปทันที!", flush=True)
                            break
                    else:
                        consec_slow = 0
                except Exception as ex:
                    safe_ex = re.sub(r"key=[A-Za-z0-9._-]+", "key=***", str(ex))
                    print(f"⚠️ Judge {mdl} key #{idx}: {safe_ex[:90]}", flush=True)
                    low_ex = safe_ex.lower()
                    if isinstance(ex, requests.exceptions.Timeout) or "read timed out" in low_ex or "timed out" in low_ex or "503" in low_ex:
                        consec_slow += 1
                        if consec_slow >= 2:
                            print(f"⏭️ [Fast-Cut Judge] {mdl} ติด HTTP 503/timeout ครบ 2 คีย์ติด -> ข้ามไปโมเดลถัดไปทันที!", flush=True)
                            break
                    else:
                        consec_slow = 0
    except Exception as e:
        print(f"⚠️ [Fast-Cut Judge ข้ามไปใช้ร่าง Pass 1]: {str(e)[:110]}", flush=True)
    return result_json


def _build_anime_public_api_inspiration(limit: int = 5) -> str:
    """Opt-in, fail-open Jikan trending anime inspiration for auto_anime_factory."""
    if os.getenv("ENABLE_PUBLIC_API_CONTEXT", "true").strip().lower() != "true":
        return ""
    try:
        try:
            from public_api_context import fetch_trending_anime_jikan
        except ImportError:
            from scripts.public_api_context import fetch_trending_anime_jikan

        items = fetch_trending_anime_jikan(limit=limit)
        if not isinstance(items, list) or not items:
            return ""

        lines = []
        for item in items[:limit]:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title_english") or item.get("title") or "").strip()
            if not title:
                continue
            genres = [str(g).strip() for g in (item.get("genres") or []) if str(g).strip()][:3]
            score = item.get("score")
            meta_parts = []
            if genres:
                meta_parts.append(", ".join(genres))
            if score is not None:
                meta_parts.append(f"score {score}")
            meta_str = f" ({' | '.join(meta_parts)})" if meta_parts else ""
            lines.append(f"- {title}{meta_str}")

        if not lines:
            return ""
        return (
            "\n\n## แรงบันดาลใจแนวโน้มอนิเมะยอดนิยมปัจจุบัน (Jikan/MAL Trending — ใช้เป็นแรงบันดาลใจด้านจังหวะ โทนภาพ และการเล่าเรื่องเท่านั้น ห้ามก๊อปชื่อหรือตัวละครมีลิขสิทธิ์):\n"
            + "\n".join(lines)
            + "\n"
        )
    except Exception:
        return ""


def main():
    VENDOR_DIRECTOR_RULES = _load_anime_vendor_prompt_pack()
    if os.getenv("STORY_PRESET", "").strip().upper() == "ANIME_MYSTERY_LEGEND":
        VENDOR_DIRECTOR_RULES += (
            "\n\n## PRESET: ANIME_MYSTERY_LEGEND (ลิขสิทธิ์ปลอดภัย / AdSense-safe)\n"
            "เล่าเรื่องต้นฉบับจากตำนาน เทพนิยายพื้นบ้าน และปริศนาจริงของโลกในสไตล์อนิเมะ "
            "ห้ามหยิบตัวละคร ฉาก หรือพล็อตจากนิยาย/การ์ตูน/เกมที่มีลิขสิทธิ์มาเล่าซ้ำ "
            "ใช้ตัวละครและเหตุการณ์ที่สร้างขึ้นเองหรืออยู่ใน public domain เท่านั้น\n"
        )
    trending_inspiration = _build_anime_public_api_inspiration(limit=5)
    if trending_inspiration:
        VENDOR_DIRECTOR_RULES += trending_inspiration
    assert GAS_URL, "❌ Missing GAS_URL secret"
    keys = [k.strip() for k in RAW_KEYS.split(",") if k.strip()]
    assert keys, "❌ Missing GEMINI_API_KEYS secret"

    print("📡 Fetching data from Google Sheets...", flush=True)
    data = requests.get(f"{GAS_URL}?action=video_series", timeout=40).json()
    recaps = data.get("recaps", [])
    episodes = data.get("episodes", [])
    chars = data.get("characters", [])

    scene_range, char_range, duration_rule = get_duration_rules(TARGET_DURATION)
    print(f"⏱️ Target duration rule: {TARGET_DURATION} -> {scene_range}", flush=True)

    # ==================================================================
    # โหมด A: นำเข้าเนื้อหาจบในคลิปเดียว (Standalone One-Shot)
    # ==================================================================
    if CUSTOM_CONTENT:
        print("✨ Mode: ONE-SHOT CUSTOM CONTENT (จบในคลิปเดียว)", flush=True)
        if EP_OVERRIDE:
            ep_label = EP_OVERRIDE
        else:
            clip_nums = [
                extract_num(ep.get("ep_number"))
                for ep in episodes
                if str(ep.get("ep_number", "")).upper().startswith("CLIP")
            ]
            clip_nums = [n for n in clip_nums if n is not None]
            next_clip = (max(clip_nums) + 1) if clip_nums else 1
            ep_label = f"CLIP-{next_clip}"

        chapter_ref = EP_OVERRIDE if EP_OVERRIDE else f"คลิปสั้น {ep_label}"
        safe_chapter_ref = chapter_ref.replace('"', "")
        print(f"🎯 Target standalone clip ID: {ep_label}", flush=True)

        prompt = f"""# ROLE: Elite Anime/Manhwa Shorts Director & FLUX Cinematographer
ภารกิจ: นำเนื้อหาต้นฉบับด้านล่างมาสร้างสตอรี่บอร์ดวิดีโออนิเมะแนวตั้งแบบ **"จบในคลิปเดียว"** จำนวน **{scene_range}**

## 1. กติกาบทพากย์สไตล์ช่องสปอยล์อนิเมะ (HIGH-RETENTION HOOK):
1. **ความยาวเป้าหมาย ({TARGET_DURATION}):** {duration_rule}
2. **เปิดคลิป 0–3 วินาทีแรกต้องหยุดนิ้วทันที:** ห้ามเปิดด้วย "สวัสดีครับ", "วันนี้จะมาเล่า", "ในตอนนี้" — ให้โยนเข้าจังหวะพีก คำท้าทาย หรือความลับที่ชวนลุ้นตั้งแต่วินาทีแรก!
3. **บทพากย์ไทย ({char_range}):** ใช้ภาษาพูดช่องสปอยล์อนิเมะที่กระชับ มีอารมณ์ สลับเสียงบรรยายกับคำพูดสั้นๆ ของตัวละครจริง ห้ามใช้ภาษาราชการแข็งๆ และตั้งค่า `"highlight": ""` ทุกซีน
4. **ยึดข้อเท็จจริง ชื่อตัวละคร และเหตุการณ์ตามต้นฉบับ 100%:** ห้ามแต่งชื่อหรือสถานที่ข้ามเรื่อง

## 2. กติกาภาพประกอบและมุมกล้อง (ANTI-BORING CINEMA):
1. ห้ามวาดตัวละครยืนนิ่งหน้าตรงซ้ำกัน! สลับระยะกล้องทุกซีน (`environment`, `hero_prop`, `visual_metaphor`, `character_action`) อย่างน้อย 40% เป็นมุมเจาะวัตถุ/ฉากกว้าง/ภาพสัญลักษณ์พลัง
2. **STRICT CHARACTER & CREATURE LOCK (ห้ามหน้าและตัวเปลี่ยนข้ามซีน!):** ก่อนเขียน `image_prompt` ให้กำหนดคีย์ลักษณะตายตัว (อายุ, ทรงผม, สีผม, สีตา, ชุด, และสี/ขนาดของสัตว์อสูร) แล้ว **ก๊อปคำบรรยายลักษณะเดิมเป๊ะๆ** ใส่ลงในทุกซีนที่ตัวละครหรือสัตว์อสูรนั้นปรากฏ ห้ามเปลี่ยนสีตา สีเขา หรือสไตล์ลายเส้นเด็ดขาด (และในบทพากย์ `narration` ห้ามใส่เครื่องหมาย `?` หรือ `!` ซ้อนกัน ให้ใช้ภาษาไทยธรรมชาติลื่นหู)
3. `image_prompt` เขียนเป็นภาษาอังกฤษที่ชัดเจนสไตล์ Solo Leveling / theatrical anime lighting (เอา Subject + Action + Camera Angle ไว้หน้าสุด) ลงท้าย `Solo Leveling manhwa anime film still, rich atmospheric lighting, crisp cel shading, vertical 9:16` และ `"motion_card": {{ "type": "none" }}` ทุกซีน

## กฎผู้กำกับและมุมกล้องต้นฉบับจาก vendor/:
{VENDOR_DIRECTOR_RULES}

## เนื้อหาต้นฉบับที่นำเข้า:
{CUSTOM_CONTENT}

ตอบกลับเป็น JSON ตามโครงสร้างนี้เท่านั้น:
{{
  "is_video_series": true,
  "ep_number": "{ep_label}",
  "chapter_ref": "{safe_chapter_ref}",
  "episode_title": "ชื่อคลิปภาษาไทยเร้าใจชวนกดดู",
  "scenes": [
    {{
      "scene_no": 1,
      "shot_category": "environment | hero_prop | visual_metaphor | character_action",
      "narration": "บทพากย์ภาษาไทยกระชับเร้าใจ เว้นวรรคตามจังหวะหายใจ",
      "highlight": "",
      "image_prompt": "Dynamic low-angle shot of ..., Solo Leveling manhwa anime film still, rich atmospheric lighting, crisp cel shading, vertical 9:16",
      "camera_motion": "zoom_in | zoom_out | pan_left | pan_right",
      "fx_overlay": "none",
      "motion_card": {{ "type": "none" }}
    }}
  ],
  "voice_script": "รวมบทพากย์ทุกซีนบรรทัดละ 1 ซีน"
}}"""

    # ==================================================================
    # โหมด B: เรียงตอนนิยายจาก Google Sheets (พร้อมท์นิยายล้วน 100%)
    # ==================================================================
    else:
        assert recaps, "❌ No recaps found in Google Sheets"
        done_nums = set()
        for ep in episodes:
            ep_str = str(ep.get("ep_number", "")).strip().upper()
            if ep_str.startswith("CLIP"):
                continue
            n = extract_num(ep_str)
            if n is not None:
                done_nums.add(n)

        print(f"📚 Already generated serial episodes ({len(done_nums)}): {sorted(done_nums)[-10:]}", flush=True)

        chosen_recap = None
        target_num = None
        if EP_OVERRIDE:
            target_num = extract_num(EP_OVERRIDE)
            for idx, r in enumerate(recaps, start=1):
                r_num = extract_num(r.get("chapter_title")) or idx
                if r_num == target_num:
                    chosen_recap = r
                    break
            if not chosen_recap and target_num and 1 <= target_num <= len(recaps):
                chosen_recap = recaps[target_num - 1]
        else:
            for idx, r in enumerate(recaps, start=1):
                r_num = extract_num(r.get("chapter_title")) or idx
                if r_num not in done_nums:
                    target_num = r_num
                    chosen_recap = r
                    break

        if not chosen_recap:
            print("🎉 All recaps in Google Sheets have been generated! Nothing left to do.", flush=True)
            write_gh_env("ALL_DONE", "true")
            return

        ep_label = f"EP.{target_num}"
        safe_recap_title = str(chosen_recap.get("chapter_title", "")).replace('"', "")
        print(f"🎯 Target next episode: {ep_label} ({chosen_recap.get('chapter_title')})", flush=True)

        prev_ep_context = _build_prev_episode_context(episodes, recaps, target_num)
        print(f"🔗 Previous Episode Context: {len(prev_ep_context)} chars", flush=True)
        chars_txt = _format_relevant_characters(chars, str(chosen_recap.get("summary") or ""), prev_ep_context, max_chars=20)

        prompt = f"""# ROLE: Elite Anime/Manhwa Recap Director (Viral Shorts/Reels Storytelling)
ภารกิจ: แปลงเรื่องย่อด้านล่างเป็นสตอรี่บอร์ดวิดีโอสปอยล์อนิเมะจำนวน **{scene_range}** สำหรับ {ep_label}

## 1. กติกาบทพากย์เร้าใจ (ANTI-SLEEPY RECAP):
1. **ความยาว ({TARGET_DURATION}):** {duration_rule}
2. **ซีน 1 = ต่อเรื่องจากตอนก่อนหน้าแบบไร้รอยต่อ (Serial Cold Open):** เปิดต่อจากเหตุการณ์ค้างของตอนก่อนหน้าเข้าสู่ฉากแอคชัน/บทสนทนาจริงทันที! **ห้ามใช้คำคลิกเบตหลุดธีม** อย่าง "หยุดดูด่วน", "ห้ามพลาด", "ตัวนี้แหละจุดเปลี่ยน" เด็ดขาด
3. **บทพากย์ไทย ({char_range}):** ซอยเป็นประโยคสั้นๆ ซีนละ 1 จังหวะการกระทำ (42–60 ตัวอักษร) เพื่อให้ซับขึ้นแค่ 1–2 บรรทัดและเปลี่ยนภาพไวทุก 3.5–4.5 วิ! ใช้ภาษาพูดช่องสปอยล์อนิเมะลื่นหู แทรกคำพูดตัวละครจริง และ **ห้ามอ่านคำบรรยายเสื้อผ้า/ทรงผม/สีตาลงในบทพากย์ `narration`** (เช่น ห้ามพูดซ้ำว่า 'ในชุดเดรสต่อสู้สีฟ้าถักเปียผมสีดำ' หรือ 'ในชุดคลุมนักบ่มเพาะสีดำสนิท' — ให้ภาพเล่าแทน ส่วนรายละเอียดตัวละครใส่ไว้ใน `image_prompt` เท่านั้น!) ตั้งค่า `"highlight": ""` ทุกซีน
4. **ซีนสุดท้าย = Cliffhanger เนื้อเรื่องแท้ๆ:** ตัดจบที่จังหวะพีคหรือปมใหม่ในเรื่องเพื่อส่งไม้ต่อให้ตอนถัดไป (**ห้ามพูดชวนคอมเมนต์/ห้ามถามคนดู** อย่าง "คิดว่าใครจะรอด พิมพ์บอกกันหน่อย" ในบทพากย์เด็ดขาด!)

## 2. กติกาภาพประกอบ (STRICT ANTI-REPETITIVE CAMERA):
1. **ห้ามวาดตัวละครยืนเก๊กซ้ำมุมเดิม!** บังคับสลับใช้ช็อตต่อไปนี้อย่างน้อย 40% ของทั้งตอน (ห้ามใช้มุมกล้องเดิมติดกัน 2 ซีน):
   - **Macro Object / Hero Prop:** ซูมเจาะวัตถุสำคัญเต็มจอ เช่น แหวนเรืองแสง, ไข่สัตว์อสูรร้าว, อาวุธ, โอสถ, ตราสัญลักษณ์ตระกูล
   - **Visual Metaphor:** ภาพสัญลักษณ์แทนพลัง/แรงกดดัน เช่น คลื่นออร่าพัดฝุ่นกระจาย, โซ่เหล็กขาดสะบั้น, พายุสายฟ้า
   - **Creature / Wide Establishing:** เจาะดวงตาสัตว์อสูร, กรงเล็บ, หรือภาพมุมกว้างอลังการของสนามประลอง/สำนัก/เมือง
2. **STRICT CHARACTER & CREATURE LOCK (ห้ามหน้าและตัวเปลี่ยนข้ามซีน!):** ก่อนเขียน `image_prompt` ให้กำหนดคีย์ลักษณะตายตัว (อายุ, ทรงผม, สีผม, สีตา, ชุด, และสี/ขนาดของสัตว์อสูร) แล้ว **ก๊อปคำบรรยายลักษณะเดิมเป๊ะๆ** ใส่ลงในทุกซีนที่ตัวละครหรือสัตว์อสูรนั้นปรากฏ ห้ามเปลี่ยนสีตา สีเขา หรือสไตล์ลายเส้นเด็ดขาด (และในบทพากย์ `narration` ห้ามใส่เครื่องหมาย `?` หรือ `!` ซ้อนกัน ให้ใช้ภาษาไทยธรรมชาติลื่นหู)
3. **Image Prompt (ภาษาอังกฤษสำหรับ FLUX):** [Camera Size & Angle] + [Subject & Dynamic Action] + [Dramatic Environment & Lighting] ลงท้ายด้วย `Solo Leveling manhwa anime film still, dramatic rim lighting, crisp cel shading, vertical 9:16`
4. ตั้งค่า `"motion_card": {{ "type": "none" }}` ทุกซีน

## กฎผู้กำกับและมุมกล้องต้นฉบับจาก vendor/:
{VENDOR_DIRECTOR_RULES}

## ตัวละครในเรื่อง:
{chars_txt or "- ตัวเอกและตัวละครตามเรื่องย่อ"}

## ความต่อเนื่องจากตอนก่อนหน้า (EP.{target_num - 1} — บังคับเล่าต่อจากตรงนี้แบบไม่กระโดดข้าม):
{prev_ep_context}

## เนื้อเรื่องย่อตอนปัจจุบัน ({chosen_recap.get('chapter_title', '')}):
{chosen_recap.get('summary', '')}

ตอบกลับเป็น JSON ตามโครงสร้างนี้เท่านั้น:
{{
  "is_video_series": true,
  "ep_number": "{ep_label}",
  "chapter_ref": "{safe_recap_title}",
  "episode_title": "ชื่อตอนภาษาไทยที่เร้าใจ",
  "scenes": [
    {{
      "scene_no": 1,
      "shot_category": "hero_prop | visual_metaphor | beast_detail | environment | character_action",
      "narration": "บทพากย์ภาษาไทยกระชับเร้าใจ",
      "highlight": "",
      "image_prompt": "Dynamic Dutch-angle close-up of ..., Solo Leveling manhwa anime film still, dramatic rim lighting, crisp cel shading, vertical 9:16",
      "camera_motion": "zoom_in | zoom_out | pan_left | pan_right",
      "fx_overlay": "none",
      "motion_card": {{ "type": "none" }}
    }}
  ],
  "voice_script": "รวมบทพากย์ทุกซีนบรรทัดละ 1 ซีน"
}}"""

    # ยิงแค่ 3 โมเดลหลัก (คลีนๆ) + ประกอบ URL แบบแยกคำกันบั๊ก Markdown 100%
    models_to_try = _get_time_aware_models(MODEL_NAME, for_judge=False)
    gen_host = ".".join(["generativelanguage", "googleapis", "com"])
    api_base = "https" + "://" + gen_host + "/v1beta/models"
    req_timeout = 45 if ("3 - 5" in TARGET_DURATION or "2 - 3" in TARGET_DURATION) else 28
    result_json = None

    result_json, _v896_rem_keys = _v896_parallel_race_generate(prompt, keys, api_base, for_judge=False)  # [V8.9.6 HOOK_PASS1]
    if _v896_rem_keys:  # [V8.9.6 HOOK_PASS1]
        keys = _v896_rem_keys  # [V8.9.6 HOOK_PASS1]
    if result_json:  # [V8.9.6 HOOK_PASS1]
        models_to_try = []  # [V8.9.6 HOOK_PASS1]
    else:  # [V8.9.6 HOOK_PASS1]
        models_to_try = ['gemini-4-helium', 'gemini-3.8-flash', 'gemini-3.1-flash-lite', 'gemini-2.5-flash']  # [V12.2 HOOK_PASS1]
    for mdl in models_to_try:
        overload_hits = 0
        timeout_hits = 0
        for idx, key in enumerate(keys, start=1):
            print(f"🚀 Calling {mdl} with key #{idx}/{len(keys)} (timeout={req_timeout}s)...", flush=True)
            url = f"{api_base}/{mdl}:generateContent?key={key}"
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": 0.7,
                    "responseMimeType": "application/json"
                }
            }
            try:
                resp = requests.post(url, json=payload, timeout=req_timeout)
                if resp.status_code == 200:
                    raw_text = _extract_gemini_non_thought_text(resp.json())
                    result_json = json.loads(clean_json_text(raw_text))
                    sc_count = len(result_json.get("scenes") or [])
                    total_chars = sum(len(str(s.get("narration") or "")) for s in (result_json.get("scenes") or []))
                    print(f"✅ Storyboard generated via {mdl} (key #{idx}): {sc_count} scenes, {total_chars} chars!", flush=True)
                    break
                elif resp.status_code in (500, 502, 503, 504):
                    overload_hits += 1
                    print(f"⚠️ {mdl} Key #{idx} server busy (HTTP {resp.status_code})", flush=True)
                    if overload_hits >= 2:
                        print(f"⚡ {mdl} กำลังคนใช้เยอะ -> ข้ามไปโมเดลถัดไปทันที!", flush=True)
                        break
                    time.sleep(3)
                else:
                    print(f"⚠️ Key #{idx} failed (HTTP {resp.status_code}): {resp.text[:140]}", flush=True)
            except requests.exceptions.Timeout:
                timeout_hits += 1
                print(f"⏱️ {mdl} Key #{idx} timed out ({req_timeout}s) -> ลองคีย์ถัดไป ({timeout_hits}/3)", flush=True)
                if timeout_hits >= 3:
                    print(f"⚡ {mdl} ค้างเกิน 3 คีย์ -> ข้ามไปโมเดลถัดไป!", flush=True)
                    break
            except Exception as e:
                safe_err = re.sub(r"key=[A-Za-z0-9._-]+", "key=***", str(e))
                print(f"⚠️ Key #{idx} exception: {safe_err}", flush=True)
        if result_json:
            break

    if not result_json:
        result_json = _v89_retry_503_rescue(prompt, keys, api_base)
    assert result_json, "❌ All Gemini API keys failed to generate storyboard"
    result_json = _v85_polish_anime_storyboard(result_json, keys, api_base, target_duration=TARGET_DURATION)

    result_json["is_video_series"] = True
    result_json["ep_number"] = ep_label
    # [V8.7 SANITIZE IMAGE PROMPT]
    for _sc in (result_json.get("scenes") or []):
        if isinstance(_sc, dict):
            _sc["highlight"] = ""
            _ip = re.sub(r"[\u0E00-\u0E7F]+", " ", str(_sc.get("image_prompt") or ""))
            _ip = re.sub(r"\s+", " ", _ip).strip(" ,.")
            if _ip and "no text" not in _ip.lower():
                _ip += ", no text, no watermark, no letters"
            _sc["image_prompt"] = _ip

    if not result_json.get("voice_script") and isinstance(result_json.get("scenes"), list):
        result_json["voice_script"] = "\n".join(
            str(s.get("narration") or s.get("dialogue") or "").strip()
            for s in result_json["scenes"]
            if str(s.get("narration") or s.get("dialogue") or "").strip()
        )

    print(f"💾 Saving {ep_label} ({result_json.get('episode_title')}) to Google Sheets...", flush=True)
    save_payload = {"action": "save_video_ep", "ai_response": json.dumps(result_json, ensure_ascii=False)}
    r_save = requests.post(GAS_URL, data=json.dumps(save_payload), headers={"Content-Type": "text/plain;charset=utf-8"}, timeout=45)
    print(f"✅ Saved to Google Sheets (HTTP {r_save.status_code})!", flush=True)

    time.sleep(4)
    write_gh_env("ALL_DONE", "false")
    write_gh_env("NEXT_EP", ep_label)

if __name__ == "__main__":
    main()
