#!/usr/bin/env python3
import argparse
import json
import os
import re
import subprocess
import time
from pathlib import Path
import requests

GEMINI_MODELS = ["gemini-3.8-flash", "gemini-flash-latest", "gemini-4-hydrogen"]


def detect_real_scene_cuts(video_path: Path, threshold: float = 27.0) -> list[dict]:
    try:
        from scenedetect import ContentDetector, detect
        scene_list = detect(str(video_path), ContentDetector(threshold=threshold))
        cuts = []
        for idx, (start_t, end_t) in enumerate(scene_list, 1):
            s_sec = round(start_t.get_seconds(), 2)
            e_sec = round(end_t.get_seconds(), 2)
            cuts.append({
                "cut_no": idx,
                "start_sec": s_sec,
                "end_sec": e_sec,
                "duration_sec": round(max(0.1, e_sec - s_sec), 2),
                "timecode": f"{start_t.get_timecode()[:8]}-{end_t.get_timecode()[:8]}",
            })
        if cuts:
            print(f"🎬 [PySceneDetect] ตรวจพบการตัดฉากจริง {len(cuts)} ช็อต!", flush=True)
            return cuts
    except Exception as e:
        print(f"ℹ️ [PySceneDetect] ไม่พร้อมใช้งาน ({str(e)[:60]}) -> ใช้ ffprobe แบ่งช่วงแทน", flush=True)

    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(video_path)],
        capture_output=True, text=True,
    )
    dur = max(10.0, float((probe.stdout or "60").strip() or 60))
    n = 7
    step = dur / n
    return [
        {"cut_no": i + 1, "start_sec": round(i * step, 2), "end_sec": round((i + 1) * step, 2), "duration_sec": round(step, 2)}
        for i in range(n)
    ]


def _pick_keys(prefer_free: bool = True) -> list[str]:
    paid = (os.environ.get("DHARMA_LLM_KEY") or os.environ.get("DHARMA_LLM_API_KEY") or "").strip()
    free_raw = (os.environ.get("GEMINI_API_KEYS") or os.environ.get("GEMINI_API_KEY") or "").replace("\n", ",")
    frees = [k.strip() for k in free_raw.split(",") if k.strip() and k.strip() != paid]
    return (frees + ([paid] if paid else [])) if prefer_free else (([paid] if paid else []) + frees)


def _upload_gemini_file(video_path: Path, api_key: str) -> tuple[str, str]:
    size = video_path.stat().st_size
    r0 = requests.post(
        f"https://generativelanguage.googleapis.com/upload/v1beta/files?key={api_key}",
        headers={
            "X-Goog-Upload-Protocol": "resumable",
            "X-Goog-Upload-Command": "start",
            "X-Goog-Upload-Header-Content-Length": str(size),
            "X-Goog-Upload-Header-Content-Type": "video/mp4",
            "Content-Type": "application/json",
        },
        json={"file": {"display_name": video_path.name}},
        timeout=30,
    )
    r0.raise_for_status()
    up_url = r0.headers.get("X-Goog-Upload-URL") or r0.headers.get("x-goog-upload-url")
    with open(video_path, "rb") as f:
        r1 = requests.post(
            up_url,
            headers={"Content-Length": str(size), "X-Goog-Upload-Offset": "0", "X-Goog-Upload-Command": "upload, finalize"},
            data=f, timeout=180,
        )
    r1.raise_for_status()
    fo = r1.json().get("file") or r1.json()
    fname, furi, state = fo.get("name", ""), fo.get("uri", ""), str(fo.get("state", "ACTIVE")).upper()
    t0 = time.time()
    while state == "PROCESSING" and (time.time() - t0) < 90:
        time.sleep(3)
        chk = requests.get(f"https://generativelanguage.googleapis.com/v1beta/{fname}?key={api_key}", timeout=20)
        if chk.status_code == 200:
            j = chk.json()
            state, furi = str(j.get("state", "")).upper(), j.get("uri") or furi
    if state != "ACTIVE":
        raise RuntimeError(f"Gemini File state={state}")
    return fname, furi


def extract_blueprint(video_path: Path, blueprint_name: str, prefer_free: bool = True) -> dict:
    cuts = detect_real_scene_cuts(video_path)
    cuts_json = json.dumps(cuts[:24], ensure_ascii=False)

    prompt = (
        "You are a World-Class Film Cinematographer & Viral Short-Form Reverse Engineer.\n"
        "Analyze BOTH the visuals and audio of this reference video alongside its real PySceneDetect cut timestamps below.\n"
        f"Real detected scene cuts:\n{cuts_json}\n\n"
        "Reverse-engineer the EXACT filmmaking recipe (camera angles, lens feel, lighting, color palette, editing rhythm, hook psychology, voice cadence, and narrative beat structure) "
        "into a reusable JSON Blueprint so our automated pipeline can produce NEW Dharma/storytelling shorts with the EXACT same cinematic craft.\n\n"
        "Return ONLY valid JSON matching this schema:\n"
        "{\n"
        f'  "blueprint_id": "{blueprint_name}",\n'
        '  "blueprint_title_th": "ชื่อสไตล์สูตรนี้ (ภาษาไทยสั้นจำง่าย)",\n'
        '  "why_it_works_th": "วิเคราะห์แก่นจิตวิทยาและงานภาพว่าทำไมคลิปนี้ถึงดึงคนดูอยู่หมัด",\n'
        '  "hook_formula_th": "สูตร 0-3 วินาทีแรกที่ต้องเลียนแบบจังหวะเป๊ะ",\n'
        '  "pacing_profile": {"avg_shot_sec": 3.2, "rhythm": "fast_hook_then_breathe | steady_cinematic | rapid_montage", "scenes_count": 7, "shots_per_scene": 2},\n'
        '  "visual_style_lock_en": "Exact English FLUX prompt suffix for medium, lens, lighting, color grading, film grain, texture, ending with: no text, no watermark, vertical 9:16",\n'
        '  "camera_signature_en": ["list of 4-6 signature camera angles/movements used in this video"],\n'
        '  "voice_direction_th": "จังหวะเสียงพากย์ อารมณ์ การเว้นวรรค และดนตรีประกอบ",\n'
        '  "director_brief_th": "คำสั่งกำกับผู้เขียนบทภาษาไทยละเอียดทีละช่วง (ซีน 1..N) สำหรับ Swap เนื้อหาใหม่แต่คงโครงสร้างเดิม 100%",\n'
        '  "shot_recipe": [\n'
        '    {"scene_no": 1, "time_range": "00:00-00:04", "beat_role": "Hook", "camera_angle_en": "extreme close-up 85mm shallow DOF", "camera_motion": "slow push-in", "lighting_en": "moody warm tungsten rim light", "composition_pattern_en": "off-center subject with dark negative space"}\n'
        "  ]\n"
        "}"
    )

    keys = _pick_keys(prefer_free=prefer_free)
    if not keys:
        raise RuntimeError("ไม่พบ Gemini API Key")

    last_err = ""
    for key in keys[:5]:
        fname = ""
        try:
            fname, furi = _upload_gemini_file(video_path, key)
            for mdl in GEMINI_MODELS:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={key}",
                    json={
                        "contents": [{"parts": [{"file_data": {"mime_type": "video/mp4", "file_uri": furi}}, {"text": prompt}]}],
                        "generationConfig": {"temperature": 0.3, "responseMimeType": "application/json"},
                    },
                    timeout=150,
                )
                if r.status_code == 200:
                    txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                    txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt.strip())
                    bp = json.loads(txt)
                    bp["detected_cuts_count"] = len(cuts)
                    bp["detected_cuts"] = cuts[:24]
                    return bp
                last_err = f"{mdl} HTTP {r.status_code}: {r.text[:140]}"
        except Exception as e:
            last_err = str(e)[:140]
        finally:
            if fname:
                try:
                    requests.delete(f"https://generativelanguage.googleapis.com/v1beta/{fname}?key={key}", timeout=15)
                except Exception:
                    pass
    raise RuntimeError(f"แกะสูตรวิดีโอไม่สำเร็จ: {last_err}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True, help="Path to reference .mp4")
    ap.add_argument("--name", required=True, help="Blueprint ID (e.g. viral_indie_doc)")
    ap.add_argument("--out-dir", default="blueprints")
    ap.add_argument("--paid-first", action="store_true")
    args = ap.parse_args()

    vp = Path(args.video)
    assert vp.exists(), f"ไม่พบไฟล์ {vp}"
    safe_id = re.sub(r"[^a-zA-Z0-9_-]+", "_", args.name.strip().lower()).strip("_") or "ref_blueprint"
    bp = extract_blueprint(vp, safe_id, prefer_free=not args.paid_first)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"{safe_id}.json"
    out_file.write_text(json.dumps(bp, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"✅ บันทึก Blueprint เรียบร้อย -> {out_file}", flush=True)


if __name__ == "__main__":
    main()
