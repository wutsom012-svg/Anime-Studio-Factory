# -*- coding: utf-8 -*-
# Anime-Studio-Factory V10.0-C — TRIPITAKA_SERIES 84000.org Auto-Series Engine
# ใช้เฉพาะโหมดพระไตรปิฎก (Workflow: tripitaka_series.yml หรือ TRIPITAKA_SERIES) เท่านั้น!
from __future__ import annotations

import html as html_lib
import json
import os
import re
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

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
BASE_READ_URL = "https://84000.org/tipitaka/pitaka_item/read_page.php"

DEFAULT_CURSOR: Dict[str, Any] = {
    "book": 12,
    "page": 1,
    "pages_per_ep": 1,
    "edition": "thai",
    "episode_no": 1,
    "last_summary": "",
    "last_title": "",
    "last_url": "https://84000.org/tipitaka/pitaka_item/read_page.php?book=12&page=1&pages=1&pagebreak=0&edition=thai",
}


class _VisibleTextExtractor(HTMLParser):
    SKIP_TAGS = {"script", "style", "select", "option", "form", "button", "noscript", "head"}
    BLOCK_TAGS = {"p", "br", "div", "tr", "td", "th", "table", "li", "h1", "h2", "h3", "h4", "hr", "pre", "blockquote", "center", "dd", "dt"}

    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._parts: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in self.SKIP_TAGS:
            self._skip_depth += 1
        elif self._skip_depth == 0 and t in self.BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self.SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif self._skip_depth == 0 and t in self.BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0 and data:
            self._parts.append(data)

    def get_text(self) -> str:
        return html_lib.unescape("".join(self._parts))


def _count_thai(text: str) -> int:
    return len(re.findall(r"[\u0e00-\u0e7f]", text or ""))


def _decode_84000_html(raw_bytes: bytes, content_type: str = "") -> str:
    ct_low = str(content_type or "").lower()
    cands = ["cp874", "utf-8"] if ("874" in ct_low or "tis-620" in ct_low or "tis620" in ct_low) else ["utf-8", "cp874"]
    best_txt, best_score = "", -10**9
    for enc in cands:
        try:
            txt = raw_bytes.decode(enc, errors="replace")
            score = _count_thai(txt) - txt.count("\ufffd") * 25
            if score > best_score:
                best_score, best_txt = score, txt
        except Exception:
            continue
    return best_txt or raw_bytes.decode("utf-8", errors="ignore")


def _clean_84000_lines(lines: List[str], book: int, page: int) -> Tuple[str, str]:
    # คัดแยกหัวข้อเล่ม/หน้า และเนื้อความพระไตรปิฎกแท้ (กันลบเนื้อหาจริงและมี fallback อัตโนมัติ)
    header_title = ""
    body_lines: List[str] = []
    boilerplate = (
        "นะโม ตัสสะ",
        "นโม ตสฺส",
        "ขอนอบน้อมแด่พระผู้มีพระภาค",
        "บทนำ พระวินัยปิฎก",
        "หน้าต่างแสดงผล",
        "ศึกษาพระสูตร",
        "สารบัญพระไตรปิฎก",
        "จัดทำโดย",
        "สงวนลิขสิทธิ์",
        "ค้นพระไตรปิฎก",
        "หนังสือธรรมะ",
        "84000.org",
    )

    started = False
    for ln in lines:
        if ln.startswith(("Title:", "URL Source:", "Markdown Content:", "![", "[![", "Published Time:")):
            continue
        if len(ln) < 160 and any(s in ln for s in boilerplate):
            continue
        if re.match(r"^พระไตรปิฎกเล่มที่\s+", ln):
            header_title = ln if not header_title else (header_title + " " + ln)
            continue
        if re.match(r"^(?:มัชฌิมนิกาย|ทีฆนิกาย|สังยุตตนิกาย|อังคุตตรนิกาย|ขุททกนิกาย|พระวินัยปิฎก|พระอภิธรรมปิฎก)", ln) and len(ln) < 90 and not started:
            header_title = (header_title + " — " + ln).strip(" —")
            continue
        if re.match(r"^หน้าที่\s*[๐-๙0-9]+\.?$", ln):
            started = True
            continue
        if len(ln) < 40 and re.match(r"^(?:หน้า|เล่ม|แสดง|ฉบับหลวง|ฉบับมหาจุฬา)\s*[0-9๐-๙]*$", ln):
            continue
        if len(ln) < 60 and ("สิ้นสุดเนื้อหา" in ln or "หน้าถัดไป" in ln or "หน้าก่อน" in ln):
            if started and len(body_lines) >= 2:
                break
            continue
        if not started and _count_thai(ln) < 15:
            continue
        started = True
        body_lines.append(ln)

    body_text = "\n".join(body_lines).strip()

    if _count_thai(body_text) < 80:
        fb = [
            ln for ln in lines
            if _count_thai(ln) >= 20
            and not (len(ln) < 120 and any(s in ln for s in boilerplate))
            and not ln.startswith(("Title:", "URL Source:", "Markdown Content:"))
        ]
        fb_txt = "\n".join(fb).strip()
        if _count_thai(fb_txt) > _count_thai(body_text):
            body_text = fb_txt

    return (header_title or f"พระไตรปิฎกฉบับหลวง เล่มที่ {book} หน้าที่ {page}"), body_text


def _clean_84000_body(html_text: str, book: int = 12, page: int = 1) -> Tuple[str, str]:
    parser = _VisibleTextExtractor()
    parser.feed(html_text)
    raw_lines = [re.sub(r"[ \t\u00a0]+", " ", ln).strip() for ln in parser.get_text().splitlines()]
    lines = [ln for ln in raw_lines if ln]
    return _clean_84000_lines(lines, book, page)


def build_84000_url(book: int, page: int, pages: int = 1, edition: str = "thai") -> str:
    return f"{BASE_READ_URL}?book={book}&page={page}&pages={pages}&pagebreak=0&edition={edition}"


def _fetch_84000_verified(url: str, book: int, page: int) -> Tuple[str, str, str]:
    # ดึงเนื้อความพระไตรปิฎกแบบ 4 ชั้น พร้อมตรวจ HTTP 200 และจำนวนอักษรไทย >= 60 ทุกชั้น
    browser_ua = (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )
    headers = {
        "User-Agent": browser_ua,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "th-TH,th;q=0.9,en-US;q=0.8,en;q=0.7",
        "Referer": "https://84000.org/#tipitaka",
        "Connection": "keep-alive",
    }
    errors: List[str] = []

    # ชั้น 1: Chrome Session ตรง
    try:
        sess = requests.Session()
        sess.headers.update(headers)
        try:
            sess.get("https://84000.org/", timeout=10)
        except Exception:
            pass
        r = sess.get(url, timeout=22)
        if r.status_code == 200:
            hdr, body = _clean_84000_body(_decode_84000_html(r.content, r.headers.get("content-type", "")), book, page)
            if _count_thai(body) >= 60:
                return "L1:ChromeSession", hdr, body
            errors.append(f"L1 HTTP 200 แต่เนื้อหาไทยน้อย ({_count_thai(body)} ชาร์)")
        else:
            errors.append(f"L1 HTTP {r.status_code}")
    except Exception as ex:
        errors.append(f"L1 {str(ex)[:60]}")

    # ชั้น 2: curl พร้อมเช็ก HTTP status code จริง (-w)
    try:
        marker = b"\n__ASF_HTTP_CODE__:"
        cp = subprocess.run(
            [
                "curl", "-sSL", "--max-time", "22",
                "-A", browser_ua,
                "-H", "Accept-Language: th-TH,th;q=0.9",
                "-e", "https://84000.org/#tipitaka",
                "-w", "\n__ASF_HTTP_CODE__:%{http_code}",
                url,
            ],
            capture_output=True,
            timeout=28,
        )
        raw_out = cp.stdout or b""
        http_code = 0
        if marker in raw_out:
            raw_body, code_part = raw_out.rsplit(marker, 1)
            try:
                http_code = int(code_part.decode("ascii", errors="ignore").strip())
            except Exception:
                http_code = 0
        else:
            raw_body = raw_out
        if cp.returncode == 0 and http_code == 200:
            hdr, body = _clean_84000_body(_decode_84000_html(raw_body, ""), book, page)
            if _count_thai(body) >= 60:
                return "L2:curl", hdr, body
            errors.append(f"L2 HTTP 200 แต่เนื้อหาไทยน้อย ({_count_thai(body)} ชาร์)")
        else:
            errors.append(f"L2 HTTP {http_code}")
    except Exception as ex:
        errors.append(f"L2 {str(ex)[:60]}")

    # ชั้น 3: Jina Reader Proxy (ข้าม WAF/บล็อก IP คลาวด์)
    try:
        r_j = requests.get(
            f"https://r.jina.ai/{url}",
            headers={"User-Agent": browser_ua, "X-Return-Format": "text"},
            timeout=35,
        )
        if r_j.status_code == 200:
            j_lines = [re.sub(r"[ \t\u00a0]+", " ", ln).strip() for ln in r_j.text.splitlines() if ln.strip()]
            hdr, body = _clean_84000_lines(j_lines, book, page)
            if _count_thai(body) >= 60:
                return "L3:JinaReader", hdr, body
            errors.append(f"L3 HTTP 200 แต่เนื้อหาไทยน้อย ({_count_thai(body)} ชาร์)")
        else:
            errors.append(f"L3 HTTP {r_j.status_code}")
    except Exception as ex:
        errors.append(f"L3 {str(ex)[:60]}")

    # ชั้น 4: Wayback Machine Archive
    try:
        wb_url = f"https://web.archive.org/web/2id_/{url}"
        r_wb = requests.get(wb_url, headers={"User-Agent": browser_ua}, timeout=30)
        if r_wb.status_code == 200:
            hdr, body = _clean_84000_body(_decode_84000_html(r_wb.content, r_wb.headers.get("content-type", "")), book, page)
            if _count_thai(body) >= 60:
                return "L4:Wayback", hdr, body
            errors.append(f"L4 HTTP 200 แต่เนื้อหาไทยน้อย ({_count_thai(body)} ชาร์)")
        else:
            errors.append(f"L4 HTTP {r_wb.status_code}")
    except Exception as ex:
        errors.append(f"L4 {str(ex)[:60]}")

    raise RuntimeError("ดึง 84000.org ไม่สำเร็จทุกชั้น -> " + " | ".join(errors))


def fetch_84000_page(book: int, page: int, pages: int = 1, edition: str = "thai") -> Dict[str, Any]:
    url = build_84000_url(book, page, pages, edition)
    cache_file = LIBRARY_DIR / f"{edition}_B{book:02d}" / f"P{page:03d}_x{pages}.txt"
    if cache_file.exists() and cache_file.stat().st_size > 120:
        raw_cached = cache_file.read_text(encoding="utf-8", errors="ignore").strip()
        lines_c = raw_cached.splitlines()
        hdr_c = lines_c[0].replace("# ", "").strip() if (lines_c and lines_c[0].startswith("# ")) else f"พระไตรปิฎก เล่ม {book} หน้า {page}"
        body_c = "\n".join(lines_c[1:]).strip() if (lines_c and lines_c[0].startswith("# ")) else raw_cached
        if _count_thai(body_c) >= 60:
            print(f"📂 [Tripitaka Library Cache] อ่านจากโฟลเดอร์โดยตรง (0 วิ): {cache_file.relative_to(REPO_ROOT)}", flush=True)
            return {
                "url": url,
                "book": book,
                "page": page,
                "pages": pages,
                "edition": edition,
                "source_layer": "Cache",
                "header_title": hdr_c,
                "body_text": body_c,
            }

    print(f"📖 [84000.org Live] กำลังดึงข้อมูลพระไตรปิฎก เล่ม {book} หน้า {page}...", flush=True)
    layer, hdr_final, body_text = _fetch_84000_verified(url, book, page)
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(f"# {hdr_final}\n{body_text}\n", encoding="utf-8")
    print(f"💾 [{layer}] แคชสำเร็จ -> {cache_file.relative_to(REPO_ROOT)} ({len(body_text):,} ตัวอักษร)", flush=True)
    return {
        "url": url,
        "book": book,
        "page": page,
        "pages": pages,
        "edition": edition,
        "source_layer": layer,
        "header_title": hdr_final,
        "body_text": body_text,
    }


def load_cursor() -> Dict[str, Any]:
    if CURSOR_PATH.exists():
        try:
            data = json.loads(CURSOR_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("book") and data.get("page"):
                merged = dict(DEFAULT_CURSOR)
                merged.update(data)
                return merged
        except Exception:
            pass
    return dict(DEFAULT_CURSOR)


def save_cursor(cur: Dict[str, Any]) -> None:
    CURSOR_PATH.parent.mkdir(parents=True, exist_ok=True)
    CURSOR_PATH.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")


def parse_target_override(ep_query: str, custom_prompt: str, cursor: Dict[str, Any]) -> Tuple[int, int, int, str, str]:
    book = int(cursor.get("book", 12))
    page = int(cursor.get("page", 1))
    pages = int(os.environ.get("TRIPITAKA_PAGES_PER_EP") or cursor.get("pages_per_ep", 1))
    edition = str(os.environ.get("TRIPITAKA_EDITION") or cursor.get("edition", "thai") or "thai").strip()
    extra_note = custom_prompt.strip()

    for src_txt in (ep_query.strip(), custom_prompt.strip()):
        if not src_txt:
            continue
        if "84000.org" in src_txt and "read_page.php" in src_txt:
            m_url = re.search(r"https?://[^\s]+", src_txt)
            if m_url:
                qs = parse_qs(urlparse(m_url.group(0)).query)
                if "book" in qs:
                    book = max(1, min(45, int(qs["book"][0])))
                if "page" in qs:
                    page = max(1, int(qs["page"][0]))
                if "pages" in qs:
                    pages = max(1, min(3, int(qs["pages"][0])))
                if "edition" in qs and qs["edition"][0]:
                    edition = qs["edition"][0].strip()
                if src_txt == extra_note:
                    extra_note = re.sub(r"https?://[^\s]+", "", extra_note).strip()
                return book, page, pages, edition, extra_note

        m_slash = re.match(r"^(?:B|เล่ม\s*)?(\d{1,2})\s*[/:\-pPหน้า\s]+(\d{1,4})(?:\s*\+(\d))?$", src_txt)
        if m_slash:
            book = max(1, min(45, int(m_slash.group(1))))
            page = max(1, int(m_slash.group(2)))
            if m_slash.group(3):
                pages = max(1, min(3, int(m_slash.group(3))))
            if src_txt == extra_note:
                extra_note = ""
            return book, page, pages, edition, extra_note

    return book, page, pages, edition, extra_note


def _generate_tripitaka_script_from_84000(
    fetched: Dict[str, Any],
    cursor: Dict[str, Any],
    extra_note: str = "",
) -> Dict[str, Any]:
    keys = pure_engine._get_gemini_keys()
    if not keys:
        raise RuntimeError("ไม่พบ GEMINI_API_KEYS สำหรับเรียบเรียงบทสารคดีพระไตรปิฎก")

    book = fetched["book"]
    page = fetched["page"]
    edition_th = "ฉบับหลวง" if fetched["edition"] == "thai" else "ฉบับมหาจุฬาฯ"
    ep_no = int(cursor.get("episode_no", 1))
    ep_code = f"TIPITAKA-B{book:02d}-P{page:03d}"
    prev_summary = str(cursor.get("last_summary") or "").strip()
    body_excerpt = fetched["body_text"][:5500]

    continuity_block = (
        f"บริบทจากตอนก่อนหน้า (ใช้เชื่อมคำเปิดตอนให้ต่อเนื่องสั้นๆ ไม่เกิน 1 ประโยค): {prev_summary}\n"
        if prev_summary
        else "นี่คือตอนเปิดซีรีส์ (ไม่ต้องพูดคำว่าจากตอนที่แล้ว)\n"
    )
    extra_block = f"คำสั่งเสริมจากผู้ใช้: {extra_note}\n" if extra_note else ""

    prompt = (
        "คุณคือผู้กำกับสารคดีพระไตรปิฎกระดับโรงภาพยนตร์ และนักวิชาการพระพุทธศาสนาเถรวาท\n"
        "ภารกิจ: เรียบเรียงเนื้อความพระไตรปิฎกต้นฉบับด้านล่างจากเว็บ 84000.org ให้เป็นบทสารคดีเล่าเรื่องต่อเนื่องความยาวประมาณ 55-65 วินาที (6 ซีน)\n\n"
        "กฎเหล็กด้านความถูกต้อง (ห้ามละเมิดเด็ดขาด):\n"
        "1. ยึดเนื้อความจริงจากข้อความต้นฉบับด้านล่างเท่านั้น ห้ามแต่งเรื่องหรือเติมเหตุการณ์ที่ไม่มีในหน้านี้\n"
        "2. แปลงสำนวนโบราณของฉบับหลวงให้เป็นภาษาไทยสารคดีที่สละสลวย ฟังลื่น เข้าใจง่าย เห็นภาพความหมายชัดเจน โดยไม่บิดเบือนแก่นธรรม\n"
        "3. ห้ามสร้างพุทธพจน์ปลอม ถ้ากล่าวถึงคำสอนให้ใช้คำว่า 'ในพระไตรปิฎกเล่มที่ ... ทรงแสดงหลัก...' หรือ 'เนื้อความในหน้านี้ชี้ให้เห็นว่า...'\n"
        "4. ไม่มีตัวละคร 2D ต้น/เพื่อน เด็ดขาด ใช้ผู้บรรยายสารคดีคนเดียว (Charon) น้ำเสียงสุขุม ลุ่มลึก มีพลัง\n"
        "5. แต่ละซีนต้องมีพรอมพ์ภาพภาษาอังกฤษ 2 ช็อต (รวม 12 ช็อต) สไตล์ High-Budget Historical Documentary Film Still (แสงจันทร์/แสงเทียนทองตัดฟ้าครามลึก อินเดียโบราณ/วัดไทยโบราณ ห้าม 2D การ์ตูน ห้ามวัดจีน ห้ามข้อความในภาพ)\n"
        "6. จบซีนที่ 6 ด้วยการสรุปแก่นสั้นๆ และทิ้งท้ายชวนติดตามหน้าถัดไปอย่างนุ่มนวล\n\n"
        f"แหล่งอ้างอิงต้นฉบับ: พระไตรปิฎก{edition_th} เล่มที่ {book} หน้าที่ {page} ({fetched['header_title']})\n"
        f"ลิงก์ต้นฉบับ: {fetched['url']}\n"
        f"{continuity_block}{extra_block}\n"
        f"=== เนื้อความต้นฉบับจาก 84000.org ===\n{body_excerpt}\n=== จบเนื้อความต้นฉบับ ===\n\n"
        "ตอบกลับเป็น JSON OBJECT เดียวตามโครงสร้างนี้เท่านั้น:\n"
        "{\n"
        f'  "episode_id": "{ep_code}",\n'
        f'  "story_mode": "TRIPITAKA_SERIES",\n'
        f'  "title": "พระไตรปิฎก EP.{ep_no} (เล่ม {book} หน้า {page}) — ชื่อตอนสั้นๆ ที่สื่อใจความหน้านี้",\n'
        '  "principle": "แก่นหลักธรรมสำคัญที่ปรากฏในหน้านี้",\n'
        f'  "sutta_ref": "พระไตรปิฎก{edition_th} เล่ม {book} หน้า {page} | {fetched["url"]}",\n'
        '  "audit_status": "GROUNDED_84000_ORG",\n'
        '  "next_continuity_summary": "สรุปสั้นๆ 1-2 ประโยคของหน้านี้เพื่อส่งต่อให้ตอนถัดไปเล่าต่อเนื่องได้ลื่นไหล",\n'
        '  "scenes": [\n'
        "    {\n"
        '      "id": 1,\n'
        '      "motion": "zoom_in | pan_left | zoom_out | pan_right | fade_out",\n'
        '      "narration": "บทบรรยายภาษาไทยสารคดี 1-2 ประโยค (อ่านแล้วประมาณ 8-11 วินาที ไม่มีสัญลักษณ์แปลกๆ)",\n'
        '      "shots": [\n'
        '        "English epic historical documentary film still shot 1 matching this exact scene, dramatic teal and gold lighting, ancient Indian/Thai Buddhist atmosphere, NOT 2D anime, NO Chinese roof, no text",\n'
        '        "English epic historical documentary film still shot 2 (different angle/close-up), no text"\n'
        '      ]\n'
        '    }\n'
        '  ]\n'
        '}\n'
    )

    for mdl in ("gemini-2.5-flash", "gemini-3.1-flash-lite"):
        for k_i, key in enumerate(keys[:6], start=1):
            try:
                print(f"📜 [TRIPITAKA_SERIES] เรียบเรียงบทจาก 84000.org เล่ม {book} หน้า {page} ด้วย {mdl} (Free#{k_i})...", flush=True)
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={key}",
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"temperature": 0.35, "responseMimeType": "application/json"},
                    },
                    timeout=55,
                )
                if r.status_code != 200:
                    continue
                txt = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts", [{}])[0].get("text", ""))
                data = pure_engine._parse_json_obj(txt)
                if isinstance(data.get("scenes"), list) and len(data["scenes"]) >= 4:
                    data["episode_id"] = ep_code
                    data["story_mode"] = "TRIPITAKA_SERIES"
                    data["sutta_ref"] = f"พระไตรปิฎก{edition_th} เล่ม {book} หน้า {page} | {fetched['url']}"
                    data["voice_preset"] = str(os.environ.get("DHARMA_VOICE_NAME") or "Charon").strip()
                    return data
            except Exception as ex:
                print(f"⚠️ [{mdl} K#{k_i}] {str(ex)[:80]}", flush=True)
                continue
    raise RuntimeError("ไม่สามารถเรียบเรียงบทจากเนื้อความ 84000.org ได้ (ลองเช็ก GEMINI_API_KEYS)")


def main() -> None:
    ep_query = (os.environ.get("EP_QUERY") or os.environ.get("INPUT_EP_QUERY") or "").strip()
    custom_prompt = (os.environ.get("CUSTOM_PROMPT") or os.environ.get("INPUT_CUSTOM_PROMPT") or "").strip()
    exec_stage = (os.environ.get("EXECUTION_STAGE") or os.environ.get("INPUT_EXECUTION_STAGE") or "FULL_VIDEO").strip().upper()

    cursor = load_cursor()
    book, page, pages, edition, extra_note = parse_target_override(ep_query, custom_prompt, cursor)

    try:
        fetched = fetch_84000_page(book, page, pages=pages, edition=edition)
    except Exception:
        if page > 1 and book < 45:
            print(f"⏭️ เล่ม {book} หน้า {page} ดึงไม่ได้ (อาจหมดเล่มแล้ว) -> ลองขยับขึ้นเล่ม {book + 1} หน้า 1...", flush=True)
            book += 1
            page = 1
            fetched = fetch_84000_page(book, page, pages=pages, edition=edition)
        else:
            raise

    print(f"✅ [84000.org OK via {fetched.get('source_layer')}] ({len(fetched['body_text']):,} ตัวอักษร) | {fetched['header_title']}", flush=True)
    script = _generate_tripitaka_script_from_84000(fetched, cursor, extra_note=extra_note)

    next_cursor = {
        "book": book,
        "page": page + pages,
        "pages_per_ep": pages,
        "edition": edition,
        "episode_no": int(cursor.get("episode_no", 1)) + 1,
        "last_episode_id": script["episode_id"],
        "last_title": script.get("title", ""),
        "last_summary": str(script.get("next_continuity_summary") or script.get("principle") or "")[:400],
        "last_url": fetched["url"],
        "next_url": build_84000_url(book, page + pages, pages, edition),
    }
    save_cursor(next_cursor)
    print(f"🔖 [Cursor Updated] รอบถัดไป -> เล่ม {book} หน้า {page + pages} ({next_cursor['next_url']})", flush=True)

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
