
# === V7.0 Paid-First Gemini Key Injector ===
def _v7_apply_paid_first_keys():
    import os
    paid = (os.environ.get("DHARMA_LLM_KEY") or "").strip()
    prio = str(os.environ.get("KEY_PRIORITY", "FREE_ONLY")).strip().upper()
    allow_paid = (prio == "PAID_FIRST") or (str(os.environ.get("ALLOW_PAID_KEY", "false")).strip().lower() in ("1", "true", "yes"))
    existing = [k.strip() for k in (os.environ.get("GEMINI_API_KEYS") or "").replace("\n", ",").split(",") if k.strip() and k.strip() != paid]
    if allow_paid and paid:
        ordered = ([paid] + existing) if prio == "PAID_FIRST" else (existing + [paid])
        os.environ["GEMINI_API_KEYS"] = ",".join(ordered)
        print(f"💳 [Paid Opt-In] ใช้โหมด {prio} (ฟรี {len(existing)} + Paid ...{paid[-4:]})", flush=True)
    else:
        os.environ["GEMINI_API_KEYS"] = ",".join(existing)
        if os.environ.get("GEMINI_API_KEY", "").strip() == paid and paid:
            os.environ["GEMINI_API_KEY"] = existing[0] if existing else ""
        print(f"🆓 [V8.6 STRICT FREE-ONLY] ใช้เฉพาะคีย์ฟรี {len(existing)} คีย์ (ล็อกบล็อกคีย์ Paid 100% — 0 บาท!)", flush=True)

_v7_apply_paid_first_keys()
# ===========================================

import os
import re
import sys
import json
import time
import requests

GAS_URL = os.getenv("GAS_URL", "").strip()
RAW_KEYS = os.getenv("GEMINI_API_KEYS", "").strip()
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-4-hydrogen").strip()
EP_OVERRIDE = os.getenv("EP_OVERRIDE", "").strip()
CUSTOM_CONTENT = os.getenv("CUSTOM_CONTENT", "").strip()
TARGET_DURATION = os.getenv("TARGET_DURATION", "ภายใน 1 นาที (8-9 ซีน ~45-55 วิ)").strip()

def write_gh_env(k, v):
    gh_env = os.getenv("GITHUB_ENV")
    if gh_env:
        with open(gh_env, "a", encoding="utf-8") as f:
            f.write(f"{k}={v}\n")

def extract_num(text):
    m = re.search(r"(\d+)", str(text or ""))
    return int(m.group(1)) if m else None

def get_duration_rules(dur_label: str):
    if "3 - 5 นาที" in dur_label or "3-5" in dur_label:
        return (
            "22–28 ซีน",
            "95–135 ตัวอักษรต่อซีน (เขียนให้เต็ม 2–3 ประโยคต่อซีน รวมทั้งคลิปประมาณ 2,400–3,300 ตัวอักษร)",
            "เล่าเรื่องลึกซึ้งเหมือนสารคดี แบ่ง 5 ช่วง: ฮุกเปิดเรื่อง -> ปูที่มา -> ไต่ระดับเหตุการณ์ -> จุดพีค -> สรุปจบในคลิปเดียว"
        )
    if "2 - 3 นาที" in dur_label or "2-3" in dur_label:
        return (
            "15–18 ซีน",
            "80–110 ตัวอักษรต่อซีน (เขียน 2 ประโยคต่อซีน รวมประมาณ 1,350–1,850 ตัวอักษร)",
            "เล่าเรื่องละเอียดครบทุกมิติ ปูที่มา-จุดพีค-บทสรุป จบในคลิปเดียว 2–3 นาที"
        )
    if "30 วินาที" in dur_label:
        return (
            "5–6 ซีน",
            "35–50 ตัวอักษรต่อซีน (รวมทั้งคลิปไม่เกิน 260 ตัวอักษร)",
            "ยิงฮุกตั้งแต่วินาทีแรก อ่านจบภายใน 30 วินาที"
        )
    return (
        "8–9 ซีน",
        "45–68 ตัวอักษรต่อซีน (รวมทั้งคลิปประมาณ 420–560 ตัวอักษร)",
        "คุมความยาวรวมประมาณ 1 นาที (50–65 วินาที) จังหวะเล่ากระชับน่าติดตาม"
    )

def clean_json_text(raw: str) -> str:
    txt = str(raw or "").strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:json)?\s*", "", txt, flags=re.IGNORECASE)
        txt = re.sub(r"\s*```$", "", txt)
    return txt.strip()


def _load_anime_vendor_prompt_pack(max_chars: int = 12000) -> str:
    try:
        import sys as _sys
        from pathlib import Path as _Path
        _sd = str(_Path(__file__).resolve().parent)
        if _sd not in _sys.path:
            _sys.path.insert(0, _sd)
        from vendor_craft_loader import load_3stage_vendor_packs
        s1, s2, _ = load_3stage_vendor_packs("ANIME_RECAP")
        combined = (s1 + "\n\n" + s2).strip()
        return combined[:max_chars]
    except Exception as e:
        print(f"⚠️ anime vendor loader warning: {e}", flush=True)
        return ""


def _v85_polish_anime_storyboard(result_json: dict, keys: list, api_base: str) -> dict:
    if not isinstance(result_json, dict) or not (result_json.get("scenes") or []):
        return result_json
    try:
        import sys as _sys
        from pathlib import Path as _Path
        _sd = str(_Path(__file__).resolve().parent)
        if _sd not in _sys.path:
            _sys.path.insert(0, _sd)
        from vendor_craft_loader import load_3stage_vendor_packs
        _, _, judge_rules = load_3stage_vendor_packs("ANIME_RECAP")
        if not judge_rules:
            return result_json
        orig_scenes = result_json.get("scenes") or []
        polish_prompt = (
            "คุณคือทีม FilmAgent Debate-Judge (Anime Director + Cinematographer + Retention Editor) ตรวจและอัปเกรดสตอรี่บอร์ดอนิเมะ JSON นี้ให้ระดับเทพ:\n\n"
            + judge_rules
            + "\n\nเช็กลิสต์แก้ให้เทพ (ห้ามลดจำนวนซีน, คงโครงสร้าง JSON เดิม 100%):\n"
            + "1. ซีน 1 ต้องเปิดด้วย Viral Hook หยุดนิ้วใน 0-3 วิ และบทพากย์ (narration) ทุกซีนเป็นภาษาพูดช่องสปอยล์อนิเมะกระชับมันส์ (ห้าม ?/! ซ้อนกัน ห้ามภาษาแปลนิยายแข็งๆ)\n"
            + "2. ทุกซีนต้องสลับมุมกล้อง/ระยะภาพชัดเจน (ห้ามยืนหน้าตรงซ้ำกัน 2 ซีนติด) และล็อกหน้าตา สีผม สีตา ชุด และลักษณะสัตว์อสูรให้เหมือนกันเป๊ะทุกซีน\n"
            + "3. ล้างคำ AI slop boost (ultra detailed, 8k, masterpiece) ออกจาก image_prompt แล้วแทนด้วย [Camera Size & Angle] + [Dynamic Action/Prop] + [Lighting/Depth] + `Solo Leveling manhwa anime film still, dramatic rim lighting, crisp cel shading, vertical 9:16`\n\n"
            + "JSON ร่างที่ต้องตรวจแก้:\n"
            + json.dumps(result_json, ensure_ascii=False)
            + "\n\nตอบกลับเป็น JSON ที่อัปเกรดแล้วเท่านั้น:"
        )
        print("🎬 [Anime Pass 2: FilmAgent Debate-Judge] กำลังตรวจแก้บท + มุมกล้อง + ล็อกหน้าตัวละคร...", flush=True)
        for mdl in ("gemini-2.5-flash", "gemini-flash-latest"):
            for idx, key in enumerate(keys, start=1):
                try:
                    url = f"{api_base}/{mdl}:generateContent?key={key}"
                    r = requests.post(
                        url,
                        json={
                            "contents": [{"parts": [{"text": polish_prompt}]}],
                            "generationConfig": {"temperature": 0.65, "responseMimeType": "application/json"},
                        },
                        timeout=45,
                    )
                    if r.status_code == 200:
                        raw = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                        upgraded = json.loads(clean_json_text(raw))
                        if isinstance(upgraded, dict) and isinstance(upgraded.get("scenes"), list) and len(upgraded["scenes"]) >= len(orig_scenes):
                            print(f"✨ [Anime Debate-Judge สำเร็จด้วย {mdl} key #{idx}] อัปเกรดครบ {len(upgraded['scenes'])} ซีน!", flush=True)
                            return upgraded
                except Exception as ex:
                    safe_ex = re.sub(r"key=[A-Za-z0-9._-]+", "key=***", str(ex))
                    print(f"⚠️ Judge {mdl} key #{idx}: {safe_ex[:90]}", flush=True)
    except Exception as e:
        print(f"⚠️ [Anime Debate-Judge ข้ามไปใช้ร่าง Pass 1]: {str(e)[:110]}", flush=True)
    return result_json


def main():
    VENDOR_DIRECTOR_RULES = _load_anime_vendor_prompt_pack()
    assert GAS_URL, "❌ Missing GAS_URL secret"
    keys = [k.strip() for k in RAW_KEYS.split(",") if k.strip()]
    assert keys, "❌ Missing GEMINI_API_KEYS secret"

    print("📡 Fetching data from Google Sheets...", flush=True)
    data = requests.get(f"{GAS_URL}?action=video_series", timeout=40).json()
    recaps = data.get("recaps", [])
    episodes = data.get("episodes", [])
    chars = data.get("characters", [])

    scene_range, char_range, duration_rule = get_duration_rules(TARGET_DURATION)
    print(f"⏱️ Target duration rule: {TARGET_DURATION} -> {scene_range}", flush=True)

    # ==================================================================
    # โหมด A: นำเข้าเนื้อหาจบในคลิปเดียว (Standalone One-Shot)
    # ==================================================================
    if CUSTOM_CONTENT:
        print("✨ Mode: ONE-SHOT CUSTOM CONTENT (จบในคลิปเดียว)", flush=True)
        if EP_OVERRIDE:
            ep_label = EP_OVERRIDE
        else:
            clip_nums = [
                extract_num(ep.get("ep_number"))
                for ep in episodes
                if str(ep.get("ep_number", "")).upper().startswith("CLIP")
            ]
            clip_nums = [n for n in clip_nums if n is not None]
            next_clip = (max(clip_nums) + 1) if clip_nums else 1
            ep_label = f"CLIP-{next_clip}"

        chapter_ref = EP_OVERRIDE if EP_OVERRIDE else f"คลิปสั้น {ep_label}"
        safe_chapter_ref = chapter_ref.replace('"', "")
        print(f"🎯 Target standalone clip ID: {ep_label}", flush=True)

        prompt = f"""# ROLE: Elite Anime/Manhwa Shorts Director & FLUX Cinematographer
ภารกิจ: นำเนื้อหาต้นฉบับด้านล่างมาสร้างสตอรี่บอร์ดวิดีโออนิเมะแนวตั้งแบบ **"จบในคลิปเดียว"** จำนวน **{scene_range}**

## 1. กติกาบทพากย์สไตล์ช่องสปอยล์อนิเมะ (HIGH-RETENTION HOOK):
1. **ความยาวเป้าหมาย ({TARGET_DURATION}):** {duration_rule}
2. **เปิดคลิป 0–3 วินาทีแรกต้องหยุดนิ้วทันที:** ห้ามเปิดด้วย "สวัสดีครับ", "วันนี้จะมาเล่า", "ในตอนนี้" — ให้โยนเข้าจังหวะพีก คำท้าทาย หรือความลับที่ชวนลุ้นตั้งแต่วินาทีแรก!
3. **บทพากย์ไทย ({char_range}):** ใช้ภาษาพูดช่องสปอยล์อนิเมะที่กระชับ มีอารมณ์ สลับเสียงบรรยายกับคำพูดสั้นๆ ของตัวละครจริง ห้ามใช้ภาษาราชการแข็งๆ และตั้งค่า `"highlight": ""` ทุกซีน
4. **ยึดข้อเท็จจริง ชื่อตัวละคร และเหตุการณ์ตามต้นฉบับ 100%:** ห้ามแต่งชื่อหรือสถานที่ข้ามเรื่อง

## 2. กติกาภาพประกอบและมุมกล้อง (ANTI-BORING CINEMA):
1. ห้ามวาดตัวละครยืนนิ่งหน้าตรงซ้ำกัน! สลับระยะกล้องทุกซีน (`environment`, `hero_prop`, `visual_metaphor`, `character_action`) อย่างน้อย 40% เป็นมุมเจาะวัตถุ/ฉากกว้าง/ภาพสัญลักษณ์พลัง
2. **STRICT CHARACTER & CREATURE LOCK (ห้ามหน้าและตัวเปลี่ยนข้ามซีน!):** ก่อนเขียน `image_prompt` ให้กำหนดคีย์ลักษณะตายตัว (อายุ, ทรงผม, สีผม, สีตา, ชุด, และสี/ขนาดของสัตว์อสูร) แล้ว **ก๊อปคำบรรยายลักษณะเดิมเป๊ะๆ** ใส่ลงในทุกซีนที่ตัวละครหรือสัตว์อสูรนั้นปรากฏ ห้ามเปลี่ยนสีตา สีเขา หรือสไตล์ลายเส้นเด็ดขาด (และในบทพากย์ `narration` ห้ามใส่เครื่องหมาย `?` หรือ `!` ซ้อนกัน ให้ใช้ภาษาไทยธรรมชาติลื่นหู)
3. `image_prompt` เขียนเป็นภาษาอังกฤษที่ชัดเจนสไตล์ Solo Leveling / theatrical anime lighting (เอา Subject + Action + Camera Angle ไว้หน้าสุด) ลงท้าย `Solo Leveling manhwa anime film still, rich atmospheric lighting, crisp cel shading, vertical 9:16` และ `"motion_card": {{ "type": "none" }}` ทุกซีน

## กฎผู้กำกับและมุมกล้องต้นฉบับจาก vendor/:
{VENDOR_DIRECTOR_RULES}

## เนื้อหาต้นฉบับที่นำเข้า:
{CUSTOM_CONTENT}

ตอบกลับเป็น JSON ตามโครงสร้างนี้เท่านั้น:
{{
  "is_video_series": true,
  "ep_number": "{ep_label}",
  "chapter_ref": "{safe_chapter_ref}",
  "episode_title": "ชื่อคลิปภาษาไทยเร้าใจชวนกดดู",
  "scenes": [
    {{
      "scene_no": 1,
      "shot_category": "environment | hero_prop | visual_metaphor | character_action",
      "narration": "บทพากย์ภาษาไทยกระชับเร้าใจ เว้นวรรคตามจังหวะหายใจ",
      "highlight": "",
      "image_prompt": "Dynamic low-angle shot of ..., Solo Leveling manhwa anime film still, rich atmospheric lighting, crisp cel shading, vertical 9:16",
      "camera_motion": "zoom_in | zoom_out | pan_left | pan_right",
      "fx_overlay": "none",
      "motion_card": {{ "type": "none" }}
    }}
  ],
  "voice_script": "รวมบทพากย์ทุกซีนบรรทัดละ 1 ซีน"
}}"""

    # ==================================================================
    # โหมด B: เรียงตอนนิยายจาก Google Sheets (พร้อมท์นิยายล้วน 100%)
    # ==================================================================
    else:
        assert recaps, "❌ No recaps found in Google Sheets"
        done_nums = set()
        for ep in episodes:
            ep_str = str(ep.get("ep_number", "")).strip().upper()
            if ep_str.startswith("CLIP"):
                continue
            n = extract_num(ep_str)
            if n is not None:
                done_nums.add(n)

        print(f"📚 Already generated serial episodes ({len(done_nums)}): {sorted(done_nums)[-10:]}", flush=True)

        chosen_recap = None
        target_num = None
        if EP_OVERRIDE:
            target_num = extract_num(EP_OVERRIDE)
            for idx, r in enumerate(recaps, start=1):
                r_num = extract_num(r.get("chapter_title")) or idx
                if r_num == target_num:
                    chosen_recap = r
                    break
            if not chosen_recap and target_num and 1 <= target_num <= len(recaps):
                chosen_recap = recaps[target_num - 1]
        else:
            for idx, r in enumerate(recaps, start=1):
                r_num = extract_num(r.get("chapter_title")) or idx
                if r_num not in done_nums:
                    target_num = r_num
                    chosen_recap = r
                    break

        if not chosen_recap:
            print("🎉 All recaps in Google Sheets have been generated! Nothing left to do.", flush=True)
            write_gh_env("ALL_DONE", "true")
            return

        ep_label = f"EP.{target_num}"
        safe_recap_title = str(chosen_recap.get("chapter_title", "")).replace('"', "")
        print(f"🎯 Target next episode: {ep_label} ({chosen_recap.get('chapter_title')})", flush=True)

        chars_txt = "\n".join(
            f"- {c.get('name', '')} ({c.get('gender', '-')}, {c.get('role', '-')}): {c.get('traits', '-')}"
            for c in chars[:8]
        )

        prompt = f"""# ROLE: Elite Anime/Manhwa Recap Director (Viral Shorts/Reels Storytelling)
ภารกิจ: แปลงเรื่องย่อด้านล่างเป็นสตอรี่บอร์ดวิดีโอสปอยล์อนิเมะจำนวน **{scene_range}** สำหรับ {ep_label}

## 1. กติกาบทพากย์เร้าใจ (ANTI-SLEEPY RECAP):
1. **ความยาว ({TARGET_DURATION}):** {duration_rule}
2. **ซีน 1 = Viral Hook 0–3 วินาที:** ห้ามเปิดแบบ "ต่อจากตอนที่แล้ว..." หรือ "ตัวเอกเดินไป..." แบบจืดๆ — ต้องเปิดด้วยความขัดแย้ง จุดพีก หรือประโยคกระตุกต่อมอยากรู้ทันที!
3. **บทพากย์ไทย ({char_range}):** ใช้ภาษาพูดช่องสปอยล์อนิเมะที่สั้น กระชับ มีพลัง (ห้ามใช้ภาษาเขียนแข็งๆ อย่าง "เขาจึงทำการ...", "ในเวลาต่อมา...") แทรกคำพูดเชือดเฉือนหรืออารมณ์ตัวละครจริง และตั้งค่า `"highlight": ""` ทุกซีน
4. **ซีนสุดท้าย = Cliffhanger คมๆ:** ทิ้งปมให้คนดูอยากรอตอนต่อไป

## 2. กติกาภาพประกอบ (STRICT ANTI-REPETITIVE CAMERA):
1. **ห้ามวาดตัวละครยืนเก๊กซ้ำมุมเดิม!** บังคับสลับใช้ช็อตต่อไปนี้อย่างน้อย 40% ของทั้งตอน (ห้ามใช้มุมกล้องเดิมติดกัน 2 ซีน):
   - **Macro Object / Hero Prop:** ซูมเจาะวัตถุสำคัญเต็มจอ เช่น แหวนเรืองแสง, ไข่สัตว์อสูรร้าว, อาวุธ, โอสถ, ตราสัญลักษณ์ตระกูล
   - **Visual Metaphor:** ภาพสัญลักษณ์แทนพลัง/แรงกดดัน เช่น คลื่นออร่าพัดฝุ่นกระจาย, โซ่เหล็กขาดสะบั้น, พายุสายฟ้า
   - **Creature / Wide Establishing:** เจาะดวงตาสัตว์อสูร, กรงเล็บ, หรือภาพมุมกว้างอลังการของสนามประลอง/สำนัก/เมือง
2. **STRICT CHARACTER & CREATURE LOCK (ห้ามหน้าและตัวเปลี่ยนข้ามซีน!):** ก่อนเขียน `image_prompt` ให้กำหนดคีย์ลักษณะตายตัว (อายุ, ทรงผม, สีผม, สีตา, ชุด, และสี/ขนาดของสัตว์อสูร) แล้ว **ก๊อปคำบรรยายลักษณะเดิมเป๊ะๆ** ใส่ลงในทุกซีนที่ตัวละครหรือสัตว์อสูรนั้นปรากฏ ห้ามเปลี่ยนสีตา สีเขา หรือสไตล์ลายเส้นเด็ดขาด (และในบทพากย์ `narration` ห้ามใส่เครื่องหมาย `?` หรือ `!` ซ้อนกัน ให้ใช้ภาษาไทยธรรมชาติลื่นหู)
3. **Image Prompt (ภาษาอังกฤษสำหรับ FLUX):** [Camera Size & Angle] + [Subject & Dynamic Action] + [Dramatic Environment & Lighting] ลงท้ายด้วย `Solo Leveling manhwa anime film still, dramatic rim lighting, crisp cel shading, vertical 9:16`
4. ตั้งค่า `"motion_card": {{ "type": "none" }}` ทุกซีน

## กฎผู้กำกับและมุมกล้องต้นฉบับจาก vendor/:
{VENDOR_DIRECTOR_RULES}

## ตัวละครในเรื่อง:
{chars_txt or "- ตัวเอกและตัวละครตามเรื่องย่อ"}

## เนื้อเรื่องย่อ ({chosen_recap.get('chapter_title', '')}):
{chosen_recap.get('summary', '')}

ตอบกลับเป็น JSON ตามโครงสร้างนี้เท่านั้น:
{{
  "is_video_series": true,
  "ep_number": "{ep_label}",
  "chapter_ref": "{safe_recap_title}",
  "episode_title": "ชื่อตอนภาษาไทยที่เร้าใจ",
  "scenes": [
    {{
      "scene_no": 1,
      "shot_category": "hero_prop | visual_metaphor | beast_detail | environment | character_action",
      "narration": "บทพากย์ภาษาไทยกระชับเร้าใจ",
      "highlight": "",
      "image_prompt": "Dynamic Dutch-angle close-up of ..., Solo Leveling manhwa anime film still, dramatic rim lighting, crisp cel shading, vertical 9:16",
      "camera_motion": "zoom_in | zoom_out | pan_left | pan_right",
      "fx_overlay": "none",
      "motion_card": {{ "type": "none" }}
    }}
  ],
  "voice_script": "รวมบทพากย์ทุกซีนบรรทัดละ 1 ซีน"
}}"""

    # ยิงแค่ 3 โมเดลหลัก (คลีนๆ) + ประกอบ URL แบบแยกคำกันบั๊ก Markdown 100%
    models_to_try = list(dict.fromkeys(["gemini-2.5-flash", "gemini-flash-latest", MODEL_NAME]))
    gen_host = ".".join(["generativelanguage", "googleapis", "com"])
    api_base = "https" + "://" + gen_host + "/v1beta/models"
    req_timeout = 120 if ("3 - 5" in TARGET_DURATION or "2 - 3" in TARGET_DURATION) else 65
    result_json = None

    for mdl in models_to_try:
        overload_hits = 0
        timeout_hits = 0
        for idx, key in enumerate(keys, start=1):
            print(f"🚀 Calling {mdl} with key #{idx}/{len(keys)} (timeout={req_timeout}s)...", flush=True)
            url = f"{api_base}/{mdl}:generateContent?key={key}"
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": 0.7,
                    "responseMimeType": "application/json"
                }
            }
            try:
                resp = requests.post(url, json=payload, timeout=req_timeout)
                if resp.status_code == 200:
                    raw_text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                    result_json = json.loads(clean_json_text(raw_text))
                    sc_count = len(result_json.get("scenes") or [])
                    total_chars = sum(len(str(s.get("narration") or "")) for s in (result_json.get("scenes") or []))
                    print(f"✅ Storyboard generated via {mdl} (key #{idx}): {sc_count} scenes, {total_chars} chars!", flush=True)
                    break
                elif resp.status_code in (500, 502, 503, 504):
                    overload_hits += 1
                    print(f"⚠️ {mdl} Key #{idx} server busy (HTTP {resp.status_code})", flush=True)
                    if overload_hits >= 2:
                        print(f"⚡ {mdl} กำลังคนใช้เยอะ -> ข้ามไปโมเดลถัดไปทันที!", flush=True)
                        break
                    time.sleep(3)
                else:
                    print(f"⚠️ Key #{idx} failed (HTTP {resp.status_code}): {resp.text[:140]}", flush=True)
            except requests.exceptions.Timeout:
                timeout_hits += 1
                print(f"⏱️ {mdl} Key #{idx} timed out ({req_timeout}s) -> ลองคีย์ถัดไป ({timeout_hits}/3)", flush=True)
                if timeout_hits >= 3:
                    print(f"⚡ {mdl} ค้างเกิน 3 คีย์ -> ข้ามไปโมเดลถัดไป!", flush=True)
                    break
            except Exception as e:
                safe_err = re.sub(r"key=[A-Za-z0-9._-]+", "key=***", str(e))
                print(f"⚠️ Key #{idx} exception: {safe_err}", flush=True)
        if result_json:
            break

    assert result_json, "❌ All Gemini API keys failed to generate storyboard"
    result_json = _v85_polish_anime_storyboard(result_json, keys, api_base)

    result_json["is_video_series"] = True
    result_json["ep_number"] = ep_label
    for _sc in (result_json.get("scenes") or []):
        if isinstance(_sc, dict):
            _sc["highlight"] = ""

    if not result_json.get("voice_script") and isinstance(result_json.get("scenes"), list):
        result_json["voice_script"] = "\n".join(
            str(s.get("narration") or s.get("dialogue") or "").strip()
            for s in result_json["scenes"]
            if str(s.get("narration") or s.get("dialogue") or "").strip()
        )

    print(f"💾 Saving {ep_label} ({result_json.get('episode_title')}) to Google Sheets...", flush=True)
    save_payload = {"action": "save_video_ep", "ai_response": json.dumps(result_json, ensure_ascii=False)}
    r_save = requests.post(GAS_URL, data=json.dumps(save_payload), headers={"Content-Type": "text/plain;charset=utf-8"}, timeout=45)
    print(f"✅ Saved to Google Sheets (HTTP {r_save.status_code})!", flush=True)

    time.sleep(4)
    write_gh_env("ALL_DONE", "false")
    write_gh_env("NEXT_EP", ep_label)

if __name__ == "__main__":
    main()
