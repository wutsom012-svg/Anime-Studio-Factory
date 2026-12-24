# AGENTS.md — กฎถาวรและสมุดจดความผิดพลาดของช่อง (100% Free Stack)
> เจอจุดไหนขัดใจในคลิป เปิดแก้ไฟล์นี้บน GitHub จาก iPad แล้วเพิ่ม 1 บรรทัด — คลิปต่อไปจะจำและแก้ตามทันที

## 1. แยกกติกาตามโหมด (ห้ามปนกันเด็ดขาด!)
- **โหมดซีรีส์เนื้อเรื่องต่อเนื่อง (`Auto Anime Serialized`):**
  - **ห้ามใส่คำคลิกเบต/คำชวนเม้นต์ในบทพากย์เด็ดขาด:** ห้ามเปิดด้วย "หยุดดูด่วน", "ห้ามพลาด", "ตัวนี้แหละจุดเปลี่ยน" และห้ามปิดด้วย "คิดว่าใครจะรอด พิมพ์บอกกันหน่อย"
  - **เล่าต่อจากตอนก่อนหน้าแบบไร้รอยต่อ:** ซีน 1 ต้องเปิดต่อจากเหตุการณ์ค้างของ `EP.(N-1)` ทันที แล้วเล่าเหตุการณ์จริงในตอนให้ครบทุกรายละเอียด (ซอยถี่ 14–16 ซีน ซีนละ 42–60 ตัวอักษร รวม ~680–860 ตัวอักษร = เปลี่ยนภาพทุก 3.5–4.5 วิ, ซับ 1–2 บรรทัด)
  - **ซีนสุดท้าย = Cliffhanger เนื้อเรื่องแท้ๆ:** ทิ้งจังหวะลุ้นจากเหตุการณ์จริงในเรื่องเพื่อส่งไม้ต่อให้ `EP.(N+1)`
- **โหมดธรรมะ / คลิปเดี่ยว (`Dharma Studio` / `One-Shot`):**
  - วินาที 0–3 เปิดด้วยปมชีวิตจริง คำสารภาพ หรือความย้อนแย้งที่หยุดนิ้วได้ทันที
  - ซีนสุดท้ายทิ้งคำถามปลายเปิดหรือข้อคิดชวนถก 1 ประโยคเพื่อกระตุ้น Comment & Hype

## 2. ภาษาพูด & เสียงพากย์ไทย
- **Humanizer ภาษาพูดคนจริง:** ห้ามเขียนภาษาแปลแข็งๆ ("เขาจึงทำการ...", "ในเวลาต่อมา...") และห้ามใช้ภาษาไลฟ์โค้ช/คำเทศน์สำเร็จรูป
- ห้ามใส่เครื่องหมาย `?` หรือ `!` ซ้อนกันท้ายประโยคไทย (กัน Gemini TTS ตวัดหางเสียงสูงเพี้ยน)
- เว้นวรรคตามจังหวะหายใจจริงของคนไทย เพื่อไม่ให้อ่านรวบคำหรืออ่านชื่อตัวละครเพี้ยน

## 3. งานภาพ Cloudflare FLUX & ความต่อเนื่อง
- **ห้ามมีตัวอักษรไทยหรือคำสั่งให้วาดข้อความใน `image_prompt`:** `image_prompt` ต้องเป็นภาษาอังกฤษล้วน 100% และลงท้าย `, no text, no watermark, no letters` เสมอ (กันภาพมีตัวอักษรประหลาดโผล่)
- **คุมสไตล์ภาพเดียวทั้งคลิป:** โหมด 35mm ใช้ 35mm ล้วน / โหมด 2D ใช้ 2D ล้วน / ฝั่งอนิเมะใช้ Solo Leveling manhwa anime ล้วน
- **โหมดเดินคุย (`WALK_*`):** ฉากหลังต้องว่างเปล่าไร้ผู้คน 100% ห้ามมีคน มือ หรือใบหน้าติดในฉากหลัง
- **ซีนพุทธกาล:** ห้ามพระพุทธเจ้าพนมมือไหว้ใคร ห้ามพระสงฆ์ปากชมพู/แก้มแดง ใช้อินเดียโบราณเท่านั้น (ห้ามโคมแดงจีน/เจดีย์จีน)
- **ล็อกลักษณะตัวละครและสัตว์อสูร:** ก๊อปคำบรรยายหน้าตา สีผม สีตา ชุด และสี/รูปร่างสัตว์อสูรคำเดิมเป๊ะๆ ลงในทุกซีนที่ปรากฏ

## 4. Mistake Log
- [2026-12-18] ตัดคำ AI Slop boost (8k, masterpiece, ultra detailed) ออกจากพรอมพ์ภาพทั้งหมดตาม `vendor/visual-skills/image/references/de-slop.md`
- [2026-12-18] ล็อกระบบเริ่มต้นเป็น 100% Free-Only (Gemini Free Keys + Cloudflare FLUX 6 บัญชี)
- [2026-12-18] แยกโหมดเนื้อเรื่องต่อเนื่องออกจากกฎคลิกเบต/ชวนคอมเมนต์ + ปิด `silenceremove` ที่หั่นคำไทยเพี้ยน + ใช้ `pythainlp` ตัดคำซับไม่ให้ฉีกกลางคำ

- [2026-12-18] **Fast-Cut Micro-Beat & Show, Don't Tell:** โหมดอนิเมะซอยเป็น 14–16 ซีน (42–60 ตัว/ซีน) เปลี่ยนภาพทุก 3.5–4.5 วิ และห้ามเอาคำบรรยายชุด/ทรงผม/สีตามาอ่านซ้ำในบทพากย์ไทย `narration` (เก็บไว้เฉพาะใน `image_prompt`)

- [2026-12-19] **V8.9 Full Repo Fix:** ขยายตัวละครเป็น 20 คนพร้อมคัดตามชื่อที่โผล่ในตอน + รองรับ `visual_anchor` + เพิ่ม Story Memory ย้อนหลัง 4 ตอน + เพิ่ม `gemini-2.5-flash-lite` & 503 Rescue + ย้าย `cron` หนี 20:00 น. + แกะ Prompt แท้จาก ViMax/ai-film-skills + รองรับ Local BGM Pool ใน `assets/bgm/`

- [2026-12-19] **V8.9.2 Voice Gender Guard & Fast-Pace:** ล็อกเพดานเสียงชาย F0 <= 158 Hz (ถ้า Gemini TTS หลุดเสียงหญิงสลับ NiwatNeural +10% ทันที) + ตัดเงียบหัวท้ายอย่างปลอดภัย (-46dB, เหลือหาง 120ms กันตัดพยางค์ไทย) + เร่งจังหวะ 1.08x

- [2026-12-19] **V8.9.4 Real-API Model & 3.8 TTS Upgrade:** ปลด `gemini-2.5-flash-lite` (404) แทนด้วย `gemini-3.1-flash-lite` (200 OK 0.4s) + ช่วงเช้าใช้ `gemini-4-helium -> gemini-3.8-flash -> gemini-2.5-flash` + อัปเกรดเสียงพากย์ฟรีเป็น `gemini-3.8-flash-tts` / `gemini-3.8-flash-lite-tts`

- [2026-12-19] **V8.9.6 Quality-First Parallel Race:** สุ่มกระจายครบทั้ง 8 คีย์ฟรีทุกรอบ + ช่วงเช้า-บ่ายยิงคู่ขนาน `4-hydrogen` & `4-helium` แล้วตุน `2.5-flash` ที่ +3s (รอลุ้นรุ่น 4 สูงสุด 25s ถ้าแน่น/503 หยิบ Flash ในกระเป๋าใช้ทันที 0 วิ)

- [2026-12-19] **V8.9.7 Dharma Sync + Thai Normalizer + GitHub BGM Pool:** ซิงก์ Parallel Race 8 คีย์ + `gemini-3.8-flash-tts` เข้า `Dharma Studio`, ติดพจนานุกรมแก้คำอ่านไทย (`scripts/thai_tts_normalizer.py`: `ทว่า`->`ทะว่า`, `อิ่นหง`->`อิ่น หง`, ห้ามคำแปลแข็งอย่าง `ทีมใหญ่` ให้ใช้ `ฝูงใหญ่`) ทั้ง 2 โรงงาน และดึงเพลง BGM ไร้ลิขสิทธิ์จาก GitHub ลง `assets/bgm/`

- [2026-12-19] **V8.9.7 Pure-Thai TTS Guard:** ห้ามส่งคำสั่งภาษาอังกฤษ (`Speak strictly...`) ปนใน `contents` ของ `gemini-3.8-flash-tts` (รุ่น 3.8 อ่านคำสั่งออกเสียง!) ดักตัดเหลือบทไทยล้วน 100% + กันคลิปเสียงยาวผิดปกติเกิน 9.5 วิ

- [2026-12-19] **V9.0 Hybrid Nano Banana + Dharma Pure-Thai TTS Sync:** แยกคีย์จ่ายเงิน `GEMINI_IMAGE_PAID_KEY` เฉพาะซีนตัวละครใน `assets/chars/` (Hard Cap Anime=10/Dharma=8 ภาพ ~10-15฿/ตอน, ซีนวิวใช้ CF FLUX $0) + ซิงก์ Pure-Thai TTS Guard & Over-Length Guard ให้ฝั่ง Dharma Studio ครบ 100%

- [2026-12-19] **V9.0.2 Free-by-Default & Opt-In Checkboxes (Anime + Dharma Sync):** ล็อกค่าเริ่มต้นทุก Workflow และ `cron` เป็นฟรี 0 บาท (`FREE_FLUX_ONLY`) + ปิดเสียงเปลี่ยนฉากกระแทกเป็นค่าเริ่มต้น (`enable_transition_sfx: false`), เพิ่มช่องติ๊ก Checkbox ใน Actions เพื่อเปิด Nano Banana / SFX เฉพาะตอนต้องการ, กด Male Guard <= 148 Hz และเพิ่มหางเสียง 0.24s กันตัดคำท้าย

- [2026-12-19] **V9.0.3 TTS Loop Fix & FLUX NSFW Guard:** หยุดลูปซ้อน `_v893_niwat.mp3` ด้วย direct `edge_tts` subprocess + hard recursion guard, ปรับเพดานเสียงชายเป็น 162 Hz, สลับ TTS หลักจาก `3.8-flash-tts` เป็น `2.5-flash-preview-tts` + เสียง `Charon`, และติด FLUX NSFW Auto-Sanitizer กัน HTTP 400 code 8007 ทั้ง 2 โรงงาน

- [2026-12-19] **V9.0.4 Turbo Anime Voice & Kill Ghost Drone BGM:** เปลี่ยนเสียงอนิเมะเป็น `EDGE_NIWAT_FAST_PRO` (สปีด +22% / เป้า 16.5 cps + หางเสียง 0.08s ตัดความเนิบนาบ), ผูก `assets/bgm/` หน้า Lyria ใน `mix_bgm_sfx.py` และบล็อก Ambient Drone สังเคราะห์ ('เสียงเปรต') ถาวร

- [2026-12-19] **V9.1 Clean Google TTS Reset:** รื้อ Wrapper เสียงที่ซ้อนทับ 5 ชั้น (`V8.9.2`–`V9.0.4`) และ F0 Gender Guard ออกทั้งหมด เหลือฟังก์ชัน Google TTS ชั้นเดียว (`GEMINI_GOOGLE_TTS`, ชาย=`Puck`, สปีด `1.22x`, สำรอง `gTTS`) ไม่วนลูป 100%

- [2026-12-21] **V9.2 Step A (Openverse + Librosa Beat Sync):** เพิ่ม `scripts/openverse_harvester.py` (ค้นเพลง BGM & SFX CC0/CC-BY ไม่ใช้ Key) และ `scripts/beat_analyzer.py` (วิเคราะห์ BPM/strong_beats ด้วย `librosa` + NumPy fallback + ล็อกเพลง `chosen_bgm.txt` ฝัง `window.__BEAT_MAP__` ลง `index.html`)

- [2026-12-21] **V9.2 Step B (Disney Motion FX + Beat-Synced Shake & Comic Lightning):** สร้าง `engine/v92_motion_fx.js` (กล้องเด้งดิสนีย์, ตึกสั่นลง `strong_beats`, กรอบสายฟ้า + เส้นสปีดไลน์ SVG, โหมดธรรมะฝุ่นแสงทอง, และ `window.V92Sprite` สำหรับ 2D Cutout), สร้าง `skills/motion_design_12_principles.md`, อัปเดต `beat_analyzer.py` ให้ฝัง inline อัตโนมัติลง `index.html` และเติมคลังเพลง Kevin MacLeod + SFX สะอาดครบทั้ง 3 โฟลเดอร์

- [2026-12-21] **V9.2 Step C (Single-Shot TTS + Auto-Align + Karaoke Sync):** เพิ่ม `scripts/single_shot_tts.py` (เจนเสียง Google Gemini TTS ครั้งเดียวทั้งตอน voice=`Puck`, speed=`1.20x`, ตัดแบ่ง `s01.mp3..sNN.mp3` ด้วย silencedetect+DP), ปลุก `engine/karaoke_sync.js` (ซับคาราโอเกะเด้งตามคำ z-index 65 ไม่สั่นตามกล้อง), เพิ่ม `pythainlp`, และลบเพลง Jingle Bells ออกจาก `assets/bgm/dharma/`

- [2026-12-21] **V9.2-F GitHub Character Pack:** ค้นหาและคัดลอกไฟล์เต็มตัวละคร 2D หลายท่าจาก GitHub ลง `assets/characters_github/raw/` (15 ไฟล์) + ประกอบ `active_rig/` พื้นใสแยกจาก `assets/characters/` เดิม พร้อมปุ่ม `use_github_characters` ใน `dharma_studio.yml`

- [2026-12-21] **V9.2-G Dict Guard (`dharma_hybrid_engine.py`):** เพิ่ม `_v92g_ensure_script_dict()` ดักก่อน `data['story_mode'] = story_mode_key` แก้ `TypeError: 'str' object does not support item assignment` เมื่อ V8.9.7 Parallel Race Dharma คืน JSON string (รองรับแกะ markdown fence, double-encoded JSON, และซ่อม JSON ที่ถูกตัดท้าย)

- [2026-12-21] **V9.8-B Epic Cinema & CF Pool Fix (`DHARMA_60S_PURE` + Repo Fixes):** ห้ามใช้ภาพ 2D การ์ตูนใน `DHARMA_60S_PURE` (เก็บ 2D ไว้เฉพาะ `WALK_TON_FRIEND` / โหมดเดินคุยเท่านั้น) และห้ามใช้ Stock Photo แบนๆ — บังคับใช้สไตล์ High-Budget Theatrical Documentary Cinema (แสงจันทร์/แสงเทียนทองตัดฟ้าครามลึก, ห้ามวัดจีน), ซอย 12 ช็อตผ่าน Thread-Safe CF Pool 6 บัญชี + HF Fallback, เสียงแยกซีนด้วย Gemini AI TTS ครบ 8 คีย์, ซับตรงตามคำพูดจริงจับเวลาด้วย `gemini_stt_sync.py` + RMS Valley Sync, และแก้บั๊ก `asset_scene_director.py` + `sync_sheets.py`

- [2026-12-24] **V13.7 Vision QC + FLUX 16:9 Head-Safe Framing + Positive Prompting + Repo Fixes:** แก้ภาพหัวขาดใน 16:9 ด้วย head-safe upper crop (28%) ใน `shared_media_core.py` + ส่งขนาด native ให้ HF FLUX fallback + ล็อกพรอมพ์ FLUX แบบเชิงบวก (ตัดคำปฏิเสธ pink-elephant ที่ทำให้หลุดภาพถ่าย/มือเพี้ยน เหลือเฉพาะ `no text, no watermark, no letters`) พร้อมตรึงสไตล์ไว้ต้นพรอมพ์ผ่าน `compose_flux_prompt`; อัปเกรด `audiobook_qc_agent.py` แยกแถบป้าย `#shot` เหนือภาพไม่บังมุมภาพ + เก็บ `still_bad`/`regen_failed`/overflow ครบไม่โดนทับ + สถานะ `ISSUES_REMAINING`; แก้ข้าม `thought` part ของ Gemini ครบทุกเอนจิน, แก้บั๊ก `SCRIPT_ONLY_REVIEW` ใน `tripitaka_audiobook_engine.py`, ปรับ `silenceremove` ปลอดภัย (-46dB + เหลือหาง 100–140ms) และเติม `gemini-2.5-flash-preview-tts` สำรองใน `dharma_hybrid_engine.py`

- [2026-12-24] **V13.8 DUAL_MOM_SON Zero-Pop Audio & Pacing (`tripitaka_audiobook_engine.py`):** แก้เฉพาะโหมดลูกถาม-แม่ตอบ (`DUAL_MOM_SON`): ถอด `silenceremove` ออกจากสาย FFmpeg + เติม micro-declick 15ms และ `apad=0.14` ก่อน `atempo` + รัน `loudnorm` ก่อนเติมเงียบ, ปิดท้ายด้วย `_finish_dual_qa_wav_pcm` (ล้าง DC offset + กรองเฉพาะเงียบสนิทต่ำกว่า `-54dB` โดยเก็บหางเสียงไทย 260ms + Hann fade-in 35ms/fade-out 90ms ลงศูนย์สนิท + เงียบหัว 45ms กันเสียงพึ่บตอนสลับคนพูด 100%), แยกหัวข้อขึ้นท่อนใหม่ไม่แปะท้ายย่อหน้าเดิม, คง `\n\n` ให้ TTS หายใจตามย่อหน้า, และตั้งจังหวะเว้นหายใจแบบคุยจริง (ลูก->แม่ 1.00s, แม่->ลูก 0.90s, ก่อนหัวข้อ 0.95s, ท่อนต่อเนื่อง 0.60s)
