import asyncio
import subprocess
from pathlib import Path
import edge_tts

VOICE_MAP = {
    "MALE": "th-TH-NiwatNeural",
    "FEMALE": "th-TH-PremwadeeNeural",
}

def get_audio_duration(file_path: Path) -> float:
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(file_path)
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode == 0 and res.stdout.strip():
        return round(float(res.stdout.strip()), 2)
    return 4.0

async def _gen_single(text: str, voice: str, out_path: Path, rate: str = "+8%"):
    communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate)
    await communicate.save(str(out_path))

def generate_scene_audios(scenes: list, audio_dir: Path, voice_gender: str = "MALE", rate: str = "+8%") -> list:
    audio_dir.mkdir(parents=True, exist_ok=True)
    voice = VOICE_MAP.get(voice_gender.upper(), VOICE_MAP["MALE"])
    timings = []
    cursor = 0.0

    for idx, sc in enumerate(scenes, start=1):
        clean_text = sc.get("tts_text") or sc.get("narration") or "..."
        out_mp3 = audio_dir / f"s{idx:02d}.mp3"
        print(f"🎙️ Generating audio s{idx:02d}.mp3 ({voice}): {clean_text[:50]}...")
        asyncio.run(_gen_single(clean_text, voice, out_mp3, rate=rate))
        dur = max(2.0, get_audio_duration(out_mp3))
        scene_dur = round(dur + 0.25, 2)
        timings.append({
            "scene_index": idx,
            "audio_file": f"audio/s{idx:02d}.mp3",
            "start": round(cursor, 2),
            "audio_duration": dur,
            "duration": scene_dur
        })
        cursor = round(cursor + scene_dur, 2)

    return timings
