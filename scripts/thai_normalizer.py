import re
import json
from pathlib import Path

try:
    from pythainlp.util import num_to_thaiword
except Exception:
    num_to_thaiword = None

DICT_PATH = Path("skills/pronunciation_dict.json")

def load_pronunciation_dict(sheet_glossary: list = None) -> dict:
    rules = {}
    if DICT_PATH.exists():
        try:
            rules.update(json.loads(DICT_PATH.read_text(encoding="utf-8")))
        except Exception:
            pass
    if sheet_glossary:
        for item in sheet_glossary:
            term = str(item.get("term", "") or item.get("word", "")).strip()
            reading = str(item.get("reading", "") or item.get("pronunciation", "")).strip()
            if term and reading:
                rules[term] = reading
    return rules

def normalize_thai_for_tts(text: str, extra_rules: dict = None) -> str:
    s = str(text or "").strip()
    if not s:
        return ""

    rules = extra_rules or {}
    for k in sorted(rules.keys(), key=len, reverse=True):
        if k:
            s = s.replace(k, rules[k])

    s = s.replace("EP.", "ตอนที่ ").replace("Ep.", "ตอนที่ ")
    s = s.replace("%", " เปอร์เซ็นต์ ")

    if num_to_thaiword:
        def _repl_num(m):
            val = int(m.group(0))
            if val <= 1000000:
                return " " + num_to_thaiword(val) + " "
            return m.group(0)
        s = re.sub(r"\b\d+\b", _repl_num, s)

    s = re.sub(r"\s+", " ", s).strip()
    return s
