import math
import os
import random
import subprocess
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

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


def make_background(arena_top: int, finish_y: int, mid_x: int, pad: int) -> Image.Image:
    # Deep radial/vertical space gradient + subtle neon grid
    y = np.linspace(0, 1, H, dtype=np.float32)[:, None]
    x = np.linspace(-1, 1, W, dtype=np.float32)[None, :]
    r = np.clip(7 + 12 * (1 - y) + 6 * np.exp(-x * x * 2.5), 0, 255)
    g = np.clip(10 + 14 * (1 - y) + 8 * np.exp(-x * x * 2.5), 0, 255)
    b = np.clip(20 + 24 * (1 - y) + 14 * np.exp(-x * x * 2.5), 0, 255)
    rgb = np.stack([r, g, b], axis=-1).astype(np.uint8)
    bg = Image.fromarray(rgb, mode="RGB").convert("RGBA")

    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    # Subtle grid inside arena
    for gx in range(pad, W - pad, 40):
        d.line([(gx, arena_top), (gx, finish_y)], fill=(148, 163, 184, 16), width=1)
    for gy in range(arena_top, finish_y, 40):
        d.line([(pad, gy), (W - pad, gy)], fill=(148, 163, 184, 16), width=1)

    # Glass header backdrop
    d.rectangle([0, 0, W, arena_top], fill=(15, 23, 42, 165))
    d.line([(0, arena_top), (W, arena_top)], fill=(148, 163, 184, 90), width=2)
    # Center glowing divider
    d.line([(mid_x, 128), (mid_x, finish_y)], fill=(148, 163, 184, 110), width=3)
    d.line([(mid_x, 128), (mid_x, finish_y)], fill=(255, 255, 255, 65), width=1)
    return Image.alpha_composite(bg, ov)


def make_ball_sprite(color, radius: int) -> Image.Image:
    # Pre-rendered glowing glass ball sprite for fast & gorgeous 60fps compositing
    glow_pad = 14
    sz = (radius + glow_pad) * 2
    cx = cy = radius + glow_pad

    glow = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([cx - radius - 4, cy - radius - 4, cx + radius + 4, cy + radius + 4], fill=(*color, 130))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=5.5))

    core = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    cd = ImageDraw.Draw(core)
    # Translucent glass body
    cd.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], fill=(*color, 185), outline=(255, 255, 255, 230), width=2)
    # Specular glass highlight
    hr = max(2, radius // 3)
    cd.ellipse([cx - radius // 2, cy - radius // 2, cx - radius // 2 + hr, cy - radius // 2 + hr], fill=(255, 255, 255, 220))
    return Image.alpha_composite(glow, core)


def synthesize_audio(events, total_sec: float, out_wav: Path):
    sr = 44100
    n_samples = int(sr * (total_sec + 0.3))
    buf_l = np.zeros(n_samples, dtype=np.float32)
    buf_r = np.zeros(n_samples, dtype=np.float32)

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
            dur = 0.28
            m = min(int(sr * dur), n_samples - idx)
            tt = np.arange(m, dtype=np.float32) / sr
            freq_sweep = 175.0 * np.exp(-tt * 9.5) + 46.0
            phase = 2 * np.pi * np.cumsum(freq_sweep) / sr
            thump = np.sin(phase) * np.exp(-tt * 13.0) * 0.44
            shatter = (np.sin(2 * np.pi * 1318.5 * tt) + 0.6 * np.sin(2 * np.pi * 1760.0 * tt)) * np.exp(-tt * 24.0) * 0.12
            sig = thump + shatter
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
    print(f"✨ Generating Math Battle V2.0 (Glass Neon): {cfg['title']} ({key})", flush=True)

    font_title = load_font(48)
    font_hook = load_font(22)
    font_side = load_font(34)
    font_cnt = load_font(22)
    font_hp = load_font(26)
    font_win = load_font(54)
    font_sub = load_font(26)

    arena_top = 240
    finish_y = 1170
    mid_x = W // 2
    pad = 16
    bounds = [(pad, mid_x - 8), (mid_x + 8, W - pad)]

    base_bg = make_background(arena_top, finish_y, mid_x, pad)
    barrier_ys = [490, 625, 760, 895, 1030]
    barrier_h = 48
    tier_colors = [
        (56, 189, 248),
        (167, 139, 250),
        (244, 114, 182),
        (251, 146, 60),
        (248, 113, 113),
    ]

    sprite_cache = {}
    def get_sprite(color, r):
        k = (color, r)
        if k not in sprite_cache:
            sprite_cache[k] = make_ball_sprite(color, r)
        return sprite_cache[k]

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
    rings = []  # [x, y, radius, max_radius, color, alpha]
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
    sub_steps = 4
    sub_dt = dt / sub_steps
    gravity = 940.0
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

                room = max(0, 180 - len(sd["balls"]))
                spawn_n = min(qty, max(6, room))
                dmg = max(1, int(round(qty / max(1, spawn_n))))
                x0, x1 = bounds[si]
                cx = (x0 + x1) * 0.5
                for _ in range(spawn_n):
                    sd["balls"].append({
                        "x": cx + random.uniform(-65, 65),
                        "y": arena_top + random.uniform(14, 46),
                        "vx": random.uniform(-220, 220),
                        "vy": random.uniform(-40, 120),
                        "r": 9 if dmg == 1 else min(14, 9 + int(math.log2(dmg + 1))),
                        "dmg": dmg,
                        "trail": [],
                    })

        # Sub-stepped Anti-Tunneling Physics
        for _ in range(sub_steps):
            for si, sd in enumerate(sides):
                x0, x1 = bounds[si]
                # Topmost unbroken barrier strictly blocks all balls above it!
                top_b = next((b for b in sd["barriers"] if b["hp"] > 0), None)

                for ball in sd["balls"]:
                    ball["vy"] += gravity * sub_dt
                    ball["x"] += ball["vx"] * sub_dt
                    ball["y"] += ball["vy"] * sub_dt

                    r = ball["r"]
                    if ball["x"] - r < x0:
                        ball["x"] = x0 + r
                        ball["vx"] = abs(ball["vx"]) * 0.94
                    elif ball["x"] + r > x1:
                        ball["x"] = x1 - r
                        ball["vx"] = -abs(ball["vx"]) * 0.94

                    if ball["y"] - r < arena_top:
                        ball["y"] = arena_top + r
                        ball["vy"] = abs(ball["vy"]) * 0.85

                    # Strict Floor Block: IMPOSSIBLE to fall through unbroken barrier
                    if top_b is not None and top_b["hp"] > 0:
                        by0 = top_b["y"]
                        if ball["y"] + r >= by0:
                            ball["y"] = by0 - r
                            ball["vy"] = -max(300.0, abs(ball["vy"]) * 0.84)
                            ball["vx"] += random.uniform(-65, 65)
                            ball["vx"] = max(-360.0, min(360.0, ball["vx"]))

                            top_b["hp"] = max(0, top_b["hp"] - ball["dmg"])
                            top_b["flash"] = 3
                            audio_events.append((t, "hit", si, sd["wave"]))
                            if len(particles) < 150:
                                particles.append([ball["x"], by0, random.uniform(-150, 150), random.uniform(-200, -40), top_b["color"], 15])

                            if top_b["hp"] == 0:
                                audio_events.append((t, "break", si, 0))
                                rings.append([(x0 + x1) * 0.5, by0 + barrier_h * 0.5, 20.0, 210.0, top_b["color"], 210])
                                for _ in range(28):
                                    particles.append([
                                        random.uniform(x0 + 10, x1 - 10),
                                        by0 + barrier_h * 0.5,
                                        random.uniform(-280, 280),
                                        random.uniform(-260, 120),
                                        top_b["color"],
                                        28,
                                    ])
                                top_b = next((b for b in sd["barriers"] if b["hp"] > 0), None)
                    else:
                        # All barriers broken -> check Finish Line
                        if winner is None and ball["y"] + r >= finish_y:
                            winner = si
                            win_time = t
                            audio_events.append((t, "win", si, 0))
                            rings.append([ball["x"], finish_y, 20.0, 280.0, sd["color"], 230])
                            for _ in range(60):
                                particles.append([
                                    ball["x"], finish_y,
                                    random.uniform(-360, 360), random.uniform(-540, -140),
                                    sd["color"], 45,
                                ])

        # Update trails, barrier flashes, particles, rings
        for sd in sides:
            for b in sd["barriers"]:
                if b["flash"] > 0:
                    b["flash"] -= 1
            for ball in sd["balls"]:
                ball["trail"].append((ball["x"], ball["y"]))
                if len(ball["trail"]) > 5:
                    ball["trail"].pop(0)

        particles = [[p[0] + p[2] * dt, p[1] + p[3] * dt, p[2], p[3] + 480 * dt, p[4], p[5] - 1] for p in particles if p[5] > 1]
        rings = [[rg[0], rg[1], rg[2] + 12.0, rg[3], rg[4], max(0, rg[5] - 12)] for rg in rings if rg[5] > 12 and rg[2] < rg[3]]

        # Render Frame (RGBA Glass Compositing)
        frame = base_bg.copy()
        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        draw = ImageDraw.Draw(ov)

        # Header text
        draw.text((W // 2, 54), cfg["title"], fill=(255, 255, 255, 255), font=font_title, anchor="mm")
        draw.text((W // 2, 102), cfg["hook"], fill=(148, 163, 184, 230), font=font_hook, anchor="mm")
        for si, sd in enumerate(sides):
            cx = (bounds[si][0] + bounds[si][1]) // 2
            draw.text((cx, 160), sd["name"], fill=(*sd["color"], 255), font=font_side, anchor="mm")
            draw.text((cx, 204), f"BALLS: {sd['total_spawned']:,}", fill=(226, 232, 240, 230), font=font_cnt, anchor="mm")

        # Glass Finish Line
        draw.rounded_rectangle([pad, finish_y, W - pad, finish_y + 44], radius=12, fill=(34, 197, 94, 70), outline=(74, 222, 128, 220), width=3)
        draw.line([(pad + 12, finish_y + 3), (W - pad - 12, finish_y + 3)], fill=(255, 255, 255, 130), width=2)
        draw.text((W // 2, finish_y + 22), "FINISH LINE", fill=(255, 255, 255, 255), font=font_hp, anchor="mm")

        # Glass Barriers with HP Fill + Cracks
        for si, sd in enumerate(sides):
            x0, x1 = bounds[si]
            for b in sd["barriers"]:
                if b["hp"] <= 0:
                    continue
                ratio = b["hp"] / max(1, b["max_hp"])
                col = b["color"]
                by0, by1 = b["y"], b["y"] + barrier_h
                bx0, bx1 = x0 + 5, x1 - 5

                # Outer glass shell
                fill_alpha = 115 if b["flash"] > 0 else 42
                border_col = (255, 255, 255, 245) if b["flash"] > 0 else (*col, 225)
                draw.rounded_rectangle([bx0, by0, bx1, by1], radius=12, fill=(*col, fill_alpha), outline=border_col, width=3)

                # Inner translucent HP bar
                fill_w = int((bx1 - bx0 - 8) * ratio)
                if fill_w > 6:
                    draw.rounded_rectangle([bx0 + 4, by0 + 4, bx0 + 4 + fill_w, by1 - 4], radius=9, fill=(*col, 135))

                # Top glass reflection line
                draw.line([(bx0 + 12, by0 + 3), (bx1 - 12, by0 + 3)], fill=(255, 255, 255, 145), width=2)

                # Crack lines when damaged
                mx = (bx0 + bx1) // 2
                if ratio < 0.65:
                    draw.line([(mx - 60, by0 + 4), (mx - 45, by0 + 22), (mx - 58, by1 - 6)], fill=(255, 255, 255, 150), width=2)
                if ratio < 0.35:
                    draw.line([(mx + 55, by0 + 4), (mx + 38, by0 + 24), (mx + 50, by1 - 5)], fill=(255, 255, 255, 185), width=2)

                draw.text((mx, (by0 + by1) // 2), f"{b['hp']:,}", fill=(255, 255, 255, 255), font=font_hp, anchor="mm")

        # Motion trails
        for sd in sides:
            col = sd["color"]
            for ball in sd["balls"]:
                tr = ball["trail"]
                n_tr = len(tr)
                for ti, (tx, ty) in enumerate(tr[:-1]):
                    frac = (ti + 1) / max(1, n_tr)
                    tr_r = max(2, int(ball["r"] * frac * 0.75))
                    draw.ellipse([tx - tr_r, ty - tr_r, tx + tr_r, ty + tr_r], fill=(*col, int(95 * frac)))

        # Shockwave rings & particles
        for rg in rings:
            rx, ry, rr, _, rcol, ralpha = rg
            draw.ellipse([rx - rr, ry - rr, rx + rr, ry + rr], outline=(*rcol, int(ralpha)), width=4)
        for p in particles:
            px, py, _, _, pcol, life = p
            pr = max(2, int(life * 0.24))
            draw.ellipse([px - pr, py - pr, px + pr, py + pr], fill=(*pcol, min(255, life * 10)))

        frame = Image.alpha_composite(frame, ov)

        # Paste glowing glass ball sprites
        for sd in sides:
            col = sd["color"]
            for ball in sd["balls"]:
                sp = get_sprite(col, ball["r"])
                half = sp.width // 2
                frame.alpha_composite(sp, (int(ball["x"]) - half, int(ball["y"]) - half))

        # Glass Winner Banner
        if winner is not None:
            wsd = sides[winner]
            win_ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            wd = ImageDraw.Draw(win_ov)
            wd.rounded_rectangle([68, 515, W - 68, 725], radius=26, fill=(15, 23, 42, 215), outline=(*wsd["color"], 240), width=5)
            wd.line([(96, 520), (W - 96, 520)], fill=(255, 255, 255, 140), width=2)
            wd.text((W // 2, 588), f"{wsd['name']} WINS!", fill=(*wsd["color"], 255), font=font_win, anchor="mm")
            wd.text((W // 2, 662), f"Total Balls: {wsd['total_spawned']:,}", fill=(241, 245, 249, 240), font=font_sub, anchor="mm")
            frame = Image.alpha_composite(frame, win_ov)

        ff_proc.stdin.write(frame.convert("RGB").tobytes())
        frame_idx += 1

        if winner is not None and (t - win_time) >= 2.0:
            break

    ff_proc.stdin.close()
    ff_proc.wait()
    total_dur = frame_idx / FPS
    print(f"🎞️ Rendered {frame_idx} frames ({total_dur:.1f}s), synthesizing audio...", flush=True)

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
    print(f"✅ Done V2.0: {out_mp4} ({out_mp4.stat().st_size / 1048576:.1f} MB)", flush=True)


if __name__ == "__main__":
    main()
