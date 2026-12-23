# -*- coding: utf-8 -*-
# Anime-Studio-Factory V12.2 — Prefix/Keyword-Safe Default Resolver
import json
import os
from pathlib import Path

DEFAULTS_FILE = Path("factory_defaults.json")
USE_DEF_PREFIX = "USE_SAVED_DEFAULT"
PROFILE = os.getenv("DEFAULT_PROFILE", "anime").strip().lower()

FALLBACK = {
    "target_duration": "ภายใน 1 นาที (14-16 ซีน ~55-65 วิ)",
    "cinema_fx_bgm": "AUTO_FULL (จัดเต็ม 2.5D + เพลง BGM & ซาวด์เปลี่ยนฉาก)",
    "voice_tone": "GEMINI_ANIME_AUTO",
    "voice_gender": "MALE",
    "aspect_ratio": "9:16",
    "telegram_target": "AUTO (พระพุทธเจ้า/คลิปเดี่ยว -> ซีรีย์ยาวลงยูทูป | นิยาย -> Animerender)",
    "physics_game_style": "RANDOM_VIRAL (ให้ AI สุ่มคิดเกมฟิสิกส์ไวรัลใหม่เอง)",
    "physics_duration_sec": "30",
    "physics_aspect_ratio": "9:16",
    "physics_telegram_target": "PHYSICS (ส่งเข้ากลุ่ม เกมฟิสิกส์)",
}

VALID_KEYS = {
    "target_duration": ("30 วินาที", "1 นาที", "2 - 3", "2-3", "3 - 5", "3-5"),
    "cinema_fx_bgm": ("AUTO_FULL", "DHARMA_ZEN", "ANIME_EPIC", "FX_25D_ONLY", "BGM_ONLY", "OFF"),
    "voice_tone": ("GEMINI_ANIME_AUTO", "ANIME_ACTION", "GEMINI_TTS_FEMALE", "GEMINI_TTS_DEEP", "STORY_BRIGHT", "NORMAL"),
    "voice_gender": ("FEMALE", "MALE"),
    "aspect_ratio": ("9:16", "16:9"),
    "telegram_target": ("AUTO", "ANIME", "YOUTUBE_DHARMA", "PHYSICS"),
    "physics_game_style": ("RANDOM_VIRAL", "BOUNCING_RING", "BATTLE_ARENA", "MULTIPLY_DROP", "SCALE_SIMULATION"),
    "physics_duration_sec": ("20", "30", "45", "60"),
    "physics_aspect_ratio": ("9:16", "16:9"),
    "physics_telegram_target": ("AUTO", "ANIME", "YOUTUBE_DHARMA", "PHYSICS"),
}


def is_valid_choice(key: str, val: str) -> bool:
    s = str(val or "").strip()
    if not s or s.startswith(USE_DEF_PREFIX):
        return False
    tokens = VALID_KEYS.get(key, ())
    s_up = s.upper()
    return any(tok.upper() in s_up for tok in tokens)


def write_gh_env(k: str, v: str):
    gh_env = os.getenv("GITHUB_ENV")
    if gh_env:
        with open(gh_env, "a", encoding="utf-8") as f:
            f.write(f"{k}={v}\n")


def main():
    event_name = os.getenv("GITHUB_EVENT_NAME", "workflow_dispatch").strip()
    saved = dict(FALLBACK)
    if DEFAULTS_FILE.exists():
        try:
            loaded = json.loads(DEFAULTS_FILE.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                saved.update(loaded)
        except Exception as ex:
            print(f"⚠️ อ่าน factory_defaults.json ไม่ได้ ใช้ค่าสำรองแทน: {ex}", flush=True)

    for k in VALID_KEYS:
        if not is_valid_choice(k, saved.get(k, "")):
            saved[k] = FALLBACK[k]

    default_action = os.getenv("IN_DEFAULT_ACTION", "RUN_ONLY").strip().upper()
    should_save = (event_name == "workflow_dispatch") and default_action.startswith("SAVE_")
    skip_run = (event_name == "workflow_dispatch") and default_action.startswith("SAVE_ONLY")

    if PROFILE == "physics":
        key_map = {
            "physics_game_style": ("IN_GAME_STYLE", "EFF_GAME_STYLE"),
            "physics_duration_sec": ("IN_DURATION_SEC", "EFF_DURATION_SEC"),
            "physics_aspect_ratio": ("IN_ASPECT_RATIO", "EFF_ASPECT_RATIO"),
            "physics_telegram_target": ("IN_TELEGRAM_TARGET", "EFF_TELEGRAM_TARGET"),
        }
    else:
        key_map = {
            "target_duration": ("IN_TARGET_DURATION", "EFF_TARGET_DURATION"),
            "cinema_fx_bgm": ("IN_CINEMA_FX", "EFF_CINEMA_FX"),
            "voice_tone": ("IN_VOICE_TONE", "EFF_VOICE_TONE"),
            "voice_gender": ("IN_VOICE_GENDER", "EFF_VOICE_GENDER"),
            "aspect_ratio": ("IN_ASPECT_RATIO", "EFF_ASPECT_RATIO"),
            "telegram_target": ("IN_TELEGRAM_TARGET", "EFF_TELEGRAM_TARGET"),
        }

    eff = {}
    for k, (in_env, out_env) in key_map.items():
        val = os.getenv(in_env, "").strip()
        if event_name == "schedule" or not val or val.startswith(USE_DEF_PREFIX):
            chosen = saved[k]
        else:
            chosen = val if is_valid_choice(k, val) else saved[k]
        eff[k] = chosen
        write_gh_env(out_env, chosen)

    if should_save:
        saved.update(eff)
        DEFAULTS_FILE.write_text(json.dumps(saved, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"💾 บันทึก Default ({PROFILE}) ลง factory_defaults.json เรียบร้อย!", flush=True)

    print("==================================================", flush=True)
    print(f"⚙️ [V12.2 Prefix-Safe] Profile: {PROFILE} | Event: {event_name} | Action: {default_action}", flush=True)
    for k, v in eff.items():
        print(f"  • {k}: {v}", flush=True)
    print("==================================================", flush=True)

    write_gh_env("SHOULD_SAVE_DEFAULTS", "true" if should_save else "false")
    write_gh_env("SKIP_RUN", "true" if skip_run else "false")


if __name__ == "__main__":
    main()
