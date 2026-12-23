# -*- coding: utf-8 -*-
# V9.2 Step A: Librosa Beat & Energy Analyzer + Deterministic BGM Lock (Anime + Dharma Studio)
import argparse
import json
import os
import random
import re
import subprocess
import wave
from pathlib import Path
from typing import Optional
import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
BGM_ROOT = REPO_ROOT / "assets" / "bgm"


def _decode_mono_f32(audio_path: Path, sr: int = 22050, max_sec: float = 120.0) -> np.ndarray:
    try:
        cmd = [
            "ffmpeg", "-v", "error", "-i", str(audio_path),
            "-t", f"{max_sec:.2f}", "-ac", "1", "-ar", str(sr),
            "-f", "f32le", "-",
        ]
        pr = subprocess.run(cmd, capture_output=True, timeout=45)
        if pr.returncode == 0 and len(pr.stdout) >= sr * 2:
            return np.frombuffer(pr.stdout, dtype=np.float32).copy()
    except Exception:
        pass

    if audio_path.suffix.lower() == ".wav":
        try:
            with wave.open(str(audio_path), "rb") as wf:
                nch = wf.getnchannels()
                fr = wf.getframerate()
                nframes = min(wf.getnframes(), int(fr * max_sec))
                raw = wf.readframes(nframes)
                arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                if nch > 1:
                    arr = arr.reshape(-1, nch).mean(axis=1)
                if fr != sr and len(arr) > 0:
                    x_old = np.linspace(0.0, 1.0, len(arr))
                    x_new = np.linspace(0.0, 1.0, int(len(arr) * sr / fr))
                    arr = np.interp(x_new, x_old, arr).astype(np.float32)
                return arr
        except Exception:
            pass
    return np.zeros(0, dtype=np.float32)


def _analyze_with_librosa(y: np.ndarray, sr: int) -> dict:
    import librosa

    hop = 512
    onset_env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop)
    tempo, beat_frames = librosa.beat.beat_track(onset_envelope=onset_env, sr=sr, hop_length=hop)
    bpm = float(np.asarray(tempo).reshape(-1)[0]) if np.size(tempo) > 0 else 120.0
    beat_times = librosa.frames_to_time(beat_frames, sr=sr, hop_length=hop)

    strong_beats = []
    if len(beat_frames) > 0:
        valid_frames = np.clip(beat_frames, 0, max(0, len(onset_env) - 1))
        strengths = onset_env[valid_frames]
        thresh = float(np.percentile(strengths, 68)) if len(strengths) >= 4 else float(np.mean(strengths))
        for idx, (bt, st) in enumerate(zip(beat_times, strengths)):
            if st >= thresh or (idx % 4 == 0):
                strong_beats.append(round(float(bt), 3))

    return {
        "engine": "librosa",
        "bpm": round(bpm, 1),
        "beats": [round(float(t), 3) for t in beat_times],
        "strong_beats": sorted(set(strong_beats)),
    }


def _analyze_numpy_fallback(y: np.ndarray, sr: int) -> dict:
    hop = 512
    win = 1024
    n_frames = max(0, (len(y) - win) // hop)
    if n_frames < 10:
        return {"engine": "numpy_fallback", "bpm": 120.0, "beats": [], "strong_beats": []}

    hann = np.hanning(win).astype(np.float32)
    prev_mag = None
    flux = np.zeros(n_frames, dtype=np.float32)
    for i in range(n_frames):
        seg = y[i * hop : i * hop + win] * hann
        mag = np.abs(np.fft.rfft(seg))
        if prev_mag is not None:
            diff = mag - prev_mag
            flux[i] = float(np.sum(diff[diff > 0]))
        prev_mag = mag

    if np.max(flux) > 1e-6:
        flux = flux / np.max(flux)
    fps = sr / hop
    min_gap = max(1, int(0.34 * fps))
    med = float(np.median(flux))
    std = float(np.std(flux))
    thresh = med + std * 0.85

    beats = []
    strong = []
    last_i = -min_gap
    for i in range(1, n_frames - 1):
        if i - last_i < min_gap:
            continue
        if flux[i] > thresh and flux[i] >= flux[i - 1] and flux[i] >= flux[i + 1]:
            t_sec = round(i / fps, 3)
            beats.append(t_sec)
            if flux[i] > med + std * 1.45:
                strong.append(t_sec)
            last_i = i

    bpm = 120.0
    if len(beats) >= 4:
        diffs = np.diff(beats)
        diffs = diffs[(diffs >= 0.30) & (diffs <= 1.20)]
        if len(diffs) > 0:
            bpm = round(float(60.0 / np.median(diffs)), 1)

    if not strong and beats:
        strong = beats[::4]

    return {
        "engine": "numpy_fallback",
        "bpm": bpm,
        "beats": beats,
        "strong_beats": strong,
    }


def _compute_energy_10hz(y: np.ndarray, sr: int) -> list:
    step = max(1, sr // 10)
    n_bins = len(y) // step
    if n_bins <= 0:
        return []
    reshaped = y[: n_bins * step].reshape(n_bins, step)
    rms = np.sqrt(np.mean(reshaped * reshaped, axis=1) + 1e-12)
    mx = float(np.max(rms)) or 1.0
    return [round(float(v / mx), 3) for v in rms]


def analyze_bgm_beats(audio_path, out_json_path=None, max_sec: float = 120.0) -> dict:
    p = Path(str(audio_path))
    sr = 22050
    result = {
        "source": p.name,
        "bgm_path": str(p),
        "duration_sec": 0.0,
        "engine": "none",
        "bpm": 120.0,
        "beats": [],
        "strong_beats": [],
        "energy_10hz": [],
    }
    if not p.exists() or p.stat().st_size < 4000:
        return result

    y = _decode_mono_f32(p, sr=sr, max_sec=max_sec)
    if y.size < sr:
        return result

    result["duration_sec"] = round(float(y.size / sr), 2)
    try:
        core = _analyze_with_librosa(y, sr)
    except Exception:
        core = _analyze_numpy_fallback(y, sr)

    result.update(core)
    result["energy_10hz"] = _compute_energy_10hz(y, sr)

    if out_json_path:
        out_p = Path(str(out_json_path))
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")

    print(
        f"🥁 [V9.2 Beat Analyzer ({result['engine']})] {p.name}: "
        f"BPM={result['bpm']} | beats={len(result['beats'])} | strong={len(result['strong_beats'])}",
        flush=True,
    )
    return result


def pick_and_lock_episode_bgm(ep_dir, category: str = "anime", html_path=None, fx_mode: str = "") -> dict:
    ep_p = Path(str(ep_dir))
    ep_p.mkdir(parents=True, exist_ok=True)
    cat = "dharma" if "dharma" in str(category or "").lower() else "anime"

    fx_enabled = os.environ.get("ENABLE_V92_MOTION_FX", "true").strip().lower() not in ("false", "0", "no", "off")
    comic_tick = os.environ.get("COMIC_ACTION_FX", "false").strip().lower() in ("true", "1", "yes", "on")
    story_mode_env = os.environ.get("STORY_MODE", "").strip().upper()
    if not fx_mode:
        fx_mode = "comic" if (comic_tick or story_mode_env == "COMIC_TON_FRIEND") else cat

    pool = []
    bgm_cat = "anime" if fx_mode == "comic" else cat
    for d in (BGM_ROOT / bgm_cat, BGM_ROOT / cat, BGM_ROOT):
        if d.exists():
            pool.extend([
                f for f in sorted(d.iterdir())
                if f.is_file() and f.suffix.lower() in (".mp3", ".wav", ".ogg", ".m4a") and f.stat().st_size > 20000
            ])
        if pool:
            break
    if pool:
        chosen = random.choice(pool)
        rel_bgm = str(chosen.relative_to(REPO_ROOT)) if str(chosen).startswith(str(REPO_ROOT)) else str(chosen)
        (ep_p / "chosen_bgm.txt").write_text(rel_bgm + "\n", encoding="utf-8")
        os.environ["CHOSEN_BGM_PATH"] = str(chosen)
        beat_map = analyze_bgm_beats(chosen, out_json_path=ep_p / "beat_map.json")
        chosen_label = chosen.name
    else:
        syn_bpm = 92.0 if cat == "dharma" else 120.0
        step_s = round(60.0 / syn_bpm, 3)
        syn_beats = [round(i * step_s, 3) for i in range(1, int(120.0 / step_s))]
        beat_map = {
            "source": "synthetic_pulse",
            "bgm_path": "",
            "duration_sec": 120.0,
            "engine": "synthetic_fallback",
            "bpm": syn_bpm,
            "beats": syn_beats,
            "strong_beats": syn_beats[::4],
            "energy_10hz": [0.65] * 600,
        }
        (ep_p / "beat_map.json").write_text(json.dumps(beat_map, ensure_ascii=False), encoding="utf-8")
        chosen_label = f"synthetic({syn_bpm:.0f}BPM)"
    beat_map["category"] = cat
    beat_map["fx_mode"] = fx_mode
    beat_map["enabled"] = bool(fx_enabled)

    if html_path:
        hp = Path(str(html_path))
        if hp.exists():
            htxt = hp.read_text(encoding="utf-8")
            compact = json.dumps(
                {
                    "source": beat_map.get("source", ""),
                    "category": cat,
                    "fx_mode": fx_mode,
                    "enabled": bool(fx_enabled),
                    "bpm": beat_map.get("bpm", 120.0),
                    "beats": beat_map.get("beats", []),
                    "strong_beats": beat_map.get("strong_beats", []),
                    "energy_10hz": beat_map.get("energy_10hz", []),
                },
                ensure_ascii=False,
            )
            beat_tag = f'<script id="v92-beat-map">window.__BEAT_MAP__ = {compact};</script>'
            if 'id="v92-beat-map"' in htxt:
                htxt = re.sub(r'<script id="v92-beat-map">[\s\S]*?</script>', lambda _m: beat_tag, htxt, count=1)
            elif "</head>" in htxt:
                htxt = htxt.replace("</head>", f"  {beat_tag}\n</head>", 1)
            else:
                htxt += "\n" + beat_tag

            if fx_enabled:
                fx_js = REPO_ROOT / "engine" / "v92_motion_fx.js"
                if fx_js.exists():
                    end_s = "</" + "script>"
                    safe_s = "<\\/" + "script>"
                    fx_body = fx_js.read_text(encoding="utf-8").replace(end_s, safe_s)
                    fx_tag = f'<script id="v92-motion-fx">\n{fx_body}\n</script>'
                    if 'id="v92-motion-fx"' in htxt:
                        htxt = re.sub(r'<script id="v92-motion-fx">[\s\S]*?</script>', lambda _m: fx_tag, htxt, count=1)
                    elif "</body>" in htxt:
                        htxt = htxt.replace("</body>", f"{fx_tag}\n</body>", 1)
                    else:
                        htxt += "\n" + fx_tag

            hp.write_text(htxt, encoding="utf-8")

            if fx_enabled:
                try:
                    embed_comic_kit_into_html(hp, fx_mode=fx_mode, enabled=True)
                except Exception as _ce:
                    print(f"⚠️ [V9.2 Comic Kit] skip: {str(_ce)[:80]}", flush=True)
                try:
                    from single_shot_tts import build_and_embed_karaoke as _embed_k
                    _embed_k(ep_p, hp, category=cat)
                except Exception as _ke:
                    print(f"⚠️ [V9.2 Karaoke] skip: {str(_ke)[:80]}", flush=True)

            print(f"🎯⚡ [V9.2-H Beat + FX + Comic Kit] เพลง={chosen_label} | mode={fx_mode} (enabled={fx_enabled}) -> {hp.name}", flush=True)

    return beat_map


def resolve_locked_bgm_path(hint_dir=None) -> Optional[Path]:
    env_p = os.environ.get("CHOSEN_BGM_PATH", "").strip()
    if env_p:
        p = Path(env_p)
        if not p.is_absolute():
            p = REPO_ROOT / p
        if p.exists() and p.stat().st_size > 15000:
            return p

    search_dirs = []
    if hint_dir:
        hd = Path(str(hint_dir))
        search_dirs.append(hd if hd.is_dir() else hd.parent)
    eps_root = REPO_ROOT / "episodes"
    if eps_root.exists():
        ep_dirs = sorted(
            [d for d in eps_root.iterdir() if d.is_dir() and (d / "chosen_bgm.txt").exists()],
            key=lambda d: (d / "chosen_bgm.txt").stat().st_mtime,
            reverse=True,
        )
        search_dirs.extend(ep_dirs[:2])

    for sd in search_dirs:
        cf = sd / "chosen_bgm.txt"
        if cf.exists():
            raw = cf.read_text(encoding="utf-8").strip().splitlines()
            if raw:
                p = Path(raw[0].strip())
                if not p.is_absolute():
                    p = REPO_ROOT / p
                if p.exists() and p.stat().st_size > 15000:
                    return p
    return None



# === [V9.2-E COMIC_KIT_EMBEDDER START] ===
def embed_comic_kit_into_html(html_path: Path, fx_mode: str = "comic", enabled: bool = True) -> bool:
    import base64 as _b64
    if not enabled or "comic" not in str(fx_mode or "").lower() or not html_path.exists():
        return False
    htxt = html_path.read_text(encoding="utf-8")

    stickers = {}
    sfx_dir = REPO_ROOT / "assets" / "comic_fx"
    if sfx_dir.exists():
        for svgp in sorted(sfx_dir.glob("*.svg")):
            stickers[svgp.stem] = "data:image/svg+xml;base64," + _b64.b64encode(svgp.read_bytes()).decode("ascii")

    css_dir = REPO_ROOT / "vendor" / "github_comic_kit" / "css"
    if css_dir.exists():
        css_chunks = [p.read_text(encoding="utf-8", errors="ignore") for p in sorted(css_dir.glob("*.css"))]
        if css_chunks:
            css_tag = '<style id="v92-github-comic-css">' + "\n".join(css_chunks) + "</style>"
            if 'id="v92-github-comic-css"' in htxt:
                htxt = re.sub(r'<style id="v92-github-comic-css">[\s\S]*?</style>', lambda _m: css_tag, htxt, count=1)
            elif "</head>" in htxt:
                htxt = htxt.replace("</head>", f"  {css_tag}\n</head>", 1)

    payload = json.dumps({"enabled": True, "fx_mode": fx_mode, "stickers": stickers}, ensure_ascii=False)
    data_tag = f'<script id="v92-comic-kit-data">window.__V92_COMIC_KIT__ = {payload};</script>'
    if 'id="v92-comic-kit-data"' in htxt:
        htxt = re.sub(r'<script id="v92-comic-kit-data">[\s\S]*?</script>', lambda _m: data_tag, htxt, count=1)
    elif "</head>" in htxt:
        htxt = htxt.replace("</head>", f"  {data_tag}\n</head>", 1)
    else:
        htxt += "\n" + data_tag

    loader_js = REPO_ROOT / "engine" / "v92_comic_kit_loader.js"
    if loader_js.exists():
        end_s = "</" + "script>"
        safe_s = "<\\/" + "script>"
        body_js = loader_js.read_text(encoding="utf-8").replace(end_s, safe_s)
        js_tag = f'<script id="v92-comic-kit-js">\n{body_js}\n</script>'
        if 'id="v92-comic-kit-js"' in htxt:
            htxt = re.sub(r'<script id="v92-comic-kit-js">[\s\S]*?</script>', lambda _m: js_tag, htxt, count=1)
        elif "</body>" in htxt:
            htxt = htxt.replace("</body>", f"{js_tag}\n</body>", 1)
        else:
            htxt += "\n" + js_tag

    html_path.write_text(htxt, encoding="utf-8")
    print(f"💥📦 [V9.2-H Comic Kit] ฝังสติกเกอร์ GitHub {len(stickers)} ชิ้น + CSShake/Animate + Danmaku ลง {html_path.name} แล้ว!", flush=True)
    return True
# === [V9.2-E COMIC_KIT_EMBEDDER END] ===

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Analyze BGM beat timestamps via librosa")
    ap.add_argument("audio", help="Path to BGM audio file")
    ap.add_argument("-o", "--out", default="", help="Output beat_map.json path")
    args = ap.parse_args()
    data = analyze_bgm_beats(args.audio, args.out or None)
    if not args.out:
        print(json.dumps({"bpm": data["bpm"], "beats_count": len(data["beats"]), "strong_count": len(data["strong_beats"]), "engine": data["engine"]}))
