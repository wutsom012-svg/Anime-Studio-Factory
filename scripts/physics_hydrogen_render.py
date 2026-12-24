
# === V7.0 Paid-First Gemini Key Injector ===
def _v7_apply_paid_first_keys():
    import os
    paid = (os.environ.get("DHARMA_LLM_KEY") or "").strip()
    prio = str(os.environ.get("KEY_PRIORITY", "FREE_ONLY")).strip().upper()
    allow_paid = (prio == "PAID_FIRST") or (str(os.environ.get("ALLOW_PAID_KEY", "false")).strip().lower() in ("1", "true", "yes"))
    existing = [k.strip() for k in (os.environ.get("GEMINI_API_KEYS") or "").replace("\n", ",").split(",") if k.strip() and k.strip() != paid]
    if allow_paid and paid:
        ordered = ([paid] + existing) if prio == "PAID_FIRST" else (existing + [paid])
        os.environ["GEMINI_API_KEYS"] = ",".join(ordered)
        print(f"💳 [Paid Opt-In] ใช้โหมด {prio} (ฟรี {len(existing)} + Paid ...{paid[-4:]})", flush=True)
    else:
        os.environ["GEMINI_API_KEYS"] = ",".join(existing)
        if os.environ.get("GEMINI_API_KEY", "").strip() == paid and paid:
            os.environ["GEMINI_API_KEY"] = existing[0] if existing else ""
        print(f"🆓 [V8.6 STRICT FREE-ONLY] ใช้เฉพาะคีย์ฟรี {len(existing)} คีย์ (ล็อกบล็อกคีย์ Paid 100% — 0 บาท!)", flush=True)

_v7_apply_paid_first_keys()
# ===========================================

import base64
import json
import math
import os
import random
import re
import shutil
import struct
import subprocess
import time
import wave
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

RAW_KEYS = os.getenv("GEMINI_API_KEYS", "").strip()
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-4-hydrogen").strip()
PHYSICS_PROMPT = str(os.getenv("PHYSICS_PROMPT", "") or "").strip()
GAME_STYLE = str(os.getenv("GAME_STYLE", "RANDOM_VIRAL") or "RANDOM_VIRAL").strip()
DURATION_SEC = max(15, min(60, int(str(os.getenv("DURATION_SEC", "30") or "30").strip())))
ASPECT_RATIO = str(os.getenv("ASPECT_RATIO", "9:16") or "9:16").strip()

FPS = 30
SR = 24000
W, H = (1280, 720) if "16:9" in ASPECT_RATIO else (720, 1280)

RANDOM_IDEAS = [
    "ลูกบอลนีออนเด้งอยู่ในวงแหวนหมุน 8 ชั้น ทุกครั้งที่ชนขอบลูกบอลจะเร็วขึ้นและเปลี่ยนสี เมื่อออกทางช่องเปิดวงแหวนจะระเบิดเป็นประกายไฟจนครบทุกชั้น",
    "ศึก 2 ลูกบอลนักสู้สีฟ้า vs สีชมพู ชนกันในสนามวงกลม มีแถบเลือด HP ด้านบน ชนกันแล้วเกิดประกายไฟและตัวเลขดาเมจ เด้งเร็วขึ้นเรื่อยๆ จนมีฝ่ายชนะน็อก",
    "ด่านลูกบอลตกผ่านหมุดปาจิงโกะและประตูคูณ x2 ที่เลื่อนไปมา ลูกบอลแตกตัวเพิ่มจำนวนจาก 1 ลูกเป็นกว่า 100 ลูกพร้อมตัวนับสดๆ",
    "จำลองพับกระดาษ 51 ครั้งจาก 0.1 มิลลิเมตร ทะลุความสูงตึกเอ็มไพร์สเตต ยอดเขาเอเวอเรสต์ ดวงจันทร์ ไปจนถึงดาวอังคาร พร้อมฉากหลังที่ค่อยๆ เปลี่ยนเป็นอวกาศ",
    "ลูกบอล 3 สีแข่งกันตกและเด้งผ่านอุปสรรคใบพัดหมุนลงสู่เส้นชัยด้านล่าง พร้อมแถบอันดับและเส้นทางแสงหางยาว",
    "ลูกบอลยักษ์เด้งในวงกลม ทุกครั้งที่เด้งจะขยายขนาดใหญ่ขึ้นทีละนิดและไล่โน้ตดนตรีสูงขึ้นเรื่อยๆ จนใหญ่เต็มวงกลมแล้วระเบิด",
    "ศึกคณิตศาสตร์ลูกบอล: ลูกบอลเด้งเข้าประตู +10, x2, -5 สะสมพลังให้แตะ 1,000 เพื่อทำลายกำแพงบอสที่ขวางด้านล่าง",
    "ลูกตุ้มฟิสิกส์นีออน 15 เส้นความยาวต่างกันแกว่งสร้างลวดลายคลื่นสะกดจิต (Pendulum Wave) ทุกครั้งที่แตะจุดสูงสุดจะเปล่งแสงและเสียงโน้ตดนตรี",
]

FALLBACK_JS = r"""
let _rngState = 1;
function _rand() {
  _rngState = (_rngState * 1664525 + 1013904223) >>> 0;
  return _rngState / 4294967296;
}
let _W, _H, _cx, _cy, _rings, _ball, _trail, _parts, _shake, _broken, _noteIdx, _hook;
const _NOTES = [261.63, 293.66, 329.63, 392.0, 440.0, 523.25, 587.33, 659.25, 783.99, 880.0];

window.initGame = function(W, H, SEED, DURATION, HOOK_TITLE) {
  _W = W; _H = H; _cx = W / 2; _cy = H * 0.55;
  _rngState = (SEED >>> 0) || 12345;
  _hook = HOOK_TITLE || "ลูกบอลจะหนีครบ 8 วงทันไหม?!";
  const maxR = Math.min(W, H) * 0.42;
  const cols = ["#00f5ff", "#52b7ff", "#9b7dff", "#e056fd", "#ff4d94", "#ff884d", "#ffd32a", "#0be881"];
  _rings = [];
  for (let i = 0; i < 8; i++) {
    _rings.push({
      r: maxR * (0.32 + 0.68 * (i / 7)),
      ang: _rand() * Math.PI * 2,
      spd: (0.9 + i * 0.14) * (i % 2 === 0 ? 1 : -1),
      gap: 0.46 + i * 0.015,
      col: cols[i % cols.length],
      alive: true,
      flash: 0
    });
  }
  _ball = { x: _cx + 15, y: _cy - 25, vx: 230, vy: -140, r: 15 };
  _trail = []; _parts = []; _shake = 0; _broken = 0; _noteIdx = 0;
};

window.stepAndDraw = function(ctx, t, dt, frameIdx, sfx) {
  const sub = 4, sdt = dt / sub;
  for (let s = 0; s < sub; s++) {
    for (const rg of _rings) {
      if (rg.alive) {
        rg.ang = (rg.ang + rg.spd * sdt) % (Math.PI * 2);
        rg.flash = Math.max(0, rg.flash - 4 * sdt);
      }
    }
    _ball.vy += 760 * sdt;
    _ball.x += _ball.vx * sdt;
    _ball.y += _ball.vy * sdt;
    const act = _rings.find(r => r.alive);
    if (act) {
      const dx = _ball.x - _cx, dy = _ball.y - _cy;
      const dist = Math.hypot(dx, dy) + 1e-6;
      if (dist + _ball.r >= act.r) {
        const ang = (Math.atan2(dy, dx) + Math.PI * 2) % (Math.PI * 2);
        let diff = (ang - act.ang + Math.PI) % (Math.PI * 2);
        if (diff < 0) diff += Math.PI * 2;
        diff -= Math.PI;
        if (Math.abs(diff) <= act.gap * 0.55) {
          act.alive = false; _broken++; _shake = 10;
          sfx.shatter(0.35); sfx.bass(0.28);
          for (let k = 0; k < 28; k++) {
            const pa = (k / 28) * Math.PI * 2;
            const ps = 100 + _rand() * 240;
            _parts.push({ x: _cx + Math.cos(pa) * act.r, y: _cy + Math.sin(pa) * act.r, vx: Math.cos(pa) * ps, vy: Math.sin(pa) * ps, col: act.col, life: 1 });
          }
        } else {
          const nx = dx / dist, ny = dy / dist;
          _ball.x = _cx + nx * (act.r - _ball.r - 0.5);
          _ball.y = _cy + ny * (act.r - _ball.r - 0.5);
          const vn = _ball.vx * nx + _ball.vy * ny;
          if (vn > 0) {
            _ball.vx -= 2.02 * vn * nx; _ball.vy -= 2.02 * vn * ny;
            const sp = Math.hypot(_ball.vx, _ball.vy);
            if (sp > 820) { _ball.vx *= 820 / sp; _ball.vy *= 820 / sp; }
            act.flash = 1; _shake = Math.max(_shake, 3);
            sfx.note(_NOTES[_noteIdx % _NOTES.length], 0.22, 0.24);
            _noteIdx++;
          }
        }
      }
    } else {
      if (_ball.x < 30 || _ball.x > _W - 30) _ball.vx *= -0.95;
      if (_ball.y < _H * 0.2 || _ball.y > _H - 30) _ball.vy *= -0.95;
      _ball.x = Math.max(30, Math.min(_W - 30, _ball.x));
      _ball.y = Math.max(_H * 0.2, Math.min(_H - 30, _ball.y));
    }
  }
  _trail.push({ x: _ball.x, y: _ball.y });
  if (_trail.length > 20) _trail.shift();
  for (const p of _parts) { p.x += p.vx * dt; p.y += p.vy * dt; p.vy += 260 * dt; p.life -= 1.6 * dt; }
  _parts = _parts.filter(p => p.life > 0);
  _shake *= 0.85;

  ctx.save();
  const bg = ctx.createRadialGradient(_cx, _cy, 40, _cx, _cy, Math.max(_W, _H) * 0.7);
  bg.addColorStop(0, "#151a36"); bg.addColorStop(1, "#070913");
  ctx.fillStyle = bg; ctx.fillRect(0, 0, _W, _H);

  const ox = _shake > 0.4 ? (_rand() - 0.5) * 2 * _shake : 0;
  const oy = _shake > 0.4 ? (_rand() - 0.5) * 2 * _shake : 0;
  ctx.translate(ox, oy);

  for (const rg of _rings) {
    if (!rg.alive) continue;
    ctx.beginPath();
    ctx.arc(_cx, _cy, rg.r, rg.ang + rg.gap * 0.5, rg.ang - rg.gap * 0.5 + Math.PI * 2);
    ctx.strokeStyle = rg.flash > 0.2 ? "#ffffff" : rg.col;
    ctx.lineWidth = 8;
    ctx.lineCap = "round";
    ctx.shadowColor = rg.col; ctx.shadowBlur = 18;
    ctx.stroke();
  }
  ctx.shadowBlur = 0;

  for (let i = 0; i < _trail.length; i++) {
    const f = (i + 1) / _trail.length;
    ctx.beginPath();
    ctx.arc(_trail[i].x, _trail[i].y, _ball.r * f * 0.85, 0, Math.PI * 2);
    ctx.fillStyle = `rgba(255, 240, 140, ${f * 0.45})`;
    ctx.fill();
  }
  ctx.beginPath();
  ctx.arc(_ball.x, _ball.y, _ball.r, 0, Math.PI * 2);
  ctx.fillStyle = "#ffffff";
  ctx.shadowColor = "#00f5ff"; ctx.shadowBlur = 22;
  ctx.fill();
  ctx.shadowBlur = 0;

  for (const p of _parts) {
    ctx.globalAlpha = Math.max(0, p.life);
    ctx.beginPath();
    ctx.arc(p.x, p.y, 5 * p.life, 0, Math.PI * 2);
    ctx.fillStyle = p.col;
    ctx.fill();
  }
  ctx.globalAlpha = 1;
  ctx.restore();

  ctx.textAlign = "center";
  ctx.font = "bold 38px Waree, Loma, sans-serif";
  ctx.lineWidth = 6; ctx.strokeStyle = "#000000"; ctx.fillStyle = "#fff59d";
  ctx.strokeText(_hook, _W / 2, _H * 0.09);
  ctx.fillText(_hook, _W / 2, _H * 0.09);

  ctx.font = "bold 28px Waree, Loma, sans-serif";
  ctx.fillStyle = "#80ecff";
  ctx.strokeText(`ทะลุแล้ว ${_broken} / 8 วง`, _W / 2, _H * 0.145);
  ctx.fillText(`ทะลุแล้ว ${_broken} / 8 วง`, _W / 2, _H * 0.145);
};
"""

HTML_SHELL = r"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
html, body { margin: 0; padding: 0; background: #070913; overflow: hidden; }
canvas { display: block; }
</style>
</head>
<body>
<canvas id="c" width="__W__" height="__H__"></canvas>
<script>
window.__SFX_EVENTS__ = [];
window.__LAST_ERR__ = "";
const _canvas = document.getElementById("c");
const _ctx = _canvas.getContext("2d");

function _makeSfx(tNow) {
  return {
    note: function(freq, dur, gain) {
      window.__SFX_EVENTS__.push({ t: tNow, type: "note", freq: Number(freq) || 440, dur: Number(dur) || 0.2, gain: Number(gain) || 0.24 });
    },
    bass: function(gain) {
      window.__SFX_EVENTS__.push({ t: tNow, type: "bass", freq: 90, dur: 0.3, gain: Number(gain) || 0.32 });
    },
    shatter: function(gain) {
      window.__SFX_EVENTS__.push({ t: tNow, type: "shatter", freq: 880, dur: 0.42, gain: Number(gain) || 0.32 });
    },
    tick: function(gain) {
      window.__SFX_EVENTS__.push({ t: tNow, type: "note", freq: 740, dur: 0.08, gain: Number(gain) || 0.16 });
    }
  };
}

__GAME_JS__

window.__BOOT__ = function(seed, dur, hookTitle) {
  window.__SFX_EVENTS__ = [];
  window.__LAST_ERR__ = "";
  try {
    if (typeof window.initGame !== "function" || typeof window.stepAndDraw !== "function") {
      throw new Error("Missing window.initGame or window.stepAndDraw");
    }
    window.initGame(__W__, __H__, seed, dur, hookTitle);
    return { ok: true };
  } catch (e) {
    window.__LAST_ERR__ = String(e && e.stack ? e.stack : e);
    return { ok: false, err: window.__LAST_ERR__ };
  }
};

window.__FRAME__ = function(tNow, dt, frameIdx) {
  try {
    window.stepAndDraw(_ctx, tNow, dt, frameIdx, _makeSfx(tNow));
    return _canvas.toDataURL("image/jpeg", 0.92);
  } catch (e) {
    window.__LAST_ERR__ = String(e && e.stack ? e.stack : e);
    return "ERR:" + window.__LAST_ERR__;
  }
};
</script>
</body>
</html>
"""


def clean_json_text(raw: str) -> str:
    txt = str(raw or "").strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:json)?\s*", "", txt, flags=re.IGNORECASE)
        txt = re.sub(r"\s*```$", "", txt)
    return txt.strip()


def call_hydrogen_json(prompt_text: str, keys: list[str]):
    models_to_try = list(dict.fromkeys(["gemini-2.5-flash", "gemini-flash-latest", MODEL_NAME]))
    gen_host = ".".join(["generativelanguage", "googleapis", "com"])
    api_base = "https" + "://" + gen_host + "/v1beta/models"

    for mdl in models_to_try:
        overload_hits = 0
        for idx, key in enumerate(keys, start=1):
            print(f"🚀 Calling {mdl} (key #{idx}/{len(keys)}) for Physics Game code...", flush=True)
            url = f"{api_base}/{mdl}:generateContent?key={key}"
            payload = {
                "contents": [{"parts": [{"text": prompt_text}]}],
                "generationConfig": {
                    "temperature": 0.85,
                    "responseMimeType": "application/json",
                },
            }
            try:
                r = requests.post(url, json=payload, timeout=120)
                if r.status_code == 200:
                    _pts = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
                    raw = "\n".join(
                        p.get("text", "") for p in _pts if isinstance(p, dict) and p.get("thought") is not True and p.get("text")
                    ).strip()
                    obj = json.loads(clean_json_text(raw))
                    if isinstance(obj, dict) and obj.get("js_code"):
                        print(f"✅ Hydrogen generated physics game via {mdl} (key #{idx}): {obj.get('game_title', '-')}", flush=True)
                        return obj
                elif r.status_code in (500, 502, 503, 504):
                    overload_hits += 1
                    print(f"⚠️ {mdl} key #{idx} server busy (HTTP {r.status_code})", flush=True)
                    if overload_hits >= 2:
                        print(f"⚡ {mdl} กำลังคนใช้เยอะ -> ข้ามไปโมเดลถัดไปทันที!", flush=True)
                        break
                    time.sleep(3)
                else:
                    print(f"⚠️ {mdl} key #{idx} failed (HTTP {r.status_code}): {r.text[:140]}", flush=True)
            except requests.exceptions.Timeout:
                print(f"⏱️ {mdl} key #{idx} timed out -> ข้ามไปโมเดลถัดไป", flush=True)
                break
            except Exception as ex:
                safe_err = re.sub(r"key=[A-Za-z0-9._-]+", "key=***", str(ex))
                print(f"⚠️ {mdl} key #{idx} exception: {safe_err}", flush=True)
    return None


def build_generation_prompt(user_prompt: str, style_label: str) -> str:
    if user_prompt:
        concept = f"ไอเดียที่ผู้ใช้สั่งโดยตรง: {user_prompt}"
    else:
        up = style_label.upper()
        if "BOUNCING_RING" in up:
            concept = "แนวลูกบอลเด้งในวงแหวนหมุนเปิดช่อง แตกกระจายทีละชั้นพร้อมแสงนีออน"
        elif "BATTLE_ARENA" in up:
            concept = "แนวศึก 2-3 ลูกบอลชนกันในสนามวงกลม มี HP/ดาเมจ/ประกายไฟ จนหาผู้ชนะ"
        elif "MULTIPLY_DROP" in up:
            concept = "แนวลูกบอลตกผ่านด่านพินและประตูคูณ x2 เพิ่มจำนวนทวีคูณจนเต็มจอ"
        elif "SCALE_SIMULATION" in up:
            concept = "แนวจำลองสเกลสุดว้าว เช่น พับกระดาษไปอวกาศ หรือเปรียบเทียบขนาดจักรวาล"
        else:
            concept = "สุ่มสร้างเกมจำลองฟิสิกส์ไวรัลแนว Satisfying แบบใหม่ที่ไม่ซ้ำจำเจ เช่น: " + random.choice(RANDOM_IDEAS)

    return f"""# ROLE: Viral TikTok/Shorts Physics Simulation & HTML5 2D Canvas Game Engineer
ภารกิจ: ออกแบบและเขียนโค้ด JavaScript สำหรับเกมจำลองฟิสิกส์แนว Satisfying ความยาว {DURATION_SEC} วินาที ขนาดหน้าจอ {W}x{H} ({ASPECT_RATIO}) ที่ดูสวยสะกดตาเหมือนคลิปไวรัลใน TikTok/Reels

## โจทย์เกมฟิสิกส์รอบนี้:
{concept}

## กฎทางเทคนิค (STRICT REQUIREMENTS):
1. เขียนเฉพาะ JavaScript บริสุทธิ์ในฟิลด์ "js_code" โดยประกาศ 2 ฟังก์ชันบน window:
   - window.initGame = function(W, H, SEED, DURATION, HOOK_TITLE) {{ ... }}
   - window.stepAndDraw = function(ctx, t, dt, frameIdx, sfx) {{ ... }}
2. ห้ามใช้ requestAnimationFrame, setInterval, setTimeout, AudioContext, fetch, Image ภายนอก หรือ library ภายนอกใดๆ ฟิสิกส์ทุกอย่างต้องคำนวณแบบ Deterministic จาก dt (1/30 วินาที) ภายใน stepAndDraw เท่านั้น
3. ใช้ตัวสุ่มจาก SEED (เขียน LCG PRNG สั้นๆ ในโค้ด) เพื่อให้รันนิ่งไม่เพี้ยน และใช้ sub-stepping 4 รอบใน stepAndDraw เพื่อให้ลูกบอลไม่ทะลุกำแพง
4. เสียงประกอบ (sfx): เรียกเมธอดที่ระบบส่งให้ตรงจังหวะเหตุการณ์จริง:
   - sfx.note(freq, dur, gain) — โน้ตดนตรีสเกล Pentatonic (เช่น 261.6, 293.7, 329.6, 392, 440, 523.3, 587.3, 659.3, 784, 880) ทุกครั้งที่เด้ง/ชน
   - sfx.bass(gain) — ซับเบสกระแทกตอนชนแรงหรือจุดพีค
   - sfx.shatter(gain) — เสียงแตก/ปลดล็อกด่าน/คูณจำนวน
   - sfx.tick(gain) — เสียงติ๊กเบาๆ (จำกัดไม่เกิน 2 เสียงต่อเฟรมเพื่อไม่ให้เสียงแตก)
5. งานภาพระดับสตูดิโอนีออน (Visual Polish):
   - พื้นหลังเข้มไล่เฉด (createRadialGradient) + เอฟเฟกต์เรืองแสง (ctx.shadowBlur, ctx.shadowColor) + หางแสงเคลื่อนที่ (motion trail) + อนุภาคประกายไฟ (particles) + สั่นจอเบาๆ (screen shake)
   - วาดหัวข้อฮุกภาษาไทยด้านบนจอด้วยฟอนต์ "bold 36px Waree, Loma, sans-serif" (สีเหลืองอ่อน/ขาว ขอบดำหนา 6px จัดกลางจอ ไม่ออกนอกขอบซ้ายขวา) พร้อมตัวนับคะแนน/จำนวน/HP สดๆ
   - ออกแบบจังหวะให้มีจุดพีคและบทสรุปชัดเจนก่อนจบเวลา {DURATION_SEC} วินาที

ตอบกลับเป็น JSON ตามโครงสร้างนี้เท่านั้น:
{{
  "game_title": "ชื่อเกมภาษาไทยสั้นๆ",
  "hook_title": "ข้อความฮุกหัวคลิปภาษาไทยสั้นกระชับ (ไม่เกิน 28 ตัวอักษร เพื่อไม่ให้ล้นจอ)",
  "caption": "แคปชันภาษาไทยชวนคอมเมนต์ + แฮชแท็ก #ฟิสิกส์ #เกมฟิสิกส์ #simulation #satisfying",
  "js_code": "// Pure JavaScript defining window.initGame and window.stepAndDraw"
}}"""


def synthesize_audio_from_events(events: list, dur_sec: float, out_wav: Path):
    n = int((dur_sec + 1.0) * SR)
    buf = [0.0] * n
    two_pi = 2.0 * math.pi
    rng = random.Random(298)

    if len(events) > 350:
        step = len(events) / 350.0
        events = [events[int(i * step)] for i in range(350)]

    for ev in events:
        t0 = max(0.0, min(dur_sec, float(ev.get("t", 0.0))))
        etype = str(ev.get("type", "note"))
        gain = max(0.04, min(0.45, float(ev.get("gain", 0.24))))
        s0 = int(t0 * SR)

        if etype == "bass":
            cnt = int(0.32 * SR)
            phase = 0.0
            for i in range(cnt):
                idx = s0 + i
                if idx >= n:
                    break
                t = i / SR
                freq = 120.0 * math.exp(-t * 8.0) + 42.0
                phase += two_pi * freq / SR
                buf[idx] += math.sin(phase) * math.exp(-t * 8.5) * gain
        elif etype == "shatter":
            cnt = int(0.42 * SR)
            for i in range(cnt):
                idx = s0 + i
                if idx >= n:
                    break
                t = i / SR
                dec = math.exp(-t * 9.0)
                chime = 0.5 * math.sin(two_pi * 880.0 * t) + 0.35 * math.sin(two_pi * 1318.5 * t)
                noise = rng.uniform(-0.32, 0.32) * math.exp(-t * 18.0)
                buf[idx] += (chime + noise) * dec * gain
        else:
            freq = max(120.0, min(2200.0, float(ev.get("freq", 440.0))))
            dur = max(0.06, min(0.45, float(ev.get("dur", 0.22))))
            cnt = int(dur * SR)
            for i in range(cnt):
                idx = s0 + i
                if idx >= n:
                    break
                t = i / SR
                att = min(1.0, t / 0.008)
                dec = math.exp(-t * 10.5)
                v = (0.72 * math.sin(two_pi * freq * t) + 0.28 * math.sin(two_pi * freq * 2.0 * t)) * att * dec * gain
                buf[idx] += v

    pcm = bytearray(n * 2)
    for i, v in enumerate(buf):
        clamped = max(-0.95, min(0.95, math.tanh(v)))
        struct.pack_into("<h", pcm, i * 2, int(clamped * 30000))

    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(bytes(pcm))


def write_gh_env_multiline(k: str, v: str):
    gh_env = os.getenv("GITHUB_ENV")
    if gh_env:
        with open(gh_env, "a", encoding="utf-8") as f:
            f.write(f"{k}<<__GH_EOF__\n{v}\n__GH_EOF__\n")


def test_and_render(js_code: str, hook_title: str, seed_val: int, tmp_dir: Path, raw_mp4: Path):
    html_text = (
        HTML_SHELL
        .replace("__W__", str(W))
        .replace("__H__", str(H))
        .replace("__GAME_JS__", js_code)
    )
    html_file = tmp_dir / "game.html"
    html_file.write_text(html_text, encoding="utf-8")

    total_frames = DURATION_SEC * FPS
    dt = 1.0 / FPS

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
        page = browser.new_page(viewport={"width": W, "height": H})
        page.goto(html_file.resolve().as_uri(), wait_until="load")

        boot = page.evaluate("([s, d, h]) => window.__BOOT__(s, d, h)", [seed_val, DURATION_SEC, hook_title])
        if not boot.get("ok"):
            err = boot.get("err", "initGame failed")
            browser.close()
            return False, f"Boot error: {err}", []

        max_jpeg_size = 0
        for tf in range(12):
            res = page.evaluate("([t, dt, idx]) => window.__FRAME__(t, dt, idx)", [tf * dt, dt, tf])
            if not isinstance(res, str) or res.startswith("ERR:") or not res.startswith("data:image/jpeg;base64,"):
                browser.close()
                return False, f"Frame {tf} error: {str(res)[:240]}", []
            b64_part = res.split(",", 1)[1]
            max_jpeg_size = max(max_jpeg_size, len(b64_part))

        if max_jpeg_size < 4000:
            browser.close()
            return False, "Canvas appears blank (JPEG output too small)", []

        page.evaluate("([s, d, h]) => window.__BOOT__(s, d, h)", [seed_val, DURATION_SEC, hook_title])
        ff_cmd = [
            "ffmpeg", "-y", "-v", "error",
            "-f", "image2pipe", "-vcodec", "mjpeg", "-r", str(FPS),
            "-i", "-",
            "-c:v", "libx264", "-preset", "fast", "-crf", "19",
            "-pix_fmt", "yuv420p",
            str(raw_mp4),
        ]
        proc = subprocess.Popen(ff_cmd, stdin=subprocess.PIPE)
        try:
            for fr in range(total_frames):
                res = page.evaluate("([t, dt, idx]) => window.__FRAME__(t, dt, idx)", [fr * dt, dt, fr])
                if not isinstance(res, str) or not res.startswith("data:image/jpeg;base64,"):
                    proc.stdin.close()
                    proc.wait()
                    browser.close()
                    return False, f"Runtime error at frame {fr}: {str(res)[:240]}", []
                proc.stdin.write(base64.b64decode(res.split(",", 1)[1]))
                if (fr + 1) % 150 == 0 or (fr + 1) == total_frames:
                    print(f"🎞️ Rendered {fr + 1}/{total_frames} frames...", flush=True)
        finally:
            if proc.stdin and not proc.stdin.closed:
                proc.stdin.close()
            rc = proc.wait()

        events = page.evaluate("() => window.__SFX_EVENTS__ || []")
        browser.close()
        if rc != 0 or not raw_mp4.exists():
            return False, f"FFmpeg encode error (rc={rc})", []
        return True, "", events


def main():
    keys = [k.strip() for k in RAW_KEYS.split(",") if k.strip()]
    seed_val = int(time.time()) % 100000

    tmp_dir = Path("_phys_tmp")
    tmp_dir.mkdir(exist_ok=True)
    raw_mp4 = tmp_dir / "video_only.mp4"
    wav_file = tmp_dir / "audio.wav"

    game_title = "เกมฟิสิกส์นีออน"
    hook_title = "ลูกบอลจะหนีครบ 8 วงทันไหม?!"
    caption = "🧪 เกมจำลองฟิสิกส์สุดเพลิน!\n#ฟิสิกส์ #เกมฟิสิกส์ #simulation #satisfying"
    js_code = FALLBACK_JS

    if keys:
        base_prompt = build_generation_prompt(PHYSICS_PROMPT, GAME_STYLE)
        gen = call_hydrogen_json(base_prompt, keys)
        if gen and gen.get("js_code"):
            game_title = str(gen.get("game_title") or game_title).strip()
            hook_title = str(gen.get("hook_title") or hook_title).strip()[:36]
            caption = str(gen.get("caption") or caption).strip()
            js_code = str(gen["js_code"]).strip()

    ok, err, events = test_and_render(js_code, hook_title, seed_val, tmp_dir, raw_mp4)
    if not ok and keys and js_code != FALLBACK_JS:
        print(f"⚠️ โค้ดรอบแรกติด Error: {err} -> ส่งให้ Hydrogen ซ่อมอัตโนมัติ 1 รอบ...", flush=True)
        repair_prompt = (
            f"โค้ด JavaScript เกมฟิสิกส์ด้านล่างรันแล้วเกิด Error นี้:\n{err}\n\n"
            f"ช่วยแก้บั๊กให้รันบน HTML5 2D Canvas ขนาด {W}x{H} ได้สมบูรณ์ 100% "
            f"โดยยังประกาศ window.initGame(W, H, SEED, DURATION, HOOK_TITLE) และ window.stepAndDraw(ctx, t, dt, frameIdx, sfx)\n\n"
            f"โค้ดเดิม:\n{js_code}\n\n"
            'ตอบกลับเป็น JSON ที่มีฟิลด์ "game_title", "hook_title", "caption", "js_code" เท่านั้น'
        )
        fixed = call_hydrogen_json(repair_prompt, keys)
        if fixed and fixed.get("js_code"):
            js_code = str(fixed["js_code"]).strip()
            ok, err, events = test_and_render(js_code, hook_title, seed_val, tmp_dir, raw_mp4)

    if not ok:
        print(f"⚠️ สลับไปใช้ Neon Physics Fallback เพื่อให้คลิปส่งออกสำเร็จ (สาเหตุ: {err})", flush=True)
        ok, err, events = test_and_render(FALLBACK_JS, hook_title, seed_val, tmp_dir, raw_mp4)
        assert ok, f"❌ Fallback render failed: {err}"

    print(f"🔊 สร้างซาวด์เอฟเฟกต์ตรงจังหวะจาก {len(events)} เหตุการณ์...", flush=True)
    synthesize_audio_from_events(events, DURATION_SEC, wav_file)

    out_mp4 = Path(f"physics_hydrogen_{seed_val}.mp4")
    mux = subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-i", str(raw_mp4), "-i", str(wav_file),
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
            "-shortest", "-movflags", "+faststart",
            str(out_mp4),
        ],
        capture_output=True, text=True, timeout=90,
    )
    assert mux.returncode == 0 and out_mp4.exists(), f"❌ Mux audio failed: {mux.stderr}"
    shutil.rmtree(tmp_dir, ignore_errors=True)

    full_caption = f"🧪 {game_title}\n{caption}"
    write_gh_env_multiline("PHYSICS_MP4", str(out_mp4))
    write_gh_env_multiline("PHYSICS_CAPTION", full_caption)
    print(f"✅ สำเร็จ! {out_mp4} ({out_mp4.stat().st_size / (1024*1024):.1f} MB) | เกม: {game_title}", flush=True)


if __name__ == "__main__":
    main()
