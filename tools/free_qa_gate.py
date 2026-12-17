#!/usr/bin/env python3
import argparse
import json
import os
import re
import subprocess
import time
from pathlib import Path
import requests


def run_local_tech_qa(mp4_path: Path) -> dict:
    issues = []
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,sample_aspect_ratio:format=duration", "-of", "json", str(mp4_path)],
        capture_output=True, text=True,
    )
    info = json.loads(probe.stdout or "{}")
    streams = info.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video"), {})
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)

    w, h = int(v.get("width") or 0), int(v.get("height") or 0)
    dur = float((info.get("format") or {}).get("duration") or 0.0)
    sar = str(v.get("sample_aspect_ratio") or "1:1")

    if not w or not h:
        issues.append("ไม่มีภาพวิดีโอในไฟล์")
    elif w >= h:
        issues.append(f"ไม่ใช่แนวตั้ง 9:16 ({w}x{h})")
    if sar not in ("1:1", "0:1", "N/A"):
        issues.append(f"SAR เพี้ยน ({sar})")
    if dur < 10.0:
        issues.append(f"คลิปสั้นผิดปกติ ({dur:.1f} วิ)")
    if not a:
        issues.append("ไม่มีเสียงพากย์")

    bd = subprocess.run(["ffmpeg", "-i", str(mp4_path), "-vf", "blackdetect=d=1.5:pix_th=0.08", "-an", "-f", "null", "-"], capture_output=True, text=True)
    blacks = re.findall(r"black_duration:([0-9.]+)", bd.stderr or "")
    if blacks:
        issues.append(f"พบจอดำค้าง {len(blacks)} ช่วง (สูงสุด {max(float(x) for x in blacks):.1f} วิ)")

    if a:
        vd = subprocess.run(["ffmpeg", "-i", str(mp4_path), "-af", "volumedetect", "-vn", "-f", "null", "-"], capture_output=True, text=True)
        mm = re.search(r"mean_volume:\s*([-0-9.]+)\s*dB", vd.stderr or "")
        if mm and float(mm.group(1)) < -42.0:
            issues.append(f"เสียงเบา/เงียบผิดปกติ ({mm.group(1)} dB)")

    return {"tech_pass": len(issues) == 0, "width": w, "height": h, "duration": round(dur, 1), "issues": issues}


def run_free_flash_ai_qa(mp4_path: Path) -> dict | None:
    paid = (os.environ.get("DHARMA_LLM_KEY") or "").strip()
    raw = (os.environ.get("GEMINI_API_KEYS") or "").replace("\n", ",")
    free_keys = [k.strip() for k in raw.split(",") if k.strip() and k.strip() != paid]
    if not free_keys:
        return None

    qa_vid = mp4_path
    if mp4_path.stat().st_size > 16 * 1024 * 1024:
        qa_vid = Path("/tmp/qa_free_480p.mp4")
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(mp4_path), "-vf", "scale=480:-2", "-c:v", "libx264", "-crf", "28", "-preset", "veryfast", "-c:a", "aac", "-b:a", "96k", str(qa_vid)],
            capture_output=True, check=True,
        )

    prompt = (
        "ตรวจ QA คลิปสั้น 9:16 นี้อย่างตรงไปตรงมา (ดูภาพ+ฟังเสียง): "
        "1) ภาพแตก/ค้าง/ตัวละครซ้อนกันไหม 2) ฟอนต์ไทยชัดไหม ซับหรือการ์ดทับตัวละครไหม 3) เสียงตรงซับและชัดไหม 4) 3 วิแรกน่าดูไหม "
        'ตอบเป็น JSON เท่านั้น: {"pass": true, "score": 9, "issues": [], "tip_th": "..."}'
    )
    for key in free_keys[:3]:
        fname = ""
        try:
            size = qa_vid.stat().st_size
            r0 = requests.post(
                f"https://generativelanguage.googleapis.com/upload/v1beta/files?key={key}",
                headers={"X-Goog-Upload-Protocol": "resumable", "X-Goog-Upload-Command": "start", "X-Goog-Upload-Header-Content-Length": str(size), "X-Goog-Upload-Header-Content-Type": "video/mp4", "Content-Type": "application/json"},
                json={"file": {"display_name": qa_vid.name}}, timeout=25,
            )
            if r0.status_code not in (200, 201):
                continue
            up_url = r0.headers.get("X-Goog-Upload-URL") or r0.headers.get("x-goog-upload-url")
            with open(qa_vid, "rb") as f:
                r1 = requests.post(up_url, headers={"Content-Length": str(size), "X-Goog-Upload-Offset": "0", "X-Goog-Upload-Command": "upload, finalize"}, data=f, timeout=120)
            if r1.status_code not in (200, 201):
                continue
            fo = r1.json().get("file") or r1.json()
            fname, furi, state = fo.get("name", ""), fo.get("uri", ""), str(fo.get("state", "ACTIVE")).upper()
            t0 = time.time()
            while state == "PROCESSING" and (time.time() - t0) < 60:
                time.sleep(3)
                c = requests.get(f"https://generativelanguage.googleapis.com/v1beta/{fname}?key={key}", timeout=15)
                if c.status_code == 200:
                    state, furi = str(c.json().get("state", "")).upper(), c.json().get("uri") or furi
            if state != "ACTIVE":
                continue
            for mdl in ("gemini-3.8-flash", "gemini-flash-latest"):
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={key}",
                    json={"contents": [{"parts": [{"file_data": {"mime_type": "video/mp4", "file_uri": furi}}, {"text": prompt}]}], "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"}},
                    timeout=90,
                )
                if r.status_code == 200:
                    txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", r.json()["candidates"][0]["content"]["parts"][0]["text"].strip())
                    return json.loads(txt)
        except Exception:
            continue
        finally:
            if fname:
                try:
                    requests.delete(f"https://generativelanguage.googleapis.com/v1beta/{fname}?key={key}", timeout=10)
                except Exception:
                    pass
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--with-free-ai", action="store_true")
    args = ap.parse_args()
    vp = Path(args.video)
    tech = run_local_tech_qa(vp)
    ai = run_free_flash_ai_qa(vp) if (args.with_free_ai and tech["tech_pass"]) else None
    print(json.dumps({"tech": tech, "ai": ai}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
