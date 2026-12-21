# Shadian Comic & Story Director Skill (V9.3 — เย่เสี่ยวเสวี่ย / ภานุสตอรี่)

## 1. โครงสร้างการเล่าเรื่อง 5 จังหวะ (5-Beat Shot Grammar — 6 ถึง 8 ซีน / ~45–55 วินาที)
1. **`closeup_hook` (00:00–00:03):** เปิดด้วยช็อตโคลสอัพหน้าตัวเอก (`closeup_dark_eyes` หรือ `front_smirk`) วางตำแหน่ง `closeup_center` พูดประโยคเปิดปมกระแทกใจ
2. **`confront_over_shoulder` (00:03–00:12):** ฉากประจันหน้า วางตัวเอกหันหลัง (`back_stand`) ที่ `left_fg` (ระยะใกล้) + คู่กรณี (`front_arrogant` / `front_calm`) ที่ `right_mid` + วาง `fg_prop` (`prop_office_desk.png` หรือ `prop_counter_front.png`) คั่นกลางเพื่อสร้างมิติห้องจริง
3. **`action_whip_spin` (00:12–00:16):** จังหวะฟาด/เหวี่ยง ใช้ท่า `back_grab` + `front_shock` พร้อม `motion: whip_in / spin_launch / shake_hit` และสติกเกอร์ `["anger", "collision", "dash"]`
4. **`building_shake_climax` (00:16–00:26):** ตัดออกภาพภายนอกตึก (`bg_building_ext_day.png` หรือ `NEW`) เปิด `beat_fx: "building_shake_lightning"` (ตึกสั่น + กรอบสายฟ้า + สปีดไลน์ + ข้อความวิ่ง Danmaku แซวฮาๆ)
5. **`aftermath_ko` (00:26–00:35):** ตัดกลับเข้าห้อง คู่กรณีนอนหมอบ (`ko_floor`) ตัวเอกยืนนิ่ง (`front_smirk` / `front_calm`) ปิดมุกหรือตบเข้าข้อคิดชีวิตแบบเฉียบคม

## 2. กฎการหยิบ Asset (100% / 70-30 Rule)
- **ตัวละคร (`actors`):** ห้ามให้ FLUX เจนคนลงฉากหลังเด็ดขาด! ใช้เฉพาะตัวละคร PNG พื้นใส (ถ้าเป็นโหมด `SCRIPT_FIRST_CASTING` สามารถกำหนดตัวละคร/ท่าใหม่ได้พร้อมแนบ `character_specs` เพื่อให้ระบบส่งเข้าคิวปั้น Tampermonkey V2.3 ก่อนเรนเดอร์)
- **ฉากหลัง (`bg`):** เลือกใช้ฉากเดิมในคลัง ~70% ถ้าบทต้องการสถานที่ใหม่ค่อยใส่ `"bg": "NEW"`, `"bg_prompt": "..."` (ต้องระบุ empty location, NO humans), และตั้งชื่อไฟล์ใน `"bg_save_name"` เช่น `bg_office_night.png`
- **ความลึก 6 เลเยอร์:** `BG (z:10)` -> `Midground Actors (z:20)` -> `Foreground Prop (z:28)` -> `Foreground Back-View Actors (z:35)` -> `Motion FX + Stickers + Danmaku (z:45-55)` -> `Karaoke Subtitles (z:65)`
