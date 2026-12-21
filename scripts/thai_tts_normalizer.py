# -*- coding: utf-8 -*-
# Thai TTS Pronunciation & Naturalness Normalizer (V8.9.7)
# ใช้ปรับข้อความก่อนส่งเข้า Gemini TTS / Edge TTS เท่านั้น (ไม่แก้ซับไตเติลบนจอ!)
# สามารถเปิดแก้/เพิ่มคำอ่านเองในไฟล์นี้บน GitHub จาก iPad ได้ตลอดเวลา
import re

COMMON_TTS_MAP = {
    "ทว่า": "ทะว่า",
    "ฯลฯ": "และอื่นๆ",
    "พ.ศ.": "พุทธศักราช ",
    "ค.ศ.": "คริสต์ศักราช ",
    "ทีมใหญ่": "ฝูงใหญ่",
}

ANIME_TTS_MAP = {
    "อิ่นหง": "อิ่น หง",
    "อินหง": "อิ่น หง",
    "ซูมู่เฉิน": "ซู มู่เฉิน",
    "หลินซู่เสียน": "หลิน ซู่เสียน",
    "ซูฉิงชาง": "ซู ฉิงชาง",
    "หลงหยวนจื๋อ": "หลง หยวนจื๋อ",
    "หลี่อวิ๋นเทา": "หลี่ อวิ๋นเทา",
    "เหยียนอี่อัน": "เหยียน อี่อัน",
    "ช่างกวนชิง": "ช่างกวน ชิง",
    "อิ่นเหว่ยห่าว": "อิ่น เหว่ยห่าว",
    "หลงฮั่นเหวิน": "หลง ฮั่นเหวิน",
    "ปลากระโดดมังกร": "ปลา กระโดดมังกร",
    "เต่าคลื่นเสียง": "เต่า คลื่นเสียง",
}

DHARMA_TTS_MAP = {
    "พุทธกาล": "พุด-ทะ-กาน",
    "สังสารวัฏ": "สัง-สา-ระ-วัด",
    "อริยสัจ": "อะ-ริ-ยะ-สัด",
    "มัชฌิมาปฏิปทา": "มัด-ชิ-มา-ปะ-ติ-ปะ-ทา",
    "อัมพลัฏฐิกราหุโลวาทสูตร": "อัม-พะ-ลัด-ถิ-กะ-รา-หุ-โล-วา-ทะ-สูด",
    "จูฬราหุโลวาทสูตร": "จู-ละ-รา-หุ-โล-วา-ทะ-สูด",
    "เบา ๆ": "เบา เบา",
    "เบาๆ": "เบา เบา",
}


def normalize_for_tts(text: str, mode: str = "ANIME") -> str:
    if not text:
        return ""
    s = str(text).strip()

    s = re.sub(r"\?+", " ", s)
    s = re.sub(r"!{2,}", "!", s)
    s = s.replace("“", "").replace("”", "").replace('"', "")
    s = re.sub(r"\.{3,}", " , ", s)
    s = s.replace("…", " , ")

    s = re.sub(r"\bEP\.?\s*(\d+)\b", r"ตอนที่ \1", s, flags=re.IGNORECASE)
    s = re.sub(r"(^|\s)ณ\s+", r"\1นะ ", s)

    mode_u = str(mode or "ANIME").upper()
    mapping = dict(COMMON_TTS_MAP)
    if "DHARMA" in mode_u:
        mapping.update(DHARMA_TTS_MAP)
    else:
        mapping.update(ANIME_TTS_MAP)

    for src_w in sorted(mapping.keys(), key=len, reverse=True):
        if src_w in s:
            s = s.replace(src_w, mapping[src_w])

    s = re.sub(r"\s{2,}", " ", s).strip()
    return s
