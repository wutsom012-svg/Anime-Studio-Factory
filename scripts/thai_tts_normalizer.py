# -*- coding: utf-8 -*-
# Thai TTS Pronunciation & Naturalness Normalizer (V12.3)
import re

COMMON_TTS_MAP = {
    "ทว่า": "ทะว่า",
    "ฯลฯ": "และอื่นๆ",
    "พ.ศ.": "พุทธศักราช ",
    "ค.ศ.": "คริสต์ศักราช ",
    "ทีมใหญ่": "ฝูงใหญ่",
}

ANIME_EN_LOANWORD_MAP = {
    "solo leveling": "โซโล่ เลเวลลิ่ง",
    "sss-rank": "แรงก์ทริปเปิลเอส",
    "ss-rank": "แรงก์ดับเบิลเอส",
    "s-rank": "แรงก์เอส",
    "a-rank": "แรงก์เอ",
    "b-rank": "แรงก์บี",
    "c-rank": "แรงก์ซี",
    "d-rank": "แรงก์ดี",
    "e-rank": "แรงก์อี",
    "f-rank": "แรงก์เอฟ",
    "level up": "เลเวลอัป",
    "rank": "แรงก์",
    "skills": "สกิล",
    "skill": "สกิล",
    "boss": "บอส",
    "level": "เลเวล",
    "lv": "เลเวล",
    "system": "ระบบ",
    "quest": "เควสต์",
    "guild": "กิลด์",
    "dungeon": "ดันเจี้ยน",
    "gate": "เกต",
    "hunter": "ฮันเตอร์",
    "mana": "มานา",
    "hp": "เอชพี",
    "mp": "เอ็มพี",
    "exp": "ค่าประสบการณ์",
    "buff": "บัฟ",
    "debuff": "ดีบัฟ",
    "npc": "เอ็นพีซี",
    "ssr": "ระดับเอสเอสอาร์",
    "sss": "ระดับเอสเอสเอส",
    "vip": "วีไอพี",
    "ai": "เอไอ",
    "combo": "คอมโบ",
    "critical": "คริติคอล",
    "shadow": "ชาโดว์",
    "monarch": "โมนาร์ช",
    "awakening": "อเวคเคนนิ่ง",
    "status": "สเตตัส",
    "inventory": "คลังเก็บของ",
    "items": "ไอเทม",
    "item": "ไอเทม",
    "drop": "ดรอป",
    "party": "ปาร์ตี้",
    "raid": "เรด",
    "tower": "ทาวเวอร์",
    "solo": "โซโล่",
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
    "เฟอร์ดา": "เฟอร์ ดา",
    "รอสโนวา": "รอส โนวา",
    "วัลโดรวา": "วัล โดรวา",
    "ปลากระโดดมังกร": "ปลา กระโดดมังกร",
    "เต่าคลื่นเสียง": "เต่า คลื่นเสียง",
}

DHARMA_TTS_MAP = {
    "พุทธกาล": "พุด-ทะ-กาน",
    "สังสารวัฏ": "สัง-สา-ระ-วัด",
    "อริยสัจ": "อะ-ริ-ยะ-สัด",
    "มัชฌิมาปฏิปทา": "มัด-ชิ-มา-ปะ-ติ-ปะ-ทา",
    "อุกกัฏฐา": "อุก-กัด-ถา",
    "สุภควัน": "สุ-พะ-คะ-วัน",
    "มูลปริยายสูตร": "มู-ละ-ปะ-ริ-ยา-ยะ-สูด",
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

    s = re.sub(r"\bEP\.?\s*(\d+)\b", lambda m: f"ตอนที่ {m.group(1)}", s, flags=re.IGNORECASE)
    s = re.sub(r"(^|\s)ณ\s+", lambda m: f"{m.group(1)}นะ ", s)

    mode_u = str(mode or "ANIME").upper()
    if "DHARMA" not in mode_u:
        for en_w in sorted(ANIME_EN_LOANWORD_MAP.keys(), key=len, reverse=True):
            th_w = ANIME_EN_LOANWORD_MAP[en_w]
            s = re.sub(
                rf"(?<![A-Za-z]){re.escape(en_w)}(?![A-Za-z])",
                lambda _m, _tw=th_w: f" {_tw} ",
                s,
                flags=re.IGNORECASE,
            )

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
