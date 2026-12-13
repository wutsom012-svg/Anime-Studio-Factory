import asyncio
import subprocess
import time
from pathlib import Path
import edge_tts
from gtts import gTTS

def get_audio_duration(mp3_path: Path) -> float:
    try:
        cmd = [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(mp3_path)
        ]
        out = subprocess.check_output(cmd, text=True).strip()
        dur = float(out)
        return max(1.2, round(dur, 2))
    except Exception:
        return 3.5

async def _edge_save(text: str, voice: str, rate: str, out_path: Path):
    comm = edge_tts.Communicate(text=text, voice=voice, rate=rate)
    await comm.save(str(out_path))

def synthesize_one(text: str, out_path: Path, voice_gender: str = "FEMALE", rate: str = "+6%"):
    primary_voice = "th-TH-PremwadeeNeural" if voice_gender.upper() == "FEMALE" else "th-TH-NiwatNeural"
    backup_voice = "th-TH-NiwatNeural" if voice_gender.upper() == "FEMALE" else "th-TH-PremwadeeNeural"

    for attempt, v_name in enumerate([primary_voice, primary_voice, backup_voice], start=1):
        try:
            print(f"🎙️ Generating {out_path.name} ({v_name} | รอบ {attempt}): {text[:36]}...", flush=True)
            asyncio.run(_edge_save(text, v_name, rate, out_path))
            if out_path.exists() and out_path.stat().st_size > 1000:
                return
        except Exception as e:
            print(f"   ⚠️ Edge-TTS รอบ {attempt} ไม่ผ่าน ({str(e)[:80]})", flush=True)
            time.sleep(1.8 * attempt)

    print(f"🔄 สลับไปใช้ gTTS (เสียงหญิงไทย) สำหรับ {out_path.name}...", flush=True)
    tts = gTTS(text=text, lang="th", slow=False)
    tts.save(str(out_path))

def generate_scene_audios(scenes: list, audio_dir: Path, voice_gender: str = "FEMALE", rate: str = "+6%") -> list:
    audio_dir.mkdir(parents=True, exist_ok=True)
    timings = []
    cursor = 0.0
    gap = 0.25

    for idx, sc in enumerate(scenes, start=1):
        text = str(sc.get("tts_text") or sc.get("narration") or sc.get("dialogue") or "").strip() or " "
        fname = f"s{idx:02d}.mp3"
        out_path = audio_dir / fname

        synthesize_one(text, out_path, voice_gender=voice_gender, rate=rate)
        audio_dur = get_audio_duration(out_path)
        slot_dur = round(audio_dur + gap, 2)

        timings.append({
            "scene_no": idx,
            "start": round(cursor, 2),
            "duration": slot_dur,
            "audio_duration": audio_dur,
            "audio_file": f"audio/{fname}"
        })
        cursor += slot_dur

    return timings
