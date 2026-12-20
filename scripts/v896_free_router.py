# -*- coding: utf-8 -*-
# V8.9.7 Shared Free-Only Router & Local BGM Pool
# ใช้ร่วมกันทั้งฝั่ง Auto Anime และ Dharma Studio (0 บาท — ล็อกคีย์ฟรี 100%)
import concurrent.futures
import json
import os
import random
import re
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
import requests

API_BASE_DEFAULT = "https://generativelanguage.googleapis.com/v1beta/models"
BLOCKED_PAID_SUFFIXES = ("NOXA",)


def get_free_gemini_keys() -> list:
    raw = os.environ.get("GEMINI_API_KEYS", "") or os.environ.get("GEMINI_API_KEY", "")
    keys = [k.strip() for k in re.split(r"[\s,;]+", raw) if k.strip()]
    safe = [k for k in keys if not any(k.endswith(sfx) for sfx in BLOCKED_PAID_SUFFIXES)]
    return list(dict.fromkeys(safe))


def parallel_race_text(
    prompt_text: str,
    keys: list = None,
    api_base: str = API_BASE_DEFAULT,
    expect_json: bool = True,
    temperature: float = 0.7,
    system_instruction: str = "",
    heavy_wait_sec: float = 25.0,
    flash_delay_sec: float = 3.0,
    tag: str = "Dharma",
):
    keys = list(keys) if keys else get_free_gemini_keys()
    if not keys:
        return None, []

    indexed_pool = [(i + 1, k) for i, k in enumerate(keys)]
    random.shuffle(indexed_pool)

    def _pick(pos):
        return indexed_pool[pos % len(indexed_pool)]

    now_th = datetime.now(timezone(timedelta(hours=7)))
    is_morning = (5 <= now_th.hour < 18)

    if is_morning:
        p1, p2, p3 = _pick(0), _pick(1), _pick(2)
        used_items = [p1, p2, p3]
        race_plan = [
            ("gemini-4-hydrogen", p1[0], p1[1], 1, 0.0),
            ("gemini-4-helium", p2[0], p2[1], 2, 0.0),
            ("gemini-2.5-flash", p3[0], p3[1], 3, flash_delay_sec),
        ]
        wait_cap = heavy_wait_sec
        mode_lbl = "เช้า-บ่าย"
    else:
        p1, p2 = _pick(0), _pick(1)
        used_items = [p1, p2]
        race_plan = [
            ("gemini-2.5-flash", p1[0], p1[1], 1, 0.0),
            ("gemini-3.1-flash-lite", p2[0], p2[1], 2, flash_delay_sec),
        ]
        wait_cap = 12.0
        mode_lbl = "เย็น-ดึก"

    plan_parts = []
    for m, ki, _, _, dl in race_plan:
        sfx = f" +{dl:.0f}s" if dl > 0 else ""
        plan_parts.append(f"{m}(K#{ki}{sfx})")
    print(f"🏎️ [V8.9.7 Parallel Race {tag}] {now_th.strftime('%H:%M')} น. ({mode_lbl}) -> {' | '.join(plan_parts)} [รอลุ้นสูงสุด {wait_cap:.0f}s]", flush=True)

    used_set = {k for _, k in used_items}
    remaining_keys = [k for _, k in indexed_pool if k not in used_set] + [k for _, k in used_items]

    results = {}
    errors = {}
    lock = threading.Lock()
    state_changed = threading.Event()
    wake_insurance = threading.Event()
    stop_race = threading.Event()
    t0 = time.monotonic()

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
        req_timeout = 38 if prio < last_p else 45
        payload = {
            "contents": [{"parts": [{"text": prompt_text}]}],
            "generationConfig": {"temperature": temperature},
        }
        if expect_json:
            payload["generationConfig"]["responseMimeType"] = "application/json"
        if system_instruction:
            payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}

        try:
            resp = requests.post(
                f"{api_base.rstrip('/')}/{mdl}:generateContent?key={api_key}",
                json=payload,
                timeout=req_timeout,
            )
            dt_sec = time.monotonic() - t0
            if resp.status_code == 200:
                parts = resp.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
                raw_txt = "\n".join(p.get("text", "") for p in parts if p.get("text")).strip()
                valid = bool(raw_txt)
                if valid and expect_json:
                    fb, lb = raw_txt.find("{"), raw_txt.rfind("}")
                    if fb != -1 and lb > fb:
                        try:
                            json.loads(raw_txt[fb : lb + 1])
                        except Exception:
                            valid = False
                    else:
                        valid = False
                if valid:
                    with lock:
                        results[prio] = (mdl, k_idx, raw_txt, dt_sec)
                        if prio == 1:
                            stop_race.set()
                            wake_insurance.set()
                        elif prio == last_p and not stop_race.is_set():
                            print(f"🎒 [V8.9.7 Pocket {tag}] {mdl} (K#{k_idx}/{len(keys)}) เสร็จตุนในกระเป๋าแล้ว ({dt_sec:.1f}s) — รอลุ้นรุ่น 4 ต่ออีกนิด...", flush=True)
                        state_changed.set()
                    return
                err_note = "invalid/empty output"
            else:
                err_note = f"HTTP {resp.status_code}"
        except Exception as ex:
            err_note = re.sub(r"key=[A-Za-z0-9._-]+", "key=***", str(ex))[:60]

        with lock:
            errors[prio] = (mdl, k_idx, err_note)
            if all(p in errors for p in heavy_prios):
                wake_insurance.set()
            state_changed.set()

    ex = concurrent.futures.ThreadPoolExecutor(max_workers=len(race_plan))
    for mdl, k_idx, api_key, prio, delay in race_plan:
        ex.submit(_call_one, mdl, k_idx, api_key, prio, delay)

    chosen = None
    helium_ready_at = None
    try:
        while True:
            elapsed = time.monotonic() - t0
            with lock:
                if 1 in results:
                    chosen = results[1]
                    break
                if is_morning and 2 in results:
                    if 1 in errors:
                        chosen = results[2]
                        break
                    if helium_ready_at is None:
                        helium_ready_at = elapsed
                    if (elapsed - helium_ready_at) >= 2.5 or elapsed >= wait_cap:
                        chosen = results[2]
                        break
                if last_p in results:
                    if all(p in errors for p in heavy_prios) or elapsed >= wait_cap:
                        chosen = results[last_p]
                        break
                if len(errors) >= len(race_plan):
                    break
                if elapsed >= wait_cap + 20.0:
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
        w_mdl, w_kidx, w_txt, w_dt = chosen
        print(f"🏆 [V8.9.7 Winner {tag}] ชนะด้วย {w_mdl} (K#{w_kidx}/{len(keys)}) ใน {w_dt:.1f}s ({len(w_txt):,} chars)", flush=True)
        return w_txt, remaining_keys

    err_sum = ", ".join(f"{m}(K#{ki}):{em}" for m, ki, em in errors.values())
    print(f"⚠️ [V8.9.7 Parallel Race {tag}] ยังไม่ผ่าน ({err_sum}) -> ลองคีย์สำรองที่เหลือ", flush=True)
    return None, remaining_keys


def pick_local_bgm(out_path, duration_sec: float = 60.0, category: str = "dharma") -> bool:
    try:
        bgm_root = Path(__file__).resolve().parent.parent / "assets" / "bgm"
        cat = "dharma" if any(k in str(category or "").lower() for k in ("dharma", "calm", "soft", "piano", "walk", "classic")) else "anime"
        pick = None

        try:
            from beat_analyzer import resolve_locked_bgm_path as _res_locked
            locked = _res_locked(Path(str(out_path)).parent)
            if locked and (cat in str(locked).lower() or "dharma" not in cat):
                pick = locked
        except Exception:
            pass

        if pick is None:
            pool = []
            for d in (bgm_root / cat, bgm_root):
                if d.exists():
                    pool.extend([
                        p for p in d.iterdir()
                        if p.is_file() and p.suffix.lower() in (".mp3", ".wav", ".m4a", ".ogg") and p.stat().st_size > 15000
                    ])
            if not pool:
                return False
            pick = random.choice(pool)

        dur = max(10.0, float(duration_sec or 60.0))
        p_out = Path(str(out_path))
        p_out.parent.mkdir(parents=True, exist_ok=True)
        codec = "pcm_s16le" if p_out.suffix.lower() == ".wav" else "libmp3lame"
        ff = subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-stream_loop", "-1", "-i", str(pick),
                "-t", f"{dur:.2f}",
                "-af", f"afade=t=in:st=0:d=1.2,afade=t=out:st={max(1.0, dur - 2.0):.2f}:d=2.0",
                "-c:a", codec,
                str(p_out),
            ],
            capture_output=True, text=True, timeout=45,
        )
        if ff.returncode == 0 and p_out.exists() and p_out.stat().st_size > 4000:
            print(f"🎵 [Local BGM Pool ({cat})] ใช้เพลงตรงบีทจาก Repo: {pick.name} (0 API Quota!)", flush=True)
            return True
    except Exception as ex:
        print(f"⚠️ [Local BGM Pool] skip: {str(ex)[:90]}", flush=True)
    return False
