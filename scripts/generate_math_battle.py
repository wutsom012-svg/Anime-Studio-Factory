import math
import os
import random
import subprocess
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H = 720, 1280
FPS = 60
MAX_SIM_SEC = 42.0
MATCHUP_MODE = str(os.getenv("MATCHUP", "RANDOM") or "RANDOM").strip().upper()

PRIMES = [2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47]
FIBS = [1, 1, 2, 3, 5, 8, 13, 21, 34, 55, 89, 144, 233, 377, 610, 987]

MATCHUPS = {
    "2N_VS_PRIME2": {
        "title": "2ⁿ VS PRIME²",
        "hook": "WHO BREAKS THROUGH FIRST?",
        "left":  {"name": "2ⁿ",     "color": (56, 189, 248),  "fn": lambda n: 2 ** n},
        "right": {"name": "PRIME²", "color": (244, 114, 182), "fn": lambda n: (PRIMES[min(n, len(PRIMES)-1)]) ** 2},
        "barriers": [35, 110, 260, 580, 1200],
    },
    "X2_VS_PLUS25": {
        "title": "×2 VS +25",
        "hook": "EXPONENTIAL VS LINEAR!",
        "left":  {"name": "×2",  "color": (52, 211, 153), "fn": lambda n: 2 ** n},
        "right": {"name": "+25", "color": (251, 191, 36), "fn": lambda n: 25 * (n + 1)},
        "barriers": [40, 120, 280, 560, 1100],
    },
    "FIB_VS_SQUARES": {
        "title": "FIBONACCI VS n²",
        "hook": "WAIT FOR THE COMEBACK...",
        "left":  {"name": "FIB(n)", "color": (167, 139, 250), "fn": lambda n: FIBS[min(n + 2, len(FIBS)-1)]},
        "right": {"name": "n²",     "color": (251, 146, 60),  "fn": lambda n: (n + 2) ** 2},
        "barriers": [30, 90, 220, 480, 950],
    },
    "3N_VS_N3": {
        "title": "3ⁿ VS n³",
        "hook": "WHICH GROWS FASTER?",
        "left":  {"name": "3ⁿ", "color": (34, 211, 238), "fn": lambda n: 3 ** n},
        "right": {"name": "n³", "color": (248, 113, 113), "fn": lambda n: (n + 2) ** 3},
        "barriers": [45, 150, 380, 900, 1900],
    },
}


def write_gh_env_multiline(k: str, v: str):
    gh_env = os.getenv("GITHUB_ENV")
    if gh_env:
        with open(gh_env, "a", encoding="utf-8") as f:
            f.write(f"{k}<<__GH_EOF__\n{v}\n__GH_EOF__\n")


def load_font(size: int):
    for p in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ):
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def synthesize_audio(events, total_sec: float, out_wav: Path):
    sr = 44100
    n_samples = int(sr * (total_sec + 0.3))
    buf_l = np.zeros(n_samples, dtype=np.float32)
    buf_r = np.zeros(n_samples, dtype=np.float32)

    # C-Major Pentatonic Marimba frequencies
    scale = [523.25, 587.33, 659.25, 783.99, 880.00, 1046.50, 1174.66, 1318.51]
    last_hit_t = -1.0

    for ev in events:
        t, kind, side, intensity = ev
        idx = int(t * sr)
        if idx < 0 or idx >= n_samples:
            continue

        if kind == "hit":
            if t - last_hit_t < 0.022:
                continue
            last_hit_t = t
            dur = 0.09
            m = min(int(sr * dur), n_samples - idx)
            tt = np.arange(m, dtype=np.float32) / sr
            freq = scale[intensity % len(scale)] * (1.0 if side == 0 else 1.122)
            env = np.exp(-tt * 38.0)
            wave_s = (0.75 * np.sin(2 * np.pi * freq * tt) + 0.25 * np.sin(2 * np.pi * freq * 2.0 * tt)) * env * 0.14
            pan_l = 0.72 if side == 0 else 0.35
            buf_l[idx:idx + m] += wave_s * pan_l
            buf_r[idx:idx + m] += wave_s * (1.07 - pan_l)

        elif kind == "break":
            dur = 0.26
            m = min(int(sr * dur), n_samples - idx)
            tt = np.arange(m, dtype=np.float32) / sr
            freq_sweep = 160.0 * np.exp(-tt * 9.0) + 48.0
            phase = 2 * np.pi * np.cumsum(freq_sweep) / sr
            thump = np.sin(phase) * np.exp(-tt * 14.0) * 0.42
            sparkle = np.sin(2 * np.pi * 1046.5 * tt) * np.exp(-tt * 22.0) * 0.14
            sig = thump + sparkle
            buf_l[idx:idx + m] += sig
            buf_r[idx:idx + m] += sig

        elif kind == "win":
            dur = 1.4
            m = min(int(sr * dur), n_samples - idx)
            tt = np.arange(m, dtype=np.float32) / sr
            sig = np.zeros(m, dtype=np.float32)
            for ci, f in enumerate((523.25, 659.25, 783.99, 1046.50)):
                delay = int(ci * 0.06 * sr)
                if delay < m:
                    sub = tt[:m - delay]
                    sig[delay:] += np.sin(2 * np.pi * f * sub) * np.exp(-sub * 3.2) * 0.18
            buf_l[idx:idx + m] += sig
            buf_r[idx:idx + m] += sig

    peak = max(1e-5, float(max(np.max(np.abs(buf_l)), np.max(np.abs(buf_r)))))
    if peak > 0.92:
        buf_l *= 0.92 / peak
        buf_r *= 0.92 / peak

    stereo = np.empty(n_samples * 2, dtype=np.int16)
    stereo[0::2] = np.clip(buf_l * 32767.0, -32767, 32767).astype(np.int16)
    stereo[1::2] = np.clip(buf_r * 32767.0, -32767, 32767).astype(np.int16)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(stereo.tobytes())


def main():
    key = MATCHUP_MODE if MATCHUP_MODE in MATCHUPS else random.choice(list(MATCHUPS.keys()))
    cfg = MATCHUPS[key]
    print(f"⚔️ Generating Math Battle: {cfg['title']} ({key})", flush=True)

    font_title = load_font(48)
    font_hook = load_font(24)
    font_side = load_font(34)
    font_cnt = load_font(24)
    font_hp = load_font(26)
    font_win = load_font(56)
    font_sub = load_font(28)

    arena_top = 240
    finish_y = 1170
    mid_x = W // 2
    pad = 16
    bounds = [(pad, mid_x - 8), (mid_x + 8, W - pad)]

    barrier_ys = [490, 625, 760, 895, 1030]
    barrier_h = 46
    tier_colors = [
        (59, 130, 246),
        (139, 92, 246),
        (236, 72, 153),
        (249, 115, 22),
        (239, 68, 68),
    ]

    sides = []
    for si, skey in enumerate(("left", "right")):
        scfg = cfg[skey]
        barriers = [
            {"y": barrier_ys[bi], "hp": cfg["barriers"][bi], "max_hp": cfg["barriers"][bi], "color": tier_colors[bi], "flash": 0}
            for bi in range(len(barrier_ys))
        ]
        sides.append({
            "name": scfg["name"],
            "color": scfg["color"],
            "fn": scfg["fn"],
            "barriers": barriers,
            "balls": [],
            "total_spawned": 0,
            "wave": 0,
        })

    particles = []
    audio_events = []
    winner = None
    win_time = None

    tmp_vid = Path("_battle_video.mp4")
    tmp_wav = Path("_battle_audio.wav")
    out_mp4 = Path(f"math_battle_{key.lower()}.mp4")

    ff_proc = subprocess.Popen(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
            "-i", "-",
            "-c:v", "libx264", "-preset", "fast", "-crf", "19", "-pix_fmt", "yuv420p",
            str(tmp_vid),
        ],
        stdin=subprocess.PIPE,
    )

    dt = 1.0 / FPS
    gravity = 920.0
    wave_interval = 2.0
    next_wave_t = 0.25
    frame_idx = 0
    max_frames = int(MAX_SIM_SEC * FPS)

    while frame_idx < max_frames:
        t = frame_idx * dt

        # Spawn waves
        if winner is None and t >= next_wave_t:
            next_wave_t += wave_interval
            for si, sd in enumerate(sides):
                n = sd["wave"]
                qty = max(1, int(sd["fn"](n)))
                sd["wave"] += 1
                sd["total_spawned"] += qty

                # Cap active balls at 260 for crisp 60fps; excess becomes high-damage power balls
                room = max(0, 260 - len(sd["balls"]))
                spawn_n = min(qty, max(6, room))
                dmg = max(1, int(round(qty / max(1, spawn_n))))
                x0, x1 = bounds[si]
                cx = (x0 + x1) * 0.5
                for _ in range(spawn_n):
                    sd["balls"].append({
                        "x": cx + random.uniform(-65, 65),
                        "y": arena_top + random.uniform(10, 45),
                        "vx": random.uniform(-220, 220),
                        "vy": random.uniform(-60, 120),
                        "r": 8 if dmg == 1 else min(13, 8 + int(math.log2(dmg + 1))),
                        "dmg": dmg,
                    })

        # Update physics
        for si, sd in enumerate(sides):
            x0, x1 = bounds[si]
            active_barriers = [b for b in sd["barriers"] if b["hp"] > 0]
            for b in active_barriers:
                if b["flash"] > 0:
                    b["flash"] -= 1

            for ball in sd["balls"]:
                ball["vy"] += gravity * dt
                ball["x"] += ball["vx"] * dt
                ball["y"] += ball["vy"] * dt

                r = ball["r"]
                if ball["x"] - r < x0:
                    ball["x"] = x0 + r
                    ball["vx"] = abs(ball["vx"]) * 0.92
                elif ball["x"] + r > x1:
                    ball["x"] = x1 - r
                    ball["vx"] = -abs(ball["vx"]) * 0.92

                if ball["y"] - r < arena_top:
                    ball["y"] = arena_top + r
                    ball["vy"] = abs(ball["vy"]) * 0.85

                # Barrier collisions
                for b in active_barriers:
                    if b["hp"] <= 0:
                        continue
                    by0, by1 = b["y"], b["y"] + barrier_h
                    if ball["y"] + r >= by0 and ball["y"] - r <= by1:
                        if ball["vy"] > 0:
                            ball["y"] = by0 - r
                            ball["vy"] = -max(260.0, abs(ball["vy"]) * 0.82)
                            ball["vx"] += random.uniform(-55, 55)
                        else:
                            ball["y"] = by1 + r
                            ball["vy"] = abs(ball["vy"]) * 0.8

                        b["hp"] = max(0, b["hp"] - ball["dmg"])
                        b["flash"] = 3
                        audio_events.append((t, "hit", si, sd["wave"]))
                        if len(particles) < 160:
                            particles.append([ball["x"], by0, random.uniform(-140, 140), random.uniform(-180, -40), b["color"], 14])

                        if b["hp"] == 0:
                            audio_events.append((t, "break", si, 0))
                            for _ in range(22):
                                particles.append([
                                    random.uniform(x0 + 10, x1 - 10),
                                    by0 + barrier_h * 0.5,
                                    random.uniform(-260, 260),
                                    random.uniform(-240, 120),
                                    b["color"],
                                    26,
                                ])
                        break

                # Finish line check
                if winner is None and ball["y"] + r >= finish_y:
                    winner = si
                    win_time = t
                    audio_events.append((t, "win", si, 0))
                    for _ in range(55):
                        particles.append([
                            ball["x"], finish_y,
                            random.uniform(-340, 340), random.uniform(-520, -120),
                            sd["color"], 45,
                        ])

        # Update particles
        new_p = []
        for p in particles:
            p[0] += p[2] * dt
            p[1] += p[3] * dt
            p[3] += 480 * dt
            p[5] -= 1
            if p[5] > 0:
                new_p.append(p)
        particles = new_p

        # Render frame
        img = Image.new("RGB", (W, H), (11, 14, 23))
        draw = ImageDraw.Draw(img)

        # Header
        draw.rectangle([0, 0, W, arena_top], fill=(16, 20, 34))
        draw.text((W // 2, 54), cfg["title"], fill=(255, 255, 255), font=font_title, anchor="mm")
        draw.text((W // 2, 102), cfg["hook"], fill=(148, 163, 184), font=font_hook, anchor="mm")
        draw.line([(0, arena_top), (W, arena_top)], fill=(51, 65, 85), width=3)

        # Center divider
        draw.line([(mid_x, 130), (mid_x, finish_y)], fill=(51, 65, 85), width=4)

        # Side labels & ball counts
        for si, sd in enumerate(sides):
            cx = (bounds[si][0] + bounds[si][1]) // 2
            draw.text((cx, 162), sd["name"], fill=sd["color"], font=font_side, anchor="mm")
            draw.text((cx, 205), f"BALLS: {sd['total_spawned']:,}", fill=(226, 232, 240), font=font_cnt, anchor="mm")

        # Finish line
        draw.rectangle([pad, finish_y, W - pad, finish_y + 42], fill=(22, 163, 74))
        draw.text((W // 2, finish_y + 21), "FINISH LINE", fill=(255, 255, 255), font=font_hp, anchor="mm")

        # Barriers
        for si, sd in enumerate(sides):
            x0, x1 = bounds[si]
            for b in sd["barriers"]:
                if b["hp"] <= 0:
                    continue
                ratio = b["hp"] / max(1, b["max_hp"])
                col = (255, 255, 255) if b["flash"] > 0 else b["color"]
                by0, by1 = b["y"], b["y"] + barrier_h
                draw.rounded_rectangle([x0 + 4, by0, x1 - 4, by1], radius=10, fill=(30, 41, 59), outline=col, width=3)
                fill_w = int((x1 - x0 - 14) * ratio)
                if fill_w > 4:
                    draw.rounded_rectangle([x0 + 7, by0 + 3, x0 + 7 + fill_w, by1 - 3], radius=7, fill=col)
                draw.text(((x0 + x1) // 2, (by0 + by1) // 2), f"{b['hp']:,}", fill=(255, 255, 255), font=font_hp, anchor="mm")

        # Balls
        for si, sd in enumerate(sides):
            col = sd["color"]
            for ball in sd["balls"]:
                x, y, r = ball["x"], ball["y"], ball["r"]
                draw.ellipse([x - r, y - r, x + r, y + r], fill=col, outline=(255, 255, 255), width=1)

        # Particles
        for p in particles:
            px, py, _, _, pcol, life = p
            pr = max(2, int(life * 0.22))
            draw.ellipse([px - pr, py - pr, px + pr, py + pr], fill=pcol)

        # Winner Banner
        if winner is not None:
            wsd = sides[winner]
            draw.rounded_rectangle([70, 520, W - 70, 720], radius=24, fill=(15, 23, 42), outline=wsd["color"], width=6)
            draw.text((W // 2, 590), f"{wsd['name']} WINS!", fill=wsd["color"], font=font_win, anchor="mm")
            draw.text((W // 2, 660), f"Total Balls: {wsd['total_spawned']:,}", fill=(241, 245, 249), font=font_sub, anchor="mm")

        ff_proc.stdin.write(img.tobytes())
        frame_idx += 1

        # Zero Dead Air: stop 2.0s after win
        if winner is not None and (t - win_time) >= 2.0:
            break

    ff_proc.stdin.close()
    ff_proc.wait()
    total_dur = frame_idx / FPS
    print(f"🎞️ Rendered {frame_idx} frames ({total_dur:.1f}s), synthesizing Marimba audio...", flush=True)

    synthesize_audio(audio_events, total_dur, tmp_wav)
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-i", str(tmp_vid), "-i", str(tmp_wav),
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart",
            str(out_mp4),
        ],
        check=True,
    )
    tmp_vid.unlink(missing_ok=True)
    tmp_wav.unlink(missing_ok=True)

    win_name = sides[winner]["name"] if winner is not None else "DRAW"
    caption = (
        f"{cfg['title']} — Who did you bet on? 👇\n\n"
        f"Winner: {win_name} 🏆\n"
        f"Comment the next math battle you want to see!\n\n"
        f"#mathbattle #satisfying #oddlysatisfying #physics #simulation #reels #math"
    )
    write_gh_env_multiline("BATTLE_MP4", str(out_mp4))
    write_gh_env_multiline("BATTLE_CAPTION", caption)
    print(f"✅ Done: {out_mp4} ({out_mp4.stat().st_size / 1048576:.1f} MB)", flush=True)


if __name__ == "__main__":
    main()
