# -*- coding: utf-8 -*-
# V9.2 Step A: Openverse Royalty-Free Audio Harvester (0 API Key Required)
# ค้นเพลง BGM (CC0/CC-BY) แยก assets/bgm/anime & dharma + เสียง SFX (whoosh/impact/lightning) ลง assets/sfx/
import argparse
import re
import subprocess
import time
from pathlib import Path
import requests

REPO_ROOT = Path(__file__).resolve().parent.parent
OPENVERSE_API = "https://api.openverse.org/v1/audio/"
HEADERS = {
    "User-Agent": "AnimeStudioFactory/9.2 (https://github.com/wutsom012-svg/Anime-Studio-Factory)",
    "Accept": "application/json",
}
BANNED_KW = (
    "speech", "voice", "vocal", "singing", "lyrics", "podcast", "interview", "lecture",
    "audiobook", "talk", "narration", "horror", "creepy", "scary", "ghost", "eerie",
    "dark ambient", "drone", "sinister", "nightmare", "scream", "crying", "arabic",
)

BGM_SPECS = {
    "anime": {
        "queries": [
            "epic action orchestral instrumental",
            "anime battle synth rock instrumental",
            "cinematic adventure drum beat",
            "heroic fantasy soundtrack",
        ],
        "min_dur": 25.0,
        "max_dur": 600.0,
        "clip_dur": 65.0,
        "lufs": -16,
    },
    "dharma": {
        "queries": [
            "calm piano meditation instrumental",
            "peaceful zen flute ambient",
            "relaxing acoustic guitar calm",
            "soft piano peaceful background",
        ],
        "min_dur": 25.0,
        "max_dur": 600.0,
        "clip_dur": 65.0,
        "lufs": -18,
    },
}

SFX_SPECS = {
    "whoosh": {
        "queries": ["whoosh swish transition", "fast air swoosh"],
        "min_dur": 0.15,
        "max_dur": 4.0,
        "clip_dur": 1.2,
    },
    "impact": {
        "queries": ["anime punch hit impact", "comic slap punch bass hit"],
        "min_dur": 0.15,
        "max_dur": 4.0,
        "clip_dur": 1.2,
    },
    "lightning": {
        "queries": ["thunder lightning electric zap", "electric spark crackle"],
        "min_dur": 0.20,
        "max_dur": 6.0,
        "clip_dur": 1.8,
    },
}


def _probe_dur(path: Path) -> float:
    try:
        pr = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            capture_output=True, text=True, timeout=15,
        )
        return float(pr.stdout.strip()) if pr.returncode == 0 and pr.stdout.strip() else 0.0
    except Exception:
        return 0.0


def _search_openverse(query: str, category: str = "music", page_size: int = 15) -> list:
    params = {
        "q": query,
        "license": "cc0,by,pdm",
        "category": category,
        "page_size": page_size,
    }
    try:
        r = requests.get(OPENVERSE_API, params=params, headers=HEADERS, timeout=20)
        if r.status_code == 200:
            return r.json().get("results") or []
        print(f"   ⚠️ Openverse '{query}' HTTP {r.status_code}", flush=True)
    except Exception as ex:
        print(f"   ⚠️ Openverse '{query}' err: {str(ex)[:70]}", flush=True)
    return []


def harvest_openverse(target_bgm: int = 4, target_sfx: int = 2) -> dict:
    tmp_dir = Path("/tmp/asf_openverse_v92")
    tmp_dir.mkdir(parents=True, exist_ok=True)
    summary = {"bgm_added": {}, "sfx_added": {}}

    bgm_credits = REPO_ROOT / "assets/bgm/CREDITS.md"
    bgm_rows = []
    if bgm_credits.exists():
        bgm_rows = [ln for ln in bgm_credits.read_text(encoding="utf-8").splitlines() if ln.startswith("| `")]

    seen_urls = set()
    for cat, spec in BGM_SPECS.items():
        dest = REPO_ROOT / "assets/bgm" / cat
        dest.mkdir(parents=True, exist_ok=True)
        existing = [p for p in dest.iterdir() if p.is_file() and p.suffix.lower() == ".mp3" and p.stat().st_size > 20000]
        saved = len(existing)
        added_here = 0
        if saved >= target_bgm:
            print(f"🎵 [Openverse BGM {cat}] มีครบ {saved}/{target_bgm} เพลงแล้ว -> ข้าม", flush=True)
            summary["bgm_added"][cat] = 0
            continue

        print(f"🔎 [Openverse BGM -> {cat}] ค้นเพลงฟรี CC0/CC-BY (มีแล้ว {saved}, เป้า {target_bgm})...", flush=True)
        for q in spec["queries"]:
            if saved >= target_bgm:
                break
            items = _search_openverse(q, category="music", page_size=15)
            time.sleep(0.5)
            for it in items:
                if saved >= target_bgm:
                    break
                url = str(it.get("url") or "").strip()
                title = str(it.get("title") or "track").strip()
                creator = str(it.get("creator") or "Openverse").strip()
                lic = str(it.get("license") or "cc0").upper()
                dur_ms = int(it.get("duration") or 0)
                if not url or url in seen_urls:
                    continue
                if dur_ms and (dur_ms < spec["min_dur"] * 1000 or dur_ms > spec["max_dur"] * 1000):
                    continue
                hay = f"{title} {it.get('tags') or ''} {it.get('genres') or ''}".lower()
                if any(bk in hay for bk in BANNED_KW):
                    continue

                ext = Path(url.split("?")[0]).suffix.lower()
                if ext not in (".mp3", ".ogg", ".wav", ".flac", ".m4a"):
                    ext = ".mp3"
                dl_f = tmp_dir / f"ov_bgm_{cat}_{saved}{ext}"
                try:
                    dr = requests.get(url, headers=HEADERS, timeout=25)
                    if dr.status_code != 200 or len(dr.content) < 120_000:
                        continue
                    dl_f.write_bytes(dr.content)
                    dur = _probe_dur(dl_f)
                    if dur < spec["min_dur"] or dur > spec["max_dur"]:
                        continue
                    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", title).strip("_")[:26] or "track"
                    out_name = f"bgm_{cat}_ov_{saved + 1:02d}_{slug}.mp3"
                    out_mp3 = dest / out_name
                    clip_d = min(dur, spec["clip_dur"])
                    af = f"loudnorm=I={spec['lufs']}:TP=-1.5:LRA=11,afade=t=in:st=0:d=1.0,afade=t=out:st={max(1.0, clip_d - 1.5):.2f}:d=1.5"
                    ff = subprocess.run(
                        ["ffmpeg", "-y", "-v", "error", "-i", str(dl_f), "-t", f"{clip_d:.2f}", "-vn", "-ac", "2", "-ar", "44100", "-af", af, "-c:a", "libmp3lame", "-b:a", "112k", str(out_mp3)],
                        capture_output=True, text=True, timeout=45,
                    )
                    if ff.returncode == 0 and out_mp3.exists() and out_mp3.stat().st_size > 80_000:
                        seen_urls.add(url)
                        saved += 1
                        added_here += 1
                        print(f"  ✅ [Openverse BGM {cat} #{saved}] {out_name} ({clip_d:.0f}s, {out_mp3.stat().st_size // 1024} KB) [{lic}]", flush=True)
                        bgm_rows.append(f"| `{cat}/{out_name}` | `Openverse ({creator})` | `{lic}` | `{title}` |")
                except Exception:
                    continue
                finally:
                    if dl_f.exists():
                        try:
                            dl_f.unlink()
                        except Exception:
                            pass
        summary["bgm_added"][cat] = added_here

    if bgm_rows:
        bgm_credits.parent.mkdir(parents=True, exist_ok=True)
        bgm_credits.write_text(
            "# Royalty-Free BGM Credits (Verified Instrumental Only)\n\n"
            "| File | Source | License | Original Track |\n"
            "| :--- | :--- | :--- | :--- |\n"
            + "\n".join(dict.fromkeys(bgm_rows)) + "\n",
            encoding="utf-8",
        )

    sfx_dir = REPO_ROOT / "assets/sfx"
    sfx_dir.mkdir(parents=True, exist_ok=True)
    sfx_credits = sfx_dir / "CREDITS.md"
    sfx_rows = []
    if sfx_credits.exists():
        sfx_rows = [ln for ln in sfx_credits.read_text(encoding="utf-8").splitlines() if ln.startswith("| `")]

    for kind, spec in SFX_SPECS.items():
        existing = [p for p in sfx_dir.iterdir() if p.is_file() and p.name.startswith(f"sfx_{kind}_") and p.suffix.lower() == ".mp3" and p.stat().st_size > 2000]
        saved = len(existing)
        added_here = 0
        if saved >= target_sfx:
            print(f"🔊 [Openverse SFX {kind}] มีครบ {saved}/{target_sfx} ไฟล์แล้ว -> ข้าม", flush=True)
            summary["sfx_added"][kind] = 0
            continue

        print(f"🔎 [Openverse SFX -> {kind}] ค้นเสียงเอฟเฟกต์ CC0/CC-BY...", flush=True)
        for q in spec["queries"]:
            if saved >= target_sfx:
                break
            items = _search_openverse(q, category="sound_effect", page_size=12)
            time.sleep(0.5)
            for it in items:
                if saved >= target_sfx:
                    break
                url = str(it.get("url") or "").strip()
                title = str(it.get("title") or kind).strip()
                creator = str(it.get("creator") or "Openverse").strip()
                lic = str(it.get("license") or "cc0").upper()
                if not url or url in seen_urls:
                    continue
                if any(bk in title.lower() for bk in ("speech", "voice", "song", "music", "talk")):
                    continue
                ext = Path(url.split("?")[0]).suffix.lower()
                if ext not in (".mp3", ".ogg", ".wav", ".flac", ".m4a"):
                    ext = ".mp3"
                dl_f = tmp_dir / f"ov_sfx_{kind}_{saved}{ext}"
                try:
                    dr = requests.get(url, headers=HEADERS, timeout=20)
                    if dr.status_code != 200 or len(dr.content) < 3000:
                        continue
                    dl_f.write_bytes(dr.content)
                    dur = _probe_dur(dl_f)
                    if dur < spec["min_dur"] or dur > spec["max_dur"]:
                        continue
                    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", title).strip("_")[:22] or kind
                    out_name = f"sfx_{kind}_{saved + 1:02d}_{slug}.mp3"
                    out_mp3 = sfx_dir / out_name
                    clip_d = min(dur, spec["clip_dur"])
                    af = f"loudnorm=I=-15:TP=-1.5:LRA=11,afade=t=out:st={max(0.05, clip_d - 0.12):.2f}:d=0.12"
                    ff = subprocess.run(
                        ["ffmpeg", "-y", "-v", "error", "-i", str(dl_f), "-t", f"{clip_d:.2f}", "-vn", "-ac", "2", "-ar", "44100", "-af", af, "-c:a", "libmp3lame", "-b:a", "128k", str(out_mp3)],
                        capture_output=True, text=True, timeout=30,
                    )
                    if ff.returncode == 0 and out_mp3.exists() and out_mp3.stat().st_size > 2000:
                        seen_urls.add(url)
                        saved += 1
                        added_here += 1
                        print(f"  ✅ [Openverse SFX {kind} #{saved}] {out_name} ({clip_d:.2f}s, {out_mp3.stat().st_size // 1024} KB) [{lic}]", flush=True)
                        sfx_rows.append(f"| `{out_name}` | `Openverse ({creator})` | `{lic}` | `{title}` |")
                except Exception:
                    continue
                finally:
                    if dl_f.exists():
                        try:
                            dl_f.unlink()
                        except Exception:
                            pass
        summary["sfx_added"][kind] = added_here

    if sfx_rows:
        sfx_credits.write_text(
            "# Royalty-Free SFX Credits (Openverse CC0/CC-BY)\n\n"
            "| File | Source | License | Original Sound |\n"
            "| :--- | :--- | :--- | :--- |\n"
            + "\n".join(dict.fromkeys(sfx_rows)) + "\n",
            encoding="utf-8",
        )

    return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Harvest CC0/CC-BY BGM & SFX from Openverse API (No API Key)")
    ap.add_argument("--bgm", type=int, default=4, help="Target BGM tracks per folder")
    ap.add_argument("--sfx", type=int, default=2, help="Target SFX files per type")
    args = ap.parse_args()
    print(harvest_openverse(target_bgm=args.bgm, target_sfx=args.sfx))
