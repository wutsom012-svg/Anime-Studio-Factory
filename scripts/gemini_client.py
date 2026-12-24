import os
import re
import json
import random
import requests

def load_api_keys() -> list:
    raw = os.getenv("GEMINI_API_KEY", "").strip()
    if not raw:
        raise ValueError("Missing GEMINI_API_KEY secret")
    # รองรับคั่นด้วยลูกน้ำ (,) หรือขึ้นบรรทัดใหม่
    keys = [k.strip() for k in re.split(r"[,\n]+", raw) if k.strip()]
    if not keys:
        raise ValueError("No valid API keys found in GEMINI_API_KEY")
    random.shuffle(keys)
    return keys

def call_gemini_json(prompt: str, temperature: float = 0.5, max_tokens: int = 4096, timeout: int = 180) -> dict:
    keys = load_api_keys()
    models = ["gemini-flash-latest", "gemini-2.5-flash", "gemini-2.0-flash"]
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": temperature,
            "maxOutputTokens": max_tokens,
            "responseMimeType": "application/json"
        }
    }

    print(f"🔑 Loaded {len(keys)} Gemini API key(s) for rotation.", flush=True)
    last_err = None

    for k_idx, api_key in enumerate(keys, start=1):
        masked = api_key[:6] + "..." + api_key[-4:] if len(api_key) > 12 else "***"
        for model in models:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
            print(f"🤖 [Key #{k_idx} ({masked})] Trying {model} (timeout={timeout}s)...", flush=True)
            try:
                resp = requests.post(url, json=payload, timeout=timeout)
                if resp.status_code == 200:
                    data = resp.json()
                    parts = ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
                    text = "\n".join(
                        p.get("text", "") for p in parts if isinstance(p, dict) and p.get("thought") is not True and p.get("text")
                    ).strip()
                    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE).strip()
                    print(f"✅ Success with Key #{k_idx} / {model}", flush=True)
                    return json.loads(text)

                last_err = f"Key #{k_idx} / {model} -> HTTP {resp.status_code}: {resp.text[:160]}"
                print(f"⚠️ {last_err}", flush=True)

                # ถ้าคีย์นี้ติดโควต้า (429) หรือคีย์ตาย (401/403) ให้ข้ามไปคีย์ถัดไปทันที
                if resp.status_code in (401, 403, 429):
                    break

            except requests.exceptions.RequestException as e:
                last_err = f"Key #{k_idx} / {model} -> Network/Timeout: {e}"
                print(f"⚠️ {last_err}", flush=True)

    raise RuntimeError(f"All Gemini keys & models failed. Last error: {last_err}")
