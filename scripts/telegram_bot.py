import os
import sys
import requests

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()

def send_message(text: str):
    if not BOT_TOKEN or not CHAT_ID:
        print("⚠️ Telegram secrets not set. Skipping notification.")
        return
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    resp = requests.post(url, data={"chat_id": CHAT_ID, "text": text, "parse_mode": "HTML"}, timeout=20)
    print("Telegram message status:", resp.status_code)

def send_video(video_path: str, caption: str = ""):
    if not BOT_TOKEN or not CHAT_ID:
        print("⚠️ Telegram secrets not set. Skipping video upload.")
        return
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendVideo"
    with open(video_path, "rb") as f:
        resp = requests.post(
            url,
            data={"chat_id": CHAT_ID, "caption": caption, "supports_streaming": True},
            files={"video": f},
            timeout=120
        )
    print("Telegram video status:", resp.status_code, resp.text[:200])

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "msg"
    if mode == "video" and len(sys.argv) >= 3:
        cap = sys.argv[3] if len(sys.argv) > 3 else "🎬 Rendered by Anime-Studio-Factory"
        send_video(sys.argv[2], cap)
    elif len(sys.argv) >= 2:
        send_message(" ".join(sys.argv[2:]))
