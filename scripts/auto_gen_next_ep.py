
# === V7.0 Paid-First Gemini Key Injector ===
def _v7_apply_paid_first_keys():
    import os
    paid = (os.environ.get("DHARMA_LLM_KEY") or "").strip()
    if not paid:
        return
    prio = str(os.environ.get("KEY_PRIORITY", "PAID_FIRST")).strip().upper()
    existing = [k.strip() for k in (os.environ.get("GEMINI_API_KEYS") or "").replace("\n", ",").split(",") if k.strip() and k.strip() != paid]
    if prio == "PAID_FIRST":
        os.environ["GEMINI_API_KEYS"] = ",".join([paid] + existing)
        os.environ["GEMINI_API_KEY"] = paid
        print(f"💳 [V7.0 Paid-First] ใช้คีย์ Paid (...{paid[-4:]}) ก่อน + คีย์ฟรีสำรอง {len(existing)} คีย์", flush=True)
    else:
        os.environ["GEMINI_API_KEYS"] = ",".join(existing + [paid])
        print(f"🔑 [V7.0 Free-First] ใช้คีย์ฟรี {len(existing)} คีย์ก่อน + Paid สำรอง (...{paid[-4:]})", flush=True)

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

def main():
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

        prompt = f"""# ROLE: Master Anime Documentary Director & FLUX Prompt Engineer
ภารกิจ: นำเนื้อหาต้นฉบับด้านล่างมาสร้างสตอรี่บอร์ดวิดีโออนิเมะแบบ **"จบในคลิปเดียว"** จำนวน **{scene_range}**

## 1. กติกาเนื้อหาและบทพากย์:
1. **ความยาวเป้าหมาย ({TARGET_DURATION}):** {duration_rule}
2. **บทพากย์ไทย (narration):** {char_range} และตั้งค่า `"highlight": ""` ทุกซีน
3. **ยึดข้อเท็จจริงและสถานที่ตามต้นฉบับ 100%:** ห้ามมโนสถานที่ข้ามเรื่อง (เช่น สวนมะม่วงห้ามเปลี่ยนเป็นป่าไผ่) และใช้ศัพท์ธรรมะให้ตรงความหมาย (เช่น "ผลของงาน" ไม่ใช่ "ผลงาน")
4. หากเนื้อหามี Hook หรือบทพากย์มาให้แล้ว ให้ยึดถ้อยคำนั้นเป็นหลักและเว้นวรรคให้เสียงพากย์อ่านชัด

## 2. กฎเฉพาะสำหรับภาพพระพุทธเจ้าและพระสงฆ์ (ใช้เฉพาะซีนที่มีพระพุทธเจ้า พระสงฆ์ หรือสามเณร):
1. **ห้ามพระพุทธเจ้าพนมมือไหว้หรือก้มกราบผู้ใดเด็ดขาด:** แยกท่าทางและตำแหน่งชัดเจน (พระพุทธเจ้าประทับนั่งสงบวางพระหัตถ์ในท่าสมาธิหรือแสดงธรรมบนอาสนะที่สูงกว่า ส่วนพระราชา/สามเณร/คฤหัสถ์นั่งประนมมือต่ำกว่า)
2. **ห้ามพระพุทธเจ้าและพระสงฆ์ปากอมชมพูหรือแก้มแดงเด็ดขาด (STRICT ANTI-MAKEUP FOR BUDDHA & MONKS):**
   - ห้ามวาดใบหน้าพระพุทธเจ้า พระสงฆ์ และสามเณรให้ออกแนวหน้าหวาน ปากสีชมพูเงา หรือมีแก้มแดงปัดแก้มเด็ดขาด
   - หลีกเลี่ยงการซูมหน้าใกล้มาก (extreme close-up face) ของพระพุทธเจ้าและพระสงฆ์ ให้เน้นมุมกล้องระดับครึ่งตัว มุมกว้าง หรือวัตถุสัญลักษณ์แทน
   - ทุก `image_prompt` ที่มีพระพุทธเจ้า พระสงฆ์ หรือสามเณร **ต้องใส่คำกำกับนี้เสมอ:** `serene austere natural face, matte natural skin tone, muted understated natural lip color, strictly NO lipstick, NO pink glossy lips, NO makeup, NO rosy cheeks, NO blush`
3. **คุมสถาปัตยกรรมยุคพุทธกาลให้ตรงอินเดียโบราณ:** ศาลาไม้สักหรือหินทรายเปิดโล่ง สวนป่า ตะเกียงดินเผา จีวรสีกรัก/เหลืองหม่น และพ่วงท้ายซีนยุคพุทธกาลว่า `authentic ancient Indian Buddhist era, strictly NO Chinese lanterns, NO red pillars, NO East Asian pagoda, NO modern backpack`
4. **แยกยุคให้ขาด:** หากเรื่องเล่าเชื่อมชีวิตคนยุคปัจจุบันกับพุทธประวัติ ให้ระบุซีนยุคปัจจุบันเป็น `modern contemporary Thai person` แยกขาดจากซีนพุทธกาล
5. **ล็อกหน้าตาตัวละครข้ามซีน:** ระบุอายุ สีผม/หนวด และชุดของตัวละครเดิมซ้ำให้เหมือนกันทุกซีนที่ปรากฏ
6. **สลับมุมกล้องหลากหลาย:** `environment`, `hero_prop`, `visual_metaphor`, `character_action` | `image_prompt` ภาษาอังกฤษเท่านั้น ลงท้าย `cinematic anime illustration, ultra detailed, 8k, no text, no watermark` | `"motion_card": {{ "type": "none" }}` ทุกซีน

## เนื้อหาต้นฉบับที่นำเข้า:
{CUSTOM_CONTENT}

ตอบกลับเป็น JSON ตามโครงสร้างนี้เท่านั้น:
{{
  "is_video_series": true,
  "ep_number": "{ep_label}",
  "chapter_ref": "{safe_chapter_ref}",
  "episode_title": "ชื่อคลิปภาษาไทยที่ดึงดูดและตรงกับเนื้อหา",
  "scenes": [
    {{
      "scene_no": 1,
      "shot_category": "environment | hero_prop | visual_metaphor | character_action",
      "narration": "บทพากย์ภาษาไทยถูกต้องตามต้นฉบับ เว้นวรรคอ่านง่าย",
      "highlight": "",
      "image_prompt": "Wide establishing shot of ..., cinematic anime illustration, ultra detailed, 8k, no text, no watermark",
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

        prompt = f"""# ROLE: Cinematic Anime/Manhwa Director (Anti-Repetitive Visual Storytelling)
ภารกิจ: แปลงเรื่องย่อด้านล่างเป็นสตอรี่บอร์ดวิดีโออนิเมะจำนวน **{scene_range}** สำหรับ {ep_label}

## กติกาความยาวและบทพากย์ ({TARGET_DURATION}):
1. {duration_rule}
2. **บทพากย์ไทย (narration):** {char_range} ผสมผสานระหว่างเสียงบรรยายกับคำพูดสั้นๆ ของตัวละครในซีนที่เหมาะสมเพื่อให้เรื่องมีชีวิตชีวา และตั้งค่า `"highlight": ""` ทุกซีน

## กติกาภาพประกอบ (STRICT ANTI-BORING VISUAL RULES):
1. **ห้ามวาดแค่ตัวละครยืนเก๊กทุกซีน!** บังคับสลับใช้ช็อตต่อไปนี้อย่างน้อย 40% ของจำนวนซีนทั้งหมด:
   - **Macro Object / Hero Prop:** ซูมเจาะวัตถุสำคัญเต็มจอ เช่น แหวนเรืองแสง, ไข่สัตว์อสูรร้าว, ผลไม้วิญญาณ, โต๊ะอาหาร, อาวุธ, ถ้วยชา, โทรศัพท์
   - **Visual Metaphor (ภาพเปรียบเปรยสกิล/พลัง):** แทนที่จะวาดคนยืนเบ่งพลัง ให้วาดเป็นสัญลักษณ์แทน เช่น เมล็ดพันธุ์มรกตแตกหน่อเติบโตเป็นต้นไม้ยักษ์, โซ่ตรวนเหล็กดำที่ขาดสะบั้น, พายุสายฟ้าผ่ากลางมหาสมุทร
   - **Creature / Extreme Detail:** ซูมเจาะแค่ดวงตาสัตว์อสูร, กรงเล็บ, หรือภาพมุมกว้าง (Wide Establishing Shot) ของสถานที่/เมือง/ห้องโถง
2. **Character Consistency (เฉพาะซีนที่มีตัวละคร):** บรรยายหน้าตา สีผม สีตา และชุดของตัวละครหลักให้ตรงกันทุกซีน และให้ทำท่าทางที่มีอารมณ์/แอคชันชัดเจน (ห้ามยืนนิ่งซ้ำมุมเดิม)
3. **Image Prompt (ภาษาอังกฤษเท่านั้น สำหรับ Flux):** ระบุ [Shot Type / Camera Angle] + [Subject: Object / Metaphor / Beast / Character Action] + [Rich Environment & Lighting] + Solo Leveling manhwa anime style, ultra detailed, 8k, no text, no watermark
4. ตั้งค่า `"motion_card": {{ "type": "none" }}` ทุกซีนเพื่อให้ภาพอนิเมะแสดงเต็มจอแบบคลีนที่สุด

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
      "image_prompt": "Macro close-up shot of ..., Solo Leveling manhwa anime style, ultra detailed, 8k, no text, no watermark",
      "camera_motion": "zoom_in | zoom_out | pan_left | pan_right",
      "fx_overlay": "none",
      "motion_card": {{ "type": "none" }}
    }}
  ],
  "voice_script": "รวมบทพากย์ทุกซีนบรรทัดละ 1 ซีน"
}}"""

    # ยิงแค่ 3 โมเดลหลัก (คลีนๆ) + ประกอบ URL แบบแยกคำกันบั๊ก Markdown 100%
    models_to_try = list(dict.fromkeys([MODEL_NAME, "gemini-2.5-flash", "gemini-flash-latest"]))
    gen_host = ".".join(["generativelanguage", "googleapis", "com"])
    api_base = "https" + "://" + gen_host + "/v1beta/models"
    req_timeout = 150 if ("3 - 5" in TARGET_DURATION or "2 - 3" in TARGET_DURATION) else 90
    result_json = None

    for mdl in models_to_try:
        overload_hits = 0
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
                print(f"⏱️ {mdl} Key #{idx} timed out ({req_timeout}s) -> ข้ามไปโมเดลถัดไปทันที!", flush=True)
                break
            except Exception as e:
                safe_err = re.sub(r"key=[A-Za-z0-9._-]+", "key=***", str(e))
                print(f"⚠️ Key #{idx} exception: {safe_err}", flush=True)
        if result_json:
            break

    assert result_json, "❌ All Gemini API keys failed to generate storyboard"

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
