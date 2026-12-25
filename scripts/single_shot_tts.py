# -*- coding: utf-8 -*-
# V9.2 Step C: Single-Shot Full-Episode Google TTS + Auto-Align Scene Splitter + Karaoke Map Builder
# - เจนเสียงพากย์ทั้งตอนใน 1 คอล -> เสียงคนเดียวกัน 100% โทนนิ่ง ไม่มีหลุดเพศกลางตอน
# - ตัดแบ่งลงไฟล์ s01.mp3..sNN.mp3 ด้วย silencedetect + Dynamic Programming (ไม่ตัดกลางคำ)
# - สร้าง karaoke_map.json และฝัง engine/karaoke_sync.js ลง index.html อัตโนมัติ
import base64
import hashlib
import json
import os
import random
import re
import subprocess
import sys
import wave
from pathlib import Path
from typing import List, Tuple
import numpy as np
import requests

REPO_ROOT = Path(__file__).resolve().parent.parent
API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
DEFAULT_MALE_VOICE = "Puck"
DEFAULT_FEMALE_VOICE = "Aoede"
DEFAULT_SPEED = 1.20


def _text_hash(text: str) -> str:
    return hashlib.sha1(re.sub(r"\s+", " ", str(text or "").strip()).encode("utf-8")).hexdigest()[:16]


def _clean_thai_spoken(text: str, mode: str = "ANIME") -> str:
    s = str(text or "").strip()
    if ":" in s:
        hd, tl = s.split(":", 1)
        if len(re.findall(r"[A-Za-z]", hd)) >= 8 and len(re.findall(r"[\u0E00-\u0E7F]", tl)) >= 4:
            s = tl.strip()
    try:
        sc_dir = str(Path(__file__).resolve().parent)
        if sc_dir not in sys.path:
            sys.path.insert(0, sc_dir)
        from thai_tts_normalizer import normalize_for_tts
        s = normalize_for_tts(s, mode=mode)
    except Exception:
        pass
    s = re.sub(r"[A-Za-z]{2,}", " ", s)
    return re.sub(r"\s{2,}", " ", s).strip()


def _probe_duration(audio_path: Path) -> float:
    try:
        pr = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(audio_path)],
            capture_output=True, text=True, timeout=15,
        )
        if pr.returncode == 0 and pr.stdout.strip():
            return float(pr.stdout.strip())
    except Exception:
        pass
    if audio_path.suffix.lower() == ".wav" and audio_path.exists():
        try:
            with wave.open(str(audio_path), "rb") as wf:
                return wf.getnframes() / float(max(1, wf.getframerate()))
        except Exception:
            pass
    return 0.0


def _decode_mono_f32(audio_path: Path, sr: int = 16000) -> np.ndarray:
    try:
        pr = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(audio_path), "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"],
            capture_output=True, timeout=45,
        )
        if pr.returncode == 0 and len(pr.stdout) >= sr:
            return np.frombuffer(pr.stdout, dtype=np.float32).copy()
    except Exception:
        pass
    if audio_path.suffix.lower() == ".wav" and audio_path.exists():
        try:
            with wave.open(str(audio_path), "rb") as wf:
                nch = wf.getnchannels()
                fr = wf.getframerate()
                arr = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
                if nch > 1:
                    arr = arr.reshape(-1, nch).mean(axis=1)
                if fr != sr and len(arr) > 0:
                    x_o = np.linspace(0.0, 1.0, len(arr))
                    x_n = np.linspace(0.0, 1.0, int(len(arr) * sr / fr))
                    arr = np.interp(x_n, x_o, arr).astype(np.float32)
                return arr
        except Exception:
            pass
    return np.zeros(0, dtype=np.float32)


def detect_pause_candidates(audio_path: Path, sr: int = 16000) -> List[Tuple[float, float]]:
    pauses: List[Tuple[float, float]] = []
    for db, min_d in (("-34dB", 0.14), ("-28dB", 0.10)):
        try:
            pr = subprocess.run(
                ["ffmpeg", "-i", str(audio_path), "-af", f"silencedetect=noise={db}:d={min_d}", "-f", "null", "-"],
                capture_output=True, text=True, timeout=30,
            )
            log = pr.stderr or ""
            st = None
            for ln in log.splitlines():
                m_s = re.search(r"silence_start:\s*([\d.]+)", ln)
                m_e = re.search(r"silence_end:\s*([\d.]+)\s*\|\s*silence_duration:\s*([\d.]+)", ln)
                if m_s:
                    st = float(m_s.group(1))
                elif m_e:
                    end_t = float(m_e.group(1))
                    dur_t = float(m_e.group(2))
                    mid_t = (st + end_t) * 0.5 if st is not None else (end_t - dur_t * 0.5)
                    pauses.append((mid_t, dur_t))
                    st = None
            if len(pauses) >= 4:
                break
        except Exception:
            pass

    y = _decode_mono_f32(audio_path, sr=sr)
    if y.size >= sr:
        hop = sr // 50
        n_fr = len(y) // hop
        rms = np.sqrt(np.mean(y[: n_fr * hop].reshape(n_fr, hop) ** 2, axis=1) + 1e-12)
        low_thr = float(np.percentile(rms, 22))
        in_low = False
        s_idx = 0
        for i in range(n_fr):
            if rms[i] <= low_thr:
                if not in_low:
                    in_low = True
                    s_idx = i
            else:
                if in_low:
                    dur_s = (i - s_idx) * 0.02
                    if dur_s >= 0.08:
                        pauses.append((((s_idx + i) * 0.5) * 0.02, dur_s))
                    in_low = False

    pauses.sort(key=lambda x: x[0])
    merged: List[Tuple[float, float]] = []
    for mid, dur in pauses:
        if merged and abs(mid - merged[-1][0]) < 0.12:
            if dur > merged[-1][1]:
                merged[-1] = (mid, dur)
        else:
            merged.append((mid, dur))
    return merged


def align_scene_boundaries(
    texts: List[str],
    total_dur: float,
    pauses: List[Tuple[float, float]],
    y: np.ndarray = None,
    sr: int = 16000,
) -> List[Tuple[float, float]]:
    n = len(texts)
    if n <= 0:
        return []
    if n == 1:
        return [(0.0, round(total_dur, 3))]

    weights = [max(4, len(re.sub(r"\s+", "", t))) for t in texts]
    tot_w = float(sum(weights))
    expected_cuts = []
    acc = 0.0
    for i in range(n - 1):
        acc += weights[i]
        expected_cuts.append((acc / tot_w) * total_dur)

    min_scene_dur = min(1.0, max(0.45, (total_dur / n) * 0.35))
    rms = None
    if y is not None and y.size >= sr:
        hop = sr // 50
        n_fr = len(y) // hop
        rms = np.sqrt(np.mean(y[: n_fr * hop].reshape(n_fr, hop) ** 2, axis=1) + 1e-12)

    cand_lists: List[List[Tuple[float, float]]] = []
    for exp_t in expected_cuts:
        win = max(1.8, (total_dur / n) * 0.95)
        cands = []
        for pm, pd in pauses:
            if abs(pm - exp_t) <= win and 0.4 <= pm <= total_dur - 0.4:
                dist_pen = abs(pm - exp_t) * 1.15
                pause_bonus = min(1.6, pd * 3.8)
                cands.append((pm, dist_pen - pause_bonus))
        fb_t = exp_t
        if rms is not None and len(rms) > 10:
            i_lo = max(1, int((exp_t - 0.45) * 50))
            i_hi = min(len(rms) - 2, int((exp_t + 0.45) * 50))
            if i_hi > i_lo:
                fb_t = (i_lo + int(np.argmin(rms[i_lo:i_hi]))) * 0.02
        cands.append((max(0.4, min(total_dur - 0.4, fb_t)), 1.4))
        cands.sort(key=lambda x: x[0])
        cand_lists.append(cands)

    m = n - 1
    dp = [[(c + (8.0 if t_c < min_scene_dur else 0.0), -1) for (t_c, c) in cand_lists[0]]]

    for i in range(1, m):
        row = []
        exp_dur = (weights[i] / tot_w) * total_dur
        for t_cur, c_cur in cand_lists[i]:
            best_val = 1e18
            best_prev = 0
            for j, (t_prev, _) in enumerate(cand_lists[i - 1]):
                seg_d = t_cur - t_prev
                if seg_d < 0.25:
                    continue
                ratio_pen = abs(seg_d - exp_dur) * 0.45
                short_pen = 6.0 if seg_d < min_scene_dur else 0.0
                val = dp[i - 1][j][0] + c_cur + ratio_pen + short_pen
                if val < best_val:
                    best_val = val
                    best_prev = j
            row.append((best_val, best_prev))
        dp.append(row)

    best_last_j = 0
    best_last_v = 1e18
    for j, (val, _) in enumerate(dp[m - 1]):
        last_seg = total_dur - cand_lists[m - 1][j][0]
        pen_last = 8.0 if last_seg < min_scene_dur else 0.0
        if val + pen_last < best_last_v:
            best_last_v = val + pen_last
            best_last_j = j

    chosen_cuts = [0.0] * m
    cur_j = best_last_j
    for i in range(m - 1, -1, -1):
        chosen_cuts[i] = cand_lists[i][cur_j][0]
        cur_j = dp[i][cur_j][1]

    bounds = [0.0] + chosen_cuts + [total_dur]
    for i in range(1, len(bounds) - 1):
        if bounds[i] <= bounds[i - 1] + 0.2:
            bounds[i] = min(total_dur - 0.2 * (len(bounds) - 1 - i), bounds[i - 1] + 0.25)

    return [(round(bounds[i], 3), round(bounds[i + 1], 3)) for i in range(n)]


def split_thai_karaoke_chunks(text: str, max_chars_per_chunk: int = 11) -> List[str]:
    s = re.sub(r"\s+", " ", str(text or "").strip())
    if not s:
        return []
    tokens = []
    try:
        from pythainlp.tokenize import word_tokenize
        tokens = [t for t in word_tokenize(s, engine="newmm") if t.strip()]
    except Exception:
        combining = set("ัิีึืุู็่้๊๋์ำะา")
        for p in s.split(" "):
            if len(p) <= max_chars_per_chunk:
                tokens.append(p)
            else:
                i = 0
                while i < len(p):
                    j = min(len(p), i + 7)
                    while j < len(p) and p[j] in combining:
                        j += 1
                    tokens.append(p[i:j])
                    i = j

    chunks = []
    buf = ""
    for tk in tokens:
        if not buf:
            buf = tk
        elif len(buf) + len(tk) <= max_chars_per_chunk:
            buf += tk
        else:
            chunks.append(buf.strip())
            buf = tk
    if buf.strip():
        chunks.append(buf.strip())
    return chunks


def build_karaoke_map_for_scenes(
    scene_texts: List[str],
    scene_audio_paths: List[Path],
    category: str = "anime",
    enabled: bool = True,
) -> dict:
    scenes_out = []
    t_cursor = 0.0
    sr = 16000
    cat = "dharma" if "dharma" in str(category or "").lower() else "anime"

    for idx, (txt, ap) in enumerate(zip(scene_texts, scene_audio_paths), start=1):
        p = Path(str(ap))
        dur = _probe_duration(p) if p.exists() else 0.0
        if dur <= 0.1:
            dur = max(1.8, len(str(txt or "")) / 13.0)

        t0 = round(t_cursor, 3)
        t1 = round(t_cursor + dur, 3)

        y = _decode_mono_f32(p, sr=sr) if p.exists() else np.zeros(0, dtype=np.float32)
        speak_start = 0.03
        speak_end = max(speak_start + 0.2, dur - 0.05)
        if y.size >= sr // 4:
            hop = sr // 50
            n_fr = len(y) // hop
            rms = np.sqrt(np.mean(y[: n_fr * hop].reshape(n_fr, hop) ** 2, axis=1) + 1e-12)
            thr = float(np.max(rms)) * 0.12
            active = np.where(rms >= thr)[0]
            if active.size >= 2:
                speak_start = max(0.0, float(active[0]) * 0.02)
                speak_end = min(dur, float(active[-1] + 1) * 0.02)
                if speak_end - speak_start < 0.25:
                    speak_start, speak_end = 0.03, max(0.3, dur - 0.05)

        chunks = split_thai_karaoke_chunks(txt, max_chars_per_chunk=11 if cat == "anime" else 14)
        words_out = []
        if chunks:
            w_lens = [max(2, len(c)) for c in chunks]
            tot_c = float(sum(w_lens))
            span = max(0.2, speak_end - speak_start)
            cur_w = t0 + speak_start
            for ch, wl in zip(chunks, w_lens):
                w_dur = (wl / tot_c) * span
                words_out.append({"w": ch, "s": round(cur_w, 3), "e": round(cur_w + w_dur, 3)})
                cur_w += w_dur

        scenes_out.append({
            "id": idx,
            "start": t0,
            "end": t1,
            "text": str(txt or "").strip(),
            "words": words_out,
        })
        t_cursor += dur

    return {
        "version": "v9.2-step-c",
        "category": cat,
        "enabled": bool(enabled),
        "total_duration": round(t_cursor, 3),
        "scenes": scenes_out,
    }


def _call_single_shot_gemini_tts(full_script: str, master_mp3: Path, gender: str = "MALE", speed: float = DEFAULT_SPEED) -> bool:
    raw_keys = os.environ.get("GEMINI_API_KEYS", "") or os.environ.get("GEMINI_API_KEY", "")
    keys = [k.strip() for k in re.split(r"[\s,;]+", raw_keys) if k.strip() and not k.strip().endswith("NOXA")]
    keys = list(dict.fromkeys(keys))
    if not keys:
        return False
    random.shuffle(keys)

    g_raw = str(gender or os.environ.get("VOICE_GENDER", "MALE")).strip().upper()
    is_female = any(k in g_raw for k in ("FEMALE", "หญิง", "PREMWADEE", "ACHARA", "AOEDE", "KORE"))
    tone_env = str(os.environ.get("VOICE_TONE", "")).upper()
    voice_name = "Charon" if ("DEEP" in tone_env or "DOC" in tone_env) else (DEFAULT_FEMALE_VOICE if is_female else DEFAULT_MALE_VOICE)

    af_master = (
        "silenceremove=start_periods=1:start_silence=0.04:start_threshold=-45dB,"
        "areverse,silenceremove=start_periods=1:start_silence=0.08:start_threshold=-45dB,areverse,"
        f"atempo={float(speed):.2f},loudnorm=I=-16:TP=-1.5:LRA=11"
    )

    for mdl in ("gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts", "gemini-2.5-flash-preview-tts"):
        for k_idx, api_key in enumerate(keys[:5], start=1):
            tmp_raw = master_mp3.with_name(master_mp3.stem + "_raw.pcm")
            try:
                print(f"🎙️ [V9.2 Single-Shot TTS] ยิงบทเต็มทั้งตอนครั้งเดียว ({len(full_script)} ตัวอักษร) -> {mdl} ({voice_name} | K#{k_idx})...", flush=True)
                resp = requests.post(
                    f"{API_BASE}/{mdl}:generateContent?key={api_key}",
                    json={
                        "contents": [{"parts": [{"text": full_script}]}],
                        "generationConfig": {
                            "temperature": 0.15,
                    "responseModalities": ["AUDIO"],
                            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice_name}}},
                        },
                    },
                    timeout=35,
                )
                if resp.status_code != 200:
                    print(f"   ⚠️ Single-Shot {mdl} K#{k_idx} HTTP {resp.status_code}", flush=True)
                    continue
                b64_data, mime = "", ""
                for c in resp.json().get("candidates") or []:
                    for prt in (c.get("content") or {}).get("parts") or []:
                        idata = prt.get("inlineData") or prt.get("inline_data") or {}
                        if idata.get("data"):
                            b64_data = idata["data"]
                            mime = str(idata.get("mimeType") or idata.get("mime_type") or "").lower()
                            break
                    if b64_data:
                        break
                if not b64_data:
                    continue

                raw_bytes = base64.b64decode(b64_data)
                if len(raw_bytes) < 16000:
                    continue
                tmp_raw.write_bytes(raw_bytes)

                if "l16" in mime or "pcm" in mime or not mime:
                    sr_m = re.search(r"rate=(\d+)", mime)
                    sr_val = sr_m.group(1) if sr_m else "24000"
                    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "s16le", "-ar", sr_val, "-ac", "1", "-i", str(tmp_raw), "-af", af_master, "-c:a", "libmp3lame", "-b:a", "192k", str(master_mp3)]
                else:
                    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(tmp_raw), "-af", af_master, "-c:a", "libmp3lame", "-b:a", "192k", str(master_mp3)]

                ff = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
                if ff.returncode == 0 and master_mp3.exists() and master_mp3.stat().st_size > 15000:
                    dur = _probe_duration(master_mp3)
                    if dur >= max(8.0, len(full_script) / 28.0):
                        print(f"✅ [V9.2 Single-Shot TTS] ได้ไฟล์เสียงหลักทั้งตอนสำเร็จ! ({dur:.1f}s | เสียงเดียว {voice_name} 100%)", flush=True)
                        return True
                    print(f"   ⚠️ เสียงสั้นเกินคาด ({dur:.1f}s) -> ลองคีย์ถัดไป", flush=True)
            except Exception as ex:
                safe_e = re.sub(r"key=[A-Za-z0-9._-]+", "key=***", str(ex))[:70]
                print(f"   ⚠️ Single-Shot {mdl} K#{k_idx}: {safe_e}", flush=True)
            finally:
                if tmp_raw.exists():
                    try:
                        tmp_raw.unlink()
                    except Exception:
                        pass
    return False


def generate_single_shot_episode_audio(
    scene_texts: List[str],
    out_dir,
    gender: str = "MALE",
    mode: str = "ANIME",
    speed: float = DEFAULT_SPEED,
    filenames: List[str] = None,
) -> bool:
    # เจนเสียงทั้งตอนรวดเดียว (1 API Call) -> ตัดแบ่งเป็น s01.mp3..sNN.mp3 ด้วย DP Silence Aligner -> สร้าง karaoke_map.json
    if not scene_texts or len(scene_texts) < 2:
        return False
    out_p = Path(str(out_dir))
    out_p.mkdir(parents=True, exist_ok=True)

    spoken_list = [_clean_thai_spoken(t, mode=mode) for t in scene_texts]
    if any(not s for s in spoken_list):
        return False

    full_script = "\n\n".join(spoken_list)
    master_mp3 = out_p / "episode_voice_master.mp3"

    if not _call_single_shot_gemini_tts(full_script, master_mp3, gender=gender, speed=speed):
        print("⚠️ [V9.2 Single-Shot TTS] ไม่สำเร็จ -> ไหลกลับโหมดเจนทีละซีนอัตโนมัติ", flush=True)
        return False

    total_dur = _probe_duration(master_mp3)
    y = _decode_mono_f32(master_mp3, sr=16000)
    pauses = detect_pause_candidates(master_mp3, sr=16000)
    bounds = align_scene_boundaries(spoken_list, total_dur, pauses, y=y, sr=16000)
    print(f"✂️ [V9.2 Auto-Align] พบจุดเว้นหายใจ {len(pauses)} จุด -> ตัดแบ่ง {len(bounds)} ซีนเรียบร้อย!", flush=True)

    out_files = []
    manifest = {}
    for idx, ((t0, t1), raw_t) in enumerate(zip(bounds, scene_texts), start=1):
        fname = filenames[idx - 1] if (filenames and idx - 1 < len(filenames)) else f"s{idx:02d}.mp3"
        dest = out_p / fname
        seg_dur = max(0.35, t1 - t0)
        af_cut = f"afade=t=in:st=0:d=0.015,afade=t=out:st={max(0.05, seg_dur - 0.02):.3f}:d=0.02,apad=pad_dur=0.06"
        ff = subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-ss", f"{t0:.3f}", "-t", f"{seg_dur:.3f}", "-i", str(master_mp3), "-af", af_cut, "-c:a", "libmp3lame", "-b:a", "192k", str(dest)],
            capture_output=True, text=True, timeout=30,
        )
        if ff.returncode != 0 or not dest.exists() or dest.stat().st_size < 1200:
            print(f"⚠️ [V9.2 Auto-Align] ตัด {fname} ไม่ผ่าน -> ยกเลิก cache", flush=True)
            return False
        out_files.append(dest)
        manifest[fname] = {
            "hash": _text_hash(raw_t),
            "clean_hash": _text_hash(_clean_thai_spoken(raw_t, mode=mode)),
            "start": t0,
            "end": t1,
            "dur": round(seg_dur, 3),
        }

    (out_p / "single_shot_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    show_subs = os.environ.get("SHOW_SUBTITLES", "true").strip().lower() not in ("false", "0", "no", "off")
    kmap = build_karaoke_map_for_scenes(scene_texts, out_files, category=mode.lower(), enabled=show_subs)
    (out_p / "karaoke_map.json").write_text(json.dumps(kmap, ensure_ascii=False), encoding="utf-8")
    print(f"🎤 [V9.2 Karaoke Map] สร้างซับคำต่อคำครบ {len(kmap['scenes'])} ซีน (รวม {kmap['total_duration']:.1f}s) เรียบร้อย!", flush=True)
    return True


def check_single_shot_cache(out_path, raw_text: str) -> bool:
    import time as _time
    try:
        p = Path(str(out_path))
        mf = p.parent / "single_shot_manifest.json"
        if not mf.exists() or not p.exists() or p.stat().st_size < 1200:
            return False
        data = json.loads(mf.read_text(encoding="utf-8"))
        entry = data.get(p.name)
        if not isinstance(entry, dict):
            return False
        same_run = (_time.time() - mf.stat().st_mtime) < 300.0
        h_raw = _text_hash(raw_text)
        h_clean = _text_hash(_clean_thai_spoken(raw_text, mode="ANIME"))
        if entry.get("hash") in (h_raw, h_clean) or entry.get("clean_hash") in (h_raw, h_clean) or same_run:
            print(f"⚡ [V9.2 Single-Shot Cache] ใช้เสียงเดียวทั้งตอน {p.name} ({entry.get('dur', 0):.2f}s | 0 API Call!)", flush=True)
            return True
    except Exception:
        pass
    return False


def build_and_embed_karaoke(ep_dir, html_path, category: str = "anime") -> bool:
    # ฝัง window.__KARAOKE_MAP__ + engine/karaoke_sync.js แบบ inline ลง index.html
    ep_p = Path(str(ep_dir))
    hp = Path(str(html_path))
    if not hp.exists():
        return False

    show_subs = os.environ.get("SHOW_SUBTITLES", "true").strip().lower() not in ("false", "0", "no", "off")
    km_path = ep_p / "karaoke_map.json"
    km_audio_path = ep_p / "audio" / "karaoke_map.json"
    kmap = None

    for cand_km in (km_path, km_audio_path):
        if cand_km.exists():
            try:
                kmap = json.loads(cand_km.read_text(encoding="utf-8"))
                kmap["enabled"] = bool(show_subs)
                break
            except Exception:
                kmap = None

    if not kmap:
        sb_path = ep_p / "storyboard.json"
        if sb_path.exists():
            try:
                sb = json.loads(sb_path.read_text(encoding="utf-8"))
                scenes = sb if isinstance(sb, list) else (sb.get("scenes") or sb.get("shots") or [])
                texts, audios = [], []
                for idx, sc in enumerate(scenes, start=1):
                    if not isinstance(sc, dict):
                        continue
                    tx = sc.get("narration") or sc.get("voice_text") or sc.get("subtitle") or sc.get("text") or ""
                    texts.append(str(tx))
                    audios.append((ep_p / "audio" / f"s{idx:02d}.mp3") if (ep_p / "audio" / f"s{idx:02d}.mp3").exists() else (ep_p / f"s{idx:02d}.mp3"))
                if texts:
                    kmap = build_karaoke_map_for_scenes(texts, audios, category=category, enabled=show_subs)
                    km_path.write_text(json.dumps(kmap, ensure_ascii=False), encoding="utf-8")
            except Exception as ex:
                print(f"⚠️ [V9.2 Karaoke] fallback build skip: {str(ex)[:80]}", flush=True)

    if not kmap or not kmap.get("scenes"):
        return False

    htxt = hp.read_text(encoding="utf-8")
    k_json = json.dumps(kmap, ensure_ascii=False)
    k_tag = f'<script id="v92-karaoke-map">window.__KARAOKE_MAP__ = {k_json};</script>'
    if 'id="v92-karaoke-map"' in htxt:
        htxt = re.sub(r'<script id="v92-karaoke-map">[\s\S]*?</script>', lambda _m: k_tag, htxt, count=1)
    elif "</head>" in htxt:
        htxt = htxt.replace("</head>", f"  {k_tag}\n</head>", 1)
    else:
        htxt += "\n" + k_tag

    k_js = REPO_ROOT / "engine" / "karaoke_sync.js"
    if k_js.exists():
        end_script = "</" + "script>"
        safe_end = "<\\/" + "script>"
        k_body = k_js.read_text(encoding="utf-8").replace(end_script, safe_end)
        js_tag = f'<script id="v92-karaoke-js">\n{k_body}\n</script>'
        if 'id="v92-karaoke-js"' in htxt:
            htxt = re.sub(r'<script id="v92-karaoke-js">[\s\S]*?</script>', lambda _m: js_tag, htxt, count=1)
        elif "</body>" in htxt:
            htxt = htxt.replace("</body>", f"{js_tag}\n</body>", 1)
        else:
            htxt += "\n" + js_tag

    hp.write_text(htxt, encoding="utf-8")
    print(f"🎤✨ [V9.2 Karaoke Sync] ฝังซับเด้งตามคำ ({len(kmap['scenes'])} ซีน, enabled={show_subs}) ลง {hp.name} สำเร็จ!", flush=True)
    return True
# === [V9.5 VOICE_LOCK_FIX START] ===
_V95_VOICE_LOCK_ACTIVE = True
# === [V9.5 VOICE_LOCK_FIX END] ===
