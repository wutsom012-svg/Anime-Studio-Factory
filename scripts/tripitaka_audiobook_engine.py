# -*- coding: utf-8 -*-
# Anime-Studio-Factory V12.4-v3 — Isolated Tripitaka Audiobook & Verbatim Engine
# - BOOK_FILE: ดึงข้อความ Pure-Python (.docx/.txt/.md/.pdf) อ่านเป๊ะทุกคำ ไม่ใช้ AI ย่อ/แต่ง
# - SUTTACENTRAL_VERBATIM: ดึงพระสูตร SuttaCentral (เช่น mn1) อ่านตรงฉบับเป๊ะ 100% ไม่ใช้ AI ย่อ
# - SUTTACENTRAL + SHORT: ส่งกลับให้ tripitaka_84000_engine เดิมทำงาน (9:16 10 ซีน) ไม่โดนบล็อก!
# - Cron Safe: ถ้ารันตาม schedule แล้วยังไม่มีไฟล์หนังสือใน episodes/tripitaka_books/ จะสลับกลับโหมดพระไตรปิฎกสั้นให้อัตโนมัติไม่แครช
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import html as html_lib
import json
import os
import random
import re
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import requests
from PIL import Image, ImageDraw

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
BOOKS_DIR = REPO_ROOT / "episodes" / "tripitaka_books"
BOOK_CURSOR_PATH = REPO_ROOT / "episodes" / "tripitaka_book_cursor.json"
HISTORY_CURSOR_PATH = REPO_ROOT / "episodes" / "history_topics_cursor.json"
ENGLISH_CURSOR_PATH = REPO_ROOT / "episodes" / "english_dialogue_cursor.json"

DEFAULT_CFG: Dict[str, Any] = {
    'source_mode': 'BOOK_FILE',
    'book_file': '',
    'book_script_mode': 'VERBATIM',
    'sutta_script_mode': 'VERBATIM',
    'topic_prompt': '',
    'cefr_level': 'B1',
    'explicit_cefr': False,
    'clip_length': 'LONG_10M',
    'target_minutes': 10,
    'chars_per_minute_th': 560,
    'aspect_ratio': '16:9',
    'resolution_16_9': '1280x720',
    'resolution_9_16': '1080x1920',
    'fps': 15,
    'seconds_per_image': 10,
    'max_images_cap': 100,
    'max_tts_chunk_chars': 750,
    'tts_engine_mode': 'GEMINI_FIRST',
    'voice_name': 'Charon',
    'voice_speed': 0.95,
    'bgm_volume': 0.14,
    'subtitles_enabled': True,
    'sub_max_chars_16_9': 72,
    'sub_max_chars_9_16': 44,
    'tg_target': 'YOUTUBE',
    'external_audio_url': '',
    'external_audio_path': '',
    'pipeline_mode': 'DRAFT',
    'draft_run_id': '',
    'draft_assets_dir': '_hf_project/draft_bundle',
    'audio_source': 'free',
    'branding_dir': 'assets/branding',
}

_CLI_OVERRIDES: Dict[str, str] = {}

CLIP_LENGTH_MINUTES = {
    "SHORT": 0,
    "LONG_3M": 3,
    "LONG_5M": 5,
    "LONG_8M": 8,
    "LONG_10M": 10,
    "LONG_15M": 15,
    "WHOLE_SUTTA": 20,
    "WHOLE_CHAPTER": 0,
}

FALLBACK_VISUAL_PROMPTS = [
    "wide serene ancient Indian forest monastery grove at twilight, sacred Bodhi tree, glowing clay oil lamp on stone step, calm misty soft teal-indigo and warm amber atmosphere",
    "peaceful sandstone stupa nestled inside tranquil bamboo and banyan forest at dawn, warm golden sunlight filtering through soft fog",
    "still lotus pond inside an ancient Buddhist sanctuary courtyard reflecting warm flickering clay lamps at soft dusty-indigo blue hour",
    "ancient carved stone temple walkway lined with quiet earthen oil lamps, soft golden dust motes floating through deep twilight mist",
    "calm mountain valley viewed from an ancient teakwood sanctuary balcony at golden sunrise, drifting white clouds, serene meditative mood",
    "close-up of a single antique brass water bowl resting on weathered sandstone beside a fallen Bodhi leaf, soft warm glowing candlelight",
    "tranquil ancient river bending gently past misty sandstone banks and ancient fig trees at dusk, soft amber horizon reflection",
    "blooming white sacred lotus rising calmly above tranquil pond water under soft diagonal morning sunbeams",
    "quiet meditation clearing beneath colossal ancient roots illuminated by soft dappled amber light, peaceful forest stillness",
    "warm glowing earthen lamps arranged gracefully along ancient stone monastery steps at twilight, soft muted indigo shadows",
    "vast tranquil sky at sunset over ancient forest canopy and distant sandstone sanctuary spire, contemplative silence",
    "gentle mist rolling across a peaceful sacred lotus lake framed by ancient gnarled Bodhi branches at twilight",
]

_TTS_COOLDOWN_LOCK = threading.Lock()
_TTS_FAIL_STREAK = 0
_TTS_PAUSE_UNTIL = 0.0


def _bkk_ts() -> str:
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    return _dt.now(_tz(_td(hours=7))).strftime("%Y-%m-%d %H:%M:%S+07:00")


def _write_gh_env(k: str, v: str) -> None:
    gh_env = os.environ.get("GITHUB_ENV", "").strip()
    if gh_env:
        with open(gh_env, "a", encoding="utf-8") as f:
            f.write(f"{k}={v}\n")


def parse_engine_cli_args(argv: Optional[List[str]] = None) -> Dict[str, str]:
    import argparse as _argparse

    parser = _argparse.ArgumentParser(add_help=False)
    parser.add_argument("--branding-dir", dest="branding_dir", default="")
    parser.add_argument("--mode", dest="pipeline_mode", default="")
    parser.add_argument("--draft-run-id", dest="draft_run_id", default="")
    parser.add_argument("--draft-assets-dir", dest="draft_assets_dir", default="")
    parser.add_argument("--audio-source", dest="audio_source", default="")
    parser.add_argument("--external-audio-url", dest="external_audio_url", default="")
    parser.add_argument("--external-audio-path", dest="external_audio_path", default="")
    parser.add_argument("--topic-prompt", dest="topic_prompt", default="")
    parser.add_argument("--cefr-level", dest="cefr_level", default="")
    ns, _ = parser.parse_known_args(list(argv) if argv is not None else [])
    return {k: str(v).strip() for k, v in vars(ns).items() if v is not None and str(v).strip() != ""}


def _read_input(name: str, *env_keys: str, default: str = "", overrides: Optional[Dict[str, str]] = None) -> str:
    ovr = overrides if overrides is not None else _CLI_OVERRIDES
    if name in ovr and str(ovr[name]).strip() != "":
        return str(ovr[name]).strip()
    ev_path = os.environ.get("GITHUB_EVENT_PATH", "").strip()
    if ev_path and Path(ev_path).exists():
        try:
            ev = json.loads(Path(ev_path).read_text(encoding="utf-8"))
            val = (ev.get("inputs") or {}).get(name)
            if val is not None and str(val).strip() != "":
                return str(val).strip()
        except Exception:
            pass
    for ek in env_keys:
        v = os.environ.get(ek, "")
        if str(v).strip() != "":
            return str(v).strip()
    return str(default or "").strip()


def _has_any_book_file() -> bool:
    if not BOOKS_DIR.exists():
        return False
    exts = (".docx", ".txt", ".md", ".pdf")
    return any(p.is_file() and p.suffix.lower() in exts and p.stat().st_size > 20 for p in BOOKS_DIR.iterdir())


def resolve_runtime_cfg(cli_argv: Optional[List[str]] = None) -> Dict[str, Any]:
    ovr = dict(_CLI_OVERRIDES)
    if cli_argv is not None:
        ovr.update(parse_engine_cli_args(cli_argv))
    cfg = dict(DEFAULT_CFG)
    cfg["source_mode"] = _read_input("source_mode", "SOURCE_MODE", "INPUT_SOURCE_MODE", default=cfg["source_mode"], overrides=ovr).upper()
    cfg["book_file"] = _read_input("book_file", "BOOK_FILE", "INPUT_BOOK_FILE", default=cfg["book_file"], overrides=ovr)
    raw_clip_len = _read_input("clip_length", "CLIP_LENGTH", "INPUT_CLIP_LENGTH", default=cfg["clip_length"], overrides=ovr).strip()
    cl_up = raw_clip_len.upper()
    if cl_up in CLIP_LENGTH_MINUTES:
        cfg["clip_length"] = cl_up
    elif "15 นาที" in raw_clip_len or "LONG_15M" in cl_up:
        cfg["clip_length"] = "LONG_15M"
    elif "10 นาที" in raw_clip_len or "LONG_10M" in cl_up:
        cfg["clip_length"] = "LONG_10M"
    elif "5 นาที" in raw_clip_len or "LONG_5M" in cl_up:
        cfg["clip_length"] = "LONG_5M"
    elif "ทั้งบท" in raw_clip_len or "WHOLE_CHAPTER" in cl_up:
        cfg["clip_length"] = "WHOLE_CHAPTER"
    elif "ทั้งพระสูตร" in raw_clip_len or "WHOLE_SUTTA" in cl_up:
        cfg["clip_length"] = "WHOLE_SUTTA"
    elif "1 นาที" in raw_clip_len or "คลิปสั้น" in raw_clip_len or cl_up == "SHORT":
        cfg["clip_length"] = "SHORT"
    else:
        cfg["clip_length"] = cl_up or cfg["clip_length"]

    raw_ratio = _read_input("aspect_ratio", "ASPECT_RATIO", "INPUT_ASPECT_RATIO", default=cfg["aspect_ratio"], overrides=ovr).strip()
    if "9:16" in raw_ratio or "แนวตั้ง" in raw_ratio:
        cfg["aspect_ratio"] = "9:16"
    elif "16:9" in raw_ratio or "แนวนอน" in raw_ratio:
        cfg["aspect_ratio"] = "16:9"
    else:
        cfg["aspect_ratio"] = raw_ratio or cfg["aspect_ratio"]

    raw_tg = _read_input("tg_target", "TG_TARGET", "INPUT_TG_TARGET", default=cfg["tg_target"], overrides=ovr).strip()
    if "TRIPITAKA" in raw_tg.upper() or "พระไตรปิฎก" in raw_tg:
        cfg["tg_target"] = "TRIPITAKA"
    elif "YOUTUBE" in raw_tg.upper() or "ซีรีส์ยาว" in raw_tg or "ซีรีย์ยาว" in raw_tg:
        cfg["tg_target"] = "YOUTUBE"
    else:
        cfg["tg_target"] = raw_tg.upper()

    cfg["book_script_mode"] = _read_input("book_script_mode", "BOOK_SCRIPT_MODE", default=cfg["book_script_mode"], overrides=ovr).upper()
    raw_sutta_sm = _read_input("script_mode", "SUTTA_SCRIPT_MODE", "INPUT_SCRIPT_MODE", default=cfg["sutta_script_mode"], overrides=ovr).upper()
    if "GROUNDED" in raw_sutta_sm or "เล่าเรื่อง" in raw_sutta_sm:
        cfg["sutta_script_mode"] = "GROUNDED_STORYTELLING"
    else:
        cfg["sutta_script_mode"] = "VERBATIM"
    cfg["tts_engine_mode"] = _read_input("tts_engine_mode", "TRIPITAKA_TTS_MODE", default=cfg["tts_engine_mode"], overrides=ovr).upper()

    raw_voice_name = _read_input("voice_name", "DHARMA_VOICE_NAME", default=cfg["voice_name"], overrides=ovr).strip()
    if "aoede" in raw_voice_name.lower() or "หญิง" in raw_voice_name:
        cfg["voice_name"] = "Aoede"
    elif "charon" in raw_voice_name.lower() or "ชาย" in raw_voice_name:
        cfg["voice_name"] = "Charon"
    else:
        cfg["voice_name"] = raw_voice_name or cfg["voice_name"]

    raw_voice_mode = _read_input("voice_mode", "VOICE_MODE", default="DUAL_MOM_SON", overrides=ovr).strip()
    vm_up = raw_voice_mode.upper()
    if "SINGLE_MOM" in vm_up or "แม่คนเดียว" in raw_voice_mode:
        cfg["voice_mode"] = "SINGLE_MOM"
    elif "SINGLE_MALE" in vm_up or "ชายสุขุม" in raw_voice_mode:
        cfg["voice_mode"] = "SINGLE_MALE"
    elif "DUAL_EN_AB" in vm_up:
        cfg["voice_mode"] = "DUAL_EN_AB"
    elif "DUAL_MOM_SON" in vm_up or "แม่-ลูก" in raw_voice_mode or "แม่ลูก" in raw_voice_mode:
        cfg["voice_mode"] = "DUAL_MOM_SON"
    else:
        cfg["voice_mode"] = vm_up

    cfg["ep_query"] = _read_input("target_ref", "TARGET_REF", "INPUT_TARGET_REF", "ep_query", "EP_QUERY", "INPUT_EP_QUERY", default="", overrides=ovr)
    cfg["custom_prompt"] = _read_input("custom_prompt", "CUSTOM_PROMPT", "INPUT_CUSTOM_PROMPT", default="", overrides=ovr)
    cfg["topic_prompt"] = _read_input("topic_prompt", "TOPIC_PROMPT", "INPUT_TOPIC_PROMPT", default="", overrides=ovr)
    raw_cefr = _read_input("cefr_level", "CEFR_LEVEL", "INPUT_CEFR_LEVEL", default="", overrides=ovr).upper()
    m_cefr = re.search(r"\b(A1|A2|B1|B2|C1)\b", raw_cefr)
    if m_cefr:
        cfg["cefr_level"] = m_cefr.group(1)
        cfg["explicit_cefr"] = True
    else:
        cfg["cefr_level"] = "B1"
        cfg["explicit_cefr"] = False
    raw_stage_env = (os.environ.get("EXECUTION_STAGE") or os.environ.get("INPUT_EXECUTION_STAGE") or "").strip()
    raw_stage_in = _read_input("execution_stage", "EXECUTION_STAGE", "INPUT_EXECUTION_STAGE", default="FULL_VIDEO", overrides=ovr)
    raw_stage = raw_stage_env or raw_stage_in
    if "เขียนบทอย่างเดียว" in raw_stage or "SCRIPT_ONLY" in raw_stage.upper():
        cfg["exec_stage"] = "SCRIPT_ONLY_REVIEW"
    elif raw_stage.strip().upper() == "DRAFT" or "DRAFT" in raw_stage.upper() or "โหมดร่าง" in raw_stage:
        cfg["exec_stage"] = "DRAFT"
    else:
        cfg["exec_stage"] = "FULL_VIDEO"

    if cfg["source_mode"] not in ("BOOK_FILE", "SUTTACENTRAL_VERBATIM", "SUTTACENTRAL", "PROMPT_HISTORY", "DUAL_EN_AB"):
        if "HISTORY" in cfg["source_mode"]:
            cfg["source_mode"] = "PROMPT_HISTORY"
        elif "DUAL_EN" in cfg["source_mode"] or "ENGLISH" in cfg["source_mode"]:
            cfg["source_mode"] = "DUAL_EN_AB"
        elif "VERBATIM" in cfg["source_mode"]:
            cfg["source_mode"] = "SUTTACENTRAL_VERBATIM"
        elif "SUTTA" in cfg["source_mode"]:
            cfg["source_mode"] = "SUTTACENTRAL"
        else:
            cfg["source_mode"] = "BOOK_FILE"

    if cfg["clip_length"] in CLIP_LENGTH_MINUTES and CLIP_LENGTH_MINUTES[cfg["clip_length"]] > 0:
        cfg["target_minutes"] = CLIP_LENGTH_MINUTES[cfg["clip_length"]]
    env_min = os.environ.get("TRIPITAKA_TARGET_MINUTES", "").strip()
    if env_min:
        try:
            cfg["target_minutes"] = max(1, min(30, int(float(env_min))))
        except Exception:
            pass
    env_spi = _read_input("seconds_per_image", "SECONDS_PER_IMAGE", "INPUT_SECONDS_PER_IMAGE", default="", overrides=ovr)
    if env_spi:
        try:
            cfg["seconds_per_image"] = max(5, min(120, int(float(env_spi))))
        except Exception:
            pass
    env_mic = _read_input("max_images_cap", "MAX_IMAGES_CAP", "INPUT_MAX_IMAGES_CAP", "image_count", "IMAGE_COUNT", default="", overrides=ovr)
    if env_mic:
        try:
            cfg["max_images_cap"] = max(2, min(160, int(float(env_mic))))
        except Exception:
            pass
    env_fps = (os.environ.get("TRIPITAKA_FPS") or os.environ.get("FPS") or "24").strip()
    if env_fps.isdigit():
        cfg["fps"] = max(8, min(30, int(env_fps)))
    env_sub = os.environ.get("TRIPITAKA_SUBTITLES", "").strip().lower()
    if env_sub in ("true", "1", "yes", "on"):
        cfg["subtitles_enabled"] = True
    elif env_sub in ("false", "0", "no", "off"):
        cfg["subtitles_enabled"] = False
    cfg["external_audio_url"] = _read_input("external_audio_url", "EXTERNAL_AUDIO_URL", "INPUT_EXTERNAL_AUDIO_URL", default="", overrides=ovr)
    cfg["external_audio_path"] = _read_input("external_audio_path", "EXTERNAL_AUDIO_PATH", "INPUT_EXTERNAL_AUDIO_PATH", default="", overrides=ovr)

    explicit_mode_in = ovr.get("pipeline_mode") or _read_input("mode", "PIPELINE_MODE", "INPUT_MODE", default="", overrides=ovr)
    raw_mode_str = str(explicit_mode_in or "").strip()
    if raw_mode_str.upper() == "FINAL" or "ตัวจริง" in raw_mode_str:
        norm_explicit_mode = "FINAL"
    elif raw_mode_str.upper() == "DRAFT" or "ร่าง" in raw_mode_str:
        norm_explicit_mode = "DRAFT"
    else:
        norm_explicit_mode = raw_mode_str.upper()
    cfg["explicit_pipeline_mode"] = norm_explicit_mode
    cfg["pipeline_mode"] = "FINAL" if norm_explicit_mode == "FINAL" else "DRAFT"
    cfg["draft_run_id"] = _read_input("draft_run_id", "DRAFT_RUN_ID", "INPUT_DRAFT_RUN_ID", default="", overrides=ovr)
    cfg["draft_assets_dir"] = _read_input("draft_assets_dir", "DRAFT_ASSETS_DIR", default=cfg["draft_assets_dir"], overrides=ovr)

    explicit_audio_src = ovr.get("audio_source") or _read_input("audio_source", "AUDIO_SOURCE", "INPUT_AUDIO_SOURCE", default="", overrides=ovr)
    raw_audio_str = str(explicit_audio_src or "").strip()
    raw_audio_low = raw_audio_str.lower()
    if "elevenlabs" in raw_audio_low:
        norm_audio_src = "elevenlabs"
    elif "external_url" in raw_audio_low or "ภายนอก" in raw_audio_str or "wav" in raw_audio_low:
        norm_audio_src = "external_url"
    elif raw_audio_low == "free" or "ฟรี" in raw_audio_str:
        norm_audio_src = "free"
    else:
        norm_audio_src = raw_audio_low
    if norm_audio_src in ("elevenlabs", "external_url", "free"):
        if norm_audio_src == "free" and (cfg["external_audio_url"] or cfg["external_audio_path"]) and not explicit_audio_src:
            cfg["audio_source"] = "external_url"
        elif norm_audio_src == "free" and (cfg["external_audio_url"] or cfg["external_audio_path"]) and str(os.environ.get("AUDIO_SOURCE", "")).strip() == "":
            cfg["audio_source"] = "external_url"
        else:
            cfg["audio_source"] = norm_audio_src
    elif cfg["external_audio_url"] or cfg["external_audio_path"]:
        cfg["audio_source"] = "external_url"
    else:
        cfg["audio_source"] = "free"

    cfg["branding_dir"] = ovr.get("branding_dir") or _read_input("branding_dir", "BRANDING_DIR", default=cfg["branding_dir"], overrides=ovr)
    return cfg


def should_advance_topic_cursor(cfg: Dict[str, Any]) -> bool:
    """Advance topic cursor ONLY when no custom topic_prompt was passed AND execution_stage is a full render."""
    if str(cfg.get("topic_prompt") or "").strip():
        return False
    exec_st = str(cfg.get("exec_stage") or "FULL_VIDEO").strip().upper()
    if exec_st in ("DRAFT", "SCRIPT_ONLY_REVIEW"):
        return False
    if str(cfg.get("explicit_pipeline_mode") or "").strip().upper() == "DRAFT":
        return False
    return True


def build_pipeline_plan(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Compute explicit stage execution flags for DRAFT vs FINAL pipeline routing."""
    mode = "FINAL" if str(cfg.get("pipeline_mode") or "DRAFT").strip().upper() == "FINAL" else "DRAFT"
    qc_env = os.environ.get("ENABLE_AUDIOBOOK_QC", "true").strip().lower() in ("1", "true", "yes", "on")
    audio_src = str(cfg.get("audio_source") or "free").strip().lower()
    if audio_src not in ("free", "elevenlabs", "external_url"):
        audio_src = "external_url" if (cfg.get("external_audio_url") or cfg.get("external_audio_path")) else "free"
    is_final = mode == "FINAL"
    return {
        "pipeline_mode": mode,
        "audio_source": audio_src,
        "require_draft_bundle": is_final,
        "run_image_generation": not is_final,
        "run_iqc_grid": (not is_final) and qc_env,
        "run_audio_qc": (not is_final) and qc_env and (audio_src == "free"),
        "export_draft_bundle": not is_final,
        "advance_book_cursor": is_final,
    }


def resolve_branding_assets(
    branding_dir: Any,
    work_dir: Optional[Path] = None,
    width: int = 1280,
    height: int = 720,
) -> Dict[str, Optional[Path]]:
    """Locate and pre-scale fixed branding assets (`intro_cover.png`, `logo_luktham_maetob.png`).

    If either file or directory is missing/unreadable, logs a UTC+7 warning and continues gracefully.
    """
    import shared_media_core as _smc

    raw_dir = str(branding_dir or "").strip() or "assets/branding"
    b_dir = Path(raw_dir).expanduser()
    if not b_dir.is_absolute():
        b_dir = (REPO_ROOT / b_dir).resolve()

    result: Dict[str, Optional[Path]] = {
        "branding_dir": b_dir,
        "intro_cover": None,
        "prepared_intro_jpg": None,
        "logo": None,
        "prepared_logo_png": None,
    }

    intro_p = b_dir / "intro_cover.png"
    if intro_p.is_file() and intro_p.stat().st_size > 64:
        try:
            with Image.open(intro_p) as im_in:
                if im_in.mode in ("RGBA", "LA") or (im_in.mode == "P" and "transparency" in im_in.info):
                    rgba = im_in.convert("RGBA")
                    bg = Image.new("RGBA", rgba.size, (18, 16, 14, 255))
                    rgb = Image.alpha_composite(bg, rgba).convert("RGB")
                else:
                    rgb = im_in.convert("RGB")
                result["intro_cover"] = intro_p
                if work_dir is not None:
                    work_dir = Path(work_dir)
                    work_dir.mkdir(parents=True, exist_ok=True)
                    fitted = _smc.fit_cover_image(rgb, width, height)
                    out_intro = work_dir / "_branding_intro_cover.jpg"
                    fitted.save(out_intro, format="JPEG", quality=94)
                    result["prepared_intro_jpg"] = out_intro
            print(f"[{_bkk_ts()}] 🖼️ [Branding] ใช้ภาพเปิดคลิปคงที่: {intro_p}", flush=True)
        except Exception as ex:
            print(f"[{_bkk_ts()}] ⚠️ [Branding] อ่านไฟล์ intro_cover.png ไม่สำเร็จ ({ex}) -> ข้ามภาพปกเปิดคลิป", flush=True)
    else:
        print(
            f"[{_bkk_ts()}] ⚠️ [Branding] ไม่พบไฟล์ intro_cover.png ใน {b_dir} -> ข้ามภาพปกเปิดคลิปและทำงานต่อตามปกติ",
            flush=True,
        )

    logo_p = b_dir / "logo_luktham_maetob.png"
    if logo_p.is_file() and logo_p.stat().st_size > 64:
        try:
            with Image.open(logo_p) as im_lg:
                rgba_lg = im_lg.convert("RGBA")
                lw, lh = rgba_lg.size
                if lw > 0 and lh > 0:
                    result["logo"] = logo_p
                    if work_dir is not None:
                        work_dir = Path(work_dir)
                        work_dir.mkdir(parents=True, exist_ok=True)
                        target_w = max(84, min(280, int(round(width * 0.14))))
                        max_h = max(64, int(round(height * 0.15)))
                        scale = min(target_w / float(lw), max_h / float(lh))
                        new_w = max(2, int(round(lw * scale)))
                        new_h = max(2, int(round(lh * scale)))
                        scaled = rgba_lg.resize((new_w, new_h), Image.Resampling.LANCZOS)
                        out_logo = work_dir / "_branding_logo_scaled.png"
                        scaled.save(out_logo, format="PNG")
                        result["prepared_logo_png"] = out_logo
            print(f"[{_bkk_ts()}] 🏷️ [Branding] ใช้โลโก้มุมจอคงที่: {logo_p}", flush=True)
        except Exception as ex:
            print(f"[{_bkk_ts()}] ⚠️ [Branding] อ่านไฟล์ logo_luktham_maetob.png ไม่สำเร็จ ({ex}) -> ข้ามโลโก้มุมจอ", flush=True)
    else:
        print(
            f"[{_bkk_ts()}] ⚠️ [Branding] ไม่พบไฟล์ logo_luktham_maetob.png ใน {b_dir} -> ข้ามโลโก้มุมจอและทำงานต่อตามปกติ",
            flush=True,
        )

    return result


def export_draft_bundle(
    bundle_dir: Path,
    storyboard: Dict[str, Any],
    shot_jpgs: List[Path],
) -> Path:
    """Export QC-passed shot images + storyboard.json for 30-day GitHub Actions draft-assets artifact."""
    import shutil as _shutil

    bundle_dir = Path(bundle_dir)
    if not bundle_dir.is_absolute():
        bundle_dir = (REPO_ROOT / bundle_dir).resolve()
    shots_out = bundle_dir / "shots"
    if shots_out.exists():
        _shutil.rmtree(shots_out)
    shots_out.mkdir(parents=True, exist_ok=True)

    rel_files: List[str] = []
    for idx, src in enumerate(shot_jpgs, start=1):
        ext = src.suffix.lower() if src.suffix.lower() in (".jpg", ".jpeg", ".png") else ".jpg"
        dst_name = f"shot_{idx:03d}{ext}"
        dst = shots_out / dst_name
        _shutil.copy2(src, dst)
        rel_files.append(f"shots/{dst_name}")

    payload = dict(storyboard)
    payload["shot_count"] = len(rel_files)
    payload["shot_files"] = rel_files
    payload["exported_at"] = _bkk_ts()

    sb_path = bundle_dir / "storyboard.json"
    sb_json = json.dumps(payload, ensure_ascii=False, indent=2)
    sb_path.write_text(sb_json, encoding="utf-8")
    try:
        HF_PROJECT_DIR.mkdir(parents=True, exist_ok=True)
        (HF_PROJECT_DIR / "storyboard.json").write_text(sb_json, encoding="utf-8")
    except Exception:
        pass
    print(f"[{_bkk_ts()}] 📦 [DRAFT Bundle] บันทึก {len(rel_files)} ภาพที่ผ่าน IQC + storyboard.json -> {bundle_dir}", flush=True)
    return sb_path


def load_draft_bundle_failfast(
    bundle_dir: Any,
    draft_run_id: str,
    target_shots_dir: Optional[Path] = None,
) -> Tuple[Dict[str, Any], List[Path]]:
    """Fail-fast loader for FINAL mode: validates draft_run_id, storyboard.json, and QC-passed images BEFORE calling ElevenLabs."""
    import shutil as _shutil

    run_id_clean = str(draft_run_id or "").strip()
    if not run_id_clean:
        raise RuntimeError("โหมด FINAL ต้องระบุ draft_run_id เพื่อดึงภาพจากรอบ DRAFT (Fail-Fast ก่อนเรียก ElevenLabs)")

    b_dir = Path(str(bundle_dir or "_hf_project/draft_bundle")).expanduser()
    if not b_dir.is_absolute():
        b_dir = (REPO_ROOT / b_dir).resolve()
    if not b_dir.exists():
        raise RuntimeError(f"ไม่พบโฟลเดอร์ draft-assets-{run_id_clean} ที่ {b_dir} (Fail-Fast ก่อนเรียก ElevenLabs)")

    sb_path = b_dir / "storyboard.json"
    if not sb_path.is_file():
        found_sbs = sorted(b_dir.rglob("storyboard.json"))
        if not found_sbs:
            raise RuntimeError(f"ไม่พบไฟล์ storyboard.json ใน artifact draft-assets-{run_id_clean} ({b_dir})")
        sb_path = found_sbs[0]
        b_dir = sb_path.parent

    try:
        storyboard = json.loads(sb_path.read_text(encoding="utf-8"))
    except Exception as ex:
        raise RuntimeError(f"ไฟล์ storyboard.json ใน draft-assets-{run_id_clean} เสียหาย: {ex}") from ex
    if not isinstance(storyboard, dict):
        raise RuntimeError(f"รูปแบบ storyboard.json ใน draft-assets-{run_id_clean} ไม่ถูกต้อง")

    ordered_imgs: List[Path] = []
    for rel in (storyboard.get("shot_files") or []):
        cand = (b_dir / str(rel)).resolve()
        if cand.is_file() and cand.stat().st_size > 100:
            ordered_imgs.append(cand)
    if not ordered_imgs:
        shots_sub = b_dir / "shots"
        search_root = shots_sub if shots_sub.is_dir() else b_dir
        ordered_imgs = sorted(
            p for p in search_root.iterdir()
            if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png") and p.name != "storyboard.json" and p.stat().st_size > 100
        )
    if not ordered_imgs:
        raise RuntimeError(f"ไม่พบไฟล์ภาพที่ผ่าน QC ใน draft-assets-{run_id_clean} (Fail-Fast ก่อนเรียก ElevenLabs)")

    if target_shots_dir is not None:
        target_shots_dir = Path(target_shots_dir)
        target_shots_dir.mkdir(parents=True, exist_ok=True)
        copied: List[Path] = []
        for idx, src in enumerate(ordered_imgs, start=1):
            dst = target_shots_dir / f"shot_{idx:03d}{src.suffix.lower() or '.jpg'}"
            if src.resolve() != dst.resolve():
                _shutil.copy2(src, dst)
            copied.append(dst)
        ordered_imgs = copied

    print(
        f"[{_bkk_ts()}] ✅ [FINAL Fail-Fast OK] โหลดภาพที่ผ่าน QC จำนวน {len(ordered_imgs)} ภาพ + storyboard.json "
        f"จาก draft-assets-{run_id_clean} สำเร็จ",
        flush=True,
    )
    return storyboard, ordered_imgs


def should_handle_current_run() -> bool:
    """V12.4-v3 Fixed Router:
    - BOOK_FILE -> เข้าโหมดหนังสือเสียง (ถ้าเป็น cron/schedule แล้วยังไม่มีไฟล์หนังสือ ให้ fallback โหมดสั้นอัตโนมัติไม่แครช!)
    - PROMPT_HISTORY / DUAL_EN_AB -> เข้าโหมดคลิปยาวประวัติศาสตร์ / บทสนทนาภาษาอังกฤษ A-B
    - SUTTACENTRAL_VERBATIM -> เข้าโหมดอ่านพระไตรปิฎกตรงฉบับ 100% (ไม่ใช้ AI ย่อ)
    - SUTTACENTRAL + LONG_* / WHOLE_SUTTA -> เข้าโหมดคลิปยาว
    - SUTTACENTRAL + SHORT -> คืน False เพื่อให้ tripitaka_84000_engine เดิมทำงาน 9:16 10 ซีนตามปกติ!
    """
    cfg = resolve_runtime_cfg()
    ev_name = os.environ.get("GITHUB_EVENT_NAME", "").strip().lower()
    if cfg["source_mode"] in ("PROMPT_HISTORY", "DUAL_EN_AB"):
        return True
    if cfg["source_mode"] == "BOOK_FILE":
        if ev_name == "schedule" and not _has_any_book_file():
            print("ℹ️ [Cron Safe] ยังไม่มีไฟล์หนังสือใน episodes/tripitaka_books/ -> สลับไปรันโหมดพระไตรปิฎกสั้น (SuttaCentral) อัตโนมัติ", flush=True)
            return False
        return True
    if cfg["clip_length"] == "SHORT":
        return False
    if cfg["source_mode"] == "SUTTACENTRAL_VERBATIM":
        return True
    if cfg["clip_length"].startswith("LONG") or cfg["clip_length"] == "WHOLE_SUTTA":
        return True
    env_min = os.environ.get("TRIPITAKA_TARGET_MINUTES", "").strip()
    try:
        if env_min and float(env_min) > 2.5:
            return True
    except Exception:
        pass
    return False


def _parse_resolution(cfg: Dict[str, Any]) -> Tuple[int, int]:
    is_land = "16:9" in str(cfg.get("aspect_ratio", "16:9"))
    raw = str(cfg["resolution_16_9"] if is_land else cfg["resolution_9_16"])
    m = re.match(r"^\s*(\d+)\s*[xX]\s*(\d+)\s*$", raw)
    if m:
        w, h = int(m.group(1)), int(m.group(2))
        return w - (w % 2), h - (h % 2)
    return (1280, 720) if is_land else (1080, 1920)


# -------------------- Pure-Python Book Extractor (Zero AI) --------------------

def _clean_text(raw: str) -> str:
    s = str(raw or "").replace("\ufeff", "").replace("\u200b", "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t\u00a0]+", " ", ln).strip() for ln in s.splitlines()]
    out = "\n".join(lines)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()


def _extract_docx(path: Path) -> str:
    ns_w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paras: List[str] = []
    with zipfile.ZipFile(path, "r") as zf:
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    for p in root.iter(f"{ns_w}p"):
        buf: List[str] = []
        for elem in p.iter():
            if elem.tag == f"{ns_w}t" and elem.text:
                buf.append(elem.text)
            elif elem.tag == f"{ns_w}tab":
                buf.append(" ")
            elif elem.tag == f"{ns_w}br":
                buf.append("\n")
        line = "".join(buf).strip()
        if line:
            paras.append(line)
    return _clean_text("\n\n".join(paras))


def _extract_txt_or_md(path: Path) -> str:
    raw_bytes = path.read_bytes()
    text = ""
    for enc in ("utf-8-sig", "utf-8", "cp874", "tis-620"):
        try:
            text = raw_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if not text:
        text = raw_bytes.decode("utf-8", errors="replace")
    if path.suffix.lower() == ".md":
        text = re.sub(r"^#{1,6}\s*", "", text, flags=re.MULTILINE)
        text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
        text = re.sub(r"`([^`]+)`", r"\1", text)
    return _clean_text(text)


def _extract_pdf(path: Path) -> str:
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(path))
        pages = [(pg.extract_text() or "").strip() for pg in reader.pages]
        txt = _clean_text("\n\n".join(p for p in pages if p))
        if txt:
            return txt
    except Exception:
        pass
    try:
        pr = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True, timeout=60)
        if pr.returncode == 0 and pr.stdout.strip():
            return _clean_text(pr.stdout)
    except Exception:
        pass
    raise RuntimeError(f"ไม่สามารถสกัดข้อความจาก PDF ({path.name}) ได้ กรุณาติดตั้ง pypdf หรือแปลงเป็น .docx/.txt")


def extract_book_text(book_path: Path) -> str:
    ext = book_path.suffix.lower()
    if ext == ".docx":
        return _extract_docx(book_path)
    if ext in (".txt", ".md"):
        return _extract_txt_or_md(book_path)
    if ext == ".pdf":
        return _extract_pdf(book_path)
    raise ValueError(f"ไม่รองรับนามสกุลไฟล์: {ext} (รองรับ .docx, .txt, .md, .pdf)")


def _find_book_file(requested: str) -> Path:
    BOOKS_DIR.mkdir(parents=True, exist_ok=True)
    exts = (".docx", ".txt", ".md", ".pdf")
    req = str(requested or "").strip()
    if req:
        cand = BOOKS_DIR / Path(req).name
        if cand.exists() and cand.is_file():
            return cand
        matches = [p for p in BOOKS_DIR.iterdir() if p.is_file() and req.lower() in p.name.lower() and p.suffix.lower() in exts]
        if matches:
            return sorted(matches)[0]
        avail = [p.name for p in sorted(BOOKS_DIR.iterdir()) if p.is_file() and not p.name.startswith(".")]
        raise FileNotFoundError(f"ไม่พบไฟล์หนังสือ '{req}' ใน episodes/tripitaka_books/ (ไฟล์ที่มี: {avail})")

    all_cands = sorted(
        (p for p in BOOKS_DIR.iterdir() if p.is_file() and p.suffix.lower() in exts and p.stat().st_size > 20),
        key=lambda p: (exts.index(p.suffix.lower()), p.name),
    )
    if all_cands:
        cur_books = (_load_book_cursor().get("books") or {})
        for cand_p in all_cands:
            if not bool((cur_books.get(cand_p.name) or {}).get("completed", False)):
                return cand_p
        return all_cands[-1]
    raise FileNotFoundError("ไม่พบไฟล์หนังสือ (.docx / .txt / .md / .pdf) ในโฟลเดอร์ episodes/tripitaka_books/ กรุณาอัปโหลดก่อนสั่งรันครับ")


# -------------------- Thai-Safe Chunking & Cursor --------------------

def _thai_word_split_long(text: str, max_chars: int) -> List[str]:
    s = str(text or "").strip()
    if len(s) <= max_chars:
        return [s] if s else []
    try:
        from pythainlp.tokenize import word_tokenize
        toks = [t for t in word_tokenize(s, engine="newmm") if t]
    except Exception:
        toks = re.split(r"(\s+)", s)
    chunks: List[str] = []
    buf = ""
    for tk in toks:
        if buf and len(buf) + len(tk) > max_chars:
            chunks.append(buf.strip())
            buf = tk.lstrip()
        else:
            buf += tk
    if buf.strip():
        chunks.append(buf.strip())
    return chunks


def split_text_into_episodes(text: str, max_chars: int) -> List[str]:
    clean = _clean_text(text)
    if not clean:
        return []
    if max_chars <= 0 or len(clean) <= max_chars:
        return [clean]
    raw_paras = [p.strip() for p in re.split(r"\n+", clean) if p.strip()]
    paras: List[str] = []
    for p in raw_paras:
        if len(p) > max_chars:
            paras.extend(_thai_word_split_long(p, max_chars))
        else:
            paras.append(p)
    parts: List[str] = []
    buf: List[str] = []
    cur = 0
    for p in paras:
        if buf and cur + len(p) + 1 > max_chars:
            parts.append("\n".join(buf))
            buf = [p]
            cur = len(p)
        else:
            buf.append(p)
            cur += len(p) + 1
    if buf:
        parts.append("\n".join(buf))
    if len(parts) >= 2 and len(parts[0]) < int(max_chars * 0.25):
        parts[1] = parts[0] + "\n" + parts[1]
        parts.pop(0)
    if len(parts) >= 2 and len(parts[-1]) < int(max_chars * 0.25):
        parts[-2] = parts[-2] + "\n" + parts[-1]
        parts.pop()
    return parts


def split_text_for_tts(text: str, max_chars: int = 320) -> List[str]:
    paras = [p.strip() for p in re.split(r"\n+", _clean_text(text)) if p.strip()]
    segs: List[str] = []
    for p in paras:
        if len(p) <= max_chars:
            if segs and len(segs[-1]) + 1 + len(p) <= max_chars:
                segs[-1] = segs[-1] + " " + p
            else:
                segs.append(p)
            continue
        pieces = [x.strip() for x in re.split(r"(?<=[。！？.!?])\s+|\s{2,}", p) if x.strip()]
        if len(pieces) == 1:
            pieces = _thai_word_split_long(p, max_chars)
        buf = ""
        for pc in pieces:
            if len(pc) > max_chars:
                if buf.strip():
                    segs.append(buf.strip())
                    buf = ""
                segs.extend(_thai_word_split_long(pc, max_chars))
            elif buf and len(buf) + 1 + len(pc) > max_chars:
                segs.append(buf.strip())
                buf = pc
            else:
                buf = (buf + " " + pc).strip() if buf else pc
        if buf.strip():
            segs.append(buf.strip())
    return [s for s in segs if re.search(r"[\u0E00-\u0E7FA-Za-z0-9]", s)]


def _load_book_cursor() -> Dict[str, Any]:
    if BOOK_CURSOR_PATH.exists():
        try:
            d = json.loads(BOOK_CURSOR_PATH.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                d.setdefault("books", {})
                return d
        except Exception:
            pass
    return {"active_book": "", "books": {}}


def _save_book_cursor(data: Dict[str, Any]) -> None:
    BOOK_CURSOR_PATH.parent.mkdir(parents=True, exist_ok=True)
    BOOK_CURSOR_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


# -------------------- Visual Prompts (Zero LLM) --------------------

def _plan_visual_prompts_zero_llm(n_images: int, is_landscape: bool) -> List[str]:
    import shared_media_core as smc

    n_images = max(2, int(n_images))
    frame_tag = "wide 16:9 horizontal storybook illustration with generous headroom" if is_landscape else "vertical 9:16 portrait storybook illustration"
    style_prefix = "flat hand-drawn pastel wax crayon and colored pencil picture-book illustration on textured cream cotton sketchbook paper"
    style_suffix = (
        f"gentle smudged waxy pastel strokes and chalky grainy matte texture, authentic ancient Indian forest and Thai teakwood sandstone Buddhist monastery atmosphere, "
        f"warm honey-amber clay oil lamp glow contrasting soft muted dusty-indigo twilight shadows, gentle floating warm golden dust motes, "
        f"peaceful contemplative healing mood, delicate hand-colored charm, {frame_tag}, no text, no watermark, no letters"
    )
    chosen = list(FALLBACK_VISUAL_PROMPTS)
    random.shuffle(chosen)
    return [
        smc.compose_flux_prompt(chosen[i % len(chosen)], style_prefix=style_prefix, tail_parts=[style_suffix], max_len=910, strip_photo_terms=True)
        for i in range(n_images)
    ]


# -------------------- Long-Clip Audio Generation (Tripitaka Voice) --------------------

def _synthesize_audiobook_segments(
    segments: List[str],
    audio_dir: Path,
    cfg: Dict[str, Any],
    pure_engine: Any,
) -> Tuple[List[Path], List[float], Path, str]:
    global _TTS_FAIL_STREAK, _TTS_PAUSE_UNTIL
    audio_dir.mkdir(parents=True, exist_ok=True)
    keys = pure_engine._get_gemini_keys()
    voice_name = str(cfg.get("voice_name") or "Charon").strip()
    speed = float(cfg.get("voice_speed") or 0.95)
    tts_mode = str(cfg.get("tts_engine_mode") or "GEMINI_FIRST").upper()
    is_female = voice_name.lower() in ("aoede", "kore", "leda", "zephyr")
    edge_voice = "th-TH-AcharaNeural" if is_female else "th-TH-NiwatNeural"
    pct = int(round((speed - 1.0) * 100))
    edge_rate = f"{pct:+d}%"
    style_hint = (
        "Warm, serene Thai female audiobook narrator speaking calmly and clearly"
        if is_female else
        "Warm, calm, grounded Thai male Tripitaka documentary narrator speaking sincerely and steadily"
    )

    seg_wavs: List[Path] = []
    seg_durs: List[float] = []
    gemini_hits = 0
    edge_hits = 0

    for idx, raw_seg in enumerate(segments, start=1):
        tts_txt = pure_engine._normalize_dharma_tts_text(raw_seg)
        out_wav = audio_dir / f"s{idx:03d}.wav"
        raw_wav = audio_dir / f"_raw_{idx:03d}.wav"
        pad_tail = 1.25 if idx == len(segments) else 0.50

        use_gemini = (tts_mode != "EDGE_FAST") and bool(keys) and (time.time() >= _TTS_PAUSE_UNTIL)
        ok_gem = False
        if use_gemini:
            rot_keys = keys[(idx - 1) % len(keys):] + keys[:(idx - 1) % len(keys)]
            ok_gem = pure_engine._try_gemini_tts_chunk(tts_txt, voice_name, rot_keys, raw_wav, style_hint)
            with _TTS_COOLDOWN_LOCK:
                if ok_gem:
                    _TTS_FAIL_STREAK = 0
                else:
                    _TTS_FAIL_STREAK += 1
                    if _TTS_FAIL_STREAK >= 3:
                        _TTS_PAUSE_UNTIL = time.time() + 86400.0
                        print("🔒 [Audiobook TTS] Gemini TTS ชนโควต้า 3 ท่อนติด -> ล็อกใช้ Edge-TTS ยาวจนจบตอน (ไม่สลับเสียงเด้งไปมา)", flush=True)

        import shared_media_core as _smc

        if ok_gem and raw_wav.exists() and raw_wav.stat().st_size > 2000:
            gemini_hits += 1
            af = _smc.build_thai_tts_audio_filter(trim_silence=True, speed=speed, pad_tail=pad_tail)
            _smc.postprocess_tts_to_wav(raw_wav, out_wav, af_filter=af)
            raw_wav.unlink(missing_ok=True)
        else:
            edge_hits += 1
            edge_mp3 = audio_dir / f"_edge_{idx:03d}.mp3"
            subprocess.run(
                [sys.executable, "-m", "edge_tts", "--voice", edge_voice, f"--rate={edge_rate}", "--pitch=-2Hz", "--text", tts_txt, "--write-media", str(edge_mp3)],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90,
            )
            af_e = _smc.build_thai_tts_audio_filter(trim_silence=False, speed=1.0, pad_tail=pad_tail)
            _smc.postprocess_tts_to_wav(edge_mp3, out_wav, af_filter=af_e)
            edge_mp3.unlink(missing_ok=True)

        dur = pure_engine._probe_duration(out_wav)
        seg_wavs.append(out_wav)
        seg_durs.append(dur)
        if idx % 5 == 0 or idx == len(segments):
            print(f"🎙️ [TTS {idx}/{len(segments)}] สะสมความยาว {sum(seg_durs):.1f}s (Gemini={gemini_hits} | Edge={edge_hits})", flush=True)

    import shared_media_core as _smc

    master_wav = audio_dir / "episode_voice_master.wav"
    _smc.concat_wav_files(seg_wavs, master_wav, list_file=audio_dir / "_concat_voice.txt")
    if gemini_hits > 0 and edge_hits == 0:
        label = f"Gemini ({voice_name} {gemini_hits}/{len(segments)})"
    elif gemini_hits > 0:
        label = f"Gemini {gemini_hits} + Edge {edge_hits} ({voice_name}/{edge_voice})"
    else:
        label = f"Edge ({edge_voice} {edge_hits}/{len(segments)})"
    return seg_wavs, seg_durs, master_wav, label


# -------------------- Fast FFmpeg + Crisp Thai Subtitle Renderer --------------------

def _make_vignette_png(out_png: Path, width: int, height: int) -> Path:
    arr = np.zeros((height, width, 4), dtype=np.uint8)
    y = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
    top_a = np.clip((0.20 - y) / 0.20, 0.0, 1.0) * 85.0
    bot_a = np.clip((y - 0.58) / 0.42, 0.0, 1.0) * 185.0
    alpha = np.clip(np.maximum(top_a, bot_a), 0, 210).astype(np.uint8)
    arr[:, :, 0] = 8
    arr[:, :, 1] = 10
    arr[:, :, 2] = 18
    arr[:, :, 3] = np.repeat(alpha, width, axis=1)
    Image.fromarray(arr, mode="RGBA").save(out_png, format="PNG")
    return out_png


def _make_gradient_fallback_jpg(out_jpg: Path, width: int, height: int, seed: int = 1) -> Path:
    y = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
    x = np.linspace(-1.0, 1.0, width, dtype=np.float32)[None, :]
    glow = np.exp(-(x * x * 1.6 + (y - 0.36) ** 2 * 3.8))
    shift = (seed % 4) * 6.0
    r = np.clip(14 + 28 * (1 - y) + (115 + shift) * glow, 0, 255)
    g = np.clip(24 + 34 * (1 - y) + (78 + shift * 0.5) * glow, 0, 255)
    b = np.clip(44 + 42 * (1 - y) + 28 * glow, 0, 255)
    rgb = np.stack([r, g, b], axis=-1).astype(np.uint8)
    im = Image.fromarray(rgb, mode="RGB")
    dr = ImageDraw.Draw(im)
    rng = random.Random(seed + 77)
    for _ in range(36):
        cx = rng.randint(0, width)
        cy = rng.randint(0, height)
        rad = rng.randint(2, max(3, width // 180))
        dr.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=(252, 224, 150))
    im.save(out_jpg, format="JPEG", quality=88)
    return out_jpg


def _prep_2x_cover_jpg(src_jpg: Path, dst_jpg: Path, target_w: int, target_h: int) -> Path:
    import shared_media_core as _smc

    im = Image.open(src_jpg)
    _smc.fit_cover_image(im, target_w, target_h, head_safe_landscape=True, mode="RGB").save(dst_jpg, format="JPEG", quality=90)
    return dst_jpg


_EN_SPEAKER_PREFIX_RE = re.compile(
    r"^\s*(?:\*\*|\[|\()?\s*(?:(?:Speaker|Person|Host|Partner|Voice)\s+)?[AB]\s*(?:\*\*|\]|\))?\s*(?::|—|–|-\s+)\s*",
    flags=re.IGNORECASE,
)


def _strip_english_speaker_prefix(text: str) -> str:
    """Strip leading `A:`, `B:`, `Speaker A:`, `Speaker B:` labels without touching English article `A `."""
    s = str(text or "").strip()
    for _ in range(3):
        nxt = _EN_SPEAKER_PREFIX_RE.sub("", s, count=1).strip()
        if nxt == s:
            break
        s = nxt
    return s


def _is_english_text(text: str) -> bool:
    s = str(text or "")
    if re.search(r"[\u0e00-\u0e7f]", s):
        return False
    return bool(re.search(r"[A-Za-z]{2,}", s))


def _english_spoken_weight(text: str) -> float:
    clean = re.sub(r"\s+", " ", _strip_english_speaker_prefix(text)).strip()
    if not clean:
        return 3.0
    words = [w for w in clean.split(" ") if w]
    letters = len(re.findall(r"[A-Za-z0-9]", clean))
    punct_pauses = len(re.findall(r"[,.;:!?—–]", clean))
    return max(3.0, letters * 1.0 + len(words) * 1.4 + punct_pauses * 2.8)


def _split_english_sub_cues(text: str, max_cue_chars: int = 72) -> List[str]:
    """Split English subtitle text into cues strictly on whitespace word boundaries (never inside words)."""
    clean = re.sub(r"\s+", " ", _strip_english_speaker_prefix(text)).strip()
    if not clean:
        return []
    cap = max(20, int(max_cue_chars))
    if len(clean) <= cap:
        return [clean]

    words = [w for w in clean.split(" ") if w]
    cues: List[str] = []
    cur_words: List[str] = []
    cur_len = 0

    for w in words:
        add_len = len(w) if not cur_words else (cur_len + 1 + len(w))
        if cur_words and add_len > cap:
            cues.append(" ".join(cur_words))
            cur_words = [w]
            cur_len = len(w)
            continue
        cur_words.append(w)
        cur_len = add_len
        if cur_len >= int(cap * 0.62) and w.endswith((".", "?", "!", ";", ":", ",")):
            cues.append(" ".join(cur_words))
            cur_words = []
            cur_len = 0

    if cur_words:
        cues.append(" ".join(cur_words))

    # Rebalance tiny 1-2 word trailing orphan without breaking word boundaries or exceeding cap
    if len(cues) >= 2 and len(cues[-1]) < 14:
        prev_w = cues[-2].split(" ")
        tail_w = cues[-1].split(" ")
        while len(prev_w) > 2 and len(" ".join(tail_w)) < 16:
            cand_tail = [prev_w[-1]] + tail_w
            if len(" ".join(cand_tail)) > cap:
                break
            tail_w = cand_tail
            prev_w = prev_w[:-1]
        cues[-2] = " ".join(prev_w)
        cues[-1] = " ".join(tail_w)

    return [c for c in cues if c]


def _format_english_sub_two_lines(text: str, is_landscape: bool = True) -> str:
    """Wrap an English subtitle cue into 1-2 balanced lines strictly on whitespace word boundaries."""
    s = re.sub(r"\s+", " ", _strip_english_speaker_prefix(text)).strip()
    one_line_lim = 40 if is_landscape else 24
    if len(s) <= one_line_lim or " " not in s:
        return f'<span class="ln">{html_lib.escape(s)}</span>'

    mid = len(s) / 2.0
    best_sp: Optional[int] = None
    best_score = 1e9
    for m in re.finditer(r" ", s):
        sp = m.start()
        if sp < 4 or sp > len(s) - 4:
            continue
        punct_bonus = -3.5 if s[sp - 1] in ",.;:!?" else 0.0
        score = abs(sp - mid) + punct_bonus
        if score < best_score:
            best_score = score
            best_sp = sp

    if best_sp is None:
        return f'<span class="ln">{html_lib.escape(s)}</span>'
    l1 = s[:best_sp].strip()
    l2 = s[best_sp + 1 :].strip()
    if l1 and l2:
        return f'<span class="ln">{html_lib.escape(l1)}</span><span class="ln">{html_lib.escape(l2)}</span>'
    return f'<span class="ln">{html_lib.escape(s)}</span>'


def _split_sub_cues(text: str, max_cue_chars: int, pure_engine: Any) -> List[str]:
    if _is_english_text(text):
        return _split_english_sub_cues(text, max_cue_chars)
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if not clean:
        return []
    if len(clean) <= max_cue_chars:
        return [clean]
    n_parts = max(2, int(np.ceil(len(clean) / float(max_cue_chars))))
    parts = pure_engine._split_text_for_shots(clean, n_parts)
    out: List[str] = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if len(p) <= max_cue_chars + 12:
            out.append(p)
        else:
            out.extend(_thai_word_split_long(p, max_cue_chars))
    return out or [clean]


def _format_sub_two_lines(text: str, is_landscape: bool, pure_engine: Any) -> str:
    if _is_english_text(text):
        return _format_english_sub_two_lines(text, is_landscape)
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    one_line_lim = 38 if is_landscape else 22
    if len(s) <= one_line_lim:
        return f'<span class="ln">{html_lib.escape(s)}</span>'
    cut = pure_engine._best_split_point(s, len(s) // 2, max_left=max(one_line_lim + 6, int(len(s) * 0.58)))
    l1 = s[:cut].strip()
    l2 = s[cut:].strip()
    if l1 and l2:
        return f'<span class="ln">{html_lib.escape(l1)}</span><span class="ln">{html_lib.escape(l2)}</span>'
    return f'<span class="ln">{html_lib.escape(s)}</span>'


def _render_subtitle_pngs_chromium(
    cue_html_list: List[str],
    out_dir: Path,
    width: int,
    sub_h: int,
    is_landscape: bool,
) -> List[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    font_css = ""
    local_font = next((p for p in (
        REPO_ROOT / "_fonts" / "Kanit-Bold.ttf",
        Path.home() / ".local" / "share" / "fonts" / "Kanit-Bold.ttf",
    ) if p.exists() and p.stat().st_size > 20_000), REPO_ROOT / "_fonts" / "Kanit-Bold.ttf")
    if local_font.exists() and local_font.stat().st_size > 20_000:
        b64_f = base64.b64encode(local_font.read_bytes()).decode("ascii")
        font_css = f"@font-face {{ font-family: 'KanitLocal'; src: url(data:font/ttf;base64,{b64_f}) format('truetype'); font-weight: 700; }}"

    font_size = (40 if width >= 1800 else 30) if is_landscape else 44
    stroke_px = 6 if (is_landscape and width < 1800) else 7
    payload_path = out_dir / "_subs_payload.json"
    items = [{"file": str((out_dir / f"sub_{i:04d}.png").resolve()), "html": h} for i, h in enumerate(cue_html_list, start=1)]
    payload_path.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")

    node_script = out_dir / "_render_subs_node.mjs"
    js_tpl = """import fs from "node:fs";
import { chromium } from "playwright";

const items = JSON.parse(fs.readFileSync("__PAYLOAD__", "utf-8"));
const W = __W__;
const H = __H__;
const browser = await chromium.launch({
  headless: true,
  args: ["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage", "--font-render-hinting=none"]
});
try {
  const ctx = await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  const baseHtml = `<!doctype html><html lang="th"><head><meta charset="utf-8"/>
<style>
__FONT_CSS__
* { box-sizing: border-box; margin: 0; padding: 0; }
html, body { width: ${W}px; height: ${H}px; background: transparent; overflow: hidden; display: flex; align-items: flex-end; justify-content: center; }
.wrap { max-width: ${Math.floor(W * 0.88)}px; text-align: center; padding: 6px 18px 10px 18px; font-family: 'KanitLocal', 'Kanit', 'Noto Sans Thai', 'Garuda', sans-serif; font-size: __FS__px; font-weight: 700; line-height: 1.38; color: #fffdf7; paint-order: stroke fill; -webkit-text-stroke: __STROKE__px rgba(8,10,16,0.96); text-shadow: 0 3px 10px rgba(0,0,0,0.95), 0 6px 24px rgba(0,0,0,0.85); }
.ln { display: block; white-space: nowrap; }
</style></head><body><div class="wrap" id="box"></div></body></html>`;
  await page.setContent(baseHtml, { waitUntil: "domcontentloaded" });
  await page.evaluate(async () => { if (document.fonts && document.fonts.ready) await document.fonts.ready; });
  for (const it of items) {
    await page.evaluate((htmlStr) => {
      const box = document.getElementById("box");
      box.innerHTML = htmlStr;
      let fs = __FS__;
      box.style.fontSize = fs + "px";
      const maxW = Math.floor(window.innerWidth * 0.86);
      const lns = Array.from(box.querySelectorAll(".ln"));
      while (fs > 20 && lns.some(el => el.scrollWidth > maxW)) {
        fs -= 2;
        box.style.fontSize = fs + "px";
      }
    }, it.html);
    await page.screenshot({ path: it.file, omitBackground: true });
  }
} finally {
  await browser.close();
}
"""
    js_code = (
        js_tpl
        .replace("__PAYLOAD__", str(payload_path.resolve()).replace("\\", "\\\\"))
        .replace("__W__", str(width))
        .replace("__H__", str(sub_h))
        .replace("__FONT_CSS__", font_css)
        .replace("__FS__", str(font_size))
        .replace("__STROKE__", str(stroke_px))
    )
    node_script.write_text(js_code, encoding="utf-8")

    try:
        pr = subprocess.run(["node", str(node_script)], capture_output=True, text=True, timeout=300)
        if pr.returncode == 0:
            pngs = [Path(it["file"]) for it in items]
            if all(p.exists() and p.stat().st_size > 200 for p in pngs):
                print(f"📝 [Sub PNG OK] เรนเดอร์ซับไทยคมกริบครบ {len(pngs)} คิว", flush=True)
                return pngs
        print(f"⚠️ [Sub PNG Skip] Node Playwright ไม่พร้อม ({(pr.stderr or pr.stdout)[:160]}) -> เรนเดอร์คลิปไร้ซับแทน", flush=True)
    except Exception as ex:
        print(f"⚠️ [Sub PNG Skip] {str(ex)[:120]} -> เรนเดอร์คลิปไร้ซับแทน", flush=True)
    return []


def _align_segment_cues_to_wav(
    cues: List[str],
    seg_dur: float,
    pure_engine: Any,
    wav_path: Optional[Path] = None,
) -> List[Tuple[float, float]]:
    """Align subtitle cues to the actual spoken window & RMS silence valleys of a segment WAV."""
    if not cues:
        return []
    seg_dur = max(0.2, float(seg_dur))
    weights = [
        max(1.0, float(_english_spoken_weight(c) if _is_english_text(c) else pure_engine._thai_spoken_weight(c)))
        for c in cues
    ]
    tot_w = sum(weights) or 1.0

    speak_s = 0.0
    speak_e = seg_dur
    rms_smooth = None
    hop_sec = 0.02

    if wav_path is not None and Path(wav_path).exists():
        try:
            import wave as _wave

            with _wave.open(str(wav_path), "rb") as wf:
                sr = wf.getframerate() or 44100
                sw = wf.getsampwidth()
                ch = wf.getnchannels() or 1
                raw = wf.readframes(wf.getnframes())
            if sw == 2 and raw:
                y = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                if ch > 1:
                    y = y.reshape(-1, ch).mean(axis=1)
                hop = max(1, int(round(sr * hop_sec)))
                nf = len(y) // hop
                if nf >= 8:
                    blk = y[: nf * hop].reshape(nf, hop)
                    raw_rms = np.sqrt(np.mean(blk * blk, axis=1) + 1e-12)
                    if nf >= 5:
                        rms_smooth = np.convolve(raw_rms, np.ones(5, dtype=np.float32) / 5.0, mode="same")
                    else:
                        rms_smooth = raw_rms
                    peak = float(np.percentile(raw_rms, 95)) or 0.05
                    thr = max(0.004, peak * 0.06)
                    act_idx = np.where(raw_rms > thr)[0]
                    if len(act_idx) >= 3:
                        cand_s = max(0.0, float(act_idx[0]) * hop_sec - 0.03)
                        cand_e = min(seg_dur, float(act_idx[-1] + 1) * hop_sec + 0.14)
                        if (cand_e - cand_s) >= 0.35:
                            speak_s, speak_e = cand_s, cand_e
        except Exception:
            rms_smooth = None

    if len(cues) == 1:
        return [(round(speak_s, 3), round(speak_e, 3))]

    active_span = max(0.35, speak_e - speak_s)
    min_cue = min(0.55, active_span / float(len(cues) * 1.8))

    # Build cumulative active-speech curve so paragraph pauses in the WAV don't skew cue proportions
    cum_act = None
    act_lo_f = 0
    med_active = 0.02
    if rms_smooth is not None and len(rms_smooth) >= 12:
        act_lo_f = max(0, min(len(rms_smooth) - 2, int(round(speak_s / hop_sec))))
        act_hi_f = max(act_lo_f + 2, min(len(rms_smooth), int(round(speak_e / hop_sec))))
        sub_rms = rms_smooth[act_lo_f:act_hi_f]
        pos_rms = sub_rms[sub_rms > 0.004]
        if len(pos_rms) >= 3:
            med_active = max(0.006, float(np.median(pos_rms)))
        # Active frames advance speech clock at 1.0; silence pauses advance at 0.08 so cues wait across pauses
        speech_rate = np.where(sub_rms > med_active * 0.22, 1.0, 0.08).astype(np.float64)
        cum_act = np.cumsum(speech_rate)
        if cum_act[-1] <= 0:
            cum_act = None

    internal_cuts: List[float] = []
    prev_cut = speak_s
    acc_w = 0.0
    for ci, w in enumerate(weights[:-1]):
        acc_w += w
        frac = acc_w / tot_w
        if cum_act is not None:
            target_act = frac * float(cum_act[-1])
            rel_f = int(np.searchsorted(cum_act, target_act))
            raw_t = (act_lo_f + rel_f) * hop_sec
        else:
            raw_t = speak_s + active_span * frac

        rem_cues = len(cues) - 1 - ci
        lo_t = prev_cut + min_cue
        hi_t = max(lo_t, speak_e - min_cue * rem_cues)
        best_t = max(lo_t, min(hi_t, raw_t))

        if rms_smooth is not None and len(rms_smooth) > 15:
            win_lo_t = max(lo_t, raw_t - 1.15)
            win_hi_t = min(hi_t, raw_t + 1.15)
            lo_f = max(0, int(round(win_lo_t / hop_sec)))
            hi_f = min(len(rms_smooth) - 1, int(round(win_hi_t / hop_sec)))
            if hi_f > lo_f:
                win = rms_smooth[lo_f : hi_f + 1]
                # Score each candidate frame: prefer deep RMS valleys close to raw_t
                idxs = np.arange(lo_f, hi_f + 1)
                dist_pen = np.abs(idxs * hop_sec - raw_t) / 1.15
                scores = (win / max(0.006, med_active)) + 0.35 * dist_pen
                best_rel = int(np.argmin(scores))
                if float(win[best_rel]) < med_active * 0.60:
                    best_t = float((lo_f + best_rel) * hop_sec)

        best_t = max(lo_t, min(hi_t, best_t))
        internal_cuts.append(best_t)
        prev_cut = best_t

    bounds = [speak_s] + internal_cuts + [speak_e]
    return [(round(a, 3), round(b, 3)) for a, b in zip(bounds[:-1], bounds[1:])]


def _render_long_video_ffmpeg(
    seg_texts: List[str],
    seg_durs: List[float],
    shot_jpgs: List[Path],
    master_wav: Path,
    final_mp4: Path,
    cfg: Dict[str, Any],
    pure_engine: Any,
    work_dir: Path,
    seg_wavs: Optional[List[Path]] = None,
    branding: Optional[Dict[str, Optional[Path]]] = None,
) -> Path:
    width, height = _parse_resolution(cfg)
    fps = int(cfg.get("fps") or 15)
    is_land = width >= height
    dar = "16/9" if is_land else "9/16"
    sub_h = (220 if height >= 1000 else 160) if is_land else 260
    sub_y = height - sub_h - ((54 if height >= 1000 else 34) if is_land else 440)
    max_cue_chars = int(cfg["sub_max_chars_16_9"] if is_land else cfg["sub_max_chars_9_16"])
    total_dur = sum(seg_durs)

    brand_info = branding if branding is not None else resolve_branding_assets(
        cfg.get("branding_dir", "assets/branding"),
        work_dir=work_dir,
        width=width,
        height=height,
    )
    intro_jpg = brand_info.get("prepared_intro_jpg")
    logo_png = brand_info.get("prepared_logo_png")
    if intro_jpg is not None and intro_jpg.exists():
        shot_jpgs = [intro_jpg] + [p for p in shot_jpgs if p.resolve() != intro_jpg.resolve()]

    vignette_png = _make_vignette_png(work_dir / "_vignette.png", width, height)

    cue_plan: List[List[Tuple[float, float, int]]] = []
    cue_html_all: List[str] = []
    if cfg.get("subtitles_enabled", True):
        for s_idx, (txt, dur) in enumerate(zip(seg_texts, seg_durs)):
            cues = _split_sub_cues(txt, max_cue_chars, pure_engine)
            wav_p = seg_wavs[s_idx] if (seg_wavs and s_idx < len(seg_wavs)) else None
            spans = _align_segment_cues_to_wav(cues, dur, pure_engine, wav_path=wav_p)
            seg_cues: List[Tuple[float, float, int]] = []
            for c_txt, (st_c, en_c) in zip(cues, spans):
                cue_html_all.append(_format_sub_two_lines(c_txt, is_land, pure_engine))
                seg_cues.append((st_c, en_c, len(cue_html_all) - 1))
            cue_plan.append(seg_cues)
    sub_pngs = _render_subtitle_pngs_chromium(cue_html_all, work_dir / "_subs", width, sub_h, is_land) if cue_html_all else []

    n_shots = max(1, len(shot_jpgs))
    slot_dur = total_dur / float(n_shots)
    render_items: List[Tuple[float, int, List[Tuple[float, float, int]]]] = []
    cum_seg = 0.0
    for idx, dur in enumerate(seg_durs):
        s_cues = cue_plan[idx] if idx < len(cue_plan) else []
        seg_end = cum_seg + dur
        # ตัดแบ่งช่วงภาพย่อยตามวินาทีจริง (total_dur / len(shot_jpgs)) เพื่อไม่ให้ภาพที่เจนมาโดนข้ามเมื่อคลิปยาวเกินช่วง TTS
        cuts = [cum_seg]
        first_slot = int(cum_seg / slot_dur) if slot_dur > 0 else 0
        last_slot = int(max(0.0, seg_end - 1e-6) / slot_dur) if slot_dur > 0 else 0
        for sl in range(first_slot + 1, min(n_shots, last_slot + 1)):
            bt = sl * slot_dur
            if bt > cum_seg + 0.01 and bt < seg_end - 0.01:
                cuts.append(bt)
        cuts.append(seg_end)

        if len(cuts) > 2:
            merged_cuts = [cuts[0]]
            for c in cuts[1:-1]:
                if (c - merged_cuts[-1]) >= 1.2:
                    merged_cuts.append(c)
            if (cuts[-1] - merged_cuts[-1]) < 1.2 and len(merged_cuts) > 1:
                merged_cuts.pop()
            merged_cuts.append(cuts[-1])
            cuts = merged_cuts

        for a_abs, b_abs in zip(cuts[:-1], cuts[1:]):
            sub_dur = b_abs - a_abs
            a_rel = a_abs - cum_seg
            b_rel = b_abs - cum_seg
            mid_t = (a_abs + b_abs) * 0.5
            img_idx = min(n_shots - 1, int(mid_t / max(1e-6, slot_dur))) if shot_jpgs else 0
            sub_cues: List[Tuple[float, float, int]] = []
            for st_r, en_r, g_i in s_cues:
                if en_r > a_rel + 0.005 and st_r < b_rel - 0.005:
                    sub_cues.append((max(0.0, st_r - a_rel), min(sub_dur, en_r - a_rel), g_i))
            render_items.append((sub_dur, img_idx, sub_cues))
        cum_seg = seg_end

    motions = ("zoom_in", "pan_left", "zoom_out", "pan_right")
    prep_cache: Dict[Path, Path] = {}
    seg_mp4s: List[Path] = []
    shown_imgs = set()
    cum_t = 0.0
    rendered_frames = 0
    for r_idx, (dur, img_idx, s_cues) in enumerate(render_items):
        src_img = shot_jpgs[img_idx]
        shown_imgs.add(img_idx)
        if src_img not in prep_cache:
            prep_cache[src_img] = _prep_2x_cover_jpg(src_img, work_dir / f"_prep_{len(prep_cache):03d}.jpg", width * 2, height * 2)
        prep_img = prep_cache[src_img]

        # Zero-drift cumulative frame accumulator: keeps video locked within ±0.5 frame of master WAV across 100+ clips
        video_start_t = rendered_frames / float(fps)
        frame_err = video_start_t - cum_t
        target_end_t = cum_t + dur
        target_end_fr = max(rendered_frames + 2, int(round(target_end_t * fps)))
        n_fr = target_end_fr - rendered_frames
        exact_dur = n_fr / float(fps)

        mo = motions[img_idx % 4]
        if mo == "zoom_in":
            zp = f"zoompan=z='1.0+0.10*on/{n_fr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={n_fr}:s={width}x{height}:fps={fps}"
        elif mo == "zoom_out":
            zp = f"zoompan=z='1.10-0.10*on/{n_fr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={n_fr}:s={width}x{height}:fps={fps}"
        elif mo == "pan_left":
            zp = f"zoompan=z='1.08':x='(iw-iw/zoom)*(1-on/{n_fr})':y='ih/2-(ih/zoom/2)':d={n_fr}:s={width}x{height}:fps={fps}"
        else:
            zp = f"zoompan=z='1.08':x='(iw-iw/zoom)*(on/{n_fr})':y='ih/2-(ih/zoom/2)':d={n_fr}:s={width}x{height}:fps={fps}"

        fade_tail = ""
        if r_idx == 0:
            fade_tail = ",fade=t=in:st=0:d=0.6"
        if r_idx == len(render_items) - 1:
            fo_st = max(0.2, exact_dur - 1.0)
            fade_tail += f",fade=t=out:st={fo_st:.2f}:d=1.0"

        inputs = ["-i", str(prep_img), "-i", str(vignette_png)]
        fc_parts = [f"[0:v]{zp}{fade_tail}[vb]", "[vb][1:v]overlay=0:0[vv]"]
        last_lbl = "vv"
        next_in_idx = 2
        if logo_png is not None and logo_png.exists():
            pad_x = 28 if is_land else 32
            pad_y = 24 if is_land else 56
            inputs.extend(["-i", str(logo_png)])
            fc_parts.append(f"[{last_lbl}][{next_in_idx}:v]overlay=W-w-{pad_x}:{pad_y}:format=auto[vlogo]")
            last_lbl = "vlogo"
            next_in_idx += 1
        if sub_pngs and s_cues:
            for ci, (st_r, en_r, g_i) in enumerate(s_cues):
                adj_st = max(0.0, min(exact_dur, st_r - frame_err))
                adj_en = max(adj_st + 0.04, min(exact_dur, en_r - frame_err))
                inputs.extend(["-i", str(sub_pngs[g_i])])
                in_idx = next_in_idx + ci
                nxt_lbl = f"vs{ci}"
                fc_parts.append(f"[{last_lbl}][{in_idx}:v]overlay=0:{sub_y}:enable='between(t,{adj_st:.3f},{adj_en:.3f})'[{nxt_lbl}]")
                last_lbl = nxt_lbl
        fc_parts.append(f"[{last_lbl}]format=yuv420p,setsar=1,setdar={dar}[vout]")

        seg_mp4 = work_dir / f"_seg_{r_idx:03d}.mp4"
        cmd = [
            "ffmpeg", "-y", "-v", "error",
            *inputs,
            "-filter_complex", ";".join(fc_parts),
            "-map", "[vout]",
            "-frames:v", str(n_fr),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
            "-pix_fmt", "yuv420p", "-r", str(fps), "-an",
            str(seg_mp4),
        ]
        subprocess.run(cmd, check=True)
        if not seg_mp4.exists() or seg_mp4.stat().st_size < 1000:
            raise RuntimeError(f"เรนเดอร์ท่อน {r_idx + 1} ไม่สำเร็จ: {seg_mp4}")
        seg_mp4s.append(seg_mp4)
        rendered_frames = target_end_fr
        cum_t = target_end_t
        if (r_idx + 1) % 5 == 0 or r_idx == len(render_items) - 1:
            print(f"🎞️ [FFmpeg Clip {r_idx + 1}/{len(render_items)}] ใช้ภาพ {len(shown_imgs)}/{n_shots} ({cum_t:.1f}/{total_dur:.1f}s)", flush=True)

    list_txt = work_dir / "_concat_segs.txt"
    list_txt.write_text("\n".join(f"file '{p.resolve()}'" for p in seg_mp4s), encoding="utf-8")
    raw_mp4 = work_dir / "video_raw.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(list_txt), "-c", "copy", str(raw_mp4)],
        check=True,
    )
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-i", str(raw_mp4), "-i", str(master_wav),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
            "-shortest", "-movflags", "+faststart",
            str(final_mp4),
        ],
        check=True,
    )
    for sp in seg_mp4s:
        sp.unlink(missing_ok=True)
    raw_mp4.unlink(missing_ok=True)

    assert final_mp4.exists() and final_mp4.stat().st_size > 100_000, f"ไฟล์ MP4 ผิดปกติ: {final_mp4}"
    return final_mp4


def _normalize_external_audio_urls(url: str) -> List[str]:
    """Expand Google Drive share links into direct download candidates while passing direct URLs through."""
    raw = str(url or "").strip()
    if not raw:
        return []
    m_file = re.search(r"drive\.google\.com/file/d/([A-Za-z0-9_-]+)", raw)
    m_id = re.search(r"drive(?:\.usercontent)?\.google\.com/.*?[?&]id=([A-Za-z0-9_-]+)", raw)
    gid = m_file.group(1) if m_file else (m_id.group(1) if m_id else "")
    if gid:
        return [
            f"https://drive.usercontent.google.com/download?id={gid}&export=download&confirm=t",
            f"https://drive.google.com/uc?export=download&id={gid}&confirm=t",
        ]
    return [raw]


def _load_external_master_audio(
    external_url: str,
    external_path: str,
    segments: List[str],
    audio_dir: Path,
    pure_engine: Any,
) -> Tuple[List[Path], List[float], Path, str]:
    """Load/download external master audio (e.g. VoxCPM2 Colab output) and slice aligned segment WAVs."""
    import shutil as _shutil
    import wave as _wave
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    import shared_media_core as _smc

    ts_bkk = _dt.now(_tz(_td(hours=7))).strftime("%Y-%m-%d %H:%M:%S+07:00")
    audio_dir.mkdir(parents=True, exist_ok=True)
    voice_master_wav = audio_dir / "episode_voice_master.wav"
    raw_src: Optional[Path] = None
    src_label = ""

    ext_p_str = str(external_path or "").strip()
    ext_u_str = str(external_url or "").strip()

    if ext_p_str:
        cand = Path(ext_p_str).expanduser()
        if not cand.is_absolute():
            cand = (REPO_ROOT / cand).resolve()
        if not cand.exists() or cand.stat().st_size < 2000:
            raise FileNotFoundError(f"ไม่พบไฟล์เสียงภายนอก EXTERNAL_AUDIO_PATH: {cand}")
        raw_src = cand
        src_label = cand.name
        print(f"[{ts_bkk}] 🎧 [External Audio] โหลดไฟล์เสียงภายนอกในเครื่อง: {cand}", flush=True)
    elif ext_u_str:
        dl_tmp = audio_dir / "_external_raw_audio"
        last_err = "unknown"
        for cand_url in _normalize_external_audio_urls(ext_u_str):
            try:
                print(f"[{ts_bkk}] 🌐 [External Audio] กำลังดาวน์โหลดเสียงภายนอก...", flush=True)
                with requests.get(cand_url, stream=True, timeout=180, allow_redirects=True) as resp:
                    if resp.status_code != 200:
                        last_err = f"HTTP {resp.status_code}"
                        continue
                    ctype = str(resp.headers.get("content-type") or "").lower()
                    if "text/html" in ctype:
                        last_err = "URL returned HTML page instead of audio (check Drive sharing = Anyone with link)"
                        continue
                    with open(dl_tmp, "wb") as out_f:
                        for chunk in resp.iter_content(chunk_size=65536):
                            if chunk:
                                out_f.write(chunk)
                if dl_tmp.exists() and dl_tmp.stat().st_size > 2000:
                    head = dl_tmp.read_bytes()[:64].lstrip().lower()
                    if head.startswith((b"<!doctype", b"<html")):
                        last_err = "Downloaded HTML error/confirm page instead of audio"
                        dl_tmp.unlink(missing_ok=True)
                        continue
                    raw_src = dl_tmp
                    src_label = "URL"
                    break
                last_err = "Downloaded file too small"
            except Exception as ex:
                last_err = f"{type(ex).__name__}: {str(ex)[:120]}"
        if raw_src is None:
            raise RuntimeError(f"ดาวน์โหลด EXTERNAL_AUDIO_URL ไม่สำเร็จ ({last_err})")
    else:
        raise ValueError("ต้องระบุ EXTERNAL_AUDIO_URL หรือ EXTERNAL_AUDIO_PATH")

    # Convert to uniform 44.1kHz mono 16-bit PCM WAV (fast direct copy if already exact format)
    already_uniform = False
    try:
        with _wave.open(str(raw_src), "rb") as wf:
            if wf.getnchannels() == 1 and wf.getsampwidth() == 2 and wf.getframerate() == 44100 and wf.getnframes() > 0:
                already_uniform = True
    except Exception:
        already_uniform = False

    if already_uniform:
        if raw_src.resolve() != voice_master_wav.resolve():
            _shutil.copyfile(raw_src, voice_master_wav)
    else:
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-i", str(raw_src),
                "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le",
                str(voice_master_wav),
            ],
            check=True,
        )
    if ext_u_str and raw_src == (audio_dir / "_external_raw_audio"):
        raw_src.unlink(missing_ok=True)

    # Read exact PCM WAV properties for zero-drift slicing
    with _wave.open(str(voice_master_wav), "rb") as wf:
        sr = wf.getframerate() or 44100
        n_frames = wf.getnframes()
        sw = wf.getsampwidth()
        ch = wf.getnchannels() or 1
        pcm_bytes = wf.readframes(n_frames)
    total_dur = n_frames / float(sr) if n_frames > 0 else _smc.probe_media_duration(voice_master_wav, default=0.0, min_dur=0.5)
    if total_dur < 0.5:
        raise RuntimeError(f"ไฟล์เสียงภายนอกสั้นผิดปกติ ({total_dur:.2f}s): {voice_master_wav}")

    n_segs = max(1, len(segments))
    spans = _align_segment_cues_to_wav(segments or [""], total_dur, pure_engine, wav_path=voice_master_wav)
    bounds: List[float] = [0.0]
    for i in range(n_segs - 1):
        if i + 1 < len(spans):
            mid = (spans[i][1] + spans[i + 1][0]) * 0.5
        else:
            mid = total_dur * ((i + 1) / float(n_segs))
        mid = max(bounds[-1] + 0.05, min(total_dur - 0.05 * (n_segs - 1 - i), mid))
        bounds.append(mid)
    bounds.append(total_dur)

    frame_bytes = sw * ch
    seg_wavs: List[Path] = []
    seg_durs: List[float] = []
    for idx in range(n_segs):
        t0, t1 = bounds[idx], bounds[idx + 1]
        f0 = max(0, min(n_frames, int(round(t0 * sr))))
        f1 = max(f0 + 1, min(n_frames, int(round(t1 * sr)))) if idx < n_segs - 1 else n_frames
        seg_p = audio_dir / f"ext_seg_{idx + 1:03d}.wav"
        with _wave.open(str(seg_p), "wb") as wf_out:
            wf_out.setnchannels(ch)
            wf_out.setsampwidth(sw)
            wf_out.setframerate(sr)
            wf_out.writeframes(pcm_bytes[f0 * frame_bytes : f1 * frame_bytes])
        seg_wavs.append(seg_p)
        seg_durs.append(round((f1 - f0) / float(sr), 4))

    print(
        f"[{ts_bkk}] ✅ [External Audio Ready] {voice_master_wav.name} | {total_dur:.2f}s ({total_dur / 60.0:.2f} min) "
        f"| จับขอบซับ {len(seg_wavs)} ท่อนสำเร็จ (ข้าม TTS ในระบบ)",
        flush=True,
    )
    return seg_wavs, seg_durs, voice_master_wav, f"External Master Audio ({src_label})"


# -------------------- Grounded SuttaCentral Storytelling --------------------

def _build_grounded_sutta_storytelling(
    raw_sutta_text: str,
    uid: str,
    thai_title: str,
    pali_title: str,
    custom_prompt: str,
    pure_engine: Any,
) -> Tuple[str, bool]:
    """Transform exact SuttaCentral text into natural spoken Thai storytelling strictly grounded in source text.

    Returns `(narration_text, ok_grounded)`. Falls back safely to `raw_sutta_text` (`ok_grounded=False`) if Gemini fails.
    """
    from gemini_client import generate_content_with_rotation

    src_text = str(raw_sutta_text or "").strip()
    if not src_text:
        return src_text, False

    keys = list(pure_engine._get_gemini_keys() or [])
    if not keys:
        print(f"⚠️ [Grounded Storytelling] ไม่พบ GEMINI_API_KEYS -> ใช้ต้นฉบับตรง {uid.upper()} แทน", flush=True)
        return src_text, False

    extra_block = f"คำสั่งเสริมจากผู้ใช้: {custom_prompt.strip()}\n" if str(custom_prompt or "").strip() else ""
    pali_label = f" ({pali_title})" if str(pali_title or "").strip() else ""
    prompt = (
        "คุณคือนักเล่าเรื่องธรรมะและสารคดีพระไตรปิฎกผู้เชี่ยวชาญ ที่ย่อยความลึกซึ้งจากพระไตรปิฎกฉบับหลวง SuttaCentral "
        "ให้คนยุคปัจจุบันฟังแล้วเข้าใจง่าย อบอุ่น สงบ ลุ่มลึก โดยยึดข้อเท็จจริงจากต้นฉบับพระสูตรด้านล่าง 100% "
        "ห้ามแต่งเติมเหตุการณ์ ตัวละคร หรือพุทธพจน์ที่ไม่มีอยู่ในต้นฉบับเด็ดขาด!\n\n"
        f"พระสูตรต้นฉบับ: {str(uid or '').upper()} — {thai_title}{pali_label}\n"
        f"{extra_block}\n"
        "โครงสร้างการเล่าเรื่อง 3 ช่วงต่อเนื่องเป็นบทพูดธรรมชาติ:\n"
        "1. ปูฉากประวัติศาสตร์และบริบทตามต้นฉบับพระสูตรให้เห็นภาพชัดเจน (ใคร อยู่ที่ไหน เกิดเหตุการณ์อะไรขึ้น)\n"
        "2. ถ่ายทอดเหตุการณ์และคำสอนหลักในพระสูตรเป็นภาษาพูดไทยร่วมสมัยที่ลื่นไหล เป็นธรรมชาติ เข้าใจได้ทันทีในการฟังรอบเดียว "
        "พร้อมอธิบายศัพท์บาลีหรือสำนวนพระไตรปิฎกที่ยากให้ชัดเจนในประโยคเดียวกัน "
        "(ห้ามใช้สำนวนแปลแข็งๆ เช่น 'ทรงชี้ถึง', 'ชี้ถึง', 'รับรู้ถึง', 'โดยความเป็นสิ่งนั้น', 'เหมาเอาว่า')\n"
        "3. เชื่อมโยงแก่นธรรมสำคัญของพระสูตรนี้เข้ากับชีวิตประจำวันของคนยุคปัจจุบันอย่างสงบ เรียบง่าย และนำไปสังเกตใจตัวเองได้จริง\n\n"
        "กฎเข้มงวดของรูปแบบผลลัพธ์:\n"
        "- ตอบกลับเป็นบทพูดภาษาไทยล้วนสำหรับใช้อ่านออกเสียงเท่านั้น (แบ่งเป็นย่อหน้าสวยงาม เว้นวรรคตามจังหวะหายใจจริง)\n"
        "- ห้ามใส่ Markdown (#, **, *, -), ห้ามใส่หัวข้อเป็นข้อย่อย, ห้ามใส่ JSON, ห้ามใส่คำสั่งกำกับเสียงหรือฉาก\n"
        "- ห้ามใส่คำคลิกเบตหรือคำชวนกดติดตาม/คอมเมนต์\n"
        "- ห้ามใส่เครื่องหมาย ? หรือ ! ซ้อนกัน\n\n"
        f"=== เนื้อความต้นฉบับจาก SuttaCentral ({str(uid or '').upper()}) ===\n"
        f"{src_text[:14000]}\n"
        "=== จบเนื้อความต้นฉบับ ===\n"
    )

    def _clean_spoken_thai(raw_out: str) -> str:
        txt = str(raw_out or "").strip()
        txt = re.sub(r"^```[a-zA-Z0-9_-]*\s*|\s*```$", "", txt, flags=re.IGNORECASE).strip()
        lines: List[str] = []
        for ln in txt.splitlines():
            s = ln.strip()
            if not s:
                lines.append("")
                continue
            s = re.sub(r"^#{1,6}\s*", "", s)
            s = re.sub(r"^\s*(?:[-*•]+|\d+[.)])\s+", "", s)
            s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
            s = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"\1", s)
            s = s.replace("`", "")
            lines.append(s.strip())
        cleaned = "\n".join(lines)
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
        bad_fixes = {
            "พระองค์ทรงชี้ถึง": "พระองค์ตรัสถึง",
            "ทรงชี้ถึง": "พระองค์ตรัสถึง",
            "เหมาเอาว่า": "ยึดถือเอาว่า",
            "รับรู้ถึง": "รับรู้",
            "โดยความเป็นสิ่งนั้น": "ตามลักษณะที่ปรากฏอยู่ตรงหน้า",
        }
        for bw, gw in bad_fixes.items():
            cleaned = cleaned.replace(bw, gw)
        cleaned = re.sub(r"[?!]{2,}", "", cleaned).strip()
        return cleaned

    def _validate_story(raw_t: str) -> Tuple[bool, Any, str]:
        cleaned = _clean_spoken_thai(raw_t)
        thai_chars = len(re.findall(r"[\u0e00-\u0e7f]", cleaned))
        if thai_chars >= 200:
            return True, cleaned, ""
        return False, None, f"thai_too_short:{thai_chars}"

    from gemini_client import TIER_STORY_SCRIPT, generate_content_with_rotation

    _, meta = generate_content_with_rotation(
        prompt,
        models=TIER_STORY_SCRIPT,
        keys=keys,
        temperature=0.55,
        max_output_tokens=4096,
        timeout=55,
        max_keys_per_model=4,
        max_transient_per_model=2,
        quota_sleep_sec=1.0,
        transient_sleep_sec=1.5,
        validator=_validate_story,
    )
    if meta.get("ok") and isinstance(meta.get("value"), str):
        story_txt = meta["value"]
        used_mdl = str(meta.get("model") or "gemini")
        print(
            f"[{_bkk_ts()}] ✨ [Grounded Storytelling] {str(uid or '').upper()} สำเร็จด้วย {used_mdl} "
            f"({len(story_txt):,} ตัวอักษร จากต้นฉบับ {len(src_text):,} ตัวอักษร)",
            flush=True,
        )
        return story_txt, True

    print(
        f"[{_bkk_ts()}] ⚠️ [Grounded Storytelling] Gemini ไม่สำเร็จ ({meta.get('error', 'unknown')}) "
        f"-> ใช้ต้นฉบับตรง SuttaCentral ({str(uid or '').upper()}) แทน (VERBATIM_FALLBACK)",
        flush=True,
    )
    return src_text, False


# -------------------- Long-Form History & English Dialogue A/B Channels --------------------

HISTORY_STYLE_PREFIX = (
    "warm painterly oil pastel and historical oil painting illustration on textured canvas, "
    "soft wax crayon grain, visible expressive brushstrokes, dramatic historical atmosphere"
)

HISTORY_FALLBACK_VISUAL_PROMPTS = [
    "panoramic historical harbor at golden sunset with wooden tall sailing ships anchored beside stone quay and warm lantern reflections on calm water",
    "grand antique library hall illuminated by diagonal sunbeams over wooden reading tables, rolled parchment scrolls, and carved stone arches",
    "ancient Silk Road caravan route winding across golden desert dunes and distant misty mountain ridges at twilight",
    "tranquil riverside historical capital at dawn with traditional timber pavilions, brick city walls, and gentle morning mist over wide river",
    "antique brass compass, astrolabe, and hand-drawn nautical chart resting on a weathered oak desk beside warm candlelight",
    "majestic historical stone fortress and city gate under dramatic amber and slate-blue evening clouds, wide scenic vista",
    "ancient cobbled courtyard and arched colonnade bathed in warm late-afternoon sunlight with long peaceful shadows",
    "panoramic view of terraced green valleys and ancient stone aqueduct spanning a misty river gorge at sunrise",
    "traditional wooden junk and galleon sailing across calm deep-blue ocean swells beneath glowing golden-hour clouds",
    "quiet historical scholar study overlooking an ancient walled city skyline at dusk, warm oil lamp glow",
    "monumental carved sandstone ruins surrounded by misty forest canopy and golden morning light beams",
    "historic stone bridge crossing a tranquil river lined with old brick buildings and warm twilight reflections",
]


def _topic_item_title(item: Any) -> str:
    if isinstance(item, dict):
        return str(item.get("title") or item.get("topic") or "").strip()
    return str(item or "").strip()


def _replenish_channel_topics(
    source_mode: str,
    existing_topics: List[Any],
    pure_engine: Any,
    count: int = 10,
) -> List[Dict[str, Any]]:
    """Generate `count` fresh, non-duplicate topics via TIER_STORY_SCRIPT when cursor queue is exhausted.

    Fails fast with RuntimeError if Gemini keys are unavailable or generation fails (never loops old topics).
    """
    from gemini_client import TIER_STORY_SCRIPT, generate_content_with_rotation, parse_json_lenient

    keys = list(pure_engine._get_gemini_keys() or [])
    if not keys:
        raise RuntimeError(
            f"[Cursor Exhausted] คิวหัวข้อ {source_mode} หมดแล้ว และไม่พบ GEMINI_API_KEYS สำหรับเติมหัวข้อใหม่ (Fail-Fast)"
        )

    existing_titles = [_topic_item_title(t) for t in (existing_topics or []) if _topic_item_title(t)]
    seen_norm = {re.sub(r"\s+", " ", t).strip().lower() for t in existing_titles}
    avoid_block = "\n".join(f"- {t}" for t in existing_titles[-45:]) or "- (none)"
    mode_u = str(source_mode or "").upper()

    if mode_u == "DUAL_EN_AB":
        prompt = (
            f"Generate {int(count)} fresh, practical, everyday English conversation topics for a 10-15 minute two-speaker (A & B) YouTube listening channel.\n"
            f"Distribute CEFR levels across A2, B1, and B2.\n"
            f"CRITICAL: Every topic MUST be completely distinct from these existing titles:\n{avoid_block}\n\n"
            f"Return ONLY a JSON array of {int(count)} objects with exact keys:\n"
            f'[{{"title": "...", "cefr_level": "A2|B1|B2", "scenario": "1-sentence everyday scenario"}}]'
        )
    else:
        prompt = (
            f"คิดหัวข้อสารคดีประวัติศาสตร์โลกและประวัติศาสตร์ไทยเชิงลึก สำหรับคลิปยาว 10-15 นาทีบน YouTube จำนวน {int(count)} หัวข้อใหม่\n"
            f"เน้นเหตุการณ์จริงที่มีจุดเปลี่ยนน่าติดตาม มีหลักฐานทางประวัติศาสตร์ชัดเจน และห้ามซ้ำกับหัวข้อเดิมต่อไปนี้เด็ดขาด:\n{avoid_block}\n\n"
            f"ตอบกลับเป็น JSON Array ของ {int(count)} ออบเจ็กต์เท่านั้น ตามโครงสร้าง:\n"
            f'[{{"title": "ชื่อตอนภาษาไทยที่น่าสนใจแต่ไม่คลิกเบต", "era": "ยุคสมัย/ปี", "focus": "ประเด็นหลักที่จะเล่า"}}]'
        )

    def _validate_topics(raw_t: str) -> Tuple[bool, Any, str]:
        parsed, ok = parse_json_lenient(raw_t, expect="any")
        if not ok:
            return False, None, "bad_json"
        arr = parsed.get("topics") if isinstance(parsed, dict) else parsed
        if not isinstance(arr, list):
            return False, None, "not_list"
        fresh: List[Dict[str, Any]] = []
        local_seen = set(seen_norm)
        for it in arr:
            if isinstance(it, str):
                t_str = it.strip()
                it_obj: Dict[str, Any] = {"title": t_str}
            elif isinstance(it, dict):
                t_str = _topic_item_title(it)
                it_obj = dict(it)
                it_obj["title"] = t_str
            else:
                continue
            norm_t = re.sub(r"\s+", " ", t_str).strip().lower()
            if len(norm_t) < 8 or norm_t in local_seen:
                continue
            local_seen.add(norm_t)
            if mode_u == "DUAL_EN_AB":
                lv = str(it_obj.get("cefr_level") or "B1").strip().upper()
                it_obj["cefr_level"] = lv if lv in ("A2", "B1", "B2") else "B1"
                it_obj["scenario"] = str(it_obj.get("scenario") or t_str).strip()
            else:
                it_obj["era"] = str(it_obj.get("era") or "").strip()
                it_obj["focus"] = str(it_obj.get("focus") or t_str).strip()
            fresh.append(it_obj)
        if len(fresh) >= min(3, max(1, int(count))):
            return True, fresh[: int(count)], ""
        return False, None, f"insufficient_unique_topics:{len(fresh)}"

    _, meta = generate_content_with_rotation(
        prompt,
        models=TIER_STORY_SCRIPT,
        keys=keys,
        temperature=0.7,
        max_output_tokens=4096,
        response_mime_type="application/json",
        timeout=50,
        validator=_validate_topics,
    )
    if meta.get("ok") and isinstance(meta.get("value"), list) and meta["value"]:
        new_items = list(meta["value"])
        print(
            f"[{_bkk_ts()}] 🔄 [Cursor Replenished] เติมหัวข้อใหม่ {len(new_items)} ตอนให้ {mode_u} ด้วย {meta.get('model')} สำเร็จ",
            flush=True,
        )
        return new_items

    raise RuntimeError(
        f"[Cursor Exhausted] คิวหัวข้อ {mode_u} หมดแล้ว (index >= {len(existing_topics)}) "
        f"และ Gemini เติมหัวข้อใหม่ไม่สำเร็จ ({meta.get('error', 'unknown')}) -> หยุดแบบ Fail-Fast"
    )


def select_topic_for_channel(
    source_mode: str,
    cfg: Dict[str, Any],
    pure_engine: Any,
    cursor_path: Optional[Path] = None,
    replenish_count: int = 10,
) -> Tuple[Dict[str, Any], Dict[str, Any], Path]:
    """Resolve active topic from custom `topic_prompt` OR cursor file (auto-replenishing on queue exhaustion)."""
    mode_u = str(source_mode or "").upper()
    c_path = cursor_path or (ENGLISH_CURSOR_PATH if mode_u == "DUAL_EN_AB" else HISTORY_CURSOR_PATH)

    cur_data: Dict[str, Any] = {"index": 0, "episode_no": 1, "last_episode_id": "", "last_title": "", "topics": []}
    if c_path.exists():
        try:
            loaded = json.loads(c_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cur_data.update(loaded)
        except Exception as ex:
            raise RuntimeError(f"อ่านไฟล์ cursor {c_path} ไม่สำเร็จ: {ex}") from ex

    custom_topic = str(cfg.get("topic_prompt") or "").strip()
    if custom_topic:
        ep_no = max(1, int(cur_data.get("episode_no", 1)))
        if mode_u == "DUAL_EN_AB":
            lv = str(cfg.get("cefr_level") or "B1").strip().upper()
            topic_obj = {"title": custom_topic, "cefr_level": lv if lv in ("A2", "B1", "B2") else "B1", "scenario": custom_topic}
        else:
            topic_obj = {"title": custom_topic, "era": "", "focus": custom_topic}
        return topic_obj, cur_data, c_path

    topics = list(cur_data.get("topics") or [])
    idx = max(0, int(cur_data.get("index", 0)))
    if idx >= len(topics):
        added = _replenish_channel_topics(mode_u, topics, pure_engine, count=replenish_count)
        topics.extend(added)
        cur_data["topics"] = topics

    if idx >= len(topics):
        raise RuntimeError(f"[Cursor Exhausted] ไม่พบหัวข้อที่ index={idx} ใน {c_path}")

    raw_item = topics[idx]
    if isinstance(raw_item, dict):
        topic_obj = dict(raw_item)
        topic_obj["title"] = _topic_item_title(raw_item)
    else:
        topic_obj = {"title": str(raw_item).strip()}
    return topic_obj, cur_data, c_path


def advance_and_save_channel_cursor(
    cursor_path: Path,
    cur_data: Dict[str, Any],
    cfg: Dict[str, Any],
    ep_code: str,
    title: str,
) -> bool:
    """Advance `index` and `episode_no` and write cursor JSON ONLY when allowed by safety rules."""
    if not should_advance_topic_cursor(cfg):
        reason = "custom topic_prompt" if str(cfg.get("topic_prompt") or "").strip() else f"exec_stage={cfg.get('exec_stage')}"
        print(f"[{_bkk_ts()}] ⏸️ [Cursor Hold] ไม่เลื่อน {cursor_path.name} ({reason})", flush=True)
        return False

    updated = dict(cur_data)
    updated["index"] = max(0, int(updated.get("index", 0))) + 1
    updated["episode_no"] = max(1, int(updated.get("episode_no", 1))) + 1
    updated["last_episode_id"] = ep_code
    updated["last_title"] = title
    cursor_path.parent.mkdir(parents=True, exist_ok=True)
    cursor_path.write_text(json.dumps(updated, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"[{_bkk_ts()}] 🔖 [Cursor Saved] {cursor_path.name} -> index={updated['index']} | next_ep={updated['episode_no']}",
        flush=True,
    )
    return True


def _clean_history_spoken_thai(raw_out: str) -> str:
    txt = str(raw_out or "").strip()
    txt = re.sub(r"^```[a-zA-Z0-9_-]*\s*|\s*```$", "", txt, flags=re.IGNORECASE).strip()
    lines: List[str] = []
    for ln in txt.splitlines():
        s = ln.strip()
        if not s:
            lines.append("")
            continue
        s = re.sub(r"^#{1,6}\s*", "", s)
        s = re.sub(r"^\s*(?:[-*•]+|\d+[.)])\s+", "", s)
        s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
        s = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"\1", s)
        s = re.sub(r"^\[[^\]]{1,40}\]\s*", "", s)
        s = s.replace("`", "")
        lines.append(s.strip())
    cleaned = "\n".join(lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    cleaned = re.sub(r"[?!]{2,}", "", cleaned).strip()
    return cleaned


def _build_history_public_api_grounding(topic_obj: Dict[str, Any], custom_prompt: str = "") -> str:
    """Opt-in, fail-open Wikipedia Fact Sheet grounding for PROMPT_HISTORY."""
    if os.getenv("ENABLE_PUBLIC_API_CONTEXT", "true").strip().lower() != "true":
        return ""
    try:
        from public_api_context import fetch_wikipedia_on_this_day, fetch_wikipedia_summary

        lines: List[str] = []
        topic_title = _topic_item_title(topic_obj)
        summary_query = str(topic_obj.get("wiki_topic") or topic_title or custom_prompt or "").strip()
        if summary_query:
            try:
                summary = fetch_wikipedia_summary(summary_query)
            except Exception:
                summary = None
            if isinstance(summary, dict):
                extract = str(summary.get("extract") or "").strip()
                if extract:
                    s_title = str(summary.get("title") or summary_query).strip()
                    lines.append(f"- Wikipedia Summary ({s_title}): {extract[:450]}")

        try:
            events = fetch_wikipedia_on_this_day(limit=3)
        except Exception:
            events = []
        if isinstance(events, list):
            for ev in events[:3]:
                if not isinstance(ev, dict):
                    continue
                ev_text = str(ev.get("text") or "").strip()
                if not ev_text:
                    continue
                ev_year = ev.get("year")
                prefix = f"[{ev_year}] " if ev_year is not None else ""
                lines.append(f"- On This Day {prefix}{ev_text[:200]}")

        if not lines:
            return ""
        return (
            "ข้อมูลอ้างอิงเสริมจาก Wikipedia (Fact Sheet — ใช้เฉพาะส่วนที่เกี่ยวข้องเพื่อเสริมความแม่นยำทางประวัติศาสตร์):\n"
            + "\n".join(lines)
            + "\n\n"
        )
    except Exception:
        return ""


def _generate_history_narrative_script(
    topic_obj: Dict[str, Any],
    target_minutes: int,
    custom_prompt: str,
    pure_engine: Any,
    chars_per_minute: int = 560,
) -> str:
    """Generate a 10-15 minute spoken Thai historical documentary narrative via TIER_STORY_SCRIPT."""
    from gemini_client import TIER_STORY_SCRIPT, generate_content_with_rotation

    keys = list(pure_engine._get_gemini_keys() or [])
    if not keys:
        raise RuntimeError("ไม่พบ GEMINI_API_KEYS สำหรับเขียนบทสารคดีประวัติศาสตร์ (PROMPT_HISTORY)")

    topic_title = _topic_item_title(topic_obj)
    era = str(topic_obj.get("era") or "").strip()
    focus = str(topic_obj.get("focus") or "").strip()
    target_min = max(5, int(target_minutes or 10))
    target_chars = max(3200, target_min * int(chars_per_minute))
    min_thai_chars = max(1400, int(target_chars * 0.42))

    extra_line = f"คำสั่งเสริมพิเศษ: {custom_prompt.strip()}\n" if str(custom_prompt or "").strip() else ""
    era_line = f"ยุคสมัย: {era}\n" if era else ""
    focus_line = f"แกนเรื่องสำคัญ: {focus}\n" if focus else ""
    grounding_block = _build_history_public_api_grounding(topic_obj, custom_prompt)

    prompt = (
        "คุณคือนักเขียนบทสารคดีประวัติศาสตร์ชั้นครู ถ่ายทอดเรื่องราวประวัติศาสตร์โลกและประวัติศาสตร์ไทยแบบลึกซึ้ง น่าติดตาม "
        "อิงข้อเท็จจริงทางประวัติศาสตร์ที่ตรวจสอบได้จริง ด้วยน้ำเสียงผู้บรรยายสารคดีที่สุขุม ลุ่มลึก และเป็นภาษาพูดคนจริง\n\n"
        f"หัวข้อสารคดี: {topic_title}\n"
        f"{era_line}{focus_line}{extra_line}"
        f"{grounding_block}"
        f"ความยาวเป้าหมาย: บทพูดต่อเนื่องสำหรับคลิปยาวประมาณ {target_min} นาที (~{target_chars:,} ตัวอักษรภาษาไทย)\n\n"
        "โครงสร้างการเล่าเรื่องต่อเนื่องแบบไร้รอยต่อ:\n"
        "1. เปิดเรื่องด้วยการพาผู้ฟังเข้าไปอยู่ในบรรยากาศสถานที่และช่วงเวลาจริงทางประวัติศาสตร์ทันที (ห้ามใช้คำคลิกเบต เช่น หยุดดูด่วน หรือ ห้ามพลาด)\n"
        "2. ไล่เรียงบริบท ต้นเหตุ ตัวบุคคลสำคัญ จุดหักเห และรายละเอียดเชิงลึกอย่างเป็นลำดับเหตุและผล เชื่อมแต่ละย่อหน้าให้ไหลลื่นเป็นเนื้อเดียวกัน\n"
        "3. ปิดท้ายด้วยผลกระทบทางประวัติศาสตร์และบทเรียนที่ตกผลึกอย่างสง่างาม (ห้ามพูดชวนกดไลก์ กดติดตาม หรือถามชวนคอมเมนต์)\n\n"
        "กฎเหล็กของภาษาพูด:\n"
        "- เขียนเป็นย่อหน้าภาษาไทยล้วนสำหรับอ่านออกเสียงเท่านั้น เว้นวรรคตามจังหวะหายใจจริงของคนไทย\n"
        "- ห้ามใช้สำนวนแปลแข็งๆ ('เขาจึงทำการ...', 'ในเวลาต่อมาได้มีการ...')\n"
        "- ห้ามใส่ Markdown (#, **, *, -), ห้ามใส่เลขข้อ, ห้ามใส่แท็กกำกับฉาก [ฉาก...] หรือ [เสียง...], ห้ามใส่เครื่องหมาย ? หรือ ! ซ้อนกัน\n"
    )

    def _validate_hist(raw_t: str) -> Tuple[bool, Any, str]:
        cleaned = _clean_history_spoken_thai(raw_t)
        th_cnt = len(re.findall(r"[\u0e00-\u0e7f]", cleaned))
        if th_cnt >= min_thai_chars:
            return True, cleaned, ""
        return False, None, f"history_script_too_short:{th_cnt}<{min_thai_chars}"

    _, meta = generate_content_with_rotation(
        prompt,
        models=TIER_STORY_SCRIPT,
        keys=keys,
        temperature=0.6,
        max_output_tokens=8192,
        response_mime_type=None,
        timeout=75,
        max_keys_per_model=4,
        max_transient_per_model=2,
        quota_sleep_sec=1.0,
        transient_sleep_sec=1.5,
        validator=_validate_hist,
    )
    if meta.get("ok") and isinstance(meta.get("value"), str):
        out_txt = meta["value"]
        print(
            f"[{_bkk_ts()}] 🏛️ [History Script Ready] {topic_title[:60]} | {len(out_txt):,} ตัวอักษร ({meta.get('model')})",
            flush=True,
        )
        return out_txt
    raise RuntimeError(f"สร้างบทสารคดีประวัติศาสตร์ไม่สำเร็จ ({meta.get('error', 'unknown')})")


_EN_TURN_LINE_RE = re.compile(
    r"^\s*(?:[-*•]\s*)?(?:\*\*|\[|\()?\s*(?:(?:Speaker|Person|Host|Partner|Voice)\s+)?([AB])\s*(?:\*\*|\]|\))?\s*(?::|—|–|-\s+)\s*(.+)$",
    flags=re.IGNORECASE,
)
_EN_INLINE_SPLIT_RE = re.compile(
    r"(?<=[.!?\"'])\s+(?=(?:\*\*|\[|\()?(?:(?:Speaker|Person)\s+)?[AB](?:\*\*|\]|\))?\s*:\s+)",
    flags=re.IGNORECASE,
)


def _normalize_english_tts_text(text: str) -> str:
    """Clean English dialogue line for TTS & subtitles: strip A:/B: labels, stage directions, and markdown."""
    s = _strip_english_speaker_prefix(text)
    s = re.sub(r"\*[^*]{1,40}\*", " ", s)
    s = re.sub(r"\[(?:laughs|sighs|chuckles|pause|music|applause|smiling)[^\]]*\]", " ", s, flags=re.IGNORECASE)
    s = re.sub(r"\((?:laughs|sighs|chuckles|pause|smiling|softly|warmly)[^)]*\)", " ", s, flags=re.IGNORECASE)
    s = s.replace("**", "").replace("__", "").replace("`", "")
    s = re.sub(r"\?{2,}", "?", s)
    s = re.sub(r"!{2,}", "!", s)
    s = re.sub(r"\s+", " ", s).strip()
    return _strip_english_speaker_prefix(s)


def _split_long_english_turn(text: str, max_chars: int = 380) -> List[str]:
    """Split a long single-speaker English turn at sentence or whitespace boundaries (never mid-word)."""
    clean = _normalize_english_tts_text(text)
    if not clean:
        return []
    cap = max(80, int(max_chars))
    if len(clean) <= cap:
        return [clean]

    sentences = [p.strip() for p in re.split(r"(?<=[.!?])\s+", clean) if p.strip()]
    chunks: List[str] = []
    cur = ""
    for sent in sentences:
        if len(sent) > cap:
            if cur:
                chunks.append(cur)
                cur = ""
            # Word-boundary fallback for an extra-long sentence
            words = sent.split(" ")
            w_buf: List[str] = []
            w_len = 0
            for w in words:
                nxt_len = len(w) if not w_buf else (w_len + 1 + len(w))
                if w_buf and nxt_len > cap:
                    chunks.append(" ".join(w_buf))
                    w_buf = [w]
                    w_len = len(w)
                else:
                    w_buf.append(w)
                    w_len = nxt_len
            if w_buf:
                chunks.append(" ".join(w_buf))
            continue
        cand = sent if not cur else f"{cur} {sent}"
        if len(cand) <= cap:
            cur = cand
        else:
            if cur:
                chunks.append(cur)
            cur = sent
    if cur:
        chunks.append(cur)
    return chunks


def parse_english_ab_dialogue(raw_text: str, max_chars: int = 380) -> List[Tuple[str, str]]:
    """Parse `A:` / `B:` (`Speaker A:` / `Speaker B:`) dialogue into `[('A'|'B', clean_text), ...]` with zero prefix leakage."""
    txt = str(raw_text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    txt = re.sub(r"^```[a-zA-Z0-9_-]*\s*|\s*```$", "", txt, flags=re.IGNORECASE).strip()
    if not txt:
        return []

    raw_turns: List[Tuple[str, str]] = []
    cur_spk = "A"

    for raw_ln in txt.splitlines():
        ln = raw_ln.strip()
        if not ln or re.match(r"^[-=_*~]{3,}$", ln) or ln.startswith("#"):
            continue
        sub_lines = _EN_INLINE_SPLIT_RE.split(ln)
        for sub in sub_lines:
            sub = sub.strip()
            if not sub:
                continue
            m = _EN_TURN_LINE_RE.match(sub)
            if m:
                cur_spk = m.group(1).upper()
                body = _normalize_english_tts_text(m.group(2))
                if body:
                    raw_turns.append((cur_spk, body))
            else:
                body = _normalize_english_tts_text(sub)
                if not body:
                    continue
                if raw_turns and raw_turns[-1][0] == cur_spk:
                    raw_turns[-1] = (cur_spk, f"{raw_turns[-1][1]} {body}".strip())
                else:
                    raw_turns.append((cur_spk, body))

    final_turns: List[Tuple[str, str]] = []
    for spk, body in raw_turns:
        for piece in _split_long_english_turn(body, max_chars=max_chars):
            clean_piece = _normalize_english_tts_text(piece)
            if clean_piece:
                final_turns.append((spk, clean_piece))
    return final_turns


def _generate_english_dialogue_ab_turns(
    topic_obj: Dict[str, Any],
    cefr_level: str,
    target_minutes: int,
    custom_prompt: str,
    pure_engine: Any,
    max_turn_chars: int = 380,
) -> List[Tuple[str, str]]:
    """Generate a 10-15 minute natural two-speaker English conversation (`A` & `B`) at `cefr_level`."""
    from gemini_client import TIER_STORY_SCRIPT, generate_content_with_rotation

    keys = list(pure_engine._get_gemini_keys() or [])
    if not keys:
        raise RuntimeError("ไม่พบ GEMINI_API_KEYS สำหรับสร้างบทสนทนาภาษาอังกฤษ (DUAL_EN_AB)")

    topic_title = _topic_item_title(topic_obj)
    scenario = str(topic_obj.get("scenario") or topic_title).strip()
    lv = str(cefr_level or "B1").strip().upper()
    if lv not in ("A1", "A2", "B1", "B2", "C1"):
        lv = "B1"
    target_min = max(5, int(target_minutes or 10))
    target_words = max(650, target_min * 125)
    min_words = max(320, int(target_words * 0.45))
    extra_line = f"Additional user focus: {custom_prompt.strip()}\n" if str(custom_prompt or "").strip() else ""

    prompt = (
        f"You are an expert English conversation writer creating a natural, warm, engaging {target_min}-minute two-speaker dialogue "
        f"for English learners at CEFR level {lv}.\n"
        f"Topic: {topic_title}\n"
        f"Scenario: {scenario}\n"
        f"{extra_line}"
        f"Target length: ~{target_words} words across 45-80 natural back-and-forth turns.\n\n"
        f"Strict formatting & quality rules:\n"
        f"1. Use ONLY `A:` and `B:` at the start of each turn (one turn per line). Speaker A is a warm female friend/colleague; Speaker B is a friendly male friend/colleague.\n"
        f"2. Calibrate vocabulary, idioms, and sentence length naturally to CEFR {lv}. Weave practical everyday expressions into the conversation and clarify subtle phrases naturally through context.\n"
        f"3. Do NOT include stage directions like `(laughs)`, `[sighs]`, markdown asterisks, bullet lists, or intro/outro announcer meta-commentary ('Welcome to our channel'). Start directly in the real-life conversation and conclude warmly and naturally.\n"
    )

    def _validate_en(raw_t: str) -> Tuple[bool, Any, str]:
        turns = parse_english_ab_dialogue(raw_t, max_chars=max_turn_chars)
        speakers_seen = {spk for spk, _ in turns}
        word_cnt = sum(len(txt.split()) for _, txt in turns)
        if len(turns) >= 12 and len(speakers_seen) >= 2 and word_cnt >= min_words:
            return True, turns, ""
        return False, None, f"en_dialogue_short:turns={len(turns)},spk={len(speakers_seen)},words={word_cnt}<{min_words}"

    _, meta = generate_content_with_rotation(
        prompt,
        models=TIER_STORY_SCRIPT,
        keys=keys,
        temperature=0.65,
        max_output_tokens=8192,
        response_mime_type=None,
        timeout=75,
        max_keys_per_model=4,
        max_transient_per_model=2,
        quota_sleep_sec=1.0,
        transient_sleep_sec=1.5,
        validator=_validate_en,
    )
    if meta.get("ok") and isinstance(meta.get("value"), list):
        turns_out: List[Tuple[str, str]] = list(meta["value"])
        tot_w = sum(len(t.split()) for _, t in turns_out)
        print(
            f"[{_bkk_ts()}] 🗣️ [English A/B Script Ready] CEFR={lv} | {len(turns_out)} turns (~{tot_w} words) via {meta.get('model')}",
            flush=True,
        )
        return turns_out
    raise RuntimeError(f"สร้างบทสนทนาภาษาอังกฤษ DUAL_EN_AB ไม่สำเร็จ ({meta.get('error', 'unknown')})")


def _synthesize_single_english_ab_turn(
    idx_1: int,
    spk: str,
    raw_text: str,
    out_wav: Path,
    pad_tail: float,
    cefr_level: str,
    tts_mode: str,
    keys: List[str],
    pure_engine: Any,
) -> Tuple[Path, float, bool]:
    """Synthesize one English A/B turn via Gemini TTS with Edge-TTS JennyNeural/GuyNeural fallback."""
    global _TTS_FAIL_STREAK, _TTS_PAUSE_UNTIL
    import shared_media_core as _smc

    voice_map_en = {
        "A": (
            "Aoede",
            "en-US-JennyNeural",
            "Warm, clear, friendly native American English female speaker in a natural everyday conversation",
        ),
        "B": (
            "Charon",
            "en-US-GuyNeural",
            "Warm, clear, friendly native American English male speaker in a natural everyday conversation",
        ),
    }
    g_voice, e_voice, hint = voice_map_en.get(str(spk or "A").upper(), voice_map_en["A"])
    tts_txt = _normalize_english_tts_text(raw_text)
    lv = str(cefr_level or "B1").upper()
    sp_val = 0.94 if lv in ("A1", "A2") else (0.97 if lv == "B1" else 1.00)
    pct = int(round((sp_val - 1.0) * 100))
    edge_rate = f"{pct:+d}%"

    raw_wav = out_wav.with_name(f"_en_raw_{idx_1:03d}.wav")
    use_gem = (tts_mode != "EDGE_FAST") and bool(keys) and (time.time() >= _TTS_PAUSE_UNTIL)
    ok_gem = False
    if use_gem:
        rot_keys = keys[(idx_1 - 1) % len(keys) :] + keys[: (idx_1 - 1) % len(keys)]
        ok_gem = pure_engine._try_gemini_tts_chunk(tts_txt, g_voice, rot_keys, raw_wav, hint)
        with _TTS_COOLDOWN_LOCK:
            if ok_gem:
                _TTS_FAIL_STREAK = 0
            else:
                _TTS_FAIL_STREAK += 1
                if _TTS_FAIL_STREAK >= 3:
                    _TTS_PAUSE_UNTIL = time.time() + 86400.0
                    print("🔒 [English TTS] Gemini TTS ชนโควต้า 3 ท่อนติด -> สลับใช้ Edge-TTS (Jenny/Guy) ยาวจนจบตอน", flush=True)

    if ok_gem and raw_wav.exists() and raw_wav.stat().st_size > 2000:
        af = _smc.build_thai_tts_audio_filter(trim_silence=True, speed=sp_val, pad_tail=pad_tail)
        _smc.postprocess_tts_to_wav(raw_wav, out_wav, af_filter=af)
        raw_wav.unlink(missing_ok=True)
        return out_wav, pure_engine._probe_duration(out_wav), True

    raw_wav.unlink(missing_ok=True)
    edge_mp3 = out_wav.with_name(f"_en_edge_{idx_1:03d}.mp3")
    subprocess.run(
        [sys.executable, "-m", "edge_tts", "--voice", e_voice, f"--rate={edge_rate}", "--text", tts_txt, "--write-media", str(edge_mp3)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=90,
    )
    af_e = _smc.build_thai_tts_audio_filter(trim_silence=False, speed=1.0, pad_tail=pad_tail)
    _smc.postprocess_tts_to_wav(edge_mp3, out_wav, af_filter=af_e)
    edge_mp3.unlink(missing_ok=True)
    return out_wav, pure_engine._probe_duration(out_wav), False


def _synthesize_english_ab_segments(
    turns: List[Tuple[str, str]],
    audio_dir: Path,
    cfg: Dict[str, Any],
    pure_engine: Any,
) -> Tuple[List[Path], List[float], Path, str]:
    import shared_media_core as _smc

    audio_dir.mkdir(parents=True, exist_ok=True)
    keys = list(pure_engine._get_gemini_keys() or [])
    tts_mode = str(cfg.get("tts_engine_mode") or "GEMINI_FIRST").upper()
    cefr_lv = str(cfg.get("cefr_level") or "B1").upper()

    seg_wavs: List[Path] = []
    seg_durs: List[float] = []
    gem_hits = 0
    edge_hits = 0

    for idx, (spk, clean_txt) in enumerate(turns, start=1):
        is_last = idx == len(turns)
        nxt_spk = turns[idx][0] if not is_last else ""
        pad_tail = 1.15 if is_last else (0.65 if nxt_spk != spk else 0.40)
        out_wav = audio_dir / f"s{idx:03d}.wav"
        _, dur, used_gem = _synthesize_single_english_ab_turn(
            idx, spk, clean_txt, out_wav, pad_tail, cefr_lv, tts_mode, keys, pure_engine
        )
        if used_gem:
            gem_hits += 1
        else:
            edge_hits += 1
        seg_wavs.append(out_wav)
        seg_durs.append(dur)
        if idx % 6 == 0 or is_last:
            print(f"🎙️ [EN-AB TTS {idx}/{len(turns)} | {spk}] total={sum(seg_durs):.1f}s (Gem={gem_hits} | Edge={edge_hits})", flush=True)

    master_wav = audio_dir / "episode_voice_master.wav"
    _smc.concat_wav_files(seg_wavs, master_wav, list_file=audio_dir / "_concat_voice.txt")
    return seg_wavs, seg_durs, master_wav, f"EnglishDualAB(CEFR-{cefr_lv}: Gem={gem_hits}, Edge={edge_hits})"


# -------------------- Main Orchestrator --------------------

def run_tripitaka_audiobook_mode(pure_engine: Any, trip_mod: Any, cli_argv: Optional[List[str]] = None) -> None:
    import shared_media_core as smc

    cfg = resolve_runtime_cfg(cli_argv=cli_argv)
    plan = build_pipeline_plan(cfg)
    pipeline_mode = plan["pipeline_mode"]
    audio_source = plan["audio_source"]
    run_id_env = str(os.environ.get("GITHUB_RUN_ID") or "").strip()

    width, height = _parse_resolution(cfg)
    is_land = width >= height
    max_chars = int(max(1200, int(cfg["target_minutes"]) * int(cfg["chars_per_minute_th"])))
    if cfg["clip_length"] in ("WHOLE_SUTTA", "WHOLE_CHAPTER"):
        max_chars = 0

    print(
        f"[{_bkk_ts()}] 📚 [V14.0 Audiobook {pipeline_mode}] source={cfg['source_mode']} | audio={audio_source} | "
        f"length={cfg['clip_length']} (~{cfg['target_minutes']}m, cap={max_chars or 'WHOLE'} chars) | "
        f"{width}x{height}@{cfg['fps']}fps | branding={cfg['branding_dir']} | tg={cfg['tg_target']}",
        flush=True,
    )

    # Step 0 (FINAL Fail-Fast): Validate and load approved DRAFT storyboard & images BEFORE any ElevenLabs / TTS call!
    draft_storyboard: Optional[Dict[str, Any]] = None
    draft_shot_jpgs: List[Path] = []
    if plan["require_draft_bundle"]:
        HF_PROJECT_DIR.mkdir(parents=True, exist_ok=True)
        draft_storyboard, draft_shot_jpgs = load_draft_bundle_failfast(
            cfg["draft_assets_dir"],
            cfg["draft_run_id"],
            target_shots_dir=HF_PROJECT_DIR / "shots",
        )
        if audio_source == "elevenlabs":
            import elevenlabs_tts as _el_precheck
            _el_precheck.load_elevenlabs_config_from_env()

    cur_data: Dict[str, Any] = {}
    topic_cursor_path: Optional[Path] = None
    en_ab_turns: List[Tuple[str, str]] = []
    book_name_recorded = ""
    part_idx = 1
    total_parts = 1
    audit_status = "VERBATIM_ZERO_AI_ALTERATION"

    if draft_storyboard and str(draft_storyboard.get("narration_text") or "").strip():
        narration_text = str(draft_storyboard["narration_text"])
        ep_code = str(draft_storyboard.get("episode_id") or "BOOK-FINAL")
        title = str(draft_storyboard.get("title") or ep_code)
        sutta_ref = str(draft_storyboard.get("sutta_ref") or "")
        principle = str(draft_storyboard.get("principle") or "")
        cfg["source_mode"] = str(draft_storyboard.get("source_mode") or cfg["source_mode"]).upper()
        book_name_recorded = str(draft_storyboard.get("book_file") or cfg.get("book_file") or "")
        part_idx = int(draft_storyboard.get("part_idx") or 1)
        total_parts = int(draft_storyboard.get("total_parts") or 1)
        next_label = str(draft_storyboard.get("next_label") or ep_code)
        if cfg["source_mode"] == "BOOK_FILE" and book_name_recorded:
            try:
                cur_data = _load_book_cursor()
                b_state = dict(cur_data.get("books", {}).get(book_name_recorded, {}))
                ep_no = int(b_state.get("episode_no", 1))
                nxt_part = part_idx + 1 if part_idx < total_parts else 1
                cur_data["active_book"] = book_name_recorded
                cur_data.setdefault("books", {})[book_name_recorded] = {
                    "part_idx": nxt_part,
                    "total_parts": total_parts,
                    "episode_no": ep_no + 1,
                    "max_chars": max_chars,
                    "source_hash": str(draft_storyboard.get("source_hash") or b_state.get("source_hash") or ""),
                    "last_episode_id": ep_code,
                    "last_title": title,
                    "completed": (part_idx >= total_parts),
                }
                next_label = f"{book_name_recorded} (ตอนที่ {nxt_part}/{total_parts})"
            except Exception:
                pass
    elif cfg["source_mode"] == "PROMPT_HISTORY":
        topic_obj, cur_data, topic_cursor_path = select_topic_for_channel("PROMPT_HISTORY", cfg, pure_engine)
        ep_no = max(1, int(cur_data.get("episode_no", 1)))
        is_custom_tp = bool(str(cfg.get("topic_prompt") or "").strip())
        ep_code = f"HIST-CUSTOM-{int(time.time()) % 100000}" if is_custom_tp else f"HIST-EP{ep_no:03d}"
        topic_title = _topic_item_title(topic_obj)
        title = topic_title if is_custom_tp else f"สารคดีประวัติศาสตร์ EP.{ep_no} — {topic_title}"
        era_s = str(topic_obj.get("era") or "ประวัติศาสตร์โลกและไทย").strip()
        sutta_ref = f"HISTORY | {era_s}"
        principle = str(topic_obj.get("focus") or topic_title).strip()
        narration_text = _generate_history_narrative_script(
            topic_obj,
            int(cfg["target_minutes"]),
            cfg.get("custom_prompt", ""),
            pure_engine,
            chars_per_minute=int(cfg["chars_per_minute_th"]),
        )
        audit_status = "HISTORY_DOCUMENTARY_SCRIPT"
        nxt_idx = int(cur_data.get("index", 0)) + (0 if is_custom_tp else 1)
        topics_list = cur_data.get("topics") or []
        next_label = _topic_item_title(topics_list[nxt_idx]) if nxt_idx < len(topics_list) else "Auto-Replenish (+10 New Topics)"
    elif cfg["source_mode"] == "DUAL_EN_AB":
        topic_obj, cur_data, topic_cursor_path = select_topic_for_channel("DUAL_EN_AB", cfg, pure_engine)
        ep_no = max(1, int(cur_data.get("episode_no", 1)))
        is_custom_tp = bool(str(cfg.get("topic_prompt") or "").strip())
        eff_cefr = str(cfg["cefr_level"] if cfg.get("explicit_cefr") else (topic_obj.get("cefr_level") or cfg.get("cefr_level") or "B1")).strip().upper()
        if eff_cefr not in ("A1", "A2", "B1", "B2", "C1"):
            eff_cefr = "B1"
        cfg["cefr_level"] = eff_cefr
        ep_code = f"ENAB-{eff_cefr}-CUSTOM" if is_custom_tp else f"ENAB-{eff_cefr}-EP{ep_no:03d}"
        topic_title = _topic_item_title(topic_obj)
        title = f"English Conversation ({eff_cefr}) — {topic_title}" if is_custom_tp else f"English Dialogue EP.{ep_no} ({eff_cefr}) — {topic_title}"
        sutta_ref = f"CEFR {eff_cefr} | Natural Everyday English Dialogue (A & B)"
        principle = str(topic_obj.get("scenario") or topic_title).strip()
        en_ab_turns = _generate_english_dialogue_ab_turns(
            topic_obj,
            eff_cefr,
            int(cfg["target_minutes"]),
            cfg.get("custom_prompt", ""),
            pure_engine,
            max_turn_chars=380,
        )
        narration_text = "\n\n".join(t for _, t in en_ab_turns)
        audit_status = f"ENGLISH_DIALOGUE_CEFR_{eff_cefr}"
        nxt_idx = int(cur_data.get("index", 0)) + (0 if is_custom_tp else 1)
        topics_list = cur_data.get("topics") or []
        next_label = _topic_item_title(topics_list[nxt_idx]) if nxt_idx < len(topics_list) else "Auto-Replenish (+10 New Topics)"
    elif cfg["source_mode"] == "BOOK_FILE":
        book_path = _find_book_file(cfg["book_file"])
        book_name_recorded = book_path.name
        full_text = extract_book_text(book_path)
        if len(full_text) < 40:
            raise RuntimeError(f"เนื้อหาในไฟล์ {book_path.name} สั้นเกินไปหรือว่างเปล่า")
        src_hash = hashlib.sha1(full_text.encode("utf-8")).hexdigest()[:12]

        cur_data = _load_book_cursor()
        b_state = dict(cur_data.get("books", {}).get(book_path.name, {}))
        part_idx = int(b_state.get("part_idx", 1))
        ep_no = int(b_state.get("episode_no", 1))
        if b_state.get("source_hash") and b_state["source_hash"] != src_hash:
            print("ℹ️ ตรวจพบเนื้อหาหนังสือมีการเปลี่ยนแปลง -> รีเซ็ตเริ่มตอนที่ 1", flush=True)
            part_idx, ep_no = 1, 1
        m_p = re.search(r"[:#pP](\d+)$", cfg["ep_query"])
        if m_p:
            part_idx = int(m_p.group(1))

        parts = split_text_into_episodes(full_text, max_chars=max_chars)
        total_parts = max(1, len(parts))
        part_idx = max(1, min(part_idx, total_parts))
        # อ่านตามต้นฉบับ 100% ไม่ผ่าน LLM ย่อ/แต่งเด็ดขาด!
        narration_text = parts[part_idx - 1]

        _mv = re.search(r"เล่ม\s*(\d+)", book_path.stem)
        _mc = re.search(r"บทที่\s*(\d+)", book_path.stem)
        slug = f"V{_mv.group(1)}_CH{_mc.group(1)}" if (_mv and _mc) else (f"CH{_mc.group(1)}" if _mc else (re.sub(r"[^A-Za-z0-9]+", "_", book_path.stem).strip("_")[:18].upper() or "BOOK"))
        ep_code = f"BOOK-{slug}-P{part_idx}"
        title = f"{book_path.stem} (ตอนที่ {part_idx}/{total_parts})"
        sutta_ref = f"BOOK: {book_path.name} | Part {part_idx}/{total_parts}"
        principle = f"หนังสือเสียงอ่านตรงฉบับ ตอนที่ {part_idx}/{total_parts} (VERBATIM 100%)"

        nxt_part = part_idx + 1 if part_idx < total_parts else 1
        cur_data["active_book"] = book_path.name
        cur_data["books"][book_path.name] = {
            "part_idx": nxt_part,
            "total_parts": total_parts,
            "episode_no": ep_no + 1,
            "max_chars": max_chars,
            "source_hash": src_hash,
            "last_episode_id": ep_code,
            "last_title": title,
            "completed": (part_idx >= total_parts),
        }
        next_label = f"{book_path.name} (ตอนที่ {nxt_part}/{total_parts})"
    else:
        cursor = trip_mod.load_cursor()
        nikaya, sutta_num, part_idx, edition, _ = trip_mod.parse_target_sutta(cfg["ep_query"], cfg["custom_prompt"], cursor)
        uid = trip_mod.format_sutta_uid(nikaya, sutta_num)
        sutta = trip_mod.fetch_sutta_cached(uid, pref_edition=edition)
        parts = split_text_into_episodes(sutta["body_text"], max_chars=max_chars)
        total_parts = max(1, len(parts))
        part_idx = max(1, min(part_idx, total_parts))
        raw_part_text = parts[part_idx - 1]
        if cfg.get("sutta_script_mode") == "GROUNDED_STORYTELLING":
            narration_text, ok_story = _build_grounded_sutta_storytelling(
                raw_part_text,
                uid,
                sutta["thai_title"],
                sutta.get("pali_title") or "",
                cfg.get("custom_prompt", ""),
                pure_engine,
            )
            audit_status = "GROUNDED_SUTTACENTRAL_STORYTELLING" if ok_story else "VERBATIM_FALLBACK"
        else:
            # อ่านพระไตรปิฎก SuttaCentral ตรงฉบับ 100% ไม่ใช้ AI สรุป/แต่งเพิ่ม!
            narration_text = raw_part_text
            audit_status = "VERBATIM_ZERO_AI_ALTERATION"

        part_sfx = f"-P{part_idx}" if total_parts > 1 else ""
        ep_code = f"TIPITAKA-{uid.upper()}{part_sfx}"
        ep_no = int(cursor.get("episode_no", 1))
        part_th = f" (ตอนที่ {part_idx}/{total_parts})" if total_parts > 1 else ""
        title = f"พระไตรปิฎก EP.{ep_no} ({uid.upper()}{part_th}) — {sutta['thai_title']}"
        sutta_ref = f"{uid.upper()} {sutta['thai_title']}{part_th} | {sutta['url']}"
        if audit_status == "GROUNDED_SUTTACENTRAL_STORYTELLING":
            principle = f"เล่าเรื่องพระไตรปิฎกอิงต้นฉบับ SuttaCentral ({uid.upper()}) — {sutta.get('pali_title') or sutta['thai_title']}"
        else:
            principle = f"อ่านพระไตรปิฎกตรงฉบับ SuttaCentral ({uid.upper()}) — {sutta.get('pali_title') or sutta['thai_title']}"

        if part_idx < total_parts:
            nxt_nk, nxt_num, nxt_part = nikaya, sutta_num, part_idx + 1
        else:
            nxt_nk, nxt_num = trip_mod._advance_next_sutta(nikaya, sutta_num)
            nxt_part = 1
        next_cursor = dict(cursor)
        next_cursor.update({
            "nikaya": nxt_nk,
            "sutta_num": nxt_num,
            "part_idx": nxt_part,
            "episode_no": ep_no + 1,
            "last_uid": uid,
            "last_episode_id": ep_code,
            "last_title": title,
            "last_summary": trip_mod._sanitize_recap_summary(narration_text[:200]),
            "last_url": sutta["url"],
            "next_uid": trip_mod.format_sutta_uid(nxt_nk, nxt_num) + (f":part{nxt_part}" if nxt_part > 1 else ""),
        })
        next_label = next_cursor["next_uid"]
        cur_data = next_cursor

    if cfg["source_mode"] == "BOOK_FILE":
        story_mode_val = "AUDIOBOOK"
    elif cfg["source_mode"] == "PROMPT_HISTORY":
        story_mode_val = "HISTORY_LONGFORM"
    elif cfg["source_mode"] == "DUAL_EN_AB":
        story_mode_val = "ENGLISH_DIALOGUE_AB"
    else:
        story_mode_val = "TRIPITAKA_SERIES"

    script_obj = {
        "episode_id": ep_code,
        "story_mode": story_mode_val,
        "source_mode": cfg["source_mode"],
        "title": title,
        "principle": principle,
        "sutta_ref": sutta_ref,
        "audit_status": audit_status,
        "scenes": [{"id": 1, "narration": narration_text[:35000]}],
    }

    if cfg["exec_stage"] == "SCRIPT_ONLY_REVIEW":
        pure_engine._log_to_dharma_sheet(script_obj, "Draft (SCRIPT_ONLY_REVIEW)")
        meta_p = HF_PROJECT_DIR / "meta.json"
        if meta_p.exists():
            meta_p.unlink()
        _write_gh_env("SKIP_HF_RENDER", "true")
        print(f"⏸️ [SCRIPT_ONLY_REVIEW] ส่งร่าง {ep_code} ({len(narration_text):,} ตัวอักษร) ลงชีตแล้ว ไม่เรนเดอร์", flush=True)
        return

    # 1) เตรียมท่อนเสียงตามโหมดและ audio_source (free / elevenlabs / external_url)
    HF_PROJECT_DIR.mkdir(parents=True, exist_ok=True)
    audio_dir = HF_PROJECT_DIR / "audio"
    qa_chunk_cap = min(int(cfg["max_tts_chunk_chars"]), 480) if _is_dual_qa_mode(cfg) else int(cfg["max_tts_chunk_chars"])
    if cfg["source_mode"] == "BOOK_FILE":
        _qa_pairs = _v125_split_qa_segments(narration_text, voice_mode=cfg.get("voice_mode", "DUAL_MOM_SON"), max_chars=qa_chunk_cap)
        cfg["_qa_pairs"] = _qa_pairs
        segments = [t for _, t in _qa_pairs]
    elif cfg["source_mode"] == "DUAL_EN_AB":
        if not en_ab_turns:
            en_ab_turns = parse_english_ab_dialogue(narration_text, max_chars=380)
        _qa_pairs = list(en_ab_turns)
        cfg["_qa_pairs"] = _qa_pairs
        segments = [_strip_english_speaker_prefix(t) for _, t in _qa_pairs]
    else:
        _qa_pairs = []
        segments = split_text_for_tts(narration_text, max_chars=int(cfg["max_tts_chunk_chars"]))
    print(f"🧩 แบ่งบทพูด {len(narration_text):,} ตัวอักษร -> {len(segments)} ท่อนเสียง (audio_source={audio_source})", flush=True)

    ext_audio_url = str(cfg.get("external_audio_url") or "").strip()
    ext_audio_path = str(cfg.get("external_audio_path") or "").strip()

    if audio_source == "elevenlabs":
        import elevenlabs_tts as _el_tts

        _norm_fn = (
            (lambda s: _normalize_dual_qa_tts_text(s, pure_engine))
            if _is_dual_qa_mode(cfg) else
            (_normalize_english_tts_text if cfg["source_mode"] == "DUAL_EN_AB" else pure_engine._normalize_dharma_tts_text)
        )
        el_out = _el_tts.synthesize_dual_speaker_audiobook(
            _qa_pairs if (cfg["source_mode"] == "BOOK_FILE" and _qa_pairs) else narration_text,
            audio_dir,
            turn_silence_sec=0.60,
            max_chars=qa_chunk_cap,
            text_normalizer=_norm_fn,
        )
        seg_wavs = list(el_out["seg_wavs"])
        seg_durs = list(el_out["seg_durs"])
        segments = list(el_out["seg_texts"])
        cfg["_qa_pairs"] = [(str(t["role"]), str(t["text"])) for t in el_out["turns"]]
        voice_master_wav = Path(el_out["episode_voice_master_wav"])
        voice_lbl = str(el_out["voice_label"])
        using_external_audio = True
    elif audio_source == "external_url" or bool(ext_audio_url or ext_audio_path):
        seg_wavs, seg_durs, voice_master_wav, voice_lbl = _load_external_master_audio(
            ext_audio_url, ext_audio_path, segments, audio_dir, pure_engine
        )
        using_external_audio = True
    elif cfg["source_mode"] == "DUAL_EN_AB":
        seg_wavs, seg_durs, voice_master_wav, voice_lbl = _synthesize_english_ab_segments(_qa_pairs, audio_dir, cfg, pure_engine)
        using_external_audio = False
    else:
        seg_wavs, seg_durs, voice_master_wav, voice_lbl = _synthesize_audiobook_segments(segments, audio_dir, cfg, pure_engine)
        using_external_audio = False

    total_dur = round(sum(seg_durs), 3)

    # 2) Stage Routing: DRAFT = เจนภาพ CF FLUX + IQC Grid + Export draft-assets | FINAL = ข้ามเจนภาพ & ข้าม IQC Grid 100%
    _qc_audio_lbl = "DISABLED"
    _qc_vis_lbl = "DISABLED"
    prompts: List[str] = []
    is_history_mode = cfg["source_mode"] == "PROMPT_HISTORY"
    is_en_ab_mode = cfg["source_mode"] == "DUAL_EN_AB"
    active_qc_profile = "HISTORY" if is_history_mode else ("ENGLISH_DIALOGUE" if is_en_ab_mode else "")

    if not plan["run_image_generation"]:
        shot_jpgs = list(draft_shot_jpgs)
        n_images = len(shot_jpgs)
        ok_count = len(shot_jpgs)
        _qc_audio_lbl = f"SKIPPED (FINAL/{audio_source})"
        _qc_vis_lbl = f"SKIPPED (Reused DRAFT #{cfg['draft_run_id']}, {ok_count} QC-passed shots)"
        print(
            f"[{_bkk_ts()}] ⏭️ [FINAL Mode] ใช้ภาพที่ผ่าน QC จาก Draft Run #{cfg['draft_run_id']} ({ok_count} ภาพ | "
            f"คำนวณจังหวะภาพใหม่ ~{total_dur / max(1, ok_count):.1f}s/ภาพ สำหรับเสียงจริง {total_dur:.1f}s) "
            f"— ข้ามการเจนภาพและข้าม IQC Grid 100%",
            flush=True,
        )
        (HF_PROJECT_DIR / "qc_report.json").write_text(
            json.dumps(
                {
                    "pipeline_mode": "FINAL",
                    "draft_run_id": cfg["draft_run_id"],
                    "audio_source": audio_source,
                    "audio_qc": {"skipped": True, "reason": f"FINAL_{audio_source}"},
                    "vision_qc": {"skipped": True, "reason": "FINAL_REUSED_DRAFT_ASSETS", "reused_shots": ok_count},
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    else:
        sec_per_img = max(5.0, float(cfg["seconds_per_image"]))
        n_needed = max(2, int(np.ceil(total_dur / sec_per_img)))
        n_images = min(int(cfg["max_images_cap"]), n_needed)
        print(
            f"🎨 เจนภาพประกอบ CF FLUX {n_images} ภาพ (ทุก ~{total_dur / max(1, n_images):.1f}s | ตั้งเป้า {sec_per_img:.0f}s/ภาพ, cap={cfg['max_images_cap']}) "
            f"({width}x{height}) สำหรับคลิปยาว {total_dur / 60.0:.2f} นาที...",
            flush=True,
        )
        _is_luktham_nature = _is_dual_qa_mode(cfg) or is_en_ab_mode
        prompts = _v126_plan_scene_matched_prompts(
            segments,
            seg_durs,
            n_images,
            pure_engine,
            is_landscape=is_land,
            is_book=(cfg["source_mode"] == "BOOK_FILE"),
            is_luktham_nature=_is_luktham_nature,
            visual_profile=("HISTORY" if is_history_mode else ""),
        )
        shots_dir = HF_PROJECT_DIR / "shots"
        shots_dir.mkdir(parents=True, exist_ok=True)
        _fb_frame = (
            ("wide 16:9 panoramic landscape composition with balanced horizon" if is_land else "vertical 9:16 portrait landscape illustration with balanced margins")
            if _is_luktham_nature else
            ("wide 16:9 horizontal storybook illustration with generous headroom" if is_land else "vertical 9:16 portrait storybook illustration")
        )
        if _is_luktham_nature:
            safe_fallback_p = (
                f"{LUKTHAM_NATURE_STYLE_PREFIX}, peaceful sunlit wildflower meadow and misty morning hills in gentle breeze, "
                f"{_fb_frame}, {LUKTHAM_NATURE_HARD_EXCLUSION}"
            )
        elif is_history_mode:
            safe_fallback_p = (
                f"{HISTORY_STYLE_PREFIX}, panoramic historical harbor with wooden sailing ships and stone arches at golden sunset, "
                f"{_fb_frame}, no text, no watermark, no letters"
            )
        elif cfg["source_mode"] == "BOOK_FILE":
            safe_fallback_p = (
                f"flat hand-drawn soft muted warm wax crayon and oil pastel storybook illustration on visible textured cream cotton sketchbook paper, "
                f"gentle smudged chalky pastel strokes and matte grainy edges, peaceful sunlit wildflower meadow in gentle morning breeze, "
                f"cozy muted earthy honey-amber and sage-green pastel palette, {_fb_frame}, no text, no watermark, no letters"
            )
        else:
            safe_fallback_p = (
                f"flat hand-drawn warm wax crayon and soft oil pastel picture-book illustration on visible textured cream cotton sketchbook paper, "
                f"gentle smudged chalky pastel strokes and matte grainy edges, tranquil ancient Indian forest clearing with sacred Bodhi tree, "
                f"glowing honey-amber earthen oil lamp, soft muted dusty-indigo twilight sky, {_fb_frame}, no text, no watermark, no letters"
            )
        ok_map: Dict[int, Path] = {}

        def _run_flux_batch(indices: List[int], workers: int, req_timeout: int) -> None:
            with ThreadPoolExecutor(max_workers=min(workers, max(1, len(indices)))) as pool:
                futs = {
                    pool.submit(
                        smc.generate_flux_image_failfast,
                        prompts[i - 1],
                        shots_dir / f"shot_{i:02d}.jpg",
                        (width, height),
                        i,
                        req_timeout,
                        safe_fallback_p,
                    ): i
                    for i in indices
                }
                for fut in as_completed(futs):
                    idx_s = futs[fut]
                    try:
                        if fut.result() and (shots_dir / f"shot_{idx_s:02d}.jpg").exists():
                            ok_map[idx_s] = shots_dir / f"shot_{idx_s:02d}.jpg"
                    except Exception as ex:
                        print(f"⚠️ [Shot #{idx_s}] {str(ex)[:70]}", flush=True)

        _run_flux_batch(list(range(1, n_images + 1)), workers=6, req_timeout=35)
        missing_shots = [i for i in range(1, n_images + 1) if i not in ok_map]
        if missing_shots:
            print(f"🔁 [CF FLUX Retry] เหลือ {len(missing_shots)} ภาพที่ยังไม่สำเร็จ -> รอ 2s แล้วลองใหม่ (2 workers)", flush=True)
            time.sleep(2.0)
            _run_flux_batch(missing_shots, workers=2, req_timeout=45)

        shot_jpgs = [ok_map[k] for k in sorted(ok_map.keys())]
        if not shot_jpgs:
            shot_jpgs = [_make_gradient_fallback_jpg(shots_dir / "fallback_01.jpg", width, height, seed=1)]
        ok_count = len(ok_map)
        print(f"✅ เจนภาพสำเร็จ {ok_count}/{n_images} ภาพ", flush=True)

        # 2.5) V13.7 Pre-Render AI QC Agent (IQC Grid Vision QC)
        if plan["run_iqc_grid"]:
            try:
                import audiobook_qc_agent as _qc_ag
                _qc_keys = list(pure_engine._get_gemini_keys() or [])
                _qc_pairs = cfg.get("_qa_pairs") or [("MALE", s) for s in segments]
                _qc_is_book = (cfg["source_mode"] == "BOOK_FILE")
                _qc_vn = str(cfg.get("voice_name") or "Charon").strip()
                _qc_is_fem = _qc_vn.lower() in ("aoede", "kore", "leda", "zephyr")
                _qc_vmap = {
                    "MOM": ("Vindemiatrix", "th-TH-PremwadeeNeural", "Warm, gentle, loving Thai mother speaking softly and clearly to her child"),
                    "SON": ("Orus", "th-TH-NiwatNeural", "Polite, earnest young Thai man asking his mother a heartfelt question"),
                    "MALE": (_qc_vn if not _qc_is_book else "Charon", "th-TH-AcharaNeural" if (not _qc_is_book and _qc_is_fem) else "th-TH-NiwatNeural", "Warm, calm, grounded Thai narrator speaking steadily"),
                }
                _qc_is_dual_qa = _is_dual_qa_mode(cfg)

                def _qc_resynth_one(seg_i: int):
                    if is_en_ab_mode:
                        spk_e, txt_e = _qc_pairs[seg_i] if seg_i < len(_qc_pairs) else ("A", segments[seg_i])
                        is_last_e = seg_i == len(segments) - 1
                        nxt_e = _qc_pairs[seg_i + 1][0] if (seg_i + 1 < len(_qc_pairs)) else ""
                        pad_e = 1.15 if is_last_e else (0.65 if nxt_e != spk_e else 0.40)
                        out_e, dur_e, _ = _synthesize_single_english_ab_turn(
                            seg_i + 1,
                            spk_e,
                            txt_e,
                            seg_wavs[seg_i],
                            pad_e,
                            str(cfg.get("cefr_level") or "B1"),
                            str(cfg.get("tts_engine_mode") or "GEMINI_FIRST").upper(),
                            _qc_keys,
                            pure_engine,
                        )
                        return out_e, dur_e
                    spk_i, txt_i = _qc_pairs[seg_i] if seg_i < len(_qc_pairs) else ("MOM", segments[seg_i])
                    gv_i, ev_i, hint_i = _qc_vmap.get(spk_i, _qc_vmap["MOM"])
                    tts_txt_q = _normalize_dual_qa_tts_text(txt_i, pure_engine) if _qc_is_dual_qa else pure_engine._normalize_dharma_tts_text(txt_i)
                    out_w = seg_wavs[seg_i]
                    sp_v = float(cfg.get("voice_speed") or 0.95)
                    pad_q = (
                        _dual_qa_pad_tail(_qc_pairs, seg_i)
                        if _qc_is_dual_qa else
                        (1.25 if seg_i == len(segments) - 1 else (0.75 if (seg_i + 1 < len(_qc_pairs) and _qc_pairs[seg_i + 1][0] != spk_i) else 0.45))
                    )
                    raw_w = out_w.with_name(f"_qc_raw_{seg_i + 1:03d}.wav")
                    ok_q = False
                    if _qc_keys and (time.time() >= _TTS_PAUSE_UNTIL):
                        rot_k = _qc_keys[(seg_i + 2) % len(_qc_keys):] + _qc_keys[:(seg_i + 2) % len(_qc_keys)]
                        if pure_engine._try_gemini_tts_chunk(tts_txt_q, gv_i, rot_k, raw_w, hint_i) and raw_w.exists() and raw_w.stat().st_size > 2000:
                            if _qc_is_dual_qa:
                                _postprocess_dual_qa_audio(raw_w, out_w, speed=sp_v, pad_tail=pad_q, is_gemini=True)
                            else:
                                af_q = smc.build_thai_tts_audio_filter(trim_silence=True, speed=sp_v, pad_tail=pad_q)
                                smc.postprocess_tts_to_wav(raw_w, out_w, af_filter=af_q)
                            raw_w.unlink(missing_ok=True)
                            ok_q = True
                    if not ok_q:
                        raw_w.unlink(missing_ok=True)
                        pct_q = int(round((sp_v - 1.0) * 100))
                        edge_mp3_q = out_w.with_name(f"_qc_edge_{seg_i + 1:03d}.mp3")
                        subprocess.run(
                            [sys.executable, "-m", "edge_tts", "--voice", ev_i, f"--rate={pct_q:+d}%", "--text", tts_txt_q, "--write-media", str(edge_mp3_q)],
                            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90,
                        )
                        if _qc_is_dual_qa:
                            _postprocess_dual_qa_audio(edge_mp3_q, out_w, speed=sp_v, pad_tail=pad_q, is_gemini=False)
                        else:
                            af_qe = smc.build_thai_tts_audio_filter(trim_silence=False, speed=1.0, pad_tail=pad_q)
                            smc.postprocess_tts_to_wav(edge_mp3_q, out_w, af_filter=af_qe)
                        edge_mp3_q.unlink(missing_ok=True)
                    return out_w, pure_engine._probe_duration(out_w)

                if using_external_audio or not plan["run_audio_qc"]:
                    _qc_audio = {
                        "skipped": True,
                        "reason": audio_source,
                        "total_segments": len(seg_wavs),
                        "initial_failed": 0,
                        "repaired": [],
                        "still_bad": [],
                    }
                    print(f"ℹ️ [Audio QC] ข้ามการเจนซ่อมเสียง (audio_source={audio_source})", flush=True)
                else:
                    _qc_audio = _qc_ag.qc_and_repair_audio_segments(
                        seg_wavs, seg_durs, segments, resynth_fn=_qc_resynth_one, max_retries=2, qc_profile=active_qc_profile
                    )
                    if _qc_audio.get("repaired"):
                        smc.concat_wav_files(seg_wavs, voice_master_wav, list_file=audio_dir / "_concat_voice.txt")
                        total_dur = round(sum(seg_durs), 3)

                _qc_buckets = _v126_build_time_window_buckets(segments, seg_durs, len(shot_jpgs), max_excerpt=220)
                if _qc_is_dual_qa or is_en_ab_mode:
                    _qc_frame = "wide 16:9 panoramic landscape composition with balanced horizon" if is_land else "vertical 9:16 portrait landscape illustration with balanced margins"
                    _qc_style = f"{_qc_frame}, {LUKTHAM_NATURE_HARD_EXCLUSION}"
                    _qc_fb = safe_fallback_p
                elif is_history_mode:
                    _qc_frame = "wide 16:9 panoramic historical composition with generous headroom" if is_land else "vertical 9:16 portrait historical illustration"
                    _qc_style = f"painterly oil pastel and historical oil painting texture, authentic period architecture and lighting, {_qc_frame}, no text, no watermark, no letters"
                    _qc_fb = safe_fallback_p
                else:
                    _qc_frame = "wide 16:9 horizontal storybook illustration with generous headroom" if is_land else "vertical 9:16 portrait storybook illustration"
                    _qc_style = (
                        f"chalky matte pastel crayon strokes, textured cream cotton paper grain, cozy earthy pastel tones, gentle warm lighting, {_qc_frame}, no text, no watermark, no letters"
                        if _qc_is_book else
                        f"chalky matte pastel crayon strokes, textured cream cotton paper grain, ancient Indian forest monastery and Bodhi tree, warm amber oil lamp and dusty-indigo twilight, {_qc_frame}, no text, no watermark, no letters"
                    )
                    _qc_fb = (
                        f"flat hand-drawn soft muted warm wax crayon storybook illustration of a peaceful sunlit wildflower meadow on cream paper, {_qc_frame}, no text, no watermark, no letters"
                        if _qc_is_book else safe_fallback_p
                    )
                _qc_vis = _qc_ag.qc_and_repair_shots_vision(
                    shot_jpgs, _qc_buckets, _qc_style, _qc_fb,
                    is_book=_qc_is_book,
                    width=width, height=height,
                    keys=_qc_keys, smc=smc, max_rounds=3, max_repairs_per_round=15,
                    is_luktham_nature=(_qc_is_dual_qa or is_en_ab_mode),
                    qc_profile=active_qc_profile,
                )
                (HF_PROJECT_DIR / "qc_report.json").write_text(
                    json.dumps({"pipeline_mode": pipeline_mode, "qc_profile": active_qc_profile, "audio_qc": _qc_audio, "vision_qc": _qc_vis}, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                _qc_audio_lbl = (
                    f"SKIPPED ({audio_source})"
                    if (using_external_audio or not plan["run_audio_qc"]) else
                    f"ตรวจ {_qc_audio.get('total_segments', 0)} ท่อน | ซ่อมผ่าน {len(_qc_audio.get('repaired') or [])} | ค้างเสีย {len(_qc_audio.get('still_bad') or [])}"
                )
                _qc_errs = "; ".join(_qc_vis.get("api_errors") or [])[:120]
                _qc_vis_lbl = (
                    f"{_qc_vis.get('status', 'UNKNOWN')} | กริด {_qc_vis.get('grids_ok', 0)}/{_qc_vis.get('grids_total', 0)} "
                    f"| ตรวจจริง {_qc_vis.get('checked', 0)}/{_qc_vis.get('total_shots', len(shot_jpgs))} ภาพ "
                    f"| เจนซ่อม {_qc_vis.get('repaired_count', 0)} | ค้างไม่ผ่าน {len(_qc_vis.get('still_bad') or [])}"
                    + (f" | err={_qc_errs}" if _qc_errs else "")
                )
            except Exception as _qce:
                _err_msg = f"{type(_qce).__name__}: {str(_qce)[:160]}"
                _qc_audio_lbl = f"ERROR ({_err_msg[:80]})"
                _qc_vis_lbl = f"ERROR ({_err_msg[:80]})"
                print(f"⚠️ [V13.5 AI QC Error] {_err_msg}", flush=True)
                try:
                    (HF_PROJECT_DIR / "qc_report.json").write_text(json.dumps({"error": _err_msg}, ensure_ascii=False, indent=2), encoding="utf-8")
                except Exception:
                    pass

        # 2.8) Export QC-passed images + storyboard.json for 30-day GitHub Actions Artifact (`draft-assets-<run_id>`)
        if plan["export_draft_bundle"] and cfg["source_mode"] == "BOOK_FILE":
            storyboard_payload = {
                "pipeline_mode": "DRAFT",
                "draft_run_id": run_id_env,
                "episode_id": ep_code,
                "title": title,
                "sutta_ref": sutta_ref,
                "principle": principle,
                "source_mode": cfg["source_mode"],
                "book_file": book_name_recorded,
                "part_idx": part_idx,
                "total_parts": total_parts,
                "next_label": next_label,
                "aspect_ratio": cfg["aspect_ratio"],
                "width": width,
                "height": height,
                "draft_duration_sec": total_dur,
                "narration_text": narration_text,
                "segments": segments,
                "prompts": prompts,
                "qc_vision_summary": _qc_vis_lbl,
            }
            export_draft_bundle(Path(cfg["draft_assets_dir"]), storyboard_payload, shot_jpgs)

    # 3) มิกซ์เสียงพากย์ + เพลงคลอ
    master_audio_wav = pure_engine._build_master_audio_wav(
        HF_PROJECT_DIR, audio_dir, total_dur, bgm_vol=float(cfg["bgm_volume"])
    )

    # 4) เรนเดอร์ MP4 คลิปยาว + Branding (`intro_cover.png` / `logo_luktham_maetob.png`) + ซับซิงก์ตามคลื่นเสียงจริง
    branding_assets = resolve_branding_assets(
        cfg.get("branding_dir", "assets/branding"),
        work_dir=HF_PROJECT_DIR,
        width=width,
        height=height,
    )
    final_mp4 = REPO_ROOT / f"tripitaka_{ep_code.lower()}.mp4"
    _render_long_video_ffmpeg(
        segments,
        seg_durs,
        shot_jpgs,
        master_audio_wav,
        final_mp4,
        cfg,
        pure_engine,
        HF_PROJECT_DIR,
        seg_wavs=seg_wavs,
        branding=branding_assets,
    )
    mb = final_mp4.stat().st_size / (1024 * 1024)
    print(
        f"[{_bkk_ts()}] 🎉 [V14.0 {pipeline_mode} Done] {final_mp4.name} | {total_dur / 60.0:.2f} นาที ({total_dur:.1f}s) "
        f"| {mb:.1f} MB | {width}x{height}@{cfg['fps']}fps",
        flush=True,
    )

    # 5) เขียน meta.json + SKIP_HF_RENDER=true เพื่อให้ deliver_tripitaka_clip.py ส่ง Telegram/Drive ต่อทันที
    if cfg["source_mode"] == "BOOK_FILE":
        hashtags_val = "#หนังสือเสียงธรรมะ #พระไตรปิฎก #ธรรมะ"
        eff_meta_mode = pipeline_mode
    elif is_history_mode:
        hashtags_val = "#ประวัติศาสตร์ #สารคดีประวัติศาสตร์ #เล่าประวัติศาสตร์"
        eff_meta_mode = "DRAFT" if (cfg["exec_stage"] == "DRAFT" or cfg.get("explicit_pipeline_mode") == "DRAFT") else "FULL"
    elif is_en_ab_mode:
        hashtags_val = f"#EnglishConversation #LearnEnglish #EnglishListening #CEFR{cfg.get('cefr_level', 'B1')}"
        eff_meta_mode = "DRAFT" if (cfg["exec_stage"] == "DRAFT" or cfg.get("explicit_pipeline_mode") == "DRAFT") else "FULL"
    else:
        hashtags_val = "#พระไตรปิฎก #อ่านตรงฉบับ #SuttaCentral"
        eff_meta_mode = "DRAFT" if (cfg["exec_stage"] == "DRAFT" or cfg.get("explicit_pipeline_mode") == "DRAFT") else "FULL"

    meta_obj = {
        "pipeline_mode": eff_meta_mode,
        "run_id": run_id_env,
        "draft_run_id": cfg.get("draft_run_id", ""),
        "audio_source": audio_source,
        "episode_id": ep_code,
        "episode_code": ep_code,
        "title": title,
        "dharma_principle": principle,
        "sutta_ref": sutta_ref,
        "hashtags": hashtags_val,
        "story_mode": story_mode_val,
        "source_mode": cfg["source_mode"],
        "duration": total_dur,
        "duration_sec": total_dur,
        "total_duration": total_dur,
        "fps": int(cfg["fps"]),
        "width": width,
        "height": height,
        "audio_wav": str(master_audio_wav.resolve()),
        "final_mp4": str(final_mp4.resolve()),
        "already_rendered": True,
    }
    (HF_PROJECT_DIR / "meta.json").write_text(json.dumps(meta_obj, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_gh_env("SKIP_HF_RENDER", "true")

    # 6) บันทึก Cursor แยกตามโหมด
    if cfg["source_mode"] == "BOOK_FILE":
        if plan["advance_book_cursor"]:
            if cur_data:
                _save_book_cursor(cur_data)
        else:
            print(f"[{_bkk_ts()}] ⏸️ [DRAFT Mode] ยังไม่เลื่อน Book Cursor เพื่อรอเรนเดอร์ FINAL ของตอน {ep_code}", flush=True)
    elif cfg["source_mode"] in ("PROMPT_HISTORY", "DUAL_EN_AB"):
        if topic_cursor_path is not None:
            advance_and_save_channel_cursor(topic_cursor_path, cur_data, cfg, ep_code, title)
    else:
        if cur_data:
            trip_mod.save_cursor(cur_data)

    pure_engine._log_to_dharma_sheet(script_obj, f"[{pipeline_mode}] {voice_lbl}")

    gh_sum = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if gh_sum:
        try:
            lines = [
                f"## 🎧 สรุปการผลิตหนังสือเสียง ({pipeline_mode} Mode — V14.0)",
                "| รายการ | ข้อมูล |",
                "| :--- | :--- |",
                f"| **โหมด / Run ID** | `{pipeline_mode}` (Run ID: `{run_id_env or '-'}` / Draft Source: `{cfg.get('draft_run_id') or '-'}`) |",
                f"| **รหัสตอน / ชื่อเรื่อง** | `{ep_code}` — {title} |",
                f"| **แหล่งข้อมูล** | `{cfg['source_mode']}` (VERBATIM 100%) |",
                f"| **ความยาว / ขนาดไฟล์** | {total_dur / 60.0:.2f} นาที ({total_dur:.1f}s) / {mb:.1f} MB |",
                f"| **สัดส่วนภาพ / เฟรมเรต** | {width}x{height} @ {cfg['fps']} fps ({ok_count}/{n_images} ภาพ) |",
                f"| **เสียงพากย์ (`{audio_source}`)** | {voice_lbl} |",
                f"| **Audio QC** | {_qc_audio_lbl} |",
                f"| **Vision QC (IQC Grid)** | {_qc_vis_lbl} |",
                f"| **⏭️ รอบถัดไป** | `{next_label}` |",
                "",
            ]
            with open(gh_sum, "a", encoding="utf-8") as sf:
                sf.write("\n".join(lines) + "\n")
        except Exception:
            pass

# === [V12.5 DUAL_VOICE_AUDIOBOOK_ADDON] ===
COZY_BOOK_VISUAL_PROMPTS = [
    "soft muted warm wax crayon and oil pastel storybook illustration of a peaceful wildflower meadow swaying in gentle morning breeze on textured cream paper",
    "soft muted warm pastel crayon illustration of a cozy sunlit wooden table with a warm ceramic teacup beside a garden window, hand-drawn textured paper grain",
    "gentle muted warm colored-pencil and crayon illustration of a sunlit green valley with pastel wildflowers at sunrise, calm healing storybook art",
    "cozy muted warm crayon storybook illustration of a quiet wooden porch overlooking a calm lotus pond and garden flowers in soft golden light",
    "warm muted oil pastel illustration of soft sunbeams filtering through gentle green leaves of a sheltering tree, earthy pastel colors, textured cream paper",
    "soft warm muted crayon illustration of blooming cosmos and daisies bathed in gentle amber twilight, dreamy hand-drawn storybook aesthetic",
    "peaceful muted pastel crayon illustration of a winding garden path lined with wildflowers toward a warm sunrise horizon, gentle grain",
    "serene muted warm crayon storybook illustration of a calm lake reflecting pastel peach and soft gold sunset clouds, quiet meditative mood",
    "cozy warm muted wax crayon illustration of a sunlit reading corner with linen curtains and potted plants, peaceful afternoon glow",
    "gentle muted oil pastel illustration of fresh green leaves glistening after light rain with soft golden sun breaking through clouds",
    "warm muted crayon storybook illustration of a small green seedling growing in rich soil watered gently under soft morning light",
    "peaceful muted pastel crayon illustration of a quiet riverside with gentle flowing water and warm overhanging willow branches",
]

LUKTHAM_NATURE_STYLE_PREFIX = (
    "oil pastel and oil painting illustration, soft crayon texture, visible gentle brushstrokes, "
    "warm comforting storybook atmosphere, soft natural lighting"
)

LUKTHAM_NATURE_HARD_EXCLUSION = (
    "pure peaceful ambient nature scenery only, no people, no human figures, no silhouettes, no hands, no faces, "
    "no animals, no birds, no cats, no dogs, no insects, no text, no watermark, no letters"
)

LUKTHAM_NATURE_VISUAL_PROMPTS = [
    "misty morning hills bathed in soft golden sunrise light with rolling pastel valleys and gentle drifting clouds",
    "warm sunlight filtering softly through lush green tree canopies onto a quiet forest floor dusted with moss",
    "calm mirror-like river and peaceful lotus pond reflecting pastel amber and soft rose twilight sky",
    "gentle wildflower meadow with cosmos, daisies, and soft meadow grasses swaying in a warm morning breeze",
    "vast golden hour sky with glowing peach, honey-amber, and lavender clouds floating above distant tranquil mountains",
    "quiet winding stone garden path bordered by blooming wildflowers and sunlit foliage leading into calm trees",
    "soft glistening rain droplets resting on fresh green leaves beneath gentle dappled sunlight after a light shower",
    "warm sunset clouds mirrored across a still mountain lake framed by soft weeping willow branches",
    "serene empty wooden bench resting peacefully beneath a wide sheltering tree in a sunlit blooming garden",
    "tranquil sunlit bamboo grove with warm diagonal morning light beams and soft misty background foliage",
    "peaceful riverside meadow at dawn with gentle ripples on clear water and warm earthy golden grass",
    "soft pastel autumn hillside with warm amber and sage-green trees glowing under calm late-afternoon sunlight",
]


_QA_HEADING_PREFIXES = ("บทที่ ", "เรื่องใกล้ตัว", "ธรรมะที่อยู่ในเรื่องนี้", "ชวนลูก", "ก่อนจบบท", "คำที่แม่ฝากไว้")


def _is_dual_qa_mode(cfg: Dict[str, Any]) -> bool:
    return (
        str(cfg.get("source_mode") or "").upper() == "BOOK_FILE"
        and str(cfg.get("voice_mode") or "").upper().startswith("DUAL")
    )


def _is_qa_heading(text: str) -> bool:
    first_ln = str(text or "").strip().splitlines()[0].strip() if str(text or "").strip() else ""
    return bool(first_ln) and any(first_ln.startswith(h) for h in _QA_HEADING_PREFIXES) and len(first_ln) <= 90


def _normalize_dual_qa_tts_text(raw_seg: str, pure_engine: Any) -> str:
    """Preserve paragraph breaks as double newlines for natural breathing pauses in DUAL_MOM_SON TTS."""
    lines = [ln.strip() for ln in str(raw_seg or "").splitlines() if ln.strip()]
    if len(lines) <= 1:
        return pure_engine._normalize_dharma_tts_text(raw_seg)
    norm_lines = [pure_engine._normalize_dharma_tts_text(ln) for ln in lines]
    norm_lines = [ln for ln in norm_lines if ln]
    return "\n\n".join(norm_lines)


def _dual_qa_pad_tail(pairs: List[Tuple[str, str]], idx_0: int) -> float:
    """Natural conversational pause timing specifically for DUAL_MOM_SON (ลูกถาม-แม่ตอบ)."""
    if idx_0 >= len(pairs) - 1:
        return 1.50
    cur_spk, _cur_txt = pairs[idx_0]
    nxt_spk, nxt_txt = pairs[idx_0 + 1]
    if cur_spk != nxt_spk:
        # Mom takes a warm, unhurried beat after Son's question before answering
        return 1.00 if (cur_spk == "SON" and nxt_spk == "MOM") else 0.90
    if _is_qa_heading(nxt_txt):
        return 0.95
    return 0.60


def _finish_dual_qa_wav_pcm(
    wav_path: Path,
    pad_tail: float,
    lead_sil: float = 0.045,
    trim_thresh_db: float = -54.0,
    keep_head_ms: float = 80.0,
    keep_tail_ms: float = 260.0,
    fade_in_ms: float = 35.0,
    max_fade_out_ms: float = 90.0,
) -> None:
    """Zero-pop, tail-safe PCM post-processing for DUAL_MOM_SON segments.
    - Removes DC bias so splice boundaries never pop.
    - Trims only dead silence below -54 dB while preserving 80ms intake & 260ms natural Thai decay tail.
    - Applies raised-cosine (Hann) fade-in and tail-only fade-out to exact 0.0000 before appending digital silence.
    """
    import array as _arr
    import math as _math
    import wave as _wave

    with _wave.open(str(wav_path), "rb") as wf:
        ch = wf.getnchannels() or 1
        sw = wf.getsampwidth()
        sr = wf.getframerate() or 44100
        raw = wf.readframes(wf.getnframes())

    if sw != 2 or not raw:
        return

    use_np = hasattr(np, "frombuffer") and hasattr(np, "cos") and hasattr(np, "linspace")
    win = max(1, int(round(sr * 0.010)))  # 10ms RMS frames
    thresh = 10.0 ** (trim_thresh_db / 20.0)
    keep_head = int(round(sr * (keep_head_ms / 1000.0)))
    keep_tail = int(round(sr * (keep_tail_ms / 1000.0)))
    lead_n = max(0, int(round(sr * max(0.0, lead_sil))))
    tail_n = max(0, int(round(sr * max(0.0, pad_tail))))

    if use_np:
        arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        if ch > 1:
            n_fr = len(arr) // ch
            arr = arr[: n_fr * ch].reshape(n_fr, ch).mean(axis=1)
        n = len(arr)
        if n < 16:
            return

        # 1) Remove any residual DC offset
        arr = arr - float(np.mean(arr))

        # 2) Ultra-gentle RMS dead-air trim (-54 dB) keeping full onset & Thai final-particle decay
        n_win = n // win
        pre_avail = 0
        post_avail = 0
        if n_win >= 2:
            blk = arr[: n_win * win].reshape(n_win, win)
            rms = np.sqrt(np.mean(blk * blk, axis=1) + 1e-12)
            active = np.nonzero(rms >= thresh)[0]
            if len(active) > 0:
                first_active = int(active[0]) * win
                last_active = min(n, (int(active[-1]) + 1) * win)
                s0 = max(0, first_active - keep_head)
                s1 = min(n, last_active + keep_tail)
                if s1 - s0 >= int(sr * 0.15):
                    pre_avail = first_active - s0
                    post_avail = s1 - last_active
                    arr = arr[s0:s1].copy()
                else:
                    pre_avail = first_active
                    post_avail = n - last_active

        m = len(arr)
        # 3) Raised-cosine (Hann half-window) fade-in & tail-only fade-out -> exact 0.0 at both edges
        fi_n = min(m // 4, max(int(sr * 0.020), min(int(sr * (fade_in_ms / 1000.0)), max(int(sr * 0.025), pre_avail))))
        if fi_n > 1:
            t_in = np.linspace(0.0, _math.pi, fi_n, endpoint=False, dtype=np.float32)
            arr[:fi_n] *= 0.5 * (1.0 - np.cos(t_in))

        fo_target = min(int(sr * (max_fade_out_ms / 1000.0)), max(int(sr * 0.020), post_avail))
        fo_n = min(m // 4, max(int(sr * 0.020), fo_target))
        if fo_n > 1:
            t_out = np.linspace(_math.pi / float(fo_n), _math.pi, fo_n, dtype=np.float32)
            arr[m - fo_n :] *= 0.5 * (1.0 + np.cos(t_out))

        # 4) Prepend/append exact digital-zero silence after loudnorm & fades
        pcm_body = np.clip(np.rint(arr * 32767.0), -32767, 32767).astype(np.int16)
        out_pcm = np.concatenate([
            np.zeros(lead_n, dtype=np.int16),
            pcm_body,
            np.zeros(tail_n, dtype=np.int16),
        ])
        out_bytes = out_pcm.tobytes()
    else:
        pcm = _arr.array("h")
        pcm.frombytes(raw)
        if ch > 1:
            mono = [sum(pcm[i + c] for c in range(ch)) / float(ch * 32768.0) for i in range(0, len(pcm) - ch + 1, ch)]
        else:
            mono = [v / 32768.0 for v in pcm]
        n = len(mono)
        if n < 16:
            return

        mean_dc = sum(mono) / float(n)
        if abs(mean_dc) > 1e-6:
            mono = [v - mean_dc for v in mono]

        first_active = 0
        last_active = n
        found = False
        for st in range(0, n, win):
            en = min(n, st + win)
            rms_v = _math.sqrt(sum(v * v for v in mono[st:en]) / float(max(1, en - st)))
            if rms_v >= thresh:
                if not found:
                    first_active = st
                    found = True
                last_active = en

        pre_avail = 0
        post_avail = 0
        if found:
            s0 = max(0, first_active - keep_head)
            s1 = min(n, last_active + keep_tail)
            if s1 - s0 >= int(sr * 0.15):
                pre_avail = first_active - s0
                post_avail = s1 - last_active
                mono = mono[s0:s1]
            else:
                pre_avail = first_active
                post_avail = n - last_active

        m = len(mono)
        fi_n = min(m // 4, max(int(sr * 0.020), min(int(sr * (fade_in_ms / 1000.0)), max(int(sr * 0.025), pre_avail))))
        for i in range(fi_n):
            g = 0.5 * (1.0 - _math.cos(_math.pi * i / float(max(1, fi_n))))
            mono[i] *= g

        fo_target = min(int(sr * (max_fade_out_ms / 1000.0)), max(int(sr * 0.020), post_avail))
        fo_n = min(m // 4, max(int(sr * 0.020), fo_target))
        for i in range(fo_n):
            idx_t = m - fo_n + i
            g = 0.5 * (1.0 + _math.cos(_math.pi * (i + 1) / float(max(1, fo_n))))
            mono[idx_t] *= g

        out_arr = _arr.array("h", [0] * lead_n)
        out_arr.extend(max(-32767, min(32767, int(round(v * 32767.0)))) for v in mono)
        out_arr.extend([0] * tail_n)
        out_bytes = out_arr.tobytes()

    with _wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(out_bytes)


def _postprocess_dual_qa_audio(src_audio: Path, out_wav: Path, speed: float, pad_tail: float, is_gemini: bool) -> None:
    """Process a single DUAL_MOM_SON TTS clip without aggressive silenceremove and with zero-pop boundaries."""
    filters = ["highpass=f=85"]
    if is_gemini:
        # 15ms raw-tail micro-declick + 140ms cushion before atempo ensures WSOLA never clicks or clips the final Thai syllable
        filters.append("areverse,afade=t=in:st=0:d=0.015:curve=hsin,areverse")
        if abs(speed - 1.0) > 0.005:
            filters.append("apad=pad_dur=0.14")
            filters.append(f"atempo={speed:.2f}")
    filters.append("loudnorm=I=-15:TP=-1.5:LRA=11")
    af = ",".join(filters)
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(src_audio), "-af", af, "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le", str(out_wav)],
        check=True,
    )
    _finish_dual_qa_wav_pcm(out_wav, pad_tail=pad_tail)


def _v125_split_qa_segments(text: str, voice_mode: str = "DUAL_MOM_SON", max_chars: int = 320) -> List[Tuple[str, str]]:
    # V13.1 + V13.8 + V13.9: ตัดคำนำหน้าทุกแบบ (ลูก:/แม่:/ลูกถาม:/แม่ตอบ:/แม่ถาม:/ลูกตอบ:/คุณแม่:/คุณลูก:) + สลับเสียงแม่-ลูกอัตโนมัติ
    # ในโหมด DUAL_MOM_SON: ไม่แปะหัวข้อไว้ท้ายย่อหน้าก่อนหน้า และคงจังหวะขึ้นย่อหน้า (\n) ไว้ให้ TTS หายใจเป็นธรรมชาติ
    vm = str(voice_mode or "DUAL_MOM_SON").upper()
    is_dual = vm.startswith("DUAL")
    cleaned = _clean_text(text)
    # แยกคำนำหน้าผู้พูดที่อาจติดอยู่กลางบรรทัด (เช่น "...เสมอ ลูก: พอจะ...") ออกเป็นท่อนใหม่ทันที
    cleaned = re.sub(
        r"(?<!\n)[ \t]+(?=(?:\*\*|\[)?(?:ลูกถาม|ลูกตอบ|ลูกชาย|ลูกสาว|ลูกพูด|คุณลูก|ผู้ถาม|ลูก|แม่ตอบ|แม่ถาม|แม่พูด|คุณแม่ตอบ|คุณแม่|ผู้ตอบ|แม่)(?:\*\*|\])?\s*[:：])",
        "\n",
        cleaned,
    )
    paras = [p.strip() for p in re.split(r"\n+", cleaned) if p.strip()]
    cur_spk = "MALE" if vm.startswith("SINGLE_MALE") else "MOM"
    tagged: List[Tuple[str, str]] = []
    hdr_skip = re.compile(r"^(?:ลูกถาม\s*[–—-]\s*แม่ตอบ|แม่ถาม\s*[–—-]\s*ลูกตอบ|ถาม\s*[–—-]\s*ตอบ|[\-_—–=•·*~\s]{3,})$")
    son_prefix = re.compile(r"^(?:[-*•]\s*)?(?:\*\*|\[)?(?:ลูกถาม|ลูกตอบ|ลูกชาย|ลูกสาว|ลูกพูด|คุณลูก|ผู้ถาม|ลูก)(?:\*\*|\])?\s*[:：]\s*")
    mom_prefix = re.compile(r"^(?:[-*•]\s*)?(?:\*\*|\[)?(?:แม่ตอบ|แม่ถาม|แม่พูด|คุณแม่ตอบ|คุณแม่|ผู้ตอบ|แม่)(?:\*\*|\])?\s*[:：]\s*")
    son_greet = re.compile(r"^(?:แม่จ๋า|คุณแม่จ๋า|แม่ครับ|แม่คะ|คุณแม่ครับ|คุณแม่คะ)")
    mom_greet = re.compile(r"^(?:ลูกจ๋า|ลูกแม่|ลูกครับ|ลูกคะ)")

    for p in paras:
        if hdr_skip.match(p):
            continue
        if son_prefix.match(p):
            if is_dual:
                cur_spk = "SON"
            p = son_prefix.sub("", p).strip()
        elif mom_prefix.match(p):
            if is_dual:
                cur_spk = "MOM"
            p = mom_prefix.sub("", p).strip()
        elif is_dual:
            if son_greet.match(p):
                cur_spk = "SON"
            elif mom_greet.match(p) or any(p.startswith(h) for h in _QA_HEADING_PREFIXES):
                cur_spk = "MOM"
        if p:
            tagged.append((cur_spk, p))

    out: List[Tuple[str, str]] = []
    joiner = "\n" if is_dual else " "
    for spk, p in tagged:
        pieces = split_text_for_tts(p, max_chars=max_chars)
        for pc in pieces:
            # In DUAL mode, never glue a new section heading onto the tail of the previous paragraph
            starts_new_section = is_dual and _is_qa_heading(pc)
            if (
                out
                and out[-1][0] == spk
                and not starts_new_section
                and len(out[-1][1]) + len(joiner) + len(pc) <= max_chars
            ):
                out[-1] = (spk, out[-1][1] + joiner + pc)
            else:
                out.append((spk, pc))
    return out

_v124_orig_plan_visuals = _plan_visual_prompts_zero_llm
def _plan_visual_prompts_zero_llm(n_images: int, is_landscape: bool, is_luktham_nature: Optional[bool] = None) -> List[str]:
    cfg = resolve_runtime_cfg()
    use_luktham = _is_dual_qa_mode(cfg) if is_luktham_nature is None else bool(is_luktham_nature)
    if use_luktham:
        import shared_media_core as smc

        n_images = max(2, int(n_images))
        frame_tag = (
            "wide 16:9 panoramic landscape composition with balanced horizon"
            if is_landscape else
            "vertical 9:16 portrait landscape illustration with balanced margins"
        )
        chosen = list(LUKTHAM_NATURE_VISUAL_PROMPTS)
        random.shuffle(chosen)
        return [
            smc.compose_flux_prompt(
                chosen[i % len(chosen)],
                style_prefix=LUKTHAM_NATURE_STYLE_PREFIX,
                tail_parts=[frame_tag, LUKTHAM_NATURE_HARD_EXCLUSION],
                max_len=910,
                strip_photo_terms=True,
            )
            for i in range(n_images)
        ]
    if cfg.get("source_mode") == "PROMPT_HISTORY" and not use_luktham:
        import shared_media_core as smc

        n_images = max(2, int(n_images))
        frame_tag = "wide 16:9 panoramic historical composition with generous headroom" if is_landscape else "vertical 9:16 portrait historical illustration"
        chosen = list(HISTORY_FALLBACK_VISUAL_PROMPTS)
        random.shuffle(chosen)
        return [
            smc.compose_flux_prompt(
                chosen[i % len(chosen)],
                style_prefix=HISTORY_STYLE_PREFIX,
                tail_parts=[frame_tag, "no text, no watermark, no letters"],
                max_len=910,
                strip_photo_terms=True,
            )
            for i in range(n_images)
        ]
    if cfg.get("source_mode") == "BOOK_FILE":
        import shared_media_core as smc

        n_images = max(2, int(n_images))
        frame_tag = "wide 16:9 horizontal storybook illustration with generous headroom" if is_landscape else "vertical 9:16 portrait storybook illustration"
        style_prefix = "flat hand-drawn pastel wax crayon and colored pencil picture-book illustration on textured cream cotton sketchbook paper"
        style_suffix = (
            f"gentle smudged chalky waxy pastel strokes and matte grainy edges, cozy warm honey-amber, soft peach, cream, and sage green palette, "
            f"modest comfortable full-sleeve cotton clothing if small distant figures appear, relaxed empty hands at sides, {frame_tag}, no text, no watermark, no letters"
        )
        chosen = list(COZY_BOOK_VISUAL_PROMPTS)
        random.shuffle(chosen)
        return [
            smc.compose_flux_prompt(chosen[i % len(chosen)], style_prefix=style_prefix, tail_parts=[style_suffix], max_len=910, strip_photo_terms=True)
            for i in range(n_images)
        ]
    return _v124_orig_plan_visuals(n_images, is_landscape)


_v124_orig_synth = _synthesize_audiobook_segments
def _synthesize_audiobook_segments(segments: List[str], audio_dir: Path, cfg: Dict[str, Any], pure_engine: Any) -> Tuple[List[Path], List[float], Path, str]:
    global _TTS_FAIL_STREAK, _TTS_PAUSE_UNTIL
    vm = str(cfg.get("voice_mode") or "DUAL_MOM_SON").upper()
    if cfg.get("source_mode") != "BOOK_FILE":
        return _v124_orig_synth(segments, audio_dir, cfg, pure_engine)

    is_dual_qa = _is_dual_qa_mode(cfg)
    # ใช้รายชื่อคู่ (speaker, text) ที่เก็บไว้ใน cfg["_qa_pairs"] ถ้ามี
    pairs: List[Tuple[str, str]] = cfg.get("_qa_pairs") or [("MOM" if not vm.startswith("SINGLE_MALE") else "MALE", s) for s in segments]
    audio_dir.mkdir(parents=True, exist_ok=True)
    keys = pure_engine._get_gemini_keys()
    speed = float(cfg.get("voice_speed") or 0.95)
    tts_mode = str(cfg.get("tts_engine_mode") or "GEMINI_FIRST").upper()
    pct = int(round((speed - 1.0) * 100))
    edge_rate = f"{pct:+d}%"

    voice_map = {
        "MOM": ("Vindemiatrix", "th-TH-PremwadeeNeural", "Warm, gentle, loving Thai mother speaking softly and clearly to her child"),
        "SON": ("Orus", "th-TH-NiwatNeural", "Polite, earnest young Thai man asking his mother a heartfelt question"),
        "MALE": ("Charon", "th-TH-NiwatNeural", "Warm, calm, grounded Thai male narrator speaking steadily"),
    }

    seg_wavs: List[Path] = []
    seg_durs: List[float] = []
    gem_hits = edge_hits = 0

    for idx, (spk, raw_seg) in enumerate(pairs, start=1):
        g_voice, e_voice, hint = voice_map.get(spk, voice_map["MOM"])
        tts_txt = _normalize_dual_qa_tts_text(raw_seg, pure_engine) if is_dual_qa else pure_engine._normalize_dharma_tts_text(raw_seg)
        out_wav = audio_dir / f"s{idx:03d}.wav"
        raw_wav = audio_dir / f"_raw_{idx:03d}.wav"
        pad_tail = (
            _dual_qa_pad_tail(pairs, idx - 1)
            if is_dual_qa else
            (1.25 if idx == len(pairs) else (0.75 if (idx < len(pairs) and pairs[idx][0] != spk) else 0.45))
        )

        use_gem = (tts_mode != "EDGE_FAST") and bool(keys) and (time.time() >= _TTS_PAUSE_UNTIL)
        ok_gem = False
        if use_gem:
            rot_keys = keys[(idx - 1) % len(keys):] + keys[:(idx - 1) % len(keys)]
            ok_gem = pure_engine._try_gemini_tts_chunk(tts_txt, g_voice, rot_keys, raw_wav, hint)
            with _TTS_COOLDOWN_LOCK:
                if ok_gem:
                    _TTS_FAIL_STREAK = 0
                else:
                    _TTS_FAIL_STREAK += 1
                    if _TTS_FAIL_STREAK >= 3:
                        _TTS_PAUSE_UNTIL = time.time() + 86400.0
                        print("🔒 [Audiobook TTS] Gemini TTS ชนโควต้า 3 ท่อนติด -> ล็อกใช้ Edge-TTS ยาวจนจบตอน (ไม่สลับเสียงเด้งไปมา)", flush=True)

        import shared_media_core as _smc

        if ok_gem and raw_wav.exists() and raw_wav.stat().st_size > 2000:
            gem_hits += 1
            if is_dual_qa:
                _postprocess_dual_qa_audio(raw_wav, out_wav, speed=speed, pad_tail=pad_tail, is_gemini=True)
            else:
                af = _smc.build_thai_tts_audio_filter(trim_silence=True, speed=speed, pad_tail=pad_tail)
                _smc.postprocess_tts_to_wav(raw_wav, out_wav, af_filter=af)
            raw_wav.unlink(missing_ok=True)
        else:
            edge_hits += 1
            edge_mp3 = audio_dir / f"_edge_{idx:03d}.mp3"
            subprocess.run([sys.executable, "-m", "edge_tts", "--voice", e_voice, f"--rate={edge_rate}", "--text", tts_txt, "--write-media", str(edge_mp3)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90)
            if is_dual_qa:
                _postprocess_dual_qa_audio(edge_mp3, out_wav, speed=speed, pad_tail=pad_tail, is_gemini=False)
            else:
                af_e = _smc.build_thai_tts_audio_filter(trim_silence=False, speed=1.0, pad_tail=pad_tail)
                _smc.postprocess_tts_to_wav(edge_mp3, out_wav, af_filter=af_e)
            edge_mp3.unlink(missing_ok=True)

        dur = pure_engine._probe_duration(out_wav)
        seg_wavs.append(out_wav)
        seg_durs.append(dur)
        if idx % 5 == 0 or idx == len(pairs) or spk == "SON":
            print(f"🎙️ [TTS {idx}/{len(pairs)} | {spk}:{g_voice}] สะสม {sum(seg_durs):.1f}s (Gem={gem_hits} | Edge={edge_hits})", flush=True)

    import shared_media_core as _smc

    master_wav = audio_dir / "episode_voice_master.wav"
    _smc.concat_wav_files(seg_wavs, master_wav, list_file=audio_dir / "_concat_voice.txt")
    return seg_wavs, seg_durs, master_wav, f"Dual-Voice({vm}: Gem={gem_hits}, Edge={edge_hits})"


# === [V12.6 SCENE_MATCHED_VISUAL_PROMPTS] ===
def _v126_build_time_window_buckets(
    segments: List[str],
    seg_durs: List[float],
    n_images: int,
    max_excerpt: int = 260,
) -> List[str]:
    total_dur = sum(seg_durs) or 1.0
    slot_dur = total_dur / float(n_images)
    spans: List[Tuple[float, float, str]] = []
    cur = 0.0
    for txt, d in zip(segments, seg_durs):
        d_eff = max(0.0, float(d))
        spans.append((cur, cur + d_eff, str(txt or "").strip()))
        cur += d_eff

    buckets: List[str] = []
    for bi in range(n_images):
        t0 = bi * slot_dur
        t1 = (bi + 1) * slot_dur
        pieces: List[str] = []
        for s0, s1, txt in spans:
            if not txt or s1 <= t0 + 1e-6 or s0 >= t1 - 1e-6:
                continue
            ov0 = max(t0, s0)
            ov1 = min(t1, s1)
            seg_len = max(1e-6, s1 - s0)
            r0 = max(0.0, (ov0 - s0) / seg_len)
            r1 = min(1.0, (ov1 - s0) / seg_len)
            if r0 <= 0.05 and r1 >= 0.95:
                sub = txt
            else:
                i0 = int(round(r0 * len(txt)))
                i1 = max(i0 + 1, int(round(r1 * len(txt))))
                # ขยับจุดตัดเข้าหาช่องว่างใกล้ที่สุด (ไม่เกิน ±15 ตัวอักษร) กันตัดกลางคำ
                if 0 < i0 < len(txt):
                    sp_l = txt.rfind(" ", max(0, i0 - 15), i0 + 1)
                    sp_r = txt.find(" ", i0, min(len(txt), i0 + 15))
                    if sp_l != -1 and (sp_r == -1 or (i0 - sp_l) <= (sp_r - i0)):
                        i0 = sp_l + 1
                    elif sp_r != -1:
                        i0 = sp_r + 1
                if i0 < i1 < len(txt):
                    sp_l = txt.rfind(" ", max(i0 + 1, i1 - 15), i1 + 1)
                    sp_r = txt.find(" ", i1, min(len(txt), i1 + 15))
                    if sp_r != -1 and (sp_l == -1 or (sp_r - i1) <= (i1 - sp_l)):
                        i1 = sp_r
                    elif sp_l != -1:
                        i1 = sp_l
                sub = txt[i0:i1].strip() or txt
            pieces.append(sub)
        if not pieces and spans:
            mid = (t0 + t1) * 0.5
            nearest = min(spans, key=lambda sp: abs(((sp[0] + sp[1]) * 0.5) - mid))
            pieces.append(nearest[2])
        buckets.append(re.sub(r"\s+", " ", " ".join(pieces)).strip()[:max_excerpt])
    return buckets


def _v126_extract_json_array(raw_t: str) -> List[Any]:
    txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", str(raw_t or "").strip(), flags=re.IGNORECASE).strip()
    try:
        obj = json.loads(txt)
    except Exception:
        m = re.search(r"\[.*\]", txt, flags=re.DOTALL)
        if not m:
            return []
        obj = json.loads(m.group(0))
    if isinstance(obj, dict):
        obj = obj.get("prompts") or obj.get("scenes") or []
    return obj if isinstance(obj, list) else []


def _v126_plan_scene_matched_prompts(
    segments: List[str],
    seg_durs: List[float],
    n_images: int,
    pure_engine: Any,
    is_landscape: bool,
    is_book: bool,
    is_luktham_nature: bool = False,
    visual_profile: str = "",
) -> List[str]:
    import shared_media_core as smc

    # ใช้ Gemini API Key คิดพรอมพ์ภาพอังกฤษทีละ batch (10 ฉาก/รอบ) ตามช่วงวินาทีจริง ส่งต่อ CF FLUX (ไม่แก้บทพูดเลย!)
    n_images = max(2, int(n_images))
    is_history = str(visual_profile or "").strip().upper() == "HISTORY" and not is_luktham_nature
    if is_history:
        frame_tag = (
            "wide 16:9 panoramic historical composition with generous headroom"
            if is_landscape else
            "vertical 9:16 portrait historical illustration with balanced margins"
        )
        style_prefix = HISTORY_STYLE_PREFIX
        style_suffix = f"authentic period architecture and historical atmosphere, {frame_tag}, no text, no watermark, no letters"
        fallback_pool = list(HISTORY_FALLBACK_VISUAL_PROMPTS)
        theme_hint = "historical documentary in oil pastel and oil painting style (world and Thai history: ancient cities, harbors, palaces, battlefields, trade routes, period architecture)"
    elif is_luktham_nature:
        frame_tag = (
            "wide 16:9 panoramic landscape composition with balanced horizon"
            if is_landscape else
            "vertical 9:16 portrait landscape illustration with balanced margins"
        )
        style_prefix = LUKTHAM_NATURE_STYLE_PREFIX
        style_suffix = f"{frame_tag}, {LUKTHAM_NATURE_HARD_EXCLUSION}"
        fallback_pool = list(LUKTHAM_NATURE_VISUAL_PROMPTS)
        theme_hint = (
            "serene ambient nature and peaceful landscape backgrounds in oil pastel, soft crayon, and warm oil painting illustration style "
            "(misty morning hills, sunlight filtering through trees, calm river or pond, wildflowers, golden hour sky, quiet garden path, "
            "rain on leaves, warm sunset clouds, serene empty wooden bench under a tree — strictly ZERO humans and ZERO animals)"
        )
    else:
        frame_tag = (
            "wide 16:9 panoramic storybook composition with generous empty headroom above subjects in the middle horizontal band"
            if is_landscape else
            "vertical 9:16 portrait storybook illustration with balanced margins"
        )
        if is_book:
            style_prefix = "flat hand-drawn pastel wax crayon and colored pencil picture-book illustration on textured cream cotton sketchbook paper"
            style_suffix = (
                f"chalky grainy matte crayon strokes, cozy muted earthy honey-amber peach and sage-green palette, "
                f"modest full-sleeve cotton clothing when distant figures appear, relaxed empty hands at sides, gentle warm lighting, "
                f"{frame_tag}, no text, no watermark, no letters"
            )
            fallback_pool = list(COZY_BOOK_VISUAL_PROMPTS)
            theme_hint = "flat hand-drawn muted wax-crayon and oil-pastel picture-book illustration for a Thai mother-and-child reflection audiobook (planting a small tree, sunlit wildflowers, cozy modest daily life, calm nature)"
        else:
            style_prefix = "flat hand-drawn warm wax crayon and soft oil pastel picture-book illustration on textured cream cotton sketchbook paper"
            style_suffix = (
                f"chalky grainy matte crayon strokes, serene ancient Indian forest monastery and Bodhi tree atmosphere, "
                f"warm honey-amber clay oil lamp glow contrasting soft muted dusty-indigo twilight shadows, peaceful contemplative healing mood, "
                f"modest full-coverage saffron-ochre traditional robes when distant figures appear, {frame_tag}, no text, no watermark, no letters"
            )
            fallback_pool = list(FALLBACK_VISUAL_PROMPTS)
            theme_hint = "serene ancient Buddhist Tripitaka illustrated storybook (ancient Indian forest, Bodhi tree, lotus pond, sandstone stupa, glowing clay oil lamps, peaceful nature, rendered in flat warm wax crayon and oil pastel art)"

    buckets = _v126_build_time_window_buckets(segments, seg_durs, n_images, max_excerpt=260)
    keys = list(pure_engine._get_gemini_keys() or [])
    from gemini_client import TIER_PROMPT_BATCH
    models = TIER_PROMPT_BATCH
    batch_size = 10
    dead_pairs = set()
    chosen_slots: List[str] = [""] * n_images
    api_ok = 0

    if keys:
        total_batches = (n_images + batch_size - 1) // batch_size
        for b_idx in range(total_batches):
            st = b_idx * batch_size
            en = min(n_images, st + batch_size)
            need = en - st
            scene_lines = "\n".join(
                f"{j + 1}. {buckets[st + j] or '(continuous calm transition)'}"
                for j in range(need)
            )
            if is_history:
                prompt = (
                    f"You are a historical illustrator creating {need} English oil pastel and oil painting illustration prompts for Cloudflare FLUX (scene {st + 1}-{en} of {n_images}).\n"
                    f"Theme: {theme_hint}\n"
                    f"Read each numbered Thai narration excerpt and create 1 distinct, concrete historical scene prompt per number.\n"
                    f"Rules:\n"
                    f"1. Every scene is an oil pastel and oil painting illustration with soft crayon texture and visible brushstrokes.\n"
                    f"2. Match the era, place, architecture, and landscape in the excerpt (world or Thai history); period attire is allowed.\n"
                    f"3. Use wide scenic or medium-wide framing with generous headroom above any figure; no tight close-ups of faces or hands.\n"
                    f"4. Write ONLY positive visual descriptions; never camera/photo terms and never negative phrases.\n"
                    f'Return ONLY a JSON array of exactly {need} concise English strings (25-45 words each): ["prompt 1", "prompt 2", ...]\n\n'
                    f"Narration excerpts:\n{scene_lines}"
                )
            elif is_luktham_nature:
                prompt = (
                    f"You are a serene nature landscape painter creating {need} English oil pastel, soft crayon, and warm oil painting illustration prompts for Cloudflare FLUX (scene {st + 1}-{en} of {n_images}).\n"
                    f"Theme: {theme_hint}\n"
                    f"Read each numbered Thai narration excerpt below and translate its emotional mood or metaphor into 1 distinct, peaceful EMPTY NATURE LANDSCAPE illustration prompt per number.\n"
                    f"Rules:\n"
                    f"1. MEDIUM & TEXTURE: Every scene must be an oil pastel and warm oil painting illustration with soft crayon texture, visible gentle brushstrokes, warm comforting storybook atmosphere, and soft natural lighting.\n"
                    f"2. PURE AMBIENT NATURE ONLY: Depict purely ambient nature, landscapes, and tranquil scenic backgrounds (e.g., misty morning hills, sunlight filtering through trees, calm river or pond, wildflowers, golden hour sky, quiet garden path, rain on leaves, warm sunset clouds, serene empty wooden bench under a tree).\n"
                    f"3. HARD EXCLUSION (ZERO HUMANS & ZERO ANIMALS): NEVER depict ANY people, human figures, silhouettes, hands, faces, children, mothers, animals, birds, cats, dogs, pets, or insects. Even if the Thai narration is a conversation between mother and child, express the mood strictly through empty nature, light, sky, water, trees, and flowers.\n"
                    f"4. CLEAN COMPOSITION: Use calm panoramic scenic views with balanced horizon and soft natural light. NEVER use camera or photo terms ('35mm', 'bokeh', 'DSLR', 'photorealistic', '3D render').\n"
                    f'Return ONLY a JSON array of exactly {need} concise English nature scene strings (25-45 words each): ["prompt 1", "prompt 2", ...]\n\n'
                    f"Narration excerpts (for mood/metaphor only — zero humans/animals in output):\n{scene_lines}"
                )
            else:
                prompt = (
                    f"You are a warm healing picture-book illustrator creating {need} English wax crayon and oil pastel illustration prompts for Cloudflare FLUX (scene {st + 1}-{en} of {n_images}).\n"
                    f"Theme: {theme_hint}\n"
                    f"Read each numbered Thai narration excerpt below and create 1 distinct, concrete English illustration scene prompt per number.\n"
                    f"Rules:\n"
                    f"1. Match the exact metaphor/mood/object mentioned in each excerpt (e.g. planting a tree, quiet desk, lotus, forest, rain, cozy home).\n"
                    f"2. Describe every scene purely as a flat, cozy, hand-drawn wax crayon and soft oil pastel picture-book illustration on textured cream paper with chalky matte strokes and muted pastel colors.\n"
                    f"3. FRAMING FOR 16:9 SAFE CROP: Because FLUX outputs 1:1 before cropping to landscape, ALWAYS use wide scenic framing or medium-wide views with generous empty sky/ceiling headroom above any figure, placing people/key objects cleanly in the middle horizontal band (never tight close-ups of faces or hands).\n"
                    f"4. MODESTY & CLEAN ANATOMY: When people appear, keep them small or medium-distant in modest full-sleeve cotton clothes (or traditional saffron robes for Tripitaka), with arms resting naturally at their sides and empty hands (do NOT put random objects in characters' hands unless directly required by the narration).\n"
                    f"5. POSITIVE-ONLY PROMPTING: Write ONLY positive visual descriptions inside each output string. NEVER put negative phrases like 'NO photo', 'NO bare skin', 'NO close-up hands', or camera terms ('35mm', 'bokeh', 'DSLR') inside the output prompts because FLUX has no negative prompt channel.\n"
                    f'Return ONLY a JSON array of exactly {need} concise English strings (25-45 words each): ["prompt 1", "prompt 2", ...]\n\n'
                    f"Narration excerpts:\n{scene_lines}"
                )
            from gemini_client import generate_content_with_rotation

            def _validate_batch(raw_t: str) -> Tuple[bool, Any, str]:
                arr = _v126_extract_json_array(raw_t)
                cleaned = [re.sub(r"\s+", " ", str(x)).strip(" ,.") for x in arr if str(x).strip()]
                if len(cleaned) >= max(2, need - 1):
                    return True, cleaned, ""
                return False, None, "insufficient_prompts"

            _, meta = generate_content_with_rotation(
                prompt,
                models=models,
                keys=keys,
                temperature=0.6,
                max_output_tokens=4096,
                response_mime_type="application/json",
                timeout=45,
                key_offset=b_idx,
                quota_sleep_sec=0.8,
                transient_sleep_sec=0.8,
                reject_max_tokens=True,
                dead_pairs=dead_pairs,
                validator=_validate_batch,
            )
            batch_arr: List[str] = list(meta["value"]) if (meta.get("ok") and isinstance(meta.get("value"), list)) else []
            used_mdl = str(meta.get("model") or "")

            if batch_arr:
                filled = min(need, len(batch_arr))
                for j in range(filled):
                    chosen_slots[st + j] = batch_arr[j]
                api_ok += filled
                print(f"🎬 [V12.6 Batch {b_idx + 1}/{total_batches}] {used_mdl} สร้างได้ {filled}/{need} ฉาก (ช่วง {st + 1}-{en})", flush=True)
            else:
                print(f"⚠️ [V12.6 Batch {b_idx + 1}/{total_batches}] Gemini ไม่ว่าง (ช่วง {st + 1}-{en}) -> ใช้คลังภาพสำรองเฉพาะช่วงนี้", flush=True)
    else:
        print("⚠️ [V12.6 Scene-Matched Prompts] ไม่พบ Gemini API Key -> ใช้คลังภาพสำรองแทน", flush=True)

    random.shuffle(fallback_pool)
    fb_i = 0
    for i in range(n_images):
        if not chosen_slots[i]:
            chosen_slots[i] = fallback_pool[fb_i % len(fallback_pool)]
            fb_i += 1
    print(f"📊 [V12.6 Scene-Matched Summary] Gemini={api_ok}/{n_images} ฉาก | Fallback={n_images - api_ok}/{n_images} ฉาก", flush=True)
    return [
        smc.compose_flux_prompt(
            chosen_slots[i],
            style_prefix=style_prefix,
            tail_parts=[style_suffix],
            max_len=910,
            strip_photo_terms=True,
        )
        for i in range(n_images)
    ]


if __name__ == "__main__":
    import dharma_pure_60s_engine as _pure_eng
    import tripitaka_84000_engine as _trip_eng
    _CLI_OVERRIDES.update(parse_engine_cli_args(sys.argv[1:]))
    run_tripitaka_audiobook_mode(_pure_eng, _trip_eng, cli_argv=sys.argv[1:])
