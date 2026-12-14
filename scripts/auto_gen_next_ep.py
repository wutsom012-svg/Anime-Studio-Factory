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
            "95–135 ตัวอักษรต่อซีน (เขียนให้เต็ม 2–3 ประโยคต่อซีน รวมทั้งคลิปต้องอยู่ที่ประมาณ 2,400–3,300 ตัวอักษร เพื่อให้อ่านออกเสียงยาว 3.5–5 นาทีจริง ห้ามเขียนสั้นเกินไป)",
            "ขยายความเล่าเรื่องอย่างลึกซึ้งเหมือนสารคดี/พอดแคสต์อนิเมะ แบ่งจังหวะเล่าเป็น 5 องก์ชัดเจน: (1) ซีน 1–2 ยิงฮุกเปิดเรื่องให้หยุดนิ้ว (2) ซีน 3–7 ปูที่มา เบื้องหลัง และบริบทสถานที่/ตัวบุคคล (3) ซีน 8–15 ไต่ระดับเหตุการณ์สำคัญและรายละเอียดเชิงลึก (4) ซีน 16–22 จุดพีค/เหตุการณ์อัศจรรย์หรือคำสอนสำคัญ (5) ซีนท้าย สรุปแก่นสาร ข้อคิด และปิดจบอย่างทรงพลังในคลิปเดียว"
        )
    if "2 - 3 นาที" in dur_label or "2-3" in dur_label:
        return (
            "15–18 ซีน",
            "80–110 ตัวอักษรต่อซีน (เขียน 2 ประโยคเต็มๆ ต่อซีน รวมทั้งคลิปประมาณ 1,350–1,850 ตัวอักษร เพื่อให้อ่านออกเสียงยาวประมาณ 2–3 นาที)",
            "เล่าเรื่องละเอียดครบทุกมิติ ปูที่มา-ไต่ระดับเหตุการณ์-จุดพีค-บทสรุปอย่างสมดุล จบครบในคลิปเดียวที่ความยาวประมาณ 2–3 นาที"
        )
    if "30 วินาที" in dur_label:
        return (
            "5–6 ซีน",
            "35–50 ตัวอักษรต่อซีน (รวมทั้งคลิปไม่เกิน 260 ตัวอักษร เพื่อให้อ่านจบภายใน 25–30 วินาที)",
            "คุมจังหวะกระชับฉับไว ตัดเข้าฮุกตั้งแต่วินาทีแรก อ่านจบทั้งหมดภายใน 30 วินาทีห้ามเกินเด็ดขาด"
        )
    return (
        "8–9 ซีน",
        "45–65 ตัวอักษรต่อซีน (รวมทั้งคลิปประมาณ 420–520 ตัวอักษร เพื่อให้อ่านจบภายใน 45–55 วินาที ไม่เกิน 1 นาที)",
        "คุมความยาวรวมให้อยู่ภายใน 1 นาที (45–55 วินาที) จังหวะเล่าเรื่องน่าติดตาม ไม่ยืดเยื้อ"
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
    # โหมด A: นำเข้าเนื้อหาเอง (จบในคลิปเดียว / One-Shot Standalone)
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
        print(f"🎯 Target standalone clip ID: {ep_label}", flush=True)

        prompt = f"""# ROLE: Viral Anime Documentary Director & Master Storyteller
ภารกิจ: นำเนื้อหาต้นฉบับด้านล่างมาสร้างเป็นสตอรี่บอร์ดวิดีโออนิเมะแนวตั้ง (9:16) แบบ **"จบในคลิปเดียว" (Standalone One-Shot)** จำนวน **{scene_range}**

## กติกาความยาวและโครงสร้าง (STRICT STRUCTURE & DURATION):
1. **ความยาวเป้าหมาย ({TARGET_DURATION}):** {duration_rule}
2. **ความยาวบทพากย์ไทย (narration):** {char_range}
   - ใช้ภาษาไทยที่สละสลวย ไหลลื่น น่าฟัง และเข้ากับโทนเรื่อง (หากเป็นพระไตรปิฎก/พุทธประวัติ/ประวัติศาสตร์ ให้ใช้ภาษาสุภาพ ทรงพลัง เห็นภาพ และกินใจ สามารถสอดแทรกบทสนทนาหรือพุทธพจน์/คำกล่าวสำคัญให้ดูมีชีวิตชีวาได้)
   - ตั้งค่า `"highlight": ""` ทุกซีน
3. **ขยายความอย่างมีคุณค่า:** หากเนื้อหาต้นฉบับที่ผู้ใช้ส่งมาเป็นหัวข้อสั้นๆ (เช่น ชื่อเหตุการณ์ในพระไตรปิฎก) ให้ขยายรายละเอียดเบื้องหลัง บริบท เหตุการณ์สำคัญ และข้อคิดตามหลักฐาน/เรื่องเล่าที่ถูกต้องให้ครบตามความยาวที่กำหนด

## กติกาภาพประกอบ (VISUAL DIVERSITY & RESPECTFUL STYLE):
1. **เลือกสไตล์ภาพอนิเมะให้เข้ากับเนื้อหาอัตโนมัติ:**
   - หากเนื้อหาเกี่ยวกับ **พระไตรปิฎก / พุทธประวัติ / ธรรมะ:** ใช้สไตล์ภาพอนิเมะแสงทองอันสง่างาม สงบ ศักดิ์สิทธิ์ บรรยากาศอินเดียโบราณ (เช่น ป่าไผ่เวฬุวัน แสงจันทร์เพ็ญ ดอกบัว บาตรทองคำ รัศมีธรรม ขบวนพระสงฆ์เดินธุดงค์ท่ามกลางหมอกยามเช้า) องค์ประกอบภาพสำรวมและทรงพลัง
   - หากเนื้อหาเป็นแนวอื่น: เลือกสไตล์ภาพอนิเมะ/มันฮวาที่เข้ากับอารมณ์เรื่องที่สุด
2. **ห้ามวาดภาพซ้ำมุมเดิมทุกซีน!** บังคับสลับใช้ช็อตหลากหลายตลอดทั้งคลิป:
   - **Wide Establishing Shot:** ภาพมุมกว้างบรรยากาศสถานที่/ทิวทัศน์/ผู้คน
   - **Macro Hero Prop:** ซูมเจาะวัตถุสัญลักษณ์สำคัญ (เช่น บาตรทองคำ, คัมภีร์ใบลาน, ดอกบัว, ตะเกียง, แสงจันทร์สะท้อนผิวน้ำ)
   - **Visual Metaphor:** ภาพเปรียบเปรยเชิงสัญลักษณ์ (เช่น ลำแสงนับพันสายพุ่งมารวมเป็นหนึ่งเดียว, ดอกบัวเบ่งบานพ้นน้ำท่ามกลางแสงอรุณ)
   - **Character / Scene Action:** ภาพเหตุการณ์สำคัญที่มีมิติแสงเงาสวยงาม
3. **Image Prompt (ภาษาอังกฤษเท่านั้น สำหรับ FLUX):** ระบุ [Shot Type / Camera Angle] + [Detailed Visual Subject & Setting] + [Cinematic Lighting & Art Style] + anime illustration, ultra detailed, 8k, no text, no watermark
4. ตั้งค่า `"motion_card": {{ "type": "none" }}` ทุกซีนเพื่อให้ภาพแสดงเต็มจอคลีนที่สุด

## เนื้อหาต้นฉบับที่นำเข้า:
{CUSTOM_CONTENT}

ตอบกลับเป็น JSON ตามโครงสร้างนี้เท่านั้น:
{{
  "is_video_series": true,
  "ep_number": "{ep_label}",
  "chapter_ref": "{chapter_ref.replace('"', '')}",
  "episode_title": "ชื่อคลิปภาษาไทยที่ดึงดูดและตรงกับเนื้อหา",
  "scenes": [
    {{
      "scene_no": 1,
      "shot_category": "environment | hero_prop | visual_metaphor | character_action",
      "narration": "บทพากย์ภาษาไทยตามเกณฑ์ความยาวที่กำหนด",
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
    # โหมด B: เรียงตอนอัตโนมัติจาก Google Sheets (Serial Episode Mode)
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
        print(f"🎯 Target next episode: {ep_label} ({chosen_recap.get('chapter_title')})", flush=True)

        chars_txt = "\n".join(
            f"- {c.get('name', '')} ({c.get('gender', '-')}, {c.get('role', '-')}): {c.get('traits', '-')}"
            for c in chars[:8]
        )

        prompt = f"""# ROLE: Cinematic Anime/Manhwa Director (Anti-Repetitive Visual Storytelling)
ภารกิจ: แปลงเรื่องย่อด้านล่างเป็นสตอรี่บอร์ดวิดีโออนิเมะแนวตั้ง (9:16) จำนวน **{scene_range}** สำหรับ {ep_label}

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
  "chapter_ref": "{str(chosen_recap.get('chapter_title', '')).replace('"', '')}",
  "episode_title": "ชื่อตอนภาษาไทยที่เร้าใจ",
  "scenes": [
    {{
      "scene_no": 1,
      "shot_category": "hero_prop | visual_metaphor | beast_detail | environment | character_action",
      "narration": "บทพากย์ภาษาไทยตามเกณฑ์ความยาวที่กำหนด",
      "highlight": "",
      "image_prompt": "Macro close-up shot of ..., Solo Leveling manhwa anime style, ultra detailed, 8k, no text, no watermark",
      "camera_motion": "zoom_in | zoom_out | pan_left | pan_right",
      "fx_overlay": "none",
      "motion_card": {{ "type": "none" }}
    }}
  ],
  "voice_script": "รวมบทพากย์ทุกซีนบรรทัดละ 1 ซีน"
}}"""

    # ==================================================================
    # ยิง Gemini API (วน 8 คีย์อัตโนมัติ + Timeout 240s สำหรับคลิปยาว)
    # ==================================================================
    models_to_try = [
        MODEL_NAME,
        "gemini-2.5-flash",
        "gemini-flash-latest",
        "gemini-3-flash-preview",
        "gemini-3.7-flash",
        "gemini-3.6-flash",
        "gemini-3.8-flash",
        "gemini-3.5-flash",
        "gemini-3.1-flash-lite",
        "gemini-2.5-flash-lite",
        "gemini-flash-lite-latest",
    ]
    models_to_try = list(dict.fromkeys([m for m in models_to_try if m]))
    api_base = "https" + "://generativelanguage.googleapis.com/v1beta/models"
    req_timeout = 150 if ("3 - 5" in TARGET_DURATION or "2 - 3" in TARGET_DURATION) else 90
    result_json = None

    for round_no in (1, 2):
        if round_no == 2:
            print("⏳ รอบแรกติด 503/โควต้าทุกโมเดล -> พัก 15 วินาทีแล้วลองรอบที่ 2...", flush=True)
            time.sleep(15)

        for mdl in models_to_try:
            overload_hits = 0
            zero_quota_hits = 0
            for idx, key in enumerate(keys, start=1):
                print(f"🚀 [R{round_no}] Calling {mdl} with key #{idx}/{len(keys)} (timeout={req_timeout}s)...", flush=True)
                url = f"{api_base}/{mdl}:generateContent?key={key}"
                payload = {
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {
                        "temperature": 0.8,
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
                            print(f"⚡ {mdl} กำลังคนใช้เยอะ (HTTP {resp.status_code}) -> ข้ามไปโมเดลถัดไปทันที!", flush=True)
                            break
                        time.sleep(5)
                    elif resp.status_code == 404:
                        print(f"⚠️ {mdl} ไม่รองรับ (HTTP 404) -> ข้ามไปโมเดลถัดไป", flush=True)
                        break
                    elif resp.status_code == 429:
                        body_txt = resp.text[:160]
                        print(f"⚠️ {mdl} Key #{idx} quota exceeded (HTTP 429): {body_txt}", flush=True)
                        if "check your plan and billing" in resp.text.lower() or "limit: 0" in resp.text.lower():
                            zero_quota_hits += 1
                            if zero_quota_hits >= 2:
                                print(f"⚡ {mdl} โควต้าฟรีเป็น 0 -> ข้ามไปโมเดลถัดไปทันที!", flush=True)
                                break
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
