#!/usr/bin/env python3
import base64
import json
import os
import subprocess
import time
from pathlib import Path
import requests

_SETTINGS_CACHE: dict | None = None

DEFAULT_DRIVE_SUBFOLDER = "10_Dharma_Studio_รันมือ"

MODE_TO_DRIVE_SUBFOLDER = {
    # 01: ลูกถามแม่ตอบ & หนังสือเสียง
    "AUDIOBOOK": "01_ลูกถามแม่ตอบ_หนังสือเสียง",
    "DUAL_MOM_SON": "01_ลูกถามแม่ตอบ_หนังสือเสียง",
    "BOOK_FILE": "01_ลูกถามแม่ตอบ_หนังสือเสียง",
    # 02: พระไตรปิฎก SuttaCentral
    "TRIPITAKA_SERIES": "02_พระไตรปิฎก_SuttaCentral",
    "GROUNDED_STORYTELLING": "02_พระไตรปิฎก_SuttaCentral",
    "SUTTACENTRAL": "02_พระไตรปิฎก_SuttaCentral",
    "SUTTACENTRAL_VERBATIM": "02_พระไตรปิฎก_SuttaCentral",
    # 03: ประวัติศาสตร์ยาว YouTube
    "HISTORY_LONGFORM": "03_ประวัติศาสตร์ยาว_YouTube",
    "PROMPT_HISTORY": "03_ประวัติศาสตร์ยาว_YouTube",
    # 04: บทสนทนาอังกฤษ A/B
    "ENGLISH_DIALOGUE_AB": "04_บทสนทนาอังกฤษ_AB",
    "DUAL_EN_AB": "04_บทสนทนาอังกฤษ_AB",
    # 05: จิตวิทยาเรื่องรอบตัว 2D
    "PSYCH_COMEDY_2D": "05_จิตวิทยาเรื่องรอบตัว_2D",
    "PSYCH_COMEDY": "05_จิตวิทยาเรื่องรอบตัว_2D",
    # 06: ธรรมะ 2D เณรน้อย & พี่ธรรม
    "DHARMA_FRIENDS_2D": "06_ธรรมะ2D_เณรน้อย_พี่ธรรม",
    "WALK_TON_FRIEND": "06_ธรรมะ2D_เณรน้อย_พี่ธรรม",
    "COMIC_TON_FRIEND": "06_ธรรมะ2D_เณรน้อย_พี่ธรรม",
    "WALK_NEN_DHARMA": "06_ธรรมะ2D_เณรน้อย_พี่ธรรม",
    "NEN_DHARMA_WALK": "06_ธรรมะ2D_เณรน้อย_พี่ธรรม",
    # 07: นิทาน 2D Shadian
    "SHADIAN_ASSET_DIRECTOR": "07_นิทาน2D_Shadian",
    "SHADIAN_2D": "07_นิทาน2D_Shadian",
    # 08: เกมฟิสิกส์ & ASMR
    "ARCADE_ASMR": "08_เกมฟิสิกส์_ASMR",
    "PHYSICS_ASMR": "08_เกมฟิสิกส์_ASMR",
    # 09: อนิเมะเรื่องยาว & ตำนานลึกลับ
    "AUTO_ANIME": "09_อนิเมะเรื่องยาว_ตำนานลึกลับ",
    "ANIME": "09_อนิเมะเรื่องยาว_ตำนานลึกลับ",
    "ANIME_MYSTERY_LEGEND": "09_อนิเมะเรื่องยาว_ตำนานลึกลับ",
    # 10: Dharma Studio รันมือ
    "DHARMA_60S_PURE": "10_Dharma_Studio_รันมือ",
    "CLASSIC_STORY_PREMIUM": "10_Dharma_Studio_รันมือ",
    "HOOK_TRIPITAKA": "10_Dharma_Studio_รันมือ",
    "SURREAL_DHARMA_ART": "10_Dharma_Studio_รันมือ",
    "TON_FREESTYLE_TALK": "10_Dharma_Studio_รันมือ",
    # 92: รวมคลิปรายสัปดาห์
    "AUTO_COMPILATION": "92_รวมคลิปรายสัปดาห์",
}

_PREFIX_TO_MODE = (
    ("BOOK", "AUDIOBOOK"),
    ("TIPITAKA", "TRIPITAKA_SERIES"),
    ("HIST", "HISTORY_LONGFORM"),
    ("ENAB", "ENGLISH_DIALOGUE_AB"),
    ("PSYCH", "PSYCH_COMEDY_2D"),
    ("SHADIAN", "SHADIAN_ASSET_DIRECTOR"),
    ("ARCADE", "ARCADE_ASMR"),
    ("PHYSICS", "PHYSICS_ASMR"),
    ("ANIME", "AUTO_ANIME"),
    ("COMPILATION", "AUTO_COMPILATION"),
)


def _match_prefix_mode(token: str) -> str:
    up = str(token or "").strip().upper()
    if not up:
        return ""
    for pfx, mode_key in _PREFIX_TO_MODE:
        if up.startswith(pfx):
            return mode_key
    if up.startswith(("PURE-", "EP01_YEAR", "RND-", "DHARMA_")):
        return "DHARMA_60S_PURE"
    if up.startswith(("WALK_", "COMIC_", "NEN_")):
        return "DHARMA_FRIENDS_2D"
    if up.startswith("EP"):
        return "AUTO_ANIME"
    return ""


def _with_draft_suffix(folder: str, episode_code: str) -> str:
    clean = str(folder or DEFAULT_DRIVE_SUBFOLDER).strip().strip("/")
    ec_up = str(episode_code or "").strip().upper()
    if "_DRAFT" in ec_up and not clean.lower().endswith("/drafts"):
        return f"{clean}/Drafts"
    return clean


def resolve_drive_subfolder(story_mode: str = "", episode_code: str = "") -> str:
    env_sub = os.environ.get("DRIVE_SUBFOLDER", "").strip()
    if env_sub:
        return _with_draft_suffix(env_sub, episode_code)
    m = str(story_mode or "").strip().upper()
    if not m:
        meta_p = Path("_hf_project/meta.json")
        if meta_p.exists():
            try:
                m = str(json.loads(meta_p.read_text(encoding="utf-8")).get("story_mode") or "").strip().upper()
            except Exception:
                pass
    if not m:
        m = str(os.environ.get("STORY_MODE", "")).strip().upper()

    folder = MODE_TO_DRIVE_SUBFOLDER.get(m)
    if not folder and m:
        mapped = _match_prefix_mode(m)
        folder = MODE_TO_DRIVE_SUBFOLDER.get(mapped)
    if not folder:
        mapped_ec = _match_prefix_mode(episode_code)
        folder = MODE_TO_DRIVE_SUBFOLDER.get(mapped_ec, DEFAULT_DRIVE_SUBFOLDER)
    return _with_draft_suffix(folder, episode_code)



def fetch_sheet_control_settings(force_refresh: bool = False) -> dict:
    global _SETTINGS_CACHE
    if _SETTINGS_CACHE is not None and not force_refresh:
        return _SETTINGS_CACHE

    defaults = {
        "script_source": "SHEET",
        "ep_query": "",
        "execution_stage": "FULL_VIDEO",
        "story_mode": "FROM_ROW",
        "visual_style": "DEFAULT",
        "voice_override": "AUTO",
        "custom_extra_prompt": "",
        "key_priority": "FREE_FIRST",
        "send_telegram": True,
        "upload_drive_mode": "MP4_AND_IMAGES",
    }
    gas_url = os.environ.get("DHARMA_GAS_URL", "").strip()
    if not gas_url:
        _SETTINGS_CACHE = defaults
        return defaults

    try:
        sep = "&" if "?" in gas_url else "?"
        r = requests.get(f"{gas_url}{sep}action=get_settings", timeout=20)
        if r.status_code == 200:
            data = r.json()
            if data.get("ok") and isinstance(data.get("settings"), dict):
                merged = dict(defaults)
                merged.update(data["settings"])
                _SETTINGS_CACHE = merged
                lbl = merged.get("labels_th") or {}
                print(
                    f"🎛️ [V7.3 Sheet Settings] โหมด={lbl.get('mode') or merged['story_mode']} | "
                    f"ภาพ={lbl.get('style') or merged['visual_style']} | "
                    f"เสียง={lbl.get('voice') or merged['voice_override']} | "
                    f"คีย์={merged['key_priority']} | TG={merged['send_telegram']} | Drive={merged['upload_drive_mode']}",
                    flush=True,
                )
                return merged
    except Exception as e:
        print(f"⚠️ โหลดตั้งค่าจากแท็บ 🎛️ ตั้งค่าการผลิต ไม่สำเร็จ (ใช้ค่าเริ่มต้น): {str(e)[:90]}", flush=True)

    _SETTINGS_CACHE = defaults
    return defaults


def build_human_spoken_script(script_data: dict) -> str:
    lines = []
    for idx, sc in enumerate(script_data.get("scenes") or [], 1):
        spk = str(sc.get("speaker_name") or sc.get("speaker") or "ผู้เล่า").strip()
        vp = str(sc.get("voice_preset") or "").strip()
        txt = str(sc.get("text") or sc.get("narration") or "").replace("[pause]", " / ").strip()
        if txt:
            tag = f"{spk} ({vp})" if vp else spk
            lines.append(f"[{idx}] {tag}: {txt}")
    return "\n".join(lines)


def build_voices_summary(script_data: dict) -> str:
    seen = []
    for sc in (script_data.get("scenes") or []):
        spk = str(sc.get("speaker_name") or sc.get("speaker") or "").strip()
        vp = str(sc.get("voice_preset") or "").strip()
        item = f"{spk}:{vp}" if (spk and vp) else (vp or spk)
        if item and item not in seen:
            seen.append(item)
    return ", ".join(seen)


def upload_episode_images_to_drive(episode_code: str, image_paths: list, story_mode: str = "") -> str:
    cfg = fetch_sheet_control_settings()
    if str(cfg.get("upload_drive_mode", "MP4_AND_IMAGES")).upper() == "OFF":
        print("ℹ️ ปิดการเก็บรูปลง Drive ตามตั้งค่าในชีต", flush=True)
        return ""
    gas_url = os.environ.get("DHARMA_GAS_URL", "").strip()
    if not gas_url:
        return ""

    folder_url = ""
    uploaded = 0
    seen_paths = set()
    for p_raw in image_paths:
        p = Path(p_raw)
        if not p.exists() or not p.is_file() or p.stat().st_size < 1500:
            continue
        rp = str(p.resolve())
        norm = rp.replace("\\", "/")
        if rp in seen_paths or "assets/characters" in norm or "node_modules" in norm:
            continue
        seen_paths.add(rp)
        ext = p.suffix.lower()
        mime = "image/png" if ext == ".png" else ("image/webp" if ext == ".webp" else "image/jpeg")
        b64 = base64.b64encode(p.read_bytes()).decode("ascii")
        try:
            r = requests.post(
                gas_url,
                json={
                    "action": "upload_episode_image",
                    "episode_code": episode_code,
                    "subfolder": resolve_drive_subfolder(story_mode, episode_code),
                    "filename": p.name,
                    "mime_type": mime,
                    "base64": b64,
                },
                timeout=(20, 90),
            )
            if r.status_code == 200 and r.json().get("ok"):
                folder_url = r.json().get("folder_url") or folder_url
                uploaded += 1
        except Exception as e:
            print(f"⚠️ อัปโหลดรูป {p.name} ขึ้น Drive ไม่สำเร็จ: {str(e)[:80]}", flush=True)

    if uploaded:
        print(f"☁️ อัปโหลดรูปประกอบตอน {episode_code} ขึ้น Drive แล้ว {uploaded} รูป -> {folder_url}", flush=True)
    return folder_url


def upload_mp4_to_drive(episode_code: str, mp4_path: str | Path, story_mode: str = "") -> str:
    gas_url = os.environ.get("DHARMA_GAS_URL", "").strip()
    p = Path(mp4_path)
    if not gas_url or not p.exists():
        return ""

    send_p = p
    size_mb = p.stat().st_size / (1024 * 1024)
    if size_mb > 25.0:
        _is_land = False
        try:
            _pr = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", str(p)], capture_output=True, text=True, timeout=15)
            _pts = _pr.stdout.strip().split("x")
            if len(_pts) == 2 and int(_pts[0]) > int(_pts[1]):
                _is_land = True
        except Exception:
            pass
        _vf_scale = "scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1,setdar=16/9" if _is_land else "scale=720:1280:force_original_aspect_ratio=decrease,pad=720:1280:(ow-iw)/2:(oh-ih)/2,setsar=1,setdar=9/16"
        print(f"🗜️ คลิปขนาด {size_mb:.1f} MB (เกิน 25 MB สำหรับ GAS Drive) -> บีบเบาๆ {'16:9' if _is_land else '9:16'} ก่อนอัปขึ้น Drive...", flush=True)
        _dur_s = 60.0
        try:
            _pd = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(p)], capture_output=True, text=True, timeout=15)
            if _pd.stdout.strip():
                _dur_s = max(10.0, float(_pd.stdout.strip()))
        except Exception:
            pass
        _aud_kbps = 64 if _dur_s > 720 else 96
        _vid_kbps = max(80, min(1600, int((20.0 * 8192.0) / _dur_s) - _aud_kbps))
        shrunk = p.with_name("drive_upload_comp.mp4")
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", str(p),
                "-vf", _vf_scale,
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast",
                "-b:v", f"{_vid_kbps}k", "-maxrate", f"{int(_vid_kbps * 1.15)}k", "-bufsize", f"{_vid_kbps * 2}k",
                "-c:a", "aac", "-b:a", f"{_aud_kbps}k", "-movflags", "+faststart", str(shrunk),
            ],
            check=True,
        )
        send_p = shrunk
        size_mb = send_p.stat().st_size / (1024 * 1024)

    sub_folder = resolve_drive_subfolder(story_mode, episode_code)
    print(f"☁️ กำลังอัปโหลดคลิป MP4 ({size_mb:.2f} MB) ขึ้น Google Drive (Dharma_Finished_Videos/{sub_folder}/{episode_code}.mp4)...", flush=True)
    b64 = base64.b64encode(send_p.read_bytes()).decode("ascii")
    payload = {
        "action": "upload_episode_video",
        "episode_code": episode_code,
        "story_mode": story_mode or os.environ.get("STORY_MODE", ""),
        "subfolder": sub_folder,
        "filename": f"{episode_code}.mp4",
        "base64": b64,
    }
    retry_backoffs = (5, 15)
    max_attempts = 1 + len(retry_backoffs)
    try:
        for attempt in range(1, max_attempts + 1):
            try:
                r = requests.post(gas_url, json=payload, timeout=(30, 300))
                if r.status_code == 200:
                    j = r.json()
                    if j.get("ok"):
                        url = j.get("file_url") or ""
                        print(f"✅ อัปโหลดคลิป MP4 ขึ้น Google Drive สำเร็จ: {url}", flush=True)
                        return url
                    print(f"⚠️ GAS ตอบกลับตอนอัปโหลด MP4: {j}", flush=True)
                    break
                print(f"⚠️ อัปโหลด MP4 ขึ้น Drive HTTP {r.status_code}: {r.text[:140]}", flush=True)
                break
            except (requests.exceptions.ConnectionError, requests.exceptions.Timeout, TimeoutError) as e:
                print(f"⚠️ อัปโหลด MP4 ขึ้น Drive timeout/connection (รอบ {attempt}/{max_attempts}): {str(e)[:120]}", flush=True)
                if attempt <= len(retry_backoffs):
                    wait_s = retry_backoffs[attempt - 1]
                    print(f"⏳ รอ {wait_s} วิ แล้วลองอัปโหลดขึ้น Drive ใหม่...", flush=True)
                    time.sleep(wait_s)
                    continue
            except Exception as e:
                print(f"⚠️ อัปโหลด MP4 ขึ้น Drive error: {str(e)[:120]}", flush=True)
                break
    finally:
        if send_p != p and send_p.exists():
            send_p.unlink(missing_ok=True)
    return ""


def sync_episode_to_sheet_v7(
    script_data: dict,
    story_mode: str = "",
    status: str = "ผลิตแล้ว",
    image_paths: list | None = None,
    idea_text: str = "",
) -> dict:
    gas_url = os.environ.get("DHARMA_GAS_URL", "").strip()
    if not gas_url:
        return {}

    from datetime import datetime, timezone, timedelta
    _src_m = str(os.environ.get("SCRIPT_SOURCE", "")).strip().upper()
    ep_code = str(script_data.get("episode_code") or "").strip()
    if _src_m == "RANDOM" or not ep_code or ep_code.startswith(("EP-AUTO", "PILOT", "V62-", "DHARMA_")) :
        ep_code = "RND-" + datetime.now(timezone(timedelta(hours=7))).strftime("%m%d-%H%M")
        script_data["episode_code"] = ep_code
    drive_url = upload_episode_images_to_drive(ep_code, image_paths or [], story_mode=story_mode) if image_paths else ""

    payload = {
        "action": "log_dharma_episode",
        "episode_code": ep_code,
        "status": status,
        "story_mode": story_mode or str(script_data.get("story_mode") or ""),
        "idea": idea_text or str(script_data.get("title") or ""),
        "title": str(script_data.get("title") or ""),
        "dharma_principle": str(script_data.get("dharma_principle") or script_data.get("principle") or ""),
        "sutta_ref": str(script_data.get("sutta_ref") or ""),
        "spoken_script": build_human_spoken_script(script_data),
        "voices_cast": build_voices_summary(script_data),
        "review_status": "รอตรวจ",
        "script_json": json.dumps(script_data, ensure_ascii=False),
        "drive_folder_url": drive_url,
        "continuity_summary": str(script_data.get("continuity_summary") or script_data.get("title") or ""),
    }
    try:
        r = requests.post(gas_url, json=payload, timeout=45)
        print(f"📊 [V78_GAS_DEBUG] Sheet POST HTTP {r.status_code} | body={r.text[:220]}", flush=True)
        print(f"📊 ซิงก์ชีต V7.3 (A-M + JSON + หลักธรรม + Drive) ตอน {ep_code}: HTTP {r.status_code}", flush=True)
        requests.post(gas_url, json={"action": "cleanup_checked_drive_folders"}, timeout=25)
        return r.json() if r.status_code == 200 else {}
    except Exception as e:
        print(f"⚠️ ซิงก์ชีต V7.3 ไม่สำเร็จ: {str(e)[:100]}", flush=True)
        return {}
