# Motion Design Skill: Disney 12 Principles for Anime-Studio-Factory (V9.2)

1. **Squash & Stretch:** ตัวละคร 2D Cutout ตอนกระโดด/ตกใจ/โดนอัด ใช้ `scaleX: 1.16, scaleY: 0.84` ก่อนเด้งกลับ (ห้ามขยับแข็งทื่อเหมือนกระดาษ)
2. **Anticipation (ถอยก่อนพุ่ง):** ก่อนตัวละครพุ่งออกหรือฟัน ให้ถอยเล็กน้อย `0.08s` (`power2.in`) แล้วค่อยดีดออกด้วย `back.out(1.7)`
3. **Staging (จัดองค์ประกอบชัด):** แยกเลเยอร์ Background, Cutout Character, SVG Comic FX (`z-index: 45`), และ Subtitle (`z-index: 60+`) — ห้ามสั่นซับไตเติลเด็ดขาด
4. **Follow Through & Overlapping Action:** เมื่อกล้องหยุดซูมหรือตัวละครเบรก ให้เส้นสปีดไลน์/สายฟ้า/พาร์ติเคิลไหลต่ออีก `0.15-0.25s`
5. **Slow In & Slow Out:** ห้ามใช้ `ease: "none"` กับการซูมหรือเลื่อนตัวละคร (ใช้ `power3.out` หรือ `back.out` ฝั่งอนิเมะ, `sine.inOut` ฝั่งธรรมะ)
6. **Arcs (เส้นโค้ง):** ช็อตเหวี่ยงตัวละคร/สิ่งของให้เคลื่อนเป็นโค้งพร้อมหมุน (`V92Sprite.spinLaunch`)
7. **Secondary Action:** ภาพนิ่งดูมีชีวิตด้วยกล้องสั่นตามบีท (`strong_beats`), กรอบสายฟ้ากระพริบ 2 เฟรม, หรือละอองแสงทองฝั่งธรรมะ
8. **Timing (คุมจังหวะด้วย Librosa):**
   - **Auto Anime:** ซีนกระชับ, Impact Shake `0.28s`, Lightning Flicker `0.24s` ลงตรง `window.__BEAT_MAP__.strong_beats`
   - **Dharma Studio:** เคลื่อนไหวนุ่มนวล (`0` shake, `0` lightning), ใช้กรอบเส้นทอง Hairline + ฝุ่นแสงลอยช้าๆ
9. **Exaggeration:** ช็อตพีค (ฉากตึกสั่น / ตะโกน / ปะทะ) ขยายแรงสั่นตามค่า `energy_10hz` + แฟลชขาว `0.09s`
