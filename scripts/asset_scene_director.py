# -*- coding: utf-8 -*-
# Anime-Studio-Factory V9.3-D — Dual-Mode Shadian Asset Scene Director (scripts/asset_scene_director.py)
# Default: SCRIPT_FIRST_CASTING (คิดบทก่อน -> เช็กตัวละครขาดส่งเข้าคิว Tampermonkey -> ครบแล้วค่อยหยิบมาเรนเดอร์)
# Alt:     USE_EXISTING_ONLY    (บังคับหยิบเฉพาะตัวละครที่มีในคลังมาเดินเรื่องเรนเดอร์เลยทันที)
from __future__ import annotations

import base64
import json
import os
import random
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

if "__file__" in globals():
    REPO_ROOT = Path(__file__).resolve().parent.parent
elif Path("/content/Anime-Studio-Factory").exists():
    REPO_ROOT = Path("/content/Anime-Studio-Factory").resolve()
else:
    REPO_ROOT = Path.cwd().resolve()

SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

HF_PROJECT_DIR = REPO_ROOT / "_hf_project"
SAVED_SCRIPT_PATH = REPO_ROOT / "episodes" / "SHADIAN_LATEST" / "director_script.json"
SKILL_MD_PATH = REPO_ROOT / "skills" / "shadian_comic_director.md"
CATALOG_PATH = REPO_ROOT / "assets" / "asset_catalog.json"


def _get_gemini_keys() -> List[str]:
    from gemini_client import get_free_gemini_keys

    return get_free_gemini_keys(shuffle=True)


def _parse_llm_json(raw_text: str) -> Dict[str, Any]:
    from gemini_client import parse_json_object

    return parse_json_object(raw_text, f"JSON สตอรีบอร์ดจาก AI (len={len(str(raw_text or ''))})")


def _call_gemini_storyboard(prompt_text: str) -> Dict[str, Any]:
    from gemini_client import generate_content_with_rotation

    keys = _get_gemini_keys()
    if not keys:
        raise RuntimeError("ไม่พบ GEMINI_API_KEYS / GEMINI_API_KEY สำหรับคิดบท")

    def _validate_sb(raw_t: str) -> Tuple[bool, Any, str]:
        data = _parse_llm_json(raw_t)
        if isinstance(data.get("scenes"), list) and len(data["scenes"]) >= 3:
            return True, data, ""
        return False, None, "insufficient_scenes"

    _, meta = generate_content_with_rotation(
        prompt_text,
        models=("gemini-4-helium", "gemini-3.8-flash", "gemini-3.1-flash-lite", "gemini-2.5-flash"),
        keys=keys,
        max_keys_per_model=5,
        temperature=0.85,
        response_mime_type="application/json",
        timeout=55,
        validator=_validate_sb,
        on_attempt=lambda mdl, k_idx, _tot: print(
            f"🎬 [Shadian Director] กำลังคิดบทสตอรีบอร์ดด้วย {mdl} (Free#{k_idx})...", flush=True
        ),
    )
    if meta.get("ok") and isinstance(meta.get("value"), dict):
        data = meta["value"]
        print(f"✅ [Shadian Director] ได้บทสตอรีบอร์ดครบ {len(data['scenes'])} ซีน!", flush=True)
        return data
    raise RuntimeError(f"คิดบทไม่สำเร็จทุกคีย์: {meta.get('error')}")


def build_director_prompt(catalog: Dict[str, Any], casting_mode: str, custom_prompt: str) -> str:
    from drive_asset_bank import format_catalog_for_prompt

    skill_txt = SKILL_MD_PATH.read_text(encoding="utf-8") if SKILL_MD_PATH.exists() else ""
    cat_block = format_catalog_for_prompt(catalog, domain="comic")

    if casting_mode == "USE_EXISTING_ONLY":
        cast_rule = (
            "โหมด CASTING = USE_EXISTING_ONLY: บังคับเลือกใช้เฉพาะตัวละคร (actor) และท่า (pose) "
            "ที่มีอยู่ในรายการ [1. CHARACTERS & POSES] ด้านล่างเท่านั้น ห้ามสร้างตัวละครใหม่ที่ไม่มีในลิสต์"
        )
    else:
        cast_rule = (
            "โหมด CASTING = SCRIPT_FIRST_CASTING (Default): ให้คิดบทและคัดเลือกตัวละครให้สนุกที่สุดก่อน! "
            "ถ้ามีตัวละคร/ท่าใน [1. CHARACTERS & POSES] ที่ตรงบทให้หยิบใช้ได้เลย "
            "แต่ถ้าบทต้องการตัวละครใหม่หรือท่าสำคัญที่ยังไม่มี (เช่น redhair_heroine ท่า back_grab หรือ closeup_dark_eyes) "
            "ให้ใส่ชื่อตัวละครภาษาอังกฤษตัวเล็ก + pose ที่ต้องการ และแนบคำอธิบายตัวละครไว้ในฟิลด์ character_specs "
            "เพื่อให้ระบบส่งเข้าคิวปั้นตัวละครใน Tampermonkey อัตโนมัติก่อนเรนเดอร์"
        )

    topic_line = custom_prompt.strip() or (
        "สุ่มเรื่องสั้นตลกร้าย/หักมุมแฝงข้อคิดชีวิตความยาว 45-55 วินาที (6-8 ซีน) "
        "สไตล์เย่เสี่ยวเสวี่ยผมแดง หรือแนวออฟฟิศ/ชีวิตประจำวันที่มีจังหวะปะทะฮาๆ ตึกสั่น แล้วจบด้วยข้อคิดเฉียบๆ"
    )

    return (
        f"{skill_txt}\n\n"
        f"{cat_block}\n\n"
        f"=== MISSION ===\n"
        f"{cast_rule}\n"
        f"โจทย์เรื่องตอนนี้: {topic_line}\n\n"
        "ตอบกลับเป็น JSON OBJECT เดียวตามโครงสร้างนี้เท่านั้น:\n"
        "{\n"
        '  "episode_id": "SHADIAN_EP01",\n'
        '  "title": "ชื่อตอนภาษาไทยสั้นๆ กระแทกใจ",\n'
        '  "danmaku": ["คอมเมนต์วิ่งขำๆ 1", "คอมเมนต์วิ่ง 2", "คอมเมนต์วิ่ง 3", "คอมเมนต์วิ่ง 4", "คอมเมนต์วิ่ง 5"],\n'
        '  "character_specs": {\n'
        '    "redhair_heroine": "cool deadpan girl with messy crimson-red hair, dark under-eye circles, oversized black hoodie"\n'
        "  },\n"
        '  "scenes": [\n'
        "    {\n"
        '      "id": 1,\n'
        '      "shot_type": "closeup_hook | confront_over_shoulder | action_whip_spin | building_shake_climax | aftermath_ko",\n'
        '      "narration": "บทพากย์ภาษาไทยธรรมชาติสั้นกระชับ (1-2 ประโยค)",\n'
        '      "bg": "ชื่อไฟล์จากคลัง หรือ NEW",\n'
        '      "bg_prompt": "English empty background prompt (no humans, 2D anime comic background) เมื่อ bg==NEW",\n'
        '      "bg_save_name": "bg_office_night.png",\n'
        '      "fg_prop": "prop_office_desk.png หรือ null",\n'
        '      "actors": [\n'
        '        {"name": "redhair_heroine", "pose": "closeup_dark_eyes", "slot": "closeup_center | left_fg | right_mid | center_mid", "motion": "pop | whip_in | shake_hit | spin_launch | idle"}\n'
        "      ],\n"
        '      "fx_stickers": ["anger", "collision"],\n'
        '      "beat_fx": "normal | building_shake_lightning"\n'
        "    }\n"
        "  ]\n"
        "}\n"
    )


def audit_missing_assets(script: Dict[str, Any], catalog: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[str]]:
    from drive_asset_bank import resolve_asset_to_local

    char_specs = script.get("character_specs") or {}
    ep_id = str(script.get("episode_id") or "SHADIAN_AUTO").strip()
    missing_items: List[Dict[str, Any]] = []
    summary_lines: List[str] = []
    seen_keys: set = set()
    order_no = 1

    base_style = (
        "2D Chinese shadian comic / flat cel-shaded cartoon character sticker, bold clean black ink outlines, "
        "isolated full-body cutout on a PURE SOLID WHITE (#FFFFFF) background, no text, no watermark, no floor background"
    )

    actors_needed: Dict[str, List[str]] = {}
    for sc in script.get("scenes") or []:
        for ac in sc.get("actors") or []:
            if not isinstance(ac, dict):
                continue
            name = re.sub(r"[^a-z0-9_]+", "_", str(ac.get("name") or "").strip().lower()).strip("_")
            pose = re.sub(r"[^a-z0-9_]+", "_", str(ac.get("pose") or "front_calm").strip().lower()).strip("_")
            if not name:
                continue
            actors_needed.setdefault(name, [])
            if pose not in actors_needed[name]:
                actors_needed[name].append(pose)

    chars_in_cat = catalog.get("characters") or {}
    for actor, poses in actors_needed.items():
        has_any_base = actor in chars_in_cat and bool(chars_in_cat[actor])
        ordered_poses = list(poses)
        if not has_any_base and "front_calm" not in ordered_poses and "idle" not in ordered_poses:
            ordered_poses.insert(0, "front_calm")

        desc = str(char_specs.get(actor) or f"expressive 2D comic character named {actor}")
        for pose in ordered_poses:
            if resolve_asset_to_local(pose, catalog, category="characters", actor=actor):
                continue
            frame_name = f"{actor}__{pose}"
            if frame_name in seen_keys:
                continue
            seen_keys.add(frame_name)

            is_base = pose in ("front_calm", "idle", "base") and not has_any_base
            if is_base:
                pr = f"Generate {base_style}. Character design: {desc}. Standing full body front 3/4 view, calm expression."
            else:
                pr = (
                    f"Keep the EXACT character from the attached reference image (100% identical face, hair, outfit, colors). "
                    f"Pose/Angle: {pose.replace('_', ' ')}. {base_style}."
                )
            missing_items.append({
                "episode_id": ep_id,
                "order_no": order_no,
                "char_id": actor,
                "frame_name": frame_name,
                "prompt": pr,
                "status": "PENDING",
            })
            summary_lines.append(f"🎭 ตัวละครขาด: {frame_name}")
            order_no += 1

    for sc in script.get("scenes") or []:
        fg = str(sc.get("fg_prop") or "").strip()
        if not fg or fg.lower() in ("null", "none"):
            continue
        if resolve_asset_to_local(fg, catalog, category="props"):
            continue
        stem = re.sub(r"^prop[_-]+", "", Path(fg).stem.lower())
        frame_name = f"prop__{stem}"
        if frame_name in seen_keys:
            continue
        seen_keys.add(frame_name)
        missing_items.append({
            "episode_id": ep_id,
            "order_no": order_no,
            "char_id": "prop",
            "frame_name": frame_name,
            "prompt": (
                f"2D anime cartoon foreground prop: front-facing {stem.replace('_', ' ')}, "
                "bold clean black ink outlines, flat cel shading, isolated on a PURE SOLID WHITE (#FFFFFF) background, no characters, no text."
            ),
            "status": "PENDING",
        })
        summary_lines.append(f"🪑 Prop บังหน้าขาด: {frame_name}")
        order_no += 1

    return missing_items, summary_lines


def push_missing_to_gas_queue(items: List[Dict[str, Any]]) -> bool:
    gas_url = (
        os.environ.get("DHARMA_GAS_URL", "").strip()
        or os.environ.get("GAS_URL", "").strip()
        or os.environ.get("SHEET_GAS_URL", "").strip()
    )
    if not gas_url or not items:
        return False
    try:
        r = requests.post(gas_url, json={"action": "enqueue_chars", "items": items}, timeout=25)
        if r.status_code == 200:
            data = r.json()
            print(f"📤 [GAS Queue] ส่งตัวละครที่ขาดเข้าแท็บ char_gen_queue สำเร็จ! (เพิ่ม {data.get('added', len(items))} รายการ)", flush=True)
            return True
    except Exception as ex:
        print(f"⚠️ [GAS Queue] ส่งคิวไม่สำเร็จ: {str(ex)[:80]}", flush=True)
    return False


def _img_to_data_uri(p: Optional[Path]) -> str:
    if not p or not p.exists():
        return ""
    ext = p.suffix.lower()
    mime = "image/svg+xml" if ext == ".svg" else ("image/jpeg" if ext in (".jpg", ".jpeg") else "image/png")
    return f"data:{mime};base64,{base64.b64encode(p.read_bytes()).decode('ascii')}"


def _generate_empty_bg_with_flux(bg_prompt: str, out_path: Path) -> bool:
    import dharma_hybrid_engine as core
    from PIL import Image
    safe_prompt = (
        f"2D anime cartoon background scenery, empty location, NO humans, NO people, NO characters, NO text: "
        f"{bg_prompt}, clean cel shading, vertical 9:16 composition, vibrant cinematic lighting"
    )
    tmp_png = out_path.with_suffix(".png")
    try:
        res = core.generate_hybrid_scene_image(safe_prompt, tmp_png, seed=random.randint(100, 9999), mood="calm")
        if tmp_png.exists() and tmp_png.stat().st_size > 5000:
            Image.open(tmp_png).convert("RGB").save(out_path, format="JPEG", quality=92)
            tmp_png.unlink(missing_ok=True)
            return True
        if isinstance(res, Image.Image):
            res.convert("RGB").save(out_path, format="JPEG", quality=92)
            return out_path.exists()
    except Exception as ex:
        print(f"⚠️ [Shadian BG FLUX] {str(ex)[:90]}", flush=True)
    return False

def _build_master_audio_wav(out_dir: Path, audio_dir: Path, total_dur: float, bgm_vol: float = 0.13) -> Path:
    # สร้าง _hf_project/master_audio.wav (44.1kHz stereo WAV) ตามสเปกของ hf_render_runner.mjs เป๊ะๆ
    master_wav = out_dir / "master_audio.wav"
    voice_src = audio_dir / "episode_voice_master.mp3"

    if not voice_src.exists():
        seg_files = sorted(audio_dir.glob("s*.mp3"))
        if seg_files:
            lst = audio_dir / "_concat_list.txt"
            lst.write_text("\n".join(f"file '{p.resolve()}'" for p in seg_files), encoding="utf-8")
            voice_src = audio_dir / "_concat_voice.mp3"
            subprocess.run(
                ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c:a", "libmp3lame", "-b:a", "160k", str(voice_src)],
                check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )

    bgm_path: Optional[Path] = None
    chosen_txt = out_dir / "chosen_bgm.txt"
    cand_bgm = ""
    if chosen_txt.exists():
        cand_bgm = chosen_txt.read_text(encoding="utf-8", errors="ignore").strip()
    if not cand_bgm:
        cand_bgm = os.environ.get("CHOSEN_BGM_PATH", "").strip()
    if cand_bgm:
        bp = Path(cand_bgm)
        if not bp.is_absolute():
            bp = REPO_ROOT / bp
        if bp.exists():
            bgm_path = bp

    if voice_src.exists() and bgm_path and bgm_path.exists():
        fade_out_st = max(0.5, float(total_dur) - 1.5)
        fc = (
            f"[0:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,volume=1.0[v];"
            f"[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
            f"volume={bgm_vol:.2f},afade=t=in:st=0:d=1.2,afade=t=out:st={fade_out_st:.2f}:d=1.5[b];"
            f"[v][b]amix=inputs=2:duration=first:dropout_transition=2:normalize=0,alimiter=limit=0.95[out]"
        )
        r = subprocess.run(
            ["ffmpeg", "-y", "-i", str(voice_src), "-stream_loop", "-1", "-i", str(bgm_path),
             "-filter_complex", fc, "-map", "[out]", "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(master_wav)],
            capture_output=True, text=True,
        )
        if r.returncode == 0 and master_wav.exists() and master_wav.stat().st_size > 4000:
            print(f"🔊 [Master WAV] มิกซ์เสียงพากย์ + BGM ({bgm_path.name}, vol={bgm_vol}) -> {master_wav.name}", flush=True)
            return master_wav

    if voice_src.exists():
        r = subprocess.run(
            ["ffmpeg", "-y", "-i", str(voice_src), "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(master_wav)],
            capture_output=True, text=True,
        )
        if r.returncode == 0 and master_wav.exists():
            print(f"🔊 [Master WAV] แปลงเสียงพากย์ล้วน -> {master_wav.name}", flush=True)
            return master_wav

    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", f"{max(3.0, total_dur):.2f}", "-c:a", "pcm_s16le", str(master_wav)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    print(f"⚠️ [Master WAV] สร้างแทร็กเงียบกัน FFmpeg พัง ({total_dur:.1f}s)", flush=True)
    return master_wav


def _log_shadian_to_sheet(script: Dict[str, Any]) -> None:
    gas_url = os.environ.get("DHARMA_GAS_URL", "").strip()
    if not gas_url:
        return
    try:
        spoken = "\n".join(str(sc.get("narration") or "").strip() for sc in (script.get("scenes") or []))
        requests.post(
            gas_url,
            json={
                "action": "log_dharma_episode",
                "episode_code": script.get("episode_id", "SHADIAN_EP"),
                "status": "ผลิตแล้ว",
                "story_mode": "SHADIAN_ASSET_DIRECTOR",
                "idea": script.get("title", ""),
                "spoken_script": spoken,
                "voices_cast": "Shadian Multi-Voice",
                "review_status": "รอตรวจ",
            },
            timeout=20,
        )
    except Exception:
        pass


def _fallback_scene_tts_mp3(text: str, out_mp3: Path, gender: str = "MALE") -> bool:
    txt = str(text or "").strip()
    if not txt:
        return False
    is_fem = str(gender or "MALE").strip().upper().startswith("F")
    gem_voice = "Aoede" if is_fem else "Puck"
    tmp_wav = out_mp3.with_suffix(".fb.wav")
    try:
        from shared_media_core import gemini_tts_with_cooldown
        if gemini_tts_with_cooldown(txt, gem_voice, tmp_wav) and tmp_wav.exists() and tmp_wav.stat().st_size > 2000:
            r = subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-i", str(tmp_wav), "-ar", "44100", "-ac", "2", "-c:a", "libmp3lame", "-b:a", "160k", str(out_mp3)],
                capture_output=True, text=True, timeout=30,
            )
            tmp_wav.unlink(missing_ok=True)
            if r.returncode == 0 and out_mp3.exists() and out_mp3.stat().st_size > 2000:
                return True
    except Exception as ex:
        print(f"  ⚠️ [Shadian Fallback Gemini TTS] {str(ex)[:90]}", flush=True)
        tmp_wav.unlink(missing_ok=True)

    edge_voice = "th-TH-PremwadeeNeural" if is_fem else "th-TH-NiwatNeural"
    try:
        r = subprocess.run(
            [sys.executable, "-m", "edge_tts", "--voice", edge_voice, "--rate=+12%", "--text", txt, "--write-media", str(out_mp3)],
            capture_output=True, text=True, timeout=40,
        )
        if r.returncode == 0 and out_mp3.exists() and out_mp3.stat().st_size > 2000:
            return True
    except Exception as ex:
        print(f"  ⚠️ [Shadian Fallback Edge TTS] {str(ex)[:90]}", flush=True)
    return False


def build_shadian_html_and_meta(script: Dict[str, Any], catalog: Dict[str, Any], out_dir: Path) -> Path:
    from drive_asset_bank import resolve_asset_to_local, register_new_background
    from single_shot_tts import generate_single_shot_episode_audio, build_karaoke_map_for_scenes, _probe_duration
    from beat_analyzer import pick_and_lock_episode_bgm

    out_dir.mkdir(parents=True, exist_ok=True)
    audio_dir = out_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    scenes = script.get("scenes") or []
    texts = [str(sc.get("narration") or "").strip() for sc in scenes]

    gender = os.environ.get("VOICE_GENDER", "MALE")
    ss_ok = generate_single_shot_episode_audio(texts, audio_dir, gender=gender, mode="ANIME")

    timings: List[Dict[str, Any]] = []
    audio_paths: List[Path] = []
    t_cur = 0.0
    for i, txt in enumerate(texts, start=1):
        ap = audio_dir / f"s{i:02d}.mp3"
        if not (ss_ok and ap.exists() and ap.stat().st_size > 2000):
            if not (ap.exists() and ap.stat().st_size > 2000):
                _fallback_scene_tts_mp3(txt, ap, gender=gender)
        has_audio = ap.exists() and ap.stat().st_size > 2000
        dur = _probe_duration(ap) if has_audio else max(2.6, len(txt) / 12.5)
        timings.append({"id": i, "start": round(t_cur, 3), "end": round(t_cur + dur, 3), "dur": round(dur, 3), "audio": f"audio/s{i:02d}.mp3"})
        audio_paths.append(ap)
        t_cur += dur

    total_dur = round(t_cur, 3)

    rendered_scenes_html = []
    for idx, (sc, tm) in enumerate(zip(scenes, timings), start=1):
        bg_name = str(sc.get("bg") or "NEW").strip()
        bg_path = resolve_asset_to_local(bg_name, catalog, category="backgrounds")
        if bg_path is None:
            tmp_bg = out_dir / f"bg_gen_{idx:02d}.jpg"
            if _generate_empty_bg_with_flux(str(sc.get("bg_prompt") or "cozy anime room"), tmp_bg):
                save_nm = str(sc.get("bg_save_name") or f"bg_scene_{idx:02d}.jpg")
                bg_path = register_new_background(tmp_bg, save_nm, repo_root=REPO_ROOT, catalog_path=CATALOG_PATH)

        bg_uri = _img_to_data_uri(bg_path)
        bg_style = f"background-image:url('{bg_uri}');" if bg_uri else "background:linear-gradient(180deg,#1e293b,#0f172a);"

        mid_html, fg_html = [], []
        for ac in sc.get("actors") or []:
            if not isinstance(ac, dict):
                continue
            a_name = str(ac.get("name") or "").strip().lower()
            a_pose = str(ac.get("pose") or "front_calm").strip().lower()
            slot = str(ac.get("slot") or "center_mid").strip().lower()
            motion = str(ac.get("motion") or "pop").strip().lower()

            ap_img = resolve_asset_to_local(a_pose, catalog, category="characters", actor=a_name)
            if not ap_img:
                ap_img = resolve_asset_to_local("idle", catalog, category="characters", actor=a_name)
            a_uri = _img_to_data_uri(ap_img)
            if not a_uri:
                continue

            tag = f'<img class="actor-sprite slot-{slot} motion-{motion}" data-actor="{a_name}" data-pose="{a_pose}" src="{a_uri}" />'
            if "fg" in slot or "closeup" in slot:
                fg_html.append(tag)
            else:
                mid_html.append(tag)

        fg_prop_html = ""
        fg_prop_name = str(sc.get("fg_prop") or "").strip()
        if fg_prop_name and fg_prop_name.lower() not in ("null", "none"):
            p_path = resolve_asset_to_local(fg_prop_name, catalog, category="props")
            p_uri = _img_to_data_uri(p_path)
            if p_uri:
                fg_prop_html = f'<img class="fg-prop" src="{p_uri}" />'

        beat_cls = "is-building-shake" if str(sc.get("beat_fx") or "") == "building_shake_lightning" else ""
        rendered_scenes_html.append(
            f'<section class="shadian-scene {beat_cls}" id="scene-{idx}" data-start="{tm["start"]}" data-end="{tm["end"]}">\n'
            f'  <div class="bg-layer" style="{bg_style}"></div>\n'
            f'  <div class="mid-actors">{"".join(mid_html)}</div>\n'
            f'  {fg_prop_html}\n'
            f'  <div class="fg-actors">{"".join(fg_html)}</div>\n'
            f'</section>'
        )

    title_txt = str(script.get("title") or "Shadian Comic Episode")
    html_str = f"""<!doctype html>
<html lang="th">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=1080,height=1920,initial-scale=1" />
<title>{title_txt}</title>
<script src="https://cdnjs.cloudflare.com/ajax/libs/gsap/3.12.5/gsap.min.js"></script>
<style>
  * {{ box-sizing:border-box; margin:0; padding:0; }}
  html, body {{ width:1080px; height:1920px; overflow:hidden; background:#090d16; }}
  .shadian-scene {{ position:fixed; inset:0; width:1080px; height:1920px; opacity:0; visibility:hidden; }}
  .shadian-scene.active {{ opacity:1; visibility:visible; }}
  .bg-layer {{ position:absolute; inset:-40px; background-size:cover; background-position:center; z-index:10; }}
  .mid-actors {{ position:absolute; inset:0; z-index:20; pointer-events:none; }}
  .fg-prop {{ position:absolute; left:50%; bottom:12%; transform:translateX(-50%); width:94%; max-height:42%; object-fit:contain; z-index:28; filter:drop-shadow(0 12px 24px rgba(0,0,0,0.45)); }}
  .fg-actors {{ position:absolute; inset:0; z-index:35; pointer-events:none; }}
  .actor-sprite {{ position:absolute; bottom:16%; object-fit:contain; filter:drop-shadow(0 14px 20px rgba(0,0,0,0.42)); }}
  .slot-center_mid {{ left:50%; transform:translateX(-50%); height:54%; }}
  .slot-right_mid {{ right:6%; height:52%; }}
  .slot-left_mid {{ left:6%; height:52%; }}
  .slot-left_fg {{ left:-4%; bottom:8%; height:64%; }}
  .slot-right_fg {{ right:-4%; bottom:8%; height:64%; }}
  .slot-closeup_center {{ left:50%; bottom:10%; transform:translateX(-50%); height:76%; }}
</style>
</head>
<body>
  <div id="ep_stage" data-composition-id="ep_stage" data-start="0" data-duration="{total_dur}" style="position:fixed;inset:0;width:1080px;height:1920px;overflow:hidden;">{"".join(rendered_scenes_html)}</div>
  <script>
    (function () {{
      var scenes = Array.from(document.querySelectorAll(".shadian-scene"));
      var totalDur = {total_dur};
      function syncScene(t) {{
        window.__HF_TIME__ = t;
        for (var i = 0; i < scenes.length; i++) {{
          var s = Number(scenes[i].dataset.start || 0);
          var e = Number(scenes[i].dataset.end || 0);
          var on = (t >= s && t < e) || (i === scenes.length - 1 && t >= s);
          scenes[i].classList.toggle("active", on);
        }}
        if (typeof window.__V92_RENDER_AT__ === "function") window.__V92_RENDER_AT__(t);
        if (typeof window.__V92_COMIC_KIT_AT__ === "function") window.__V92_COMIC_KIT_AT__(t);
        if (typeof window.__V92_KARAOKE_AT__ === "function") window.__V92_KARAOKE_AT__(t);
      }}
      window.__timelines = window.__timelines || {{}};
      var _state = {{ t: 0 }};
      if (window.gsap) {{
        var _tl = window.gsap.timeline({{ paused: true }});
        _tl.to(_state, {{
          t: totalDur,
          duration: totalDur,
          ease: "none",
          onUpdate: function () {{ syncScene(_state.t); }}
        }}, 0);
        window.__timelines["ep_stage"] = _tl;
      }} else {{
        var _curT = 0;
        window.__timelines["ep_stage"] = {{
          pause: function (v) {{ if (typeof v === "number") {{ _curT = v; syncScene(_curT); }} return this; }},
          play: function () {{ return this; }},
          duration: function () {{ return totalDur; }},
          totalDuration: function () {{ return totalDur; }},
          time: function (v) {{ if (typeof v === "number") {{ _curT = v; syncScene(_curT); return this; }} return _curT; }},
          totalTime: function (v) {{ if (typeof v === "number") {{ _curT = v; syncScene(_curT); return this; }} return _curT; }},
          seek: function (v) {{ _curT = Number(v) || 0; syncScene(_curT); return this; }},
          progress: function (p) {{ if (typeof p === "number") {{ _curT = p * totalDur; syncScene(_curT); return this; }} return totalDur > 0 ? (_curT / totalDur) : 0; }}
        }};
      }}
      window.__renderAt = syncScene;
      syncScene(0);
    }})();
  </script>
</body>
</html>
"""
    html_path = out_dir / "index.html"
    html_path.write_text(html_str, encoding="utf-8")

    show_subs = os.environ.get("SHOW_SUBTITLES", "true").strip().lower() not in ("false", "0", "no", "off")
    kmap = build_karaoke_map_for_scenes(texts, audio_paths, category="anime", enabled=show_subs)
    (out_dir / "karaoke_map.json").write_text(json.dumps(kmap, ensure_ascii=False), encoding="utf-8")

    os.environ["COMIC_ACTION_FX"] = "true"
    try:
        pick_and_lock_episode_bgm(out_dir, category="dharma", html_path=html_path, fx_mode="comic")
    except Exception as _be:
        print(f"⚠️ [Shadian BGM] skip: {str(_be)[:80]}", flush=True)
    master_wav_path = _build_master_audio_wav(out_dir, audio_dir, total_dur, bgm_vol=0.18)
    meta_obj = {
        "episode_id": script.get("episode_id", "SHADIAN_EP"),
        "episode_code": script.get("episode_id", "SHADIAN_EP"),
        "title": title_txt,
        "duration": total_dur,
        "total_duration": total_dur,
        "fps": int(os.environ.get("FPS", "30") or "30"),
        "audio_wav": str(master_wav_path.resolve()),
        "final_mp4": str((REPO_ROOT / "dharma_hf_out.mp4").resolve()),
        "width": 1080,
        "height": 1920,
        "audio_master": "audio/episode_voice_master.mp3" if (audio_dir / "episode_voice_master.mp3").exists() else "",
        "scenes": timings,
    }
    (out_dir / "meta.json").write_text(json.dumps(meta_obj, ensure_ascii=False, indent=2), encoding="utf-8")

    dm_list = script.get("danmaku") or []
    if isinstance(dm_list, list) and dm_list:
        htxt = html_path.read_text(encoding="utf-8")
        htxt = htxt.replace('"fx_mode": "comic"', f'"fx_mode": "comic", "danmaku": {json.dumps(dm_list, ensure_ascii=False)}', 1)
        html_path.write_text(htxt, encoding="utf-8")


    _log_shadian_to_sheet(script)
    print(f"🎬✨ [Shadian Asset Director] ประกอบ _hf_project/index.html สำเร็จ ({len(scenes)} ซีน, {total_dur:.1f}s)!", flush=True)
    return html_path


def main() -> None:
    from drive_asset_bank import build_asset_catalog

    casting_mode = os.environ.get("CASTING_MODE", "SCRIPT_FIRST_CASTING").strip().upper()
    exec_stage = os.environ.get("EXECUTION_STAGE", "FULL_VIDEO").strip().upper()
    custom_prompt = os.environ.get("CUSTOM_PROMPT", "").strip()
    try:
        from channel_profile_loader import active_profile, apply_profile_to_topic
        _prof = active_profile()
    except Exception:
        _prof = {}
    if _prof:  # CHANNEL_PROFILE set: topic guidance + default casting (unset -> unchanged)
        custom_prompt = apply_profile_to_topic(_prof, custom_prompt)
        if not os.environ.get("CASTING_MODE", "").strip() and _prof.get("casting_mode"):
            casting_mode = str(_prof["casting_mode"]).strip().upper()
        if _prof.get("use_github_characters"):
            os.environ.setdefault("USE_GITHUB_CHARACTERS", "true")
    force_new_script = os.environ.get("FORCE_NEW_SCRIPT", "false").strip().lower() in ("true", "1", "yes")

    print(f"🚀 [V9.3-D Shadian Asset Director] เริ่มทำงาน | casting_mode={casting_mode} | stage={exec_stage}", flush=True)
    catalog = build_asset_catalog(repo_root=REPO_ROOT, out_path=CATALOG_PATH)

    script: Optional[Dict[str, Any]] = None
    if SAVED_SCRIPT_PATH.exists() and not force_new_script and not custom_prompt:
        try:
            script = json.loads(SAVED_SCRIPT_PATH.read_text(encoding="utf-8"))
            print(f"📄 [Resume Draft] หยิบบทที่คิดค้างไว้มาเช็กความพร้อมตัวละคร: {SAVED_SCRIPT_PATH.relative_to(REPO_ROOT)}", flush=True)
        except Exception:
            script = None

    if script is None:
        prompt_text = build_director_prompt(catalog, casting_mode=casting_mode, custom_prompt=custom_prompt)
        script = _call_gemini_storyboard(prompt_text)
        SAVED_SCRIPT_PATH.parent.mkdir(parents=True, exist_ok=True)
        SAVED_SCRIPT_PATH.write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"💾 บันทึกบทสตอรีบอร์ดไว้ที่ {SAVED_SCRIPT_PATH.relative_to(REPO_ROOT)}", flush=True)

    if casting_mode == "SCRIPT_FIRST_CASTING":
        missing_items, summary_lines = audit_missing_assets(script, catalog)
        if missing_items or exec_stage == "SCRIPT_ONLY_REVIEW":
            print("\n━━━━━━━━━━ 🛑 AUTO-CASTING GATE: หยุดรอปั้นตัวละครที่ขาด (Script-First) ━━━━━━━━━━", flush=True)
            for ln in summary_lines:
                print("  " + ln, flush=True)
            if missing_items:
                push_missing_to_gas_queue(missing_items)
            meta_p = HF_PROJECT_DIR / "meta.json"
            if meta_p.exists():
                meta_p.unlink()
            print("💡 เปิด Gemini + Tampermonkey V2.3 กด '🔄 โหลด' แล้ว '▶ รันคิวอัตโนมัติ' ปั้นตัวละครที่ขาด -> ไดคัตเสร็จแล้วกดรัน Workflow ซ้ำเพื่อเรนเดอร์ทันที!", flush=True)
            return

    build_shadian_html_and_meta(script, catalog, HF_PROJECT_DIR)
    if SAVED_SCRIPT_PATH.exists():
        try:
            SAVED_SCRIPT_PATH.unlink()
        except Exception:
            pass


if __name__ == "__main__":
    main()
