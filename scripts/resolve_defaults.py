import json
import os
from pathlib import Path

DEFAULTS_FILE = Path("factory_defaults.json")
USE_DEF_PREFIX = "USE_SAVED_DEFAULT"
PROFILE = os.getenv("DEFAULT_PROFILE", "anime").strip().lower()

FALLBACK = {
  "target_duration": "ภายใน 1 นาที (8-9 ซีน ~45-55 วิ)",
  "cinema_fx_bgm": "AUTO_FULL (จัดเต็ม 2.5D + เพลง BGM & ซาวด์เปลี่ยนฉาก)",
  "voice_tone": "DOCUMENTARY_NATURAL (สารคดี/พระไตรปิฎก: นิวัฒน์นุ่มธรรมชาติ ไม่ดัดเสียง)",
  "voice_gender": "FEMALE",
  "aspect_ratio": "9:16",
  "telegram_target": "AUTO (พระพุทธเจ้า/คลิปเดี่ยว -> ซีรีย์ยาวลงยูทูป | นิยาย -> Animerender)",
  "physics_game_style": "RANDOM_VIRAL (ให้ Hydrogen สุ่มคิดเกมฟิสิกส์ไวรัลใหม่เอง)",
  "physics_duration_sec": "30",
  "physics_aspect_ratio": "9:16",
  "physics_telegram_target": "PHYSICS (ส่งเข้ากลุ่ม เกมฟิสิกส์)"
}

ALLOWED = {
    "target_duration": ["ภายใน 1 นาที (8-9 ซีน ~45-55 วิ)", "2 - 3 นาที (15-18 ซีน เล่าละเอียด)", "3 - 5 นาที (22-28 ซีน จัดเต็มคลิปยาว)", "ภายใน 30 วินาที (5-6 ซีน ยิงฮุกสั้น)"],
    "cinema_fx_bgm": ["AUTO_FULL (จัดเต็ม 2.5D + เพลง BGM & ซาวด์เปลี่ยนฉาก)", "DHARMA_ZEN (2.5D แสงทอง + ดนตรีธรรมะสงบ + เสียงระฆัง/ลม)", "ANIME_EPIC (2.5D สะเก็ดไฟ + ดนตรีอนิเมะ + ซาวด์เปลี่ยนฉาก)", "FX_25D_ONLY (เปิดแค่ภาพขยับ 2.5D ไม่มีเพลง BGM)", "BGM_ONLY (เปิดแค่เพลง BGM + ซาวด์ ไม่มีเอฟเฟกต์ 2.5D)", "OFF (ปิดทั้ง 2.5D และ BGM)"],
    "voice_tone": ["DOCUMENTARY_NATURAL (สารคดี/พระไตรปิฎก: นิวัฒน์นุ่มธรรมชาติ ไม่ดัดเสียง)", "GEMINI_TTS_DEEP (Gemini AI เสียงชายสุขุม/สารคดี - ใช้ 8 คีย์เดิม)", "GEMINI_TTS_FEMALE (Gemini AI เสียงหญิงนุ่มนวล - ใช้ 8 คีย์เดิม)", "ANIME_ACTION (สปอยล์อนิเมะกระชับ: เร็วขึ้น +10% เสียงใส)", "STORY_BRIGHT (เล่านิทาน/คลิปสั้น: เปรมวดีสดใส +4%)", "NORMAL (ปกติตามเพศที่เลือก)"],
    "voice_gender": ["FEMALE", "MALE"],
    "aspect_ratio": ["9:16", "16:9"],
    "telegram_target": ["AUTO (พระพุทธเจ้า/คลิปเดี่ยว -> ซีรีย์ยาวลงยูทูป | นิยาย -> Animerender)", "ANIME (ส่งเข้ากลุ่ม Animerender)", "YOUTUBE_DHARMA (ส่งเข้ากลุ่ม ซีรีย์ยาวลงยูทูป)", "PHYSICS (ส่งเข้ากลุ่ม เกมฟิสิกส์)"],
    "physics_game_style": ["RANDOM_VIRAL (ให้ Hydrogen สุ่มคิดเกมฟิสิกส์ไวรัลใหม่เอง)", "BOUNCING_RING (แนวลูกบอลเด้งหนีวงแหวนหมุน/แตกกระจาย)", "BATTLE_ARENA (แนวลูกบอลสู้กัน/ลดเลือด/อัปเกรดอาวุธ)", "MULTIPLY_DROP (แนวด่านคูณจำนวน x2 / ตกทะลุด่านพิน)", "SCALE_SIMULATION (แนวจำลองสเกล/พับกระดาษ/คณิตศาสตร์อวกาศ)"],
    "physics_duration_sec": ["20", "30", "45", "60"],
    "physics_aspect_ratio": ["9:16", "16:9"],
    "physics_telegram_target": ["AUTO (พระพุทธเจ้า/คลิปเดี่ยว -> ซีรีย์ยาวลงยูทูป | นิยาย -> Animerender)", "ANIME (ส่งเข้ากลุ่ม Animerender)", "YOUTUBE_DHARMA (ส่งเข้ากลุ่ม ซีรีย์ยาวลงยูทูป)", "PHYSICS (ส่งเข้ากลุ่ม เกมฟิสิกส์)"],
}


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

    for k, allowed_vals in ALLOWED.items():
        if saved.get(k) not in allowed_vals:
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
        allowed_vals = ALLOWED[k]
        if event_name == "schedule" or not val or val.startswith(USE_DEF_PREFIX):
            chosen = saved[k]
        else:
            chosen = val if val in allowed_vals else saved[k]
        eff[k] = chosen
        write_gh_env(out_env, chosen)

    if should_save:
        saved.update(eff)
        DEFAULTS_FILE.write_text(json.dumps(saved, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"💾 บันทึก Default ({PROFILE}) ลง factory_defaults.json เรียบร้อย!", flush=True)

    print("==================================================", flush=True)
    print(f"⚙️ Profile: {PROFILE} | Event: {event_name} | Action: {default_action}", flush=True)
    for k, v in eff.items():
        print(f"   • {k}: {v}", flush=True)
    print("==================================================", flush=True)

    write_gh_env("SHOULD_SAVE_DEFAULTS", "true" if should_save else "false")
    write_gh_env("SKIP_RUN", "true" if skip_run else "false")


if __name__ == "__main__":
    main()
