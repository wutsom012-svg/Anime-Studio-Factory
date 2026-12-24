# Fixed Branding Assets (`assets/branding/`)

โฟลเดอร์นี้สำหรับเก็บไฟล์ภาพแบรนด์คงที่ของรายการ **ลูกถาม-แม่ตอบ (Audiobook Studio)** เพื่อนำมาใช้ซ้ำอัตโนมัติในทุกตอนโดยไม่ต้องสุ่มเจนใหม่

---

## ไฟล์ที่รองรับ (Static Branding Files)

### 1. `intro_cover.png`
- **หน้าที่:** ภาพปกเปิดคลิป (Opening / Intro Cover Image) ที่ใช้ซ้ำในช่วงเปิดเรื่องของทุกตอน
- **สเปกแนะนำ:**
  - แนวนอน YouTube (`16:9`): `1920x1080` หรือ `1280x720` พิกเซล (PNG)
  - แนวตั้ง Shorts/Reels (`9:16`): `1080x1920` พิกเซล (PNG, ระบบจะจัดเฟรมแบบ Head-Safe Cover ให้อัตโนมัติ)
- **พฤติกรรมในระบบ:** หากพบไฟล์ `assets/branding/intro_cover.png` เอนจินเรนเดอร์จะนำภาพนี้ไปใช้เป็นภาพเปิดคลิป (Intro Visual) ช่วงต้นตอนโดยอัตโนมัติ

### 2. `logo_luktham_maetob.png`
- **หน้าที่:** โลโก้ / ลายน้ำประจำรายการ (Transparent Watermark / Channel Logo) ซ้อนทับที่มุมภาพตลอดทั้งคลิป
- **สเปกแนะนำ:**
  - ไฟล์ **PNG พื้นหลังโปร่งใส (RGBA Alpha Channel)**
  - ความกว้างแนะนำ `300–600 px` (ระบบจะย่อสัดส่วนอัตโนมัติให้พอดีมุมขวาบน ไม่บังซับไตเติลด้านล่าง)
- **พฤติกรรมในระบบ:** หากพบไฟล์ `assets/branding/logo_luktham_maetob.png` เอนจินเรนเดอร์จะซ้อนโลโก้ลงที่มุมขวาบนของวิดีโออย่างแนบเนียนตลอดคลิป

---

## การเรียกใช้งาน & Fallback อัตโนมัติ

เอนจิน `scripts/tripitaka_audiobook_engine.py` รองรับพารามิเตอร์:

```bash
python scripts/tripitaka_audiobook_engine.py --branding-dir assets/branding
```

- **Graceful Fallback (ไม่แครช 100%):** หากยังไม่ได้วางไฟล์ `intro_cover.png` หรือ `logo_luktham_maetob.png` (หรือไม่มีโฟลเดอร์) ระบบจะแสดงข้อความแจ้งเตือน (`WARNING`) ใน Log พร้อมเวลา `Asia/Bangkok (UTC+7)` แล้วเรนเดอร์วิดีโอต่อจนจบตามปกติโดยไม่หยุดทำงาน
