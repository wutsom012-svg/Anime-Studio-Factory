# Local Royalty-Free BGM Pool (0 บาท / 0 API Quota)
วางไฟล์เพลง `.mp3` หรือ `.wav` ที่ไม่มีลิขสิทธิ์ไว้ในโฟลเดอร์นี้ผ่าน GitHub บน iPad ได้เลย:
- `assets/bgm/anime/` — เพลงประกอบสายอนิเมะแอคชัน/แฟนตาซี (ใช้กับ `Auto Anime Factory`)
- `assets/bgm/dharma/` — เพลงบรรเลงเปียโน/อคูสติกอุ่นๆ (ใช้กับ `Dharma Studio`)
- หรือวางตรง `assets/bgm/` เพื่อใช้ร่วมกันทุกโหมด

เมื่อมีไฟล์ในนี้ `scripts/mix_bgm_sfx.py` จะสุ่มหยิบไปตัดต่อ + วนลูป + ลดเสียงตอนคนพูด (Auto-Ducking) ให้อัตโนมัติทันทีโดยไม่ต้องเสียเวลายิง Lyria ที่ติด 429!
