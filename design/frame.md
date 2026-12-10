# Frame.md — Anime-Studio-Factory Video Design System

## 1. Canvas & Safe Zones (Vertical 9:16)
- **Resolution:** `1080 x 1920` (30fps / 60fps deterministic)
- **Top HUD Zone:** `top: 6%` (Episode badge left, countdown timer right)
- **Hero Stage Zone:** `top: 16%` to `bottom: 24%` (Characters, 3D Props, Cut-out UI)
- **Subtitle Safe Zone:** `bottom: 13%` (Avoid TikTok/Reels right-side icons & bottom caption bar)

## 2. Color & Atmospheric Lighting Tokens
- **Base Background:** `#0B1015` (Deep Midnight) / `#141D18` (Dark Studio Olive)
- **Volumetric Light Cone:** `linear-gradient(160deg, rgba(250,204,21,0.28) 0%, rgba(56,189,248,0.0) 75%)` with `mix-blend-mode: screen`
- **Primary Accents:**
  - Alert / Climax: `#FF3B30`
  - Highlight Gold / Keyword Pill: `#FACC15` / `#D4E157`
  - Mana / Hologram Cyan: `#38BDF8`
- **Depth of Field (DOF):** Foreground framing props `filter: blur(5px)`, Background during UI focus `filter: brightness(0.35) blur(3px)`

## 3. Typography & Karaoke Subtitles
- **Font Family:** `'Kanit', 'Noto Sans Thai', sans-serif`
- **Main Subtitle:** `52px`, weight `800`, white `#FFFFFF`, thick dark stroke/shadow
- **Active Keyword Pill:** Background `#D4E157`, text `#0B1015`, padding `2px 14px`, border-radius `10px`

## 4. Anti-Boring 6-Shot Cinematography Rule
- Never hold a static frame longer than `3.5s` (always apply Ken Burns push-in `1.0 -> 1.12` or 3D camera orbit).
- Rotate between: `ECU Hero Prop`, `Over-The-Shoulder (OTS)`, `Top-Down 90°`, `POV Interaction`, `3D Orbit`, and `Split-Screen`.
