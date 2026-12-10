import os
import re
import json
import sys
import requests
from pathlib import Path
from gemini_client import call_gemini_json

GAS_URL = os.getenv("GAS_URL", "").strip()
SELECTED_CHAR = os.getenv("SELECTED_CHAR", "").strip()
CUSTOM_NAME = os.getenv("CUSTOM_NAME", "").strip()
ENTITY_NAME = CUSTOM_NAME if CUSTOM_NAME else ("" if SELECTED_CHAR.startswith("--") else SELECTED_CHAR)
ENTITY_TYPE = os.getenv("ENTITY_TYPE", "HUMAN").upper().strip()
ENGINE_MODE = os.getenv("ENGINE_MODE", "SVG_CUTOUT_25D").upper().strip()
EXTRA_NOTES = os.getenv("EXTRA_NOTES", "").strip()

def safe_slug(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9\u0E00-\u0E7F_-]+", "_", name).strip("_")
    return cleaned[:48] or "entity"

def fetch_entity_lore(entity_name: str) -> str:
    if not GAS_URL:
        return ""
    try:
        resp = requests.get(f"{GAS_URL}?action=video_series", timeout=25)
        data = resp.json()
        for c in data.get("characters", []):
            if entity_name.lower() in str(c.get("name", "")).lower():
                return f"Role: {c.get('role', '-')}, Gender: {c.get('gender', '-')}, Affiliation: {c.get('affiliation', '-')}, Traits: {c.get('traits', '-')}"
    except Exception as e:
        print(f"⚠️ Could not fetch lore from GAS: {e}", flush=True)
    return ""

def sync_rig_to_gas(rig_payload: dict):
    if not GAS_URL:
        return
    body = {
        "action": "save_entity_rig",
        "ai_response": json.dumps(rig_payload, ensure_ascii=False)
    }
    resp = requests.post(GAS_URL, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), headers={"Content-Type": "text/plain;charset=utf-8"}, timeout=30)
    print("📡 GAS asset_rigs sync status:", resp.status_code, resp.text[:200], flush=True)

def main():
    if not ENTITY_NAME:
        raise ValueError("กรุณาเลือกตัวละครจาก Dropdown หรือพิมพ์ชื่อใหม่ในช่อง custom_name ครับ")

    rules_text = Path("skills/rig_anatomy_rules.md").read_text(encoding="utf-8")
    sheet_lore = fetch_entity_lore(ENTITY_NAME)

    prompt = f"""You are a Lead Technical Rigging Artist for HTML5/GSAP/Three.js deterministic video rendering (HyperFrames).
Follow these strict rules:
{rules_text}

## TARGET ENTITY TO BUILD:
- entity_name: "{ENTITY_NAME}"
- entity_type: "{ENTITY_TYPE}"
- engine_mode: "{ENGINE_MODE}"
- sheet_lore: "{sheet_lore or 'No extra lore in sheet'}"
- extra_notes: "{EXTRA_NOTES or 'None'}"

Return ONLY a valid JSON object with these exact keys:
{{
  "entity_name": "{ENTITY_NAME}",
  "entity_type": "{ENTITY_TYPE}",
  "engine_mode": "{ENGINE_MODE}",
  "visual_summary": "สรุปดีไซน์ สี จุดเด่น และส่วนที่ขยับได้ (ภาษาไทยสั้นๆ)",
  "rig_code_snippet": "// Self-contained JS registering window.RIG_REGISTRY['{ENTITY_NAME}'] = function(container) {{ ... return {{ root, setState, update }}; }};"
}}
"""
    print(f"🧬 Generating {ENTITY_TYPE} rig for '{ENTITY_NAME}' ({ENGINE_MODE})...", flush=True)
    result = call_gemini_json(prompt, temperature=0.4, max_tokens=4096, timeout=180)

    folder_map = {"HUMAN": "human", "BEAST": "beast", "HERO_PROP": "props"}
    prefix_map = {"HUMAN": "human", "BEAST": "beast", "HERO_PROP": "prop"}
    sub = folder_map.get(ENTITY_TYPE, "props")
    prefix = prefix_map.get(ENTITY_TYPE, "prop")

    out_dir = Path("assets/rigs") / sub
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"{prefix}_{safe_slug(ENTITY_NAME)}.js"

    header = (
        f"// Entity: {ENTITY_NAME} | Type: {ENTITY_TYPE} | Engine: {ENGINE_MODE}\n"
        f"// Summary: {result.get('visual_summary', '')}\n"
        f"window.RIG_REGISTRY = window.RIG_REGISTRY || {{}};\n\n"
    )
    out_file.write_text(header + result.get("rig_code_snippet", "") + "\n", encoding="utf-8")
    print(f"✅ Saved rig file: {out_file}", flush=True)

    sync_rig_to_gas(result)

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"❌ Rig Builder failed: {e}", file=sys.stderr, flush=True)
        sys.exit(1)
