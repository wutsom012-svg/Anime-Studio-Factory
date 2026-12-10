# Modular Rig Anatomy Rules (HUMAN / BEAST / HERO_PROP)

## Core Contract (Mandatory for ALL Rigs)
- Every rig MUST register itself to `window.RIG_REGISTRY[entityName] = factoryFn`.
- Calling `factoryFn(containerOrScene)` MUST return an object with:
  - `root`: DOM/SVG `<g>` element (for `SVG_CUTOUT_25D`) or `THREE.Group` (for `THREEJS_3D`)
  - `setState(stateName)`: supports `IDLE`, `TALKING`, `SHOCKED`, `CASTING`, `CRACKING`
  - `update(timeSec, isSpeaking)`: deterministic frame update (NO `Date.now()` or `Math.random()` inside render loop — use `Math.sin(timeSec * ...)` so HyperFrames renders 100% deterministically!)

## 1. HUMAN Anatomy Rules
- Hierarchical modular layers with explicit transform origins:
  - `root` (world X/Y, overall scale, subtle breathing `scaleY: 1.0 -> 1.018`)
  - `torso` (layered outfit/robe/armor with 2-tone cel shading, trim, and drop shadow)
  - `head` (neck pivot; slight nod/tilt when `isSpeaking`)
    - `eyes` (iris gradient + 2 specular highlights; deterministic blink every `3.4s` via `timeSec % 3.4 > 3.25`)
    - `mouth` (deterministic lip-sync oscillation when `isSpeaking === true`)
  - `armFront` & `armBack` (shoulder pivots for gestures / casting)
  - `cloakOrHairBack` (secondary motion sway driven by `Math.sin(timeSec * 3.2)`)

## 2. BEAST Anatomy Rules (STRICT: ZERO HUMAN PRESETS)
- NEVER apply human hair (`twin_drills`, `spiky_short`), human faces, or human clothes to beasts.
- Build species-accurate mythical/creature anatomy:
  - Horns, glowing eyes, scales/fur plates, mane/flames, wings or tail segments, claws/hooves.
  - Elemental aura particles orbiting `root` deterministically using `timeSec`.
  - States: `IDLE` (hover/breathe), `CASTING` (roar + aura flare), `SHOCKED` (recoil).

## 3. HERO_PROP Anatomy Rules (Designed for Extreme Close-Up / ECU)
- High-detail multi-part interactive object meant to fill 50–70% of a 9:16 frame:
  - Example (Beast Egg): outer shaded shell, glowing crack lines (`opacity` / `strokeDashoffset` driven by `CRACKING` state), inner core radiance, orbiting rune ring.
  - Example (Magic Ring / Artifact): metallic specular gradients, rotating rune bands, pulsing central gem.
