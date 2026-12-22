# -*- coding: utf-8 -*-
# Anime-Studio-Factory V10.7 — TRIPITAKA_SERIES SuttaCentral Open API Engine
# - SuttaCentral Open API (JSON) + GitHub sc-data Fallback (0% 403)
# - ซอยประโยคสั้นกระชับ (8 ซีน) + เจนภาพเยอะขึ้น (3 ช็อต/ซีน = 24 ภาพ/คลิป)
# - ล้างคำเชิญชวน "ในตอนต่อไป" ไม่ให้รั่วไปต้นคลิปถัดไป + พิมพ์ที่คั่นหนังสือลง GitHub Summary
from __future__ import annotations

import html as html_lib
import json
import os
import re
import sys
import time
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

if "__file__" in globals():
    REPO_ROOT = Path(__file__).resolve().parent.parent
elif Path("/content/Anime-Studio-Factory").exists():
    REPO_ROOT = Path("/content/Anime-Studio-Factory").resolve()
else:
    REPO_ROOT = Path.cwd().resolve()

SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import dharma_pure_60s_engine as pure_engine

CURSOR_PATH = REPO_ROOT / "episodes" / "tipitaka_84000_cursor.json"
LIBRARY_DIR = REPO_ROOT / "episodes" / "tripitaka_library"
HF_PROJECT_DIR = REPO_ROOT / "_hf_project"

SC_API_BASE = "https://suttacentral.net/api"
SC_WEB_BASE = "https://suttacentral.net"
SC_DATA_RAW = "https://raw.githubusercontent.com/suttacentral/sc-data/main/html_text/th/pli/sutta"

NIKAYA_LIMITS: Dict[str, Tuple[int, str]] = {
    "mn": (152, "มัชฌิมนิกาย (เล่ม 12-14)"),
    "dn": (34, "ทีฆนิกาย (เล่ม 9-11)"),
    "ud": (80, "อุทาน (เล่ม 25)"),
    "iti": (112, "อิติวุตตกะ (เล่ม 25)"),
}

DEFAULT_SCENES_PER_EP = 6
DEFAULT_SHOTS_PER_SCENE = 2

DEFAULT_CURSOR: Dict[str, Any] = {
    "nikaya": "mn",
    "sutta_num": 1,
    "part_idx": 1,
    "edition": "siam_rath",
    "episode_no": 1,
    "scenes_per_ep": DEFAULT_SCENES_PER_EP,
    "shots_per_scene": DEFAULT_SHOTS_PER_SCENE,
    "last_uid": "",
    "last_episode_id": "",
    "last_title": "",
    "last_summary": "",
    "last_url": "",
    "next_uid": "mn1",
}


class _SuttaHtmlToText(HTMLParser):
    SKIP_TAGS = {"script", "style", "head", "nav", "footer", "aside"}
    BLOCK_TAGS = {"p", "br", "div", "h1", "h2", "h3", "h4", "h5", "li", "blockquote", "section", "article", "tr"}

    def __init__(self) -> None:
        super().__init__()
        self._skip = 0
        self._out: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in self.SKIP_TAGS:
            self._skip += 1
        elif self._skip == 0 and t in self.BLOCK_TAGS:
            self._out.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self.SKIP_TAGS and self._skip > 0:
            self._skip -= 1
        elif self._skip == 0 and t in self.BLOCK_TAGS:
            self._out.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip == 0 and data:
            self._out.append(data)

    def get_clean_text(self) -> str:
        raw = html_lib.unescape("".join(self._out))
        lines = [re.sub(r"[ \t\u00a0]+", " ", ln).strip() for ln in raw.splitlines()]
        cleaned = [ln for ln in lines if ln and not re.match(r"^(?:PTS|CS|VRI|ไทย)\s*[0-9.]+$", ln)]
        return "\n".join(cleaned).strip()


def _count_thai(text: str) -> int:
    return len(re.findall(r"[\u0e00-\u0e7f]", text or ""))


def _html_to_clean_thai(html_str: str) -> str:
    cleaned_html = re.sub(r"<footer[\s\S]*?</footer>", "", str(html_str or ""), flags=re.IGNORECASE)
    cleaned_html = re.sub(r"<header[\s\S]*?</header>", "", cleaned_html, flags=re.IGNORECASE)
    p = _SuttaHtmlToText()
    p.feed(cleaned_html)
    return p.get_clean_text()


def _pick_thai_translation(translations: List[Dict[str, Any]], pref_edition: str = "siam_rath") -> Optional[Dict[str, Any]]:
    th_list = [t for t in (translations or []) if str(t.get("lang") or "").lower() == "th"]
    if not th_list:
        return None
    pref = str(pref_edition or "siam_rath").lower()
    if pref in ("siam_rath", "thai"):
        for t in th_list:
            au = str(t.get("author_uid") or "").lower()
            an = str(t.get("author") or "").lower()
            if "siam" in au or "syam" in au or "หลวง" in an or "สยามรัฐ" in an:
                return t
    elif pref in ("mcu", "mahachula"):
        for t in th_list:
            au = str(t.get("author_uid") or "").lower()
            an = str(t.get("author") or "").lower()
            if "mcu" in au or "maha" in au or "มหาจุฬา" in an:
                return t
    return th_list[0]


def _fetch_sutta_from_suttacentral(uid: str, pref_edition: str = "siam_rath") -> Dict[str, Any]:
    uid = uid.strip().lower()
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; AnimeStudioFactory/10.7; +https://suttacentral.net)",
        "Accept": "application/json,text/html;q=0.9,*/*;q=0.8",
    }
    errors: List[str] = []
    pali_title, thai_title, volpages = "", "", ""
    author_name = "พระไตรปิฎกฉบับหลวง (สยามรัฐ)"
    author_uid = "siam_rath"

    try:
        r_px = requests.get(f"{SC_API_BASE}/suttaplex/{uid}", headers=headers, timeout=25)
        if r_px.status_code == 200:
            px_data = r_px.json()
            px = px_data[0] if (isinstance(px_data, list) and px_data) else (px_data if isinstance(px_data, dict) else {})
            pali_title = str(px.get("original_title") or "").strip()
            volpages = str(px.get("volpages") or "").strip()
            tr = _pick_thai_translation(px.get("translations") or [], pref_edition=pref_edition)
            if tr:
                author_uid = str(tr.get("author_uid") or "siam_rath").strip()
                author_name = str(tr.get("author") or author_name).strip()
                thai_title = str(tr.get("title") or "").strip()
                segmented = bool(tr.get("segmented", False))

                body_text = ""
                if segmented:
                    r_b = requests.get(f"{SC_API_BASE}/bilarasuttas/{uid}/{author_uid}?lang=th", headers=headers, timeout=25)
                    if r_b.status_code == 200:
                        t_map = r_b.json().get("translation_text") or {}
                        if isinstance(t_map, dict):
                            body_text = "\n".join(str(v).strip() for v in t_map.values() if str(v).strip())
                if _count_thai(body_text) < 80:
                    r_s = requests.get(f"{SC_API_BASE}/suttas/{uid}/{author_uid}?lang=th", headers=headers, timeout=25)
                    if r_s.status_code == 200:
                        sj = r_s.json()
                        tr_obj = sj.get("translation") or {}
                        if not thai_title:
                            thai_title = str(tr_obj.get("title") or "").strip()
                        raw_html = str(tr_obj.get("text") or "")
                        if raw_html:
                            body_text = _html_to_clean_thai(raw_html)
                if _count_thai(body_text) >= 80:
                    return {
                        "uid": uid,
                        "source_layer": f"SuttaCentralAPI({author_uid})",
                        "url": f"{SC_WEB_BASE}/{uid}/th/{author_uid}",
                        "pali_title": pali_title,
                        "thai_title": thai_title or pali_title or uid.upper(),
                        "author_name": author_name,
                        "author_uid": author_uid,
                        "volpages": volpages,
                        "body_text": body_text,
                    }
                errors.append(f"API({author_uid}) เนื้อหาไทยน้อย")
            else:
                errors.append("API ไม่พบแปลภาษาไทย")
        else:
            errors.append(f"suttaplex HTTP {r_px.status_code}")
    except Exception as ex:
        errors.append(f"API: {str(ex)[:80]}")

    m_nk = re.match(r"^([a-z]+)", uid)
    nk = m_nk.group(1) if m_nk else "mn"
    for raw_url in (f"{SC_DATA_RAW}/{nk}/{uid}.html", f"{SC_DATA_RAW}/kn/{nk}/{uid}.html"):
        try:
            r_gh = requests.get(raw_url, headers=headers, timeout=25)
            if r_gh.status_code == 200 and len(r_gh.text) > 200:
                m_h1 = re.search(r"<h1[^>]*>([\s\S]*?)</h1>", r_gh.text, flags=re.IGNORECASE)
                h1_txt = re.sub(r"<[^>]+>", "", m_h1.group(1)).strip() if m_h1 else ""
                body_text = _html_to_clean_thai(r_gh.text)
                if _count_thai(body_text) >= 80:
                    return {
                        "uid": uid,
                        "source_layer": "SuttaCentralGitHub(sc-data)",
                        "url": f"{SC_WEB_BASE}/{uid}/th/siam_rath",
                        "pali_title": pali_title,
                        "thai_title": thai_title or h1_txt or uid.upper(),
                        "author_name": author_name,
                        "author_uid": "siam_rath",
                        "volpages": volpages,
                        "body_text": body_text,
                    }
        except Exception as ex:
            errors.append(f"sc-data: {str(ex)[:60]}")

    raise RuntimeError(f"ดึงพระสูตร {uid} จาก SuttaCentral ไม่สำเร็จ -> " + " | ".join(errors))


def fetch_sutta_cached(uid: str, pref_edition: str = "siam_rath") -> Dict[str, Any]:
    uid = uid.strip().lower()
    m_nk = re.match(r"^([a-z]+)", uid)
    nk = m_nk.group(1) if m_nk else "misc"
    cache_json = LIBRARY_DIR / f"sc_{nk}" / f"{uid}.json"

    if cache_json.exists() and cache_json.stat().st_size > 200:
        try:
            cached = json.loads(cache_json.read_text(encoding="utf-8"))
            if _count_thai(str(cached.get("body_text") or "")) >= 80:
                cached["source_layer"] = "LibraryCache"
                print(f"📂 [Tripitaka Cache] อ่าน {uid.upper()} จากโฟลเดอร์ (0 วิ): {cached.get('thai_title', '')}", flush=True)
                return cached
        except Exception:
            pass

    print(f"📖 [SuttaCentral Live] กำลังดึงพระสูตร {uid.upper()} (ภาษาไทย)...", flush=True)
    data = _fetch_sutta_from_suttacentral(uid, pref_edition=pref_edition)
    cache_json.parent.mkdir(parents=True, exist_ok=True)
    cache_json.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"💾 [{data['source_layer']}] แคช {uid.upper()} สำเร็จ ({len(data['body_text']):,} ตัวอักษร) -> {data['thai_title']}", flush=True)
    return data


def split_sutta_into_parts(body_text: str, max_chars: int = 2400) -> List[str]:
    clean = str(body_text or "").strip()
    if not clean:
        return []
    if max_chars <= 0 or len(clean) <= max_chars:
        return [clean]

    paras = [p.strip() for p in clean.splitlines() if p.strip()]
    parts: List[str] = []
    buf: List[str] = []
    cur_len = 0
    for p in paras:
        if buf and (cur_len + len(p) + 1 > max_chars):
            parts.append("\n".join(buf))
            buf = [p]
            cur_len = len(p)
        else:
            buf.append(p)
            cur_len += len(p) + 1
    if buf:
        parts.append("\n".join(buf))

    if len(parts) >= 2 and len(parts[-1]) < 450:
        parts[-2] = parts[-2] + "\n" + parts[-1]
        parts.pop()
    return parts


def load_cursor() -> Dict[str, Any]:
    if CURSOR_PATH.exists():
        try:
            data = json.loads(CURSOR_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("nikaya") and data.get("sutta_num"):
                merged = dict(DEFAULT_CURSOR)
                merged.update(data)
                return merged
        except Exception:
            pass
    return dict(DEFAULT_CURSOR)


def save_cursor(cur: Dict[str, Any]) -> None:
    CURSOR_PATH.parent.mkdir(parents=True, exist_ok=True)
    CURSOR_PATH.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")


def parse_target_sutta(ep_query: str, custom_prompt: str, cursor: Dict[str, Any]) -> Tuple[str, int, int, str, str]:
    env_nk = str(os.environ.get("TRIPITAKA_NIKAYA") or "").strip().lower()
    nikaya = str(cursor.get("nikaya") or "mn").strip().lower()
    sutta_num = int(cursor.get("sutta_num", 1))
    part_idx = int(cursor.get("part_idx", 1))
    edition = str(os.environ.get("TRIPITAKA_EDITION") or cursor.get("edition", "siam_rath") or "siam_rath").strip()
    extra_note = custom_prompt.strip()

    if env_nk and env_nk in NIKAYA_LIMITS and env_nk != nikaya and not ep_query.strip():
        nikaya, sutta_num, part_idx = env_nk, 1, 1

    for src in (ep_query.strip(), custom_prompt.strip()):
        if not src:
            continue
        m_url = re.search(r"suttacentral\.net/([a-z]+)(\d+)", src, flags=re.IGNORECASE)
        if m_url:
            nikaya = m_url.group(1).lower()
            sutta_num = int(m_url.group(2))
            part_idx = 1
            if src == extra_note:
                extra_note = re.sub(r"https?://[^\s]+", "", extra_note).strip()
            return nikaya, sutta_num, part_idx, edition, extra_note

        m_uid = re.match(r"^([a-z]{2,4})\s*[-_ ]?(\d{1,3})(?:\s*[:/pP]\s*(\d{1,2}))?$", src, flags=re.IGNORECASE)
        if m_uid:
            nikaya = m_uid.group(1).lower()
            sutta_num = int(m_uid.group(2))
            part_idx = int(m_uid.group(3)) if m_uid.group(3) else 1
            if src == extra_note:
                extra_note = ""
            return nikaya, sutta_num, part_idx, edition, extra_note

    return nikaya, sutta_num, part_idx, edition, extra_note


def _advance_next_sutta(nikaya: str, sutta_num: int) -> Tuple[str, int]:
    order = ["mn", "dn", "ud", "iti"]
    max_num = NIKAYA_LIMITS.get(nikaya, (152, ""))[0]
    if sutta_num < max_num:
        return nikaya, sutta_num + 1
    try:
        nxt = order[(order.index(nikaya) + 1) % len(order)]
    except ValueError:
        nxt = "mn"
    return nxt, 1


def _sanitize_recap_summary(raw_sum: str) -> str:
    s = re.sub(r"\s+", " ", str(raw_sum or "")).strip()
    s = re.sub(r"(?:ซึ่ง|ใน)?ตอน(?:ต่อไป|หน้า|ถัดไป)[\s\S]*$", "", s).strip(" ,.;:-")
    s = re.sub(r"ขอเชิญ[\s\S]*$", "", s).strip(" ,.;:-")
    s = re.sub(r"ติดตาม[\s\S]*$", "", s).strip(" ,.;:-")
    return s[:220]


def _ensure_rich_shots_per_scene(scenes: List[Dict[str, Any]], target_shots: int = 3) -> List[Dict[str, Any]]:
    # รับประกันว่าทุกซีนมีภาพครบตาม target_shots (เช่น 3 ช็อต/ซีน = 24 ภาพ) โดยเติมมุมกล้องหลากหลายให้ถ้า AI ส่งมาไม่ครบ
    angle_prefixes = [
        "Epic wide cinematic establishing shot of",
        "Atmospheric dramatic medium shot of",
        "Intimate poetic close-up detail shot of",
        "Sweeping low-angle twilight silhouette view of",
    ]
    for sc in scenes:
        raw_shots = [str(x).strip() for x in (sc.get("shots") or []) if str(x).strip()]
        if not raw_shots:
            raw_shots = ["ancient tranquil Indian-Thai sandstone Buddhist temple courtyard glowing with warm candlelight at twilight"]
        base_seed = raw_shots[0]
        while len(raw_shots) < target_shots:
            idx_a = len(raw_shots) % len(angle_prefixes)
            raw_shots.append(
                f"{angle_prefixes[idx_a]} {base_seed}, subtle shift in perspective, dramatic teal and gold lighting, no text"
            )
        sc["shots"] = raw_shots[:target_shots]
    return scenes


def _generate_tripitaka_script(
    sutta: Dict[str, Any],
    part_text: str,
    part_idx: int,
    total_parts: int,
    cursor: Dict[str, Any],
    extra_note: str = "",
    scenes_per_ep: int = DEFAULT_SCENES_PER_EP,
    shots_per_scene: int = DEFAULT_SHOTS_PER_SCENE,
) -> Dict[str, Any]:
    keys = pure_engine._get_gemini_keys()
    if not keys:
        raise RuntimeError("ไม่พบ GEMINI_API_KEYS สำหรับเรียบเรียงบทสารคดีพระไตรปิฎก")

    uid = sutta["uid"].upper()
    ep_no = int(cursor.get("episode_no", 1))
    part_suffix = f"-P{part_idx}" if total_parts > 1 else ""
    ep_code = f"TIPITAKA-{uid}{part_suffix}"
    part_label_th = f" (ตอนที่ {part_idx}/{total_parts})" if total_parts > 1 else ""
    total_shots = scenes_per_ep * shots_per_scene

    prev_summary = _sanitize_recap_summary(cursor.get("last_summary") or "") if part_idx > 1 else ""
    continuity_block = (
        f"เนื้อหาที่เล่าจบไปก่อนหน้านี้ (ใช้เป็นบริบทเงียบๆ เพื่อให้เล่าต่อจากจุดนี้ได้ลื่นไหลเหมือนเรื่องเดียวกัน ห้ามพูดคำว่า จากตอนที่แล้ว หรือ ในตอนที่ผ่านมา เด็ดขาด): {prev_summary}\n"
        if prev_summary
        else "นี่คือตอนเปิดเรื่องของพระสูตรนี้ ให้เริ่มเล่าเข้าฉากและเหตุการณ์ตรงๆ อย่างสงบ เห็นภาพ\n"
    )
    extra_block = f"คำสั่งเสริมจากผู้ใช้: {extra_note}\n" if extra_note else ""
    closing_rule = (
        f"ซีนที่ {scenes_per_ep} (ซีนสุดท้าย): จบลงที่เนื้อหาของพระสูตรท่อนนี้อย่างสงบและสมบูรณ์ในตัวมันเอง เพื่อไหลต่อเนื่องเข้าสู่เนื้อหาถัดไปแบบเนียนๆ **ห้ามพูดคำว่า ตอนต่อไป, ตอนหน้า, ตอนถัดไป, ติดตาม, รอชม, พบกันใหม่ หรือประโยคเชิญชวนใดๆ เด็ดขาด!**"
        if part_idx < total_parts
        else f"ซีนที่ {scenes_per_ep} (ซีนสุดท้ายของพระสูตร): ปิดท้ายด้วยแก่นธรรมของพระสูตรนี้อย่างสงบ ลุ่มลึก และสมบูรณ์ โดยไม่พูดคำว่าติดตามหรือตอนต่อไป"
    )

    shots_example = ",\n".join(
        f'        "Cinematic ancient Indian forest and stone monastery scene shot {i} ({"wide atmospheric view" if i == 1 else "serene close-up natural detail"}), warm clay oil lamp glow, misty twilight indigo sky, calm water reflection"'
        for i in range(1, shots_per_scene + 1)
    )

    prompt = (
        "คุณคือปราชญ์ภาษาไทยและนักเขียนบทสารคดีพระพุทธศาสนามืออาชีพ ที่เขียนร้อยแก้วภาษาไทยได้สละสลวย ถูกหลักราชาศัพท์ และฟังเหมือนคนจริงเล่าเรื่องอย่างสงบลุ่มลึก\n"
        f"ภารกิจ: เรียบเรียงเนื้อความพระไตรปิฎกต้นฉบับด้านล่าง ให้เป็นบทบรรยายสารคดีที่ไหลลื่นเป็นเรื่องเดียวกัน ความยาว ~50-55 วินาที แบ่งเป็น {scenes_per_ep} ซีน\n\n"
        "กฎเหล็กด้านภาษาและวรรณศิลป์ (สำคัญที่สุด ห้ามละเมิดเด็ดขาด!):\n"
        "1. **ภาษาไทยต้องเป็นธรรมชาติและถูกหลักราชาศัพท์ 100% (ห้ามภาษาแปลอังกฤษและห้ามภาษาปากปนราชาศัพท์!):**\n"
        "   - **คำต้องห้ามเด็ดขาด (ห้ามโผล่แม้แต่คำเดียว):** ทรงชี้ถึง, ชี้ถึง, รับรู้ถึง, เหมาเอาว่า, คนดี (ห้ามใช้แทนคำว่าสัตบุรุษ), ฝึกฝนในธรรม, อันล้ำค่า, ผู้มุ่งมั่น, อย่างต่อเนื่อง, ก้าวแรกของการถอดถอนทุกข์, ติดตามการเดินทางแห่งธรรม, เจาะลึกรากเหง้าแห่งธรรมะ, น่าทึ่ง, ใจดวงนั้น, เปิดประตูสู่, ตอนต่อไป, ตอนหน้า, ตอนถัดไป, โปรดติดตาม, ติดตามชม, รอติดตาม, จากตอนที่แล้ว, พบกันใหม่\n"
        "   - **ให้ใช้คำไทยที่ถูกต้องและไพเราะแทน:** ใช้ 'พระพุทธองค์ทรงอธิบายว่า...', 'พระองค์ตรัสถึง...', 'ทรงแสดงให้เห็นว่า...' (ห้ามใช้ 'ทรงชี้ถึง' เด็ดขาด!) | ใช้ 'สัตบุรุษ' หรือ 'ผู้รู้ธรรม' (ห้ามลดระดับเป็น 'คนดี') | ใช้ 'ยึดถือว่าเป็นตัวเรา เป็นของเรา' (ห้ามใช้ภาษาปาก 'เหมาเอาว่า')\n"
        "2. **ห้ามละประธานเมื่อเปลี่ยนตัวละคร:** หากซีนก่อนหน้าจบด้วยเรื่องของภิกษุหรือปุถุชน แล้วซีนถัดไปกลับมาเล่าถึงพระพุทธเจ้า ต้องระบุประธานให้ชัดเสมอ (เช่น 'พระพุทธองค์ตรัสต่อไปว่า...' ไม่ใช่ขึ้นต้นลอยๆ ว่า 'ทรง...' จนคนฟังงงว่าใครทำ)\n"
        "3. **เล่าเรื่องไหลลื่นเป็นสายเดียวกัน ไม่ใช่สรุปหัวข้อทื่อๆ:** หลีกเลี่ยงการขึ้นต้นซ้ำซากว่า 'พระองค์ตรัสว่า...' ทุกซีน ให้ใช้คำเชื่อมร้อยแก้วอย่างงดงาม (เช่น 'ครั้งหนึ่ง...', 'ครั้นเหล่าภิกษุตั้งใจสดับ...', 'พระพุทธองค์จึงทรงอธิบายถึง...', 'แต่เมื่อรับรู้สิ่งเหล่านั้นแล้ว...', 'ที่เป็นเช่นนี้ก็เพราะ...')\n"
        "4. **เล่าตรงตามลำดับพระสูตร (ไม่มี Hook 3 วิแบบไลฟ์โค้ช):** เริ่มเข้าฉาก สถานที่ และเนื้อความของพระสูตรอย่างเรียบงาม ชวนฟัง และเห็นภาพ\n"
        "5. **1 ซีน = 1 ใจความจบสมบูรณ์:** ยึดข้อเท็จจริงจากต้นฉบับ 100% ห้ามแต่งเรื่องเพิ่ม ห้ามสร้างพุทธพจน์ปลอม รวบรายการซ้ำๆ อย่างมีชั้นเชิง ไม่ท่องซ้ำโครงสร้างเดิม\n"
        "6. **จังหวะภาษาพูด:** ทุกซีนยาว 14-20 คำ (~65-86 ตัวอักษร แบ่งเป็น 2 ช่วงวลีสมดุลกันเพื่อให้จับคู่กับภาพ 2 ช็อตได้พอดี 1:1) เว้นวรรคตามจังหวะหายใจจริง\n"
        f"7. {closing_rule}\n"
        f"8. **กฎภาพ (Positive-Only สำหรับ FLUX):** แต่ละซีนมีพรอมพ์ภาพภาษาอังกฤษ {shots_per_scene} ช็อต (รวม {total_shots} ภาพ) บรรยายเฉพาะสิ่งที่อยากให้เห็น (ancient Indian forest grove, sacred Bodhi tree, weathered sandstone stupa, glowing clay oil lamp, calm misty river at dusk, gentle rain ripples) ห้ามพิมพ์คำว่า Chinese, pagoda, lantern, book, scroll, text, moon\n\n"
        "ตัวอย่างมาตรฐานภาษาที่ต้องการ (ดูระดับความสละสลวยและจังหวะการเชื่อมประโยค):\n"
        "- ซีน 1: 'ครั้งหนึ่ง ใต้ร่มไม้พญารังในป่าสุภควัน เมืองอุกกัฏฐา พระพุทธองค์ตรัสเรียกภิกษุทั้งหลายเข้ามาพร้อมกัน'\n"
        "- ซีน 2: 'พระองค์ตรัสว่าจะทรงแสดงมูลปริยาย อันเป็นรากเหง้าแห่งธรรมทั้งปวง เหล่าภิกษุจึงน้อมรับและตั้งใจสดับ'\n"
        "- ซีน 3: 'พระพุทธองค์ทรงเริ่มต้นด้วยเรื่องของปุถุชน ผู้ไม่เคยสดับคำสอนของพระอริยะ และไม่คุ้นเคยในธรรมของสัตบุรุษ'\n"
        "- ซีน 4: 'เมื่อเขารับรู้ธาตุดิน น้ำ ไฟ ลม ตลอดจนสัตว์ เทวดา และมาร ตามที่ปรากฏอยู่ตรงหน้า'\n"
        "- ซีน 5: 'จิตที่ยังขาดปัญญากลับสำคัญมั่นหมาย ยึดถือเอาสิ่งเหล่านั้นว่าเป็นตัวเรา เป็นของเรา และหลงเพลิดเพลินติดใจ'\n"
        "- ซีน 6: 'พระองค์ตรัสว่าความหลงยึดมั่นทั้งหมดนี้ ล้วนเกิดจากเหตุเพียงประการเดียว คือการยังไม่กำหนดรู้ความจริงของสิ่งเหล่านั้น'\n\n"
        f"พระสูตรต้นฉบับ: {uid} — {sutta['thai_title']} ({sutta.get('pali_title', '')}){part_label_th}\n"
        f"ฉบับแปล: {sutta.get('author_name', 'ฉบับหลวง')} | ลิงก์: {sutta['url']}\n"
        f"{continuity_block}{extra_block}\n"
        f"=== เนื้อความต้นฉบับจาก SuttaCentral ===\n{part_text[:6000]}\n=== จบเนื้อความต้นฉบับ ===\n\n"
        "ตอบกลับเป็น JSON OBJECT เดียวตามโครงสร้างนี้เท่านั้น:\n"
        "{\n"
        f'  "episode_id": "{ep_code}",\n'
        f'  "story_mode": "TRIPITAKA_SERIES",\n'
        f'  "title": "พระไตรปิฎก EP.{ep_no} ({uid}{part_label_th}) — ชื่อตอนสั้นๆ สงบและตรงเนื้อหาพระสูตร",\n'
        '  "principle": "แก่นหลักธรรมสำคัญของตอนนี้ใน 1 ประโยคที่ชัดเจน",\n'
        f'  "sutta_ref": "{uid} {sutta["thai_title"]}{part_label_th} | {sutta["url"]}",\n'
        '  "audit_status": "GROUNDED_SUTTACENTRAL_API",\n'
        '  "next_continuity_summary": "บันทึกช่วยจำอดีต 1 ประโยคสั้นๆ ว่าตอนนี้เล่าจบเนื้อหาเรื่องใดไปแล้ว (ห้ามมีคำว่า ตอนต่อไป)",\n'
        '  "scenes": [\n'
        "    {\n"
        '      "id": 1,\n'
        '      "motion": "zoom_in | pan_left | zoom_out | pan_right | fade_out",\n'
        '      "narration": "บทบรรยายสารคดีภาษาไทยสละสลวย ถูกหลักราชาศัพท์ 14-20 คำ ไร้คำว่า ทรงชี้ถึง/เหมาเอาว่า/คนดี",\n'
        '      "shots": [\n'
        f"{shots_example}\n"
        "      ]\n"
        "    }\n"
        "  ]\n"
        "}\n"
    )

    env_pref = str(os.environ.get("GEMINI_SCRIPT_MODEL") or "").strip()
    default_chain = list(("gemini-4-hydrogen", "gemini-4-helium", "gemini-3.8-flash", "gemini-2.5-flash", "gemini-3.1-flash-lite"))
    models_to_try = ([env_pref] + [m for m in default_chain if m != env_pref]) if env_pref else default_chain

    for mdl in models_to_try:
        for k_i, key in enumerate(keys[:5], start=1):
            try:
                print(f"🧠 [TRIPITAKA V11.4] กำลังเขียนบท {uid}{part_label_th} ด้วย {mdl} (Free#{k_i})...", flush=True)
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={key}",
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"temperature": 0.38, "responseMimeType": "application/json"},
                    },
                    timeout=65,
                )
                if r.status_code == 404:
                    print(f"  ⏭️ [{mdl}] HTTP 404 -> สลับไปโมเดลถัดไปทันที", flush=True)
                    break
                if r.status_code == 503:
                    print(f"  ⏳ [{mdl} K#{k_i}] HTTP 503 (เซิร์ฟเวอร์ยุ่ง) -> พัก 3 วิแล้วสลับคีย์...", flush=True)
                    time.sleep(3)
                    continue
                if r.status_code != 200:
                    print(f"  ⚠️ [{mdl} K#{k_i}] HTTP {r.status_code}: {r.text[:90]}", flush=True)
                    continue
                txt = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts", [{}])[0].get("text", ""))
                data = pure_engine._parse_json_obj(txt)
                if isinstance(data.get("scenes"), list) and len(data["scenes"]) >= 4:
                    bad_word_fixes = {
                        "พระองค์ทรงชี้ถึง": "พระองค์ตรัสถึง",
                        "ทรงชี้ถึง": "พระองค์ตรัสถึง",
                        "เหมาเอาว่า": "ยึดถือเอาว่า",
                        "รับรู้ถึง": "รับรู้",
                    }
                    for sc in data["scenes"]:
                        nar = str(sc.get("narration") or "")
                        for bw, gw in bad_word_fixes.items():
                            nar = nar.replace(bw, gw)
                        sc["narration"] = nar.strip()
                        cleaned_sh = []
                        for sh in (sc.get("shots") or []):
                            sh_c = re.sub(r"\b(?:no\s+)?(?:chinese|pagoda|lanterns?|books?|scrolls?|pages?|moons?|bearded|sage|text|watermark)\b", "", str(sh or ""), flags=re.IGNORECASE)
                            sh_c = re.sub(r"\s{2,}", " ", sh_c).strip(" ,.")
                            if len(sh_c) < 18:
                                sh_c = "ancient Indian forest grove with sacred Bodhi tree and glowing clay oil lamp at dusk, misty valley"
                            cleaned_sh.append(sh_c)
                        sc["shots"] = cleaned_sh
                    print(f"🚀 [TRIPITAKA LLM WIN!] เขียนบทสำเร็จด้วยโมเดล: {mdl} (Free#{k_i})", flush=True)
                    data["scenes"] = _ensure_rich_shots_per_scene(data["scenes"], target_shots=shots_per_scene)
                    data["episode_id"] = ep_code
                    data["story_mode"] = "TRIPITAKA_SERIES"
                    data["llm_model"] = mdl
                    data["sutta_ref"] = f"{uid} {sutta['thai_title']}{part_label_th} | {sutta['url']}"
                    data["voice_preset"] = str(os.environ.get("DHARMA_VOICE_NAME") or "Charon").strip()
                    return data
            except Exception as ex:
                print(f"  ⚠️ [{mdl} K#{k_i}] {str(ex)[:80]}", flush=True)
                continue
    raise RuntimeError(f"ไม่สามารถเรียบเรียงบทจากพระสูตร {uid} ได้ทุกโมเดล (ลองเช็ก GEMINI_API_KEYS)")

def main() -> None:
    ep_query = (os.environ.get("EP_QUERY") or os.environ.get("INPUT_EP_QUERY") or "").strip()
    custom_prompt = (os.environ.get("CUSTOM_PROMPT") or os.environ.get("INPUT_CUSTOM_PROMPT") or "").strip()
    exec_stage = (os.environ.get("EXECUTION_STAGE") or os.environ.get("INPUT_EXECUTION_STAGE") or "FULL_VIDEO").strip().upper()
    chunk_mode = (os.environ.get("TRIPITAKA_CHUNK_MODE") or "PARTS_2400").strip().upper()

    cursor = load_cursor()
    scenes_per_ep = max(4, min(10, int(os.environ.get("TRIPITAKA_SCENES_PER_EP") or cursor.get("scenes_per_ep") or DEFAULT_SCENES_PER_EP)))
    shots_per_scene = max(1, min(4, int(os.environ.get("TRIPITAKA_SHOTS_PER_SCENE") or cursor.get("shots_per_scene") or DEFAULT_SHOTS_PER_SCENE)))
    os.environ["MAX_SHOTS_PER_SCENE"] = str(shots_per_scene)

    nikaya, sutta_num, part_idx, edition, extra_note = parse_target_sutta(ep_query, custom_prompt, cursor)
    uid = f"{nikaya}{sutta_num}"

    sutta = fetch_sutta_cached(uid, pref_edition=edition)
    max_chars = 0 if chunk_mode == "WHOLE_SUTTA" else (3600 if chunk_mode == "PARTS_3600" else 2400)
    parts = split_sutta_into_parts(sutta["body_text"], max_chars=max_chars)
    total_parts = max(1, len(parts))
    cur_part = max(1, min(part_idx, total_parts))
    part_text = parts[cur_part - 1]

    print(
        f"✅ [SuttaCentral Ready] {uid.upper()} — {sutta['thai_title']} "
        f"(ตอนที่ {cur_part}/{total_parts} | {len(part_text):,} ตัวอักษร | เป้าหมาย {scenes_per_ep} ซีน × {shots_per_scene} ช็อต = {scenes_per_ep * shots_per_scene} ภาพ)",
        flush=True,
    )
    script = _generate_tripitaka_script(
        sutta, part_text, cur_part, total_parts, cursor,
        extra_note=extra_note,
        scenes_per_ep=scenes_per_ep,
        shots_per_scene=shots_per_scene,
    )

    if cur_part < total_parts:
        nxt_nk, nxt_num, nxt_part = nikaya, sutta_num, cur_part + 1
    else:
        nxt_nk, nxt_num = _advance_next_sutta(nikaya, sutta_num)
        nxt_part = 1

    next_cursor = {
        "nikaya": nxt_nk,
        "sutta_num": nxt_num,
        "part_idx": nxt_part,
        "edition": edition,
        "episode_no": int(cursor.get("episode_no", 1)) + 1,
        "scenes_per_ep": scenes_per_ep,
        "shots_per_scene": shots_per_scene,
        "last_uid": uid,
        "last_episode_id": script["episode_id"],
        "last_title": script.get("title", ""),
        "last_summary": _sanitize_recap_summary(script.get("next_continuity_summary") or script.get("principle") or ""),
        "last_url": sutta["url"],
        "next_uid": f"{nxt_nk}{nxt_num}" + (f":part{nxt_part}" if nxt_part > 1 else ""),
    }
    save_cursor(next_cursor)
    print(f"🔖 [Cursor Updated] รอบถัดไป -> {next_cursor['next_uid'].upper()}", flush=True)

    gh_sum = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if gh_sum:
        try:
            n_sc = len(script.get("scenes") or [])
            n_sh = sum(len(s.get("shots") or []) for s in (script.get("scenes") or []))
            md_lines = [
                "## 📖 สถานะที่คั่นหนังสือพระไตรปิฎก (Tripitaka Studio V11.4)",
                "| รายการ | ข้อมูล |",
                "| :--- | :--- |",
                f"| **ตอนที่ผลิตในรอบนี้** | `{script['episode_id']}` — {sutta['thai_title']} (ตอนที่ {cur_part}/{total_parts}) |",
                f"| **โมเดลเขียนบท (LLM)** | `{script.get('llm_model', 'unknown')}` |",
                f"| **จำนวนซีน / ภาพ AI** | {n_sc} ซีน / {n_sh} ภาพ ({shots_per_scene} ช็อตต่อซีน) |",
                f"| **ลิงก์ต้นฉบับ SuttaCentral** | {sutta['url']} |",
                f"| **ไฟล์แคชบน GitHub** | `episodes/tripitaka_library/sc_{nikaya}/{uid}.json` |",
                f"| **⏭️ รอบหน้า (ถ้าเว้นช่อง 1 ว่าง)** | **`{next_cursor['next_uid']}`** (แก้ไข/รันซ้ำตอนนี้ให้พิมพ์ `{uid}:{cur_part}` ในช่อง 1) |",
                f"| **บันทึกช่วยจำส่งต่อ** | {next_cursor['last_summary'] or '-'} |",
                "",
            ]
            with open(gh_sum, "a", encoding="utf-8") as sf:
                sf.write("\n".join(md_lines) + "\n")
        except Exception:
            pass

    if exec_stage == "SCRIPT_ONLY_REVIEW":
        pure_engine._log_to_dharma_sheet(script, "Draft (SCRIPT_ONLY_REVIEW)")
        meta_p = HF_PROJECT_DIR / "meta.json"
        if meta_p.exists():
            meta_p.unlink()
        print("⏸️ [SCRIPT_ONLY_REVIEW] ส่งร่างสคริปต์พระไตรปิฎกลงชีตเรียบร้อยแล้ว หยุดรอตรวจก่อนเรนเดอร์ครับ", flush=True)
        return

    pure_engine.build_pure_dharma_bundle(script, HF_PROJECT_DIR)


if __name__ == "__main__":
    main()
