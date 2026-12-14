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

def write_gh_env(k, v):
    gh_env = os.getenv("GITHUB_ENV")
    if gh_env:
        with open(gh_env, "a", encoding="utf-8") as f:
            f.write(f"{k}={v}\n")

def extract_ep_num(text):
    m = re.search(r"(\d+)", str(text or ""))
    return int(m.group(1)) if m else None

def main():
    assert GAS_URL, "❌ Missing GAS_URL secret"
    keys = [k.strip() for k in RAW_KEYS.split(",") if k.strip()]
    assert keys, "❌ Missing GEMINI_API_KEYS secret"

    print("📡 Fetching recaps & existing episodes from Google Sheets...", flush=True)
    data = requests.get(f"{GAS_URL}?action=video_series", timeout=40).json()
    recaps = data.get("recaps", [])
    episodes = data.get("episodes", [])
    chars = data.get("characters", [])
    assert recaps, "❌ No recaps found in Google Sheets"

    done_nums = set()
    for ep in episodes:
        n = extract_ep_num(ep.get("ep_number"))
        if n is not None:
            done_nums.add(n)

    print(f"📚 Already generated episodes ({len(done_nums)}): {sorted(done_nums)[-10:]}", flush=True)

    chosen_recap = None
    target_num = None

    if EP_OVERRIDE:
        target_num = extract_ep_num(EP_OVERRIDE)
        for idx, r in enumerate(recaps, start=1):
            r_num = extract_ep_num(r.get("chapter_title")) or idx
            if r_num == target_num:
                chosen_recap = r
                break
        if not chosen_recap and target_num and 1 <= target_num <= len(recaps):
            chosen_recap = recaps[target_num - 1]
    else:
        for idx, r in enumerate(recaps, start=1):
            r_num = extract_ep_num(r.get("chapter_title")) or idx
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
ภารกิจ: แปลงเรื่องย่อด้านล่างเป็นสตอรี่บอร์ดวิดีโอสั้นแนวตั้ง (9:16) จำนวน 8–10 ซีน สำหรับ {ep_label}

## กติกาเหล็ก (STRICT ANTI-BORING VISUAL RULES):
1. **ห้ามวาดแค่ตัวละครยืนเก๊กทุกซีน!** ใน 8–10 ซีน **ต้องมีอย่างน้อย 3–4 ซีนที่ไม่มีหน้าตัวละครเต็มตัว** โดยบังคับสลับใช้ช็อตเหล่านี้:
   - **Macro Object / Hero Prop:** ซูมเจาะวัตถุสำคัญเต็มจอ เช่น แหวนเรืองแสง, ไข่สัตว์อสูรร้าว, ผลไม้วิญญาณ, โต๊ะอาหาร, อาวุธ, ถ้วยชา, โทรศัพท์
   - **Visual Metaphor (ภาพเปรียบเปรยสกิล/พลัง):** แทนที่จะวาดคนยืนเบ่งพลัง ให้วาดเป็นสัญลักษณ์แทน เช่น เมล็ดพันธุ์มรกตแตกหน่อเติบโตเป็นต้นไม้ยักษ์, โซ่ตรวนเหล็กดำที่ขาดสะบั้น, พายุสายฟ้าผ่ากลางมหาสมุทร
   - **Creature / Extreme Detail:** ซูมเจาะแค่ดวงตาสัตว์อสูร, กรงเล็บ, หรือภาพมุมกว้าง (Wide Establishing Shot) ของสถานที่/เมือง/ห้องโถง
2. **Character Consistency (เฉพาะซีนที่มีตัวละคร):** บรรยายหน้าตา สีผม สีตา และชุดของตัวละครหลักให้ตรงกันทุกซีน และให้ทำท่าทางที่มีอารมณ์/แอคชันชัดเจน (ห้ามยืนนิ่งซ้ำมุมเดิม)
3. **Image Prompt (ภาษาอังกฤษเท่านั้น สำหรับ Flux):** ระบุ [Shot Type / Camera Angle] + [Subject: Object / Metaphor / Beast / Character Action] + [Rich Environment & Lighting] + Solo Leveling manhwa anime style, ultra detailed, 8k, no text, no watermark
4. **บทพากย์ไทย (narration) & คาราโอเกะ (highlight):** 1–2 ประโยคกระชับเร้าใจ (40–80 ตัวอักษร) **ผสมผสานระหว่างเสียงบรรยายกับคำพูดสั้นๆ ของตัวละครในซีนที่เหมาะสมเพื่อให้เรื่องมีชีวิตชีวา** โดยตั้งค่า highlight เป็นค่าว่าง "" ทุกซีน (ไม่ต้องใส่สีไฮไลต์)
5. ตั้งค่า motion_card เป็น {{"type": "none"}} ทุกซีนเพื่อให้ภาพอนิเมะแสดงเต็มจอแบบคลีนที่สุด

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

    models_to_try = [MODEL_NAME, "gemini-3.5-flash"]
    result_json = None

    for mdl in models_to_try:
        for idx, key in enumerate(keys, start=1):
            print(f"🚀 Calling {mdl} with key #{idx}/{len(keys)}...", flush=True)
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={key}"
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": 0.8,
                    "responseMimeType": "application/json"
                }
            }
            try:
                resp = requests.post(url, json=payload, timeout=120)
                if resp.status_code == 200:
                    raw_text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                    result_json = json.loads(raw_text)
                    print(f"✅ Storyboard generated via {mdl} (key #{idx})!", flush=True)
                    break
                else:
                    print(f"⚠️ Key #{idx} failed (HTTP {resp.status_code}): {resp.text[:140]}", flush=True)
            except Exception as e:
                print(f"⚠️ Key #{idx} exception: {e}", flush=True)
        if result_json:
            break

    assert result_json, "❌ All Gemini API keys failed to generate storyboard"

    result_json["is_video_series"] = True
    result_json["ep_number"] = ep_label
    # [V28.1 NO-HIGHLIGHT]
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
    r_save = requests.post(GAS_URL, data=json.dumps(save_payload), headers={"Content-Type": "text/plain;charset=utf-8"}, timeout=40)
    print(f"✅ Saved to Google Sheets (HTTP {r_save.status_code})!", flush=True)

    # รอ 4 วินาทีให้ Google Sheets อัปเดตข้อมูลเสร็จสมบูรณ์ก่อนสั่งเรนเดอร์
    time.sleep(4)
    write_gh_env("ALL_DONE", "false")
    write_gh_env("NEXT_EP", ep_label)

if __name__ == "__main__":
    main()
