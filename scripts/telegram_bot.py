import os
import sys
import json
import subprocess
import requests

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()

def get_video_meta(video_path: str):
    try:
        cmd = [
            "ffprobe", "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height,duration",
            "-of", "json",
            video_path
        ]
        out = subprocess.check_output(cmd, text=True)
        stream = json.loads(out)["streams"][0]
        w = int(stream.get("width", 1080))
        h = int(stream.get("height", 1920))
        dur = int(float(stream.get("duration", 0)))
        return w, h, dur
    except Exception:
        return 1080, 1920, 0

def send_video(video_path: str, caption: str):
    if not TOKEN or not CHAT_ID:
        print("⚠️ Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID")
        return
    w, h, dur = get_video_meta(video_path)
    print(f"📤 Sending video to Telegram ({w}x{h}, {dur}s)...", flush=True)
    url = f"https://api.telegram.org/bot{TOKEN}/sendVideo"
    data = {
        "chat_id": CHAT_ID,
        "caption": caption[:1000],
        "width": w,
        "height": h,
        "supports_streaming": "true",
    }
    if dur > 0:
        data["duration"] = dur
    with open(video_path, "rb") as f:
        resp = requests.post(url, data=data, files={"video": f}, timeout=180)
    if not resp.ok:
        raise RuntimeError(f"Telegram sendVideo failed: {resp.status_code} {resp.text}")
    print("✅ Sent video to Telegram!", flush=True)

def send_message(text: str):
    if not TOKEN or not CHAT_ID:
        return
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    requests.post(url, data={"chat_id": CHAT_ID, "text": text[:4000]}, timeout=30)

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "text"
    if mode == "video":
        send_video(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "")
    else:
        send_message(" ".join(sys.argv[2:]))
