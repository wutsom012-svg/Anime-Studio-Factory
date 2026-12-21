import os
import re
import requests
from pathlib import Path

GAS_URL = (os.getenv("DHARMA_GAS_URL") or os.getenv("GAS_URL") or "").strip() or os.getenv("GAS_URL", "https://script.google.com/macros/s/AKfycbyiZgPleUvFPwBuugYiH7sZNTAFbLjJUXKk2-QNxAOHv_iGkIfyy2u9URvuwkwcoqQv/exec").strip()

YAML_TEMPLATE = """name: 1. Rig Builder (asset_rigs)

on:
  workflow_dispatch:
    inputs:
      selected_char:
        description: 'เลือกตัวละคร/สัตว์อสูรจากชีต (ดึงอัตโนมัติจาก GAS)'
        type: choice
        required: true
        default: '__DEFAULT_CHAR__'
        options:
__OPTS_YAML__
      custom_name:
        description: 'หรือพิมพ์ชื่อพร็อพ/ตัวละครใหม่เอง (ถ้ากรอกช่องนี้จะใช้ชื่อนี้แทน Dropdown)'
        required: false
        default: ''
      entity_type:
        description: 'ประเภทโมเดล'
        type: choice
        required: true
        default: 'HUMAN'
        options:
          - HUMAN
          - BEAST
          - HERO_PROP
      engine_mode:
        description: 'โหมดเอนจินภาพ'
        type: choice
        required: true
        default: 'SVG_CUTOUT_25D'
        options:
          - SVG_CUTOUT_25D
          - THREEJS_3D
      extra_notes:
        description: 'รายละเอียดเพิ่มเติม (ไม่บังคับ)'
        required: false
        default: ''

jobs:
  build-rig:
    runs-on: ubuntu-latest
    permissions:
      contents: write
    steps:
      - name: Checkout Repo
        uses: actions/checkout@v4

      - name: Setup Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.11'

      - name: Install Dependencies
        run: pip install requests

      - name: Generate Rig & Sync to Google Sheets (asset_rigs)
        env:
          GAS_URL: ${{ secrets.GAS_URL }}
          GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
          SELECTED_CHAR: ${{ github.event.inputs.selected_char }}
          CUSTOM_NAME: ${{ github.event.inputs.custom_name }}
          ENTITY_TYPE: ${{ github.event.inputs.entity_type }}
          ENGINE_MODE: ${{ github.event.inputs.engine_mode }}
          EXTRA_NOTES: ${{ github.event.inputs.extra_notes }}
        run: python scripts/rig_builder.py

      - name: Commit & Push Rig File to Repo
        run: |
          git config user.name "github-actions[bot]"
          git config user.email "github-actions[bot]@users.noreply.github.com"
          git add assets/rigs/
          if ! git diff --cached --quiet; then
            git commit -m "feat(rig): build ${{ github.event.inputs.entity_type }} rig"
            git pull --rebase origin main || true
            git push origin main
          fi

      - name: Notify Telegram
        env:
          TELEGRAM_BOT_TOKEN: ${{ secrets.TELEGRAM_BOT_TOKEN }}
          TELEGRAM_CHAT_ID: ${{ secrets.TELEGRAM_CHAT_ID }}
        run: |
          TARGET="${{ github.event.inputs.custom_name || github.event.inputs.selected_char }}"
          python scripts/telegram_bot.py msg "🧬 ปั้น Rig <b>${TARGET}</b> [${{ github.event.inputs.entity_type }} | ${{ github.event.inputs.engine_mode }}] เสร็จแล้ว!"
"""

def clean_name(raw: str) -> str:
    return re.sub(r"\s*\([^)]*\)", "", str(raw or "")).strip()

def build_rig_workflow_yaml(char_options: list) -> str:
    opts_yaml = "\n".join(["          - '" + c.replace("'", "") + "'" for c in char_options])
    return (
        YAML_TEMPLATE
        .replace("__DEFAULT_CHAR__", char_options[0].replace("'", ""))
        .replace("__OPTS_YAML__", opts_yaml)
    )

def main():
    print("📡 Fetching characters from GAS to update GitHub Actions dropdown...")
    resp = requests.get(f"{GAS_URL}?action=video_series", timeout=30)
    resp.raise_for_status()
    data = resp.json()

    seen = set()
    options = ["-- พิมพ์ชื่อเองในช่อง custom_name --"]
    for c in data.get("characters", []):
        name = clean_name(c.get("name", ""))
        if name and name not in seen:
            seen.add(name)
            options.append(name)
        if len(options) >= 95:
            break

    yml_path = Path(".github/workflows/1_rig_builder.yml")
    yml_path.write_text(build_rig_workflow_yaml(options), encoding="utf-8")
    print(f"✅ Updated {yml_path} with {len(options) - 1} characters from Google Sheets!")

if __name__ == "__main__":
    main()
