import os
import json
import sys
import requests
from pathlib import Path

GAS_URL = (os.getenv("DHARMA_GAS_URL") or os.getenv("GAS_URL") or "").strip() or os.getenv("GAS_URL", "https://script.google.com/macros/s/AKfycbyiZgPleUvFPwBuugYiH7sZNTAFbLjJUXKk2-QNxAOHv_iGkIfyy2u9URvuwkwcoqQv/exec").strip()
OUT_DIR = Path("cache")
OUT_DIR.mkdir(exist_ok=True)

def fetch_sheet_data():
    if not GAS_URL:
        raise ValueError("Missing GAS_URL environment variable")
    url = f"{GAS_URL}?action=video_series"
    print(f"📡 Fetching data from GAS...")
    resp = requests.get(url, timeout=30)
    resp.raise_for_status()
    data = resp.json()
    if data.get("status") != "success":
        raise RuntimeError(f"GAS returned error: {data}")

    out_path = OUT_DIR / "sheet_data.json"
    out_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"✅ Synced: {len(data.get('recaps', []))} recaps | {len(data.get('characters', []))} characters | {len(data.get('asset_rigs', {}))} rigs")
    return data

if __name__ == "__main__":
    try:
        fetch_sheet_data()
    except Exception as e:
        print(f"❌ Sync failed: {e}", file=sys.stderr)
        sys.exit(1)
