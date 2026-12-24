# -*- coding: utf-8 -*-
"""Offline smoke tests (unittest only). No network / API / real ffmpeg calls."""
from __future__ import annotations

import ast
import base64
import io
import math
import os
import re
import struct
import sys
import tempfile
import threading
import unittest
import wave
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from PIL import Image  # noqa: E402

import gemini_client as gc  # noqa: E402
import shared_media_core as smc  # noqa: E402
import tripitaka_audiobook_engine as eng  # noqa: E402
import audiobook_qc_agent as qc  # noqa: E402
import dharma_drive_sync as dds  # noqa: E402

_THAI = re.compile(r"[\u0E00-\u0E7F]")


def _write_sine_wav(path: Path, seconds: float, amp: float = 0.4, sr: int = 22050) -> None:
    n = int(seconds * sr)
    frames = b"".join(
        struct.pack("<h", int(amp * 32767 * math.sin(2 * math.pi * 220.0 * i / sr))) for i in range(n)
    )
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(frames)


def _flag(cmd, name):
    return cmd[cmd.index(name) + 1]


class TestGeminiThoughtParts(unittest.TestCase):
    def test_skips_thought_parts(self):
        payload = {
            "candidates": [{
                "finishReason": "STOP",
                "content": {"parts": [
                    {"text": "INTERNAL REASONING", "thought": True},
                    {"text": "คำตอบจริง"},
                    {"text": "   "},
                    {"text": "บรรทัดสอง"},
                ]},
            }]
        }
        text, finish = smc.extract_gemini_text(payload)
        self.assertEqual(text, "คำตอบจริง\nบรรทัดสอง")
        self.assertEqual(finish, "STOP")
        self.assertNotIn("INTERNAL", text)

    def test_blocked_and_empty(self):
        self.assertEqual(smc.extract_gemini_text({"promptFeedback": {"blockReason": "SAFETY"}}), ("", "blocked:SAFETY"))
        self.assertEqual(smc.extract_gemini_text({"candidates": []}), ("", "empty_candidates"))
        self.assertEqual(smc.extract_gemini_text("not a dict")[1], "invalid_payload")

    def test_only_thought_yields_empty(self):
        payload = {"candidates": [{"content": {"parts": [{"text": "x", "thought": True}]}}]}
        self.assertEqual(smc.extract_gemini_text(payload)[0], "")


class TestQaSegments(unittest.TestCase):
    def test_prefixes_stripped(self):
        text = "ลูกถาม: วันนี้ฟ้าสวยจังเลย\nแม่ตอบ: ใช่จ้ะ ฟ้าสวยมาก\nแม่ถาม: ลูกอยากไปไหนไหม\nลูกตอบ: อยากไปสวนครับ"
        pairs = eng._v125_split_qa_segments(text, voice_mode="DUAL_MOM_SON", max_chars=320)
        self.assertTrue(pairs)
        joined = "\n".join(t for _, t in pairs)
        for pfx in ("ลูกถาม:", "แม่ตอบ:", "แม่ถาม:", "ลูกตอบ:"):
            self.assertNotIn(pfx, joined)
        spk = [s for s, _ in pairs]
        self.assertIn("SON", spk)
        self.assertIn("MOM", spk)

    def test_prefix_sets_speaker(self):
        pairs = eng._v125_split_qa_segments("ลูกถาม: หนูสงสัยครับ\n\nแม่ตอบ: ไหนบอกแม่ซิ", voice_mode="DUAL_MOM_SON", max_chars=50)
        self.assertEqual([s for s, _ in pairs], ["SON", "MOM"])
        self.assertTrue(pairs[0][1].startswith("หนูสงสัย"))
        self.assertTrue(pairs[1][1].startswith("ไหนบอก"))

    def test_greetings_switch_speaker(self):
        text = "แม่จ๋า หนูหิวข้าวแล้ว\nลูกจ๋า รอแม่สักครู่นะ"
        pairs = eng._v125_split_qa_segments(text, voice_mode="DUAL_MOM_SON", max_chars=50)
        self.assertEqual([s for s, _ in pairs], ["SON", "MOM"])

    def test_header_line_skipped(self):
        pairs = eng._v125_split_qa_segments("ลูกถาม – แม่ตอบ\nลูกถาม: ทำไมฝนตก", voice_mode="DUAL_MOM_SON", max_chars=320)
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0][0], "SON")

    def test_bare_son_mom_prefixes_and_dividers(self):
        text = (
            "----------------------\n"
            "แม่: ยังมีเหตุปัจจัยอื่นร่วมอยู่ด้วยเสมอ ลูก: พอจะยกตัวอย่างให้ลูกเห็นภาพได้ไหมแม่\n"
            "แม่: ลองนึกถึงเรื่องง่าย ๆ นะจ๊ะ"
        )
        pairs = eng._v125_split_qa_segments(text, voice_mode="DUAL_MOM_SON", max_chars=320)
        self.assertEqual([s for s, _ in pairs], ["MOM", "SON", "MOM"])
        joined = "\n".join(t for _, t in pairs)
        for bad in ("ลูก:", "แม่:", "------"):
            self.assertNotIn(bad, joined)
        self.assertTrue(pairs[1][1].startswith("พอจะยกตัวอย่าง"))


class TestRuntimeCfgStage(unittest.TestCase):
    def _stage(self, **env):
        base = {k: v for k, v in os.environ.items() if k not in ("GITHUB_EVENT_PATH", "EXECUTION_STAGE", "INPUT_EXECUTION_STAGE")}
        base.update(env)
        with mock.patch.dict(os.environ, base, clear=True):
            return eng.resolve_runtime_cfg()["exec_stage"]

    def test_english_value(self):
        self.assertEqual(self._stage(EXECUTION_STAGE="SCRIPT_ONLY_REVIEW"), "SCRIPT_ONLY_REVIEW")
        self.assertEqual(self._stage(INPUT_EXECUTION_STAGE="script_only"), "SCRIPT_ONLY_REVIEW")

    def test_thai_value(self):
        self.assertEqual(self._stage(EXECUTION_STAGE="เขียนบทอย่างเดียว (ตรวจร่างก่อน)"), "SCRIPT_ONLY_REVIEW")

    def test_default_full_video(self):
        self.assertEqual(self._stage(), "FULL_VIDEO")
        self.assertEqual(self._stage(EXECUTION_STAGE="FULL_VIDEO"), "FULL_VIDEO")


class TestFluxPromptAndCrop(unittest.TestCase):
    def test_compose_prompt(self):
        base = "ฉากสวนสวย a mother and child in a garden, masterpiece, 8k, ultra detailed, with no hands"
        prefix = "flat hand-drawn wax crayon picture-book illustration"
        out = smc.compose_flux_prompt(base, style_prefix=prefix, tail_parts=["wide framing"], max_len=910, strip_photo_terms=True)
        self.assertIsNone(_THAI.search(out))
        self.assertTrue(out.startswith(prefix))
        self.assertTrue(out.endswith("no text, no watermark, no letters"))
        for bad in ("masterpiece", "8k", "ultra detailed", "no hands"):
            self.assertNotIn(bad, out.lower())
        self.assertLessEqual(len(out), 910)

    def test_long_prompt_keeps_prefix_and_tail(self):
        out = smc.compose_flux_prompt("a quiet scene " * 200, style_prefix="STYLE ANCHOR", tail_parts=["tail marker"], max_len=300)
        self.assertLessEqual(len(out), 300)
        self.assertTrue(out.startswith("STYLE ANCHOR"))
        self.assertIn("tail marker", out)
        self.assertTrue(out.endswith("no letters"))

    def test_head_safe_16x9_crop(self):
        # 1024x1024 source with a red "head" band at 15%-22% height. A pure center crop would cut it off.
        src = Image.new("RGB", (1024, 1024), (30, 60, 200))
        band_top, band_bot = int(1024 * 0.15), int(1024 * 0.22)
        for y in range(band_top, band_bot):
            for x in range(400, 624):
                src.putpixel((x, y), (255, 0, 0))
        buf = io.BytesIO()
        src.save(buf, format="PNG")
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "shot.jpg"
            ok = smc._save_image_bytes(buf.getvalue(), out, target_size=(1280, 720))
            self.assertTrue(ok)
            im = Image.open(out).convert("RGB")
            self.assertEqual(im.size, (1280, 720))
            red_rows = [y for y in range(im.height) if (lambda p: p[0] > 200 and p[1] < 80 and p[2] < 80)(im.getpixel((640, y)))]
            self.assertTrue(red_rows, "head band was cropped out of the 16:9 frame")
            self.assertGreater(min(red_rows), 8)  # not clipped at the very top edge


class TestQcAgent(unittest.TestCase):
    def test_wav_health(self):
        with tempfile.TemporaryDirectory() as td:
            good = Path(td) / "good.wav"
            _write_sine_wav(good, 3.0)
            ok, reason, dur = qc._analyze_wav_health(good, "ทดสอบข้อความ" * 4)
            self.assertTrue(ok, reason)
            self.assertAlmostEqual(dur, 3.0, delta=0.1)

            silent = Path(td) / "silent.wav"
            _write_sine_wav(silent, 3.0, amp=0.0)
            ok2, _, _ = qc._analyze_wav_health(silent, "x")
            self.assertFalse(ok2)

            ok3, _, _ = qc._analyze_wav_health(Path(td) / "missing.wav", "x")
            self.assertFalse(ok3)

    def test_contact_sheet_3x2(self):
        # 6 tiles -> 2 columns x 3 rows grid (landscape 640x360 tiles + 38px header strips)
        with tempfile.TemporaryDirectory() as td:
            tiles = []
            for i in range(1, 7):
                p = Path(td) / f"s{i}.jpg"
                Image.new("RGB", (1280, 720), (i * 30, 90, 140)).save(p, "JPEG")
                tiles.append((i, p))
            b64 = qc._make_contact_sheet_b64(tiles, is_landscape=True)
            im = Image.open(io.BytesIO(base64.b64decode(b64)))
            pad, hdr, tw, th = 8, 38, 640, 360
            self.assertEqual(im.size, (2 * tw + 3 * pad, 3 * (hdr + th) + 4 * pad))


class TestBitrateCeiling(unittest.TestCase):
    DUR_16_MIN = 16 * 60

    def test_drive_upload_bitrate(self):
        calls = []

        def fake_run(cmd, *a, **kw):
            calls.append(list(cmd))
            res = mock.Mock(returncode=0, stdout="", stderr="")
            if cmd[0] == "ffprobe":
                res.stdout = "1280x720" if "stream=width,height" in cmd else str(self.DUR_16_MIN)
            elif cmd[0] == "ffmpeg":
                Path(cmd[-1]).write_bytes(b"\0" * 50_000)
            return res

        resp = mock.Mock(status_code=200, text="ok")
        resp.json.return_value = {"ok": True, "file_url": "http://example.invalid/f"}
        with tempfile.TemporaryDirectory() as td:
            mp4 = Path(td) / "clip.mp4"
            with open(mp4, "wb") as f:
                f.truncate(30 * 1024 * 1024)  # sparse 30 MB > 25 MB trigger
            with mock.patch.dict(os.environ, {"DHARMA_GAS_URL": "http://gas.invalid/exec"}), \
                    mock.patch.object(dds.subprocess, "run", side_effect=fake_run), \
                    mock.patch.object(dds.requests, "post", return_value=resp):
                url = dds.upload_mp4_to_drive("BOOK-TEST-P1", mp4)
        self.assertTrue(url)
        ff = [c for c in calls if c[0] == "ffmpeg"]
        self.assertEqual(len(ff), 1)
        vid = int(_flag(ff[0], "-b:v").rstrip("k"))
        aud = int(_flag(ff[0], "-b:a").rstrip("k"))
        maxr = int(_flag(ff[0], "-maxrate").rstrip("k"))
        self.assertLessEqual(vid, 1600)
        self.assertGreaterEqual(vid, 80)
        self.assertLessEqual(maxr, int(vid * 1.15))
        est_mb = (vid + aud) * self.DUR_16_MIN / 8192.0
        self.assertLessEqual(est_mb, 21.0)  # ~20 MB target, under the 25 MB GAS ceiling

    def test_telegram_bitrate(self):
        calls = []

        def fake_run(cmd, *a, **kw):
            calls.append(list(cmd))
            Path(cmd[-1]).write_bytes(b"\0" * 100_000)
            return mock.Mock(returncode=0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as td:
            mp4 = Path(td) / "clip.mp4"
            with open(mp4, "wb") as f:
                f.truncate(60 * 1024 * 1024)  # sparse 60 MB > 48.5 MB trigger
            with mock.patch.object(smc.subprocess, "run", side_effect=fake_run):
                out = smc.compress_for_telegram(mp4, self.DUR_16_MIN)
            self.assertTrue(out.name.endswith("_tgcomp.mp4"))
        cmd = calls[0]
        vid = int(_flag(cmd, "-b:v").rstrip("k"))
        aud = int(_flag(cmd, "-b:a").rstrip("k"))
        maxr = int(_flag(cmd, "-maxrate").rstrip("k"))
        self.assertGreaterEqual(vid, 120)
        self.assertLessEqual(maxr, int(vid * 1.15))
        est_mb = (vid + aud) * self.DUR_16_MIN / 8192.0
        self.assertLessEqual(est_mb, 50.0)  # Telegram bot upload cap


class TestGeminiClientCore(unittest.TestCase):
    def test_one_way_import_architecture(self):
        tree = ast.parse((SCRIPTS / "gemini_client.py").read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertNotIn("shared_media_core", imported)
        self.assertIs(smc.extract_gemini_text, gc.extract_gemini_text)
        self.assertIs(smc.get_free_gemini_keys, gc.get_free_gemini_keys)

    def test_get_free_gemini_keys_combines_and_blocks_noxa_and_paid(self):
        env = {
            "GEMINI_API_KEYS": "AIzaFreeKeyOne111111, AIzaPaidBillingNOXA, AIzaPaidDharma999999",
            "GEMINI_FREE_KEYS": "AIzaFreeKeyTwo222222\nAIzaFreeKeyOne111111",
            "GEMINI_API_KEY": "AIzaFreeKeyThree333333",
            "DHARMA_LLM_KEY": "AIzaPaidDharma999999",
            "GEMINI_PAID_KEY": "AIzaPaidExplicit8888",
            "GEMINI_IMAGE_PAID_KEY": "AIzaPaidImg777777777",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            keys = gc.get_free_gemini_keys(shuffle=False)
        self.assertEqual(
            keys,
            ["AIzaFreeKeyOne111111", "AIzaFreeKeyTwo222222", "AIzaFreeKeyThree333333"],
        )

    def test_extract_gemini_text_max_tokens_and_thought(self):
        payload = {
            "candidates": [{
                "finishReason": "MAX_TOKENS",
                "content": {
                    "parts": [
                        {"text": "hidden chain of thought", "thought": True},
                        {"text": '{"partial": true'},
                    ]
                },
            }]
        }
        txt, finish = gc.extract_gemini_text(payload)
        self.assertEqual(txt, '{"partial": true')
        self.assertEqual(finish, "MAX_TOKENS")

        blocked_txt, blocked_finish = gc.extract_gemini_text({"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"}})
        self.assertEqual(blocked_txt, "")
        self.assertEqual(blocked_finish, "blocked:PROHIBITED_CONTENT")

    def test_rotation_404_skips_model_and_429_503_sleep_and_rotate_keys(self):
        attempts = []
        sleeps = []

        def fake_post(url, json=None, timeout=None):
            m = re.search(r"/models/([^:]+):generateContent\?key=(.+)$", url)
            mdl, key = m.group(1), m.group(2)
            attempts.append((mdl, key))
            resp = mock.Mock()
            if mdl == "m-404":
                resp.status_code = 404
            elif mdl == "m-main" and key == "k1":
                resp.status_code = 429
            elif mdl == "m-main" and key == "k2":
                resp.status_code = 503
            else:
                resp.status_code = 200
                resp.json.return_value = {
                    "candidates": [{
                        "finishReason": "STOP",
                        "content": {"parts": [{"text": "thinking", "thought": True}, {"text": '["ok"]'}]},
                    }]
                }
            return resp

        dead = set()
        fail_counts = {}
        lock = threading.Lock()
        with mock.patch.object(gc.requests, "post", side_effect=fake_post), \
                mock.patch.object(gc.time, "sleep", side_effect=lambda s: sleeps.append(s)):
            txt, meta = gc.generate_content_with_rotation(
                "test prompt",
                models=("m-404", "m-main"),
                keys=["k1", "k2", "k3"],
                quota_sleep_sec=0.25,
                transient_sleep_sec=0.5,
                dead_pairs=dead,
                state_lock=lock,
                model_fail_counts=fail_counts,
            )

        self.assertTrue(meta["ok"])
        self.assertEqual(txt, '["ok"]')
        self.assertEqual(meta["model"], "m-main")
        self.assertEqual(meta["key"], "k3")
        # m-404 tried only k1, then immediately skipped k2/k3 and marked all keys dead for m-404
        self.assertEqual(attempts, [("m-404", "k1"), ("m-main", "k1"), ("m-main", "k2"), ("m-main", "k3")])
        self.assertEqual(sleeps, [0.25, 0.5])
        for k in ("k1", "k2", "k3"):
            self.assertIn(("m-404", k), dead)
        self.assertIn(("m-main", "k1"), dead)
        self.assertEqual(fail_counts.get("m-404"), 1)

    def test_rotation_deprioritizes_failing_models_and_rejects_max_tokens(self):
        called_models = []

        def fake_post(url, json=None, timeout=None):
            m = re.search(r"/models/([^:]+):generateContent\?key=(.+)$", url)
            mdl, _key = m.group(1), m.group(2)
            called_models.append(mdl)
            resp = mock.Mock(status_code=200)
            if mdl == "m-fast":
                # First return MAX_TOKENS when reject_max_tokens=True on k1, then STOP on k2
                fin = "MAX_TOKENS" if called_models.count("m-fast") == 1 else "STOP"
                resp.json.return_value = {"candidates": [{"finishReason": fin, "content": {"parts": [{"text": "[]"}]}}]}
            else:
                resp.json.return_value = {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "[]"}]}}]}
            return resp

        dead = {("m-fast", "k_dead")}
        fail_counts = {"m-flaky": 2, "m-fast": 0}
        lock = threading.Lock()
        with mock.patch.object(gc.requests, "post", side_effect=fake_post):
            txt, meta = gc.generate_content_with_rotation(
                "qc prompt",
                models=("m-flaky", "m-fast"),
                keys=["k_dead", "k1", "k2"],
                reject_max_tokens=True,
                dead_pairs=dead,
                state_lock=lock,
                model_fail_counts=fail_counts,
            )

        self.assertTrue(meta["ok"])
        self.assertEqual(txt, "[]")
        self.assertEqual(meta["model"], "m-fast")
        # m-flaky had fail_count >= 2 so m-fast ran first; k_dead was skipped; k1 hit MAX_TOKENS; k2 succeeded
        self.assertEqual(called_models, ["m-fast", "m-fast"])


class TestSharedAudioAndCoverHelpers(unittest.TestCase):
    def test_build_thai_tts_audio_filter(self):
        gem_af = smc.build_thai_tts_audio_filter(trim_silence=True, speed=0.95, pad_tail=0.45)
        self.assertIn("start_threshold=-46dB:start_silence=0.04", gem_af)
        self.assertIn("start_threshold=-46dB:start_silence=0.14", gem_af)
        self.assertIn("atempo=0.95", gem_af)
        self.assertIn("highpass=f=80", gem_af)
        self.assertIn("afade=t=in:st=0:d=0.015", gem_af)
        self.assertIn("apad=pad_dur=0.45", gem_af)
        self.assertIn("loudnorm=I=-15:TP=-1.5:LRA=11", gem_af)

        edge_af = smc.build_thai_tts_audio_filter(trim_silence=False, speed=1.0, pad_tail=1.0)
        self.assertNotIn("silenceremove", edge_af)
        self.assertNotIn("atempo", edge_af)
        self.assertEqual(edge_af, "highpass=f=80,afade=t=in:st=0:d=0.015,apad=pad_dur=1.00,loudnorm=I=-15:TP=-1.5:LRA=11")

    def test_fit_cover_image_preserves_28pct_head_safe_crop_on_16x9(self):
        # Build a 1000x1000 image where each row y encodes y//4 in the red channel so we can verify exact crop y0.
        src = Image.new("RGB", (1000, 1000), (0, 0, 0))
        px = src.load()
        for y in range(1000):
            val = min(255, y // 4)
            for x in range(1000):
                px[x, y] = (val, 40, 80)

        out_16x9 = smc.fit_cover_image(src, 1280, 720, head_safe_landscape=True)
        self.assertEqual(out_16x9.size, (1280, 720))
        # Resized to 1280x1280 -> nh - th = 560 -> 28% upper offset = round(560 * 0.28) = 157 -> maps to src y ~= 122 -> R ~= 30
        # Whereas a 50% center crop would have y0 = 280 -> maps to src y ~= 219 -> R ~= 54
        top_r_head_safe = out_16x9.getpixel((640, 0))[0]
        out_center = smc.fit_cover_image(src, 1280, 720, head_safe_landscape=False)
        top_r_center = out_center.getpixel((640, 0))[0]
        self.assertAlmostEqual(top_r_head_safe, int((157 / 1.28) // 4), delta=2)
        self.assertLess(top_r_head_safe, top_r_center - 18)

        out_9x16 = smc.fit_cover_image(src, 720, 1280)
        self.assertEqual(out_9x16.size, (720, 1280))


class TestAudiobookSubtitleSyncAndImageDefaults(unittest.TestCase):
    def test_align_segment_cues_trims_silence_and_snaps_to_valley(self):
        import dharma_pure_60s_engine as pure_eng

        sr = 22050
        def _tone(sec: float, amp: float) -> bytes:
            n = int(sec * sr)
            return b"".join(
                struct.pack("<h", int(amp * 32767 * math.sin(2 * math.pi * 220.0 * i / sr))) for i in range(n)
            )

        # Layout: 0.4s lead silence | 2.0s speech A | 0.8s mid pause | 2.0s speech B | 1.0s tail silence (total 6.2s)
        pcm = _tone(0.4, 0.0) + _tone(2.0, 0.4) + _tone(0.8, 0.0) + _tone(2.0, 0.4) + _tone(1.0, 0.0)
        with tempfile.TemporaryDirectory() as td:
            wav_p = Path(td) / "seg.wav"
            with wave.open(str(wav_p), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(pcm)
            cues = ["ประโยคแรกของแม่พูดให้ลูกฟัง", "ประโยคที่สองของแม่พูดต่อให้จบ"]
            spans = eng._align_segment_cues_to_wav(cues, 6.2, pure_eng, wav_path=wav_p)

        self.assertEqual(len(spans), 2)
        (s0, e0), (s1, e1) = spans
        # Subtitle starts near 0.4s (not 0.0s) and ends near 5.34s (not 6.2s trailing silence)
        self.assertGreaterEqual(s0, 0.32)
        self.assertLessEqual(s0, 0.45)
        self.assertLessEqual(e1, 5.45)
        self.assertGreaterEqual(e1, 5.15)
        # Internal boundary snaps inside the 2.4s..3.2s pause valley
        self.assertAlmostEqual(e0, s1, places=3)
        self.assertGreaterEqual(e0, 2.35)
        self.assertLessEqual(e0, 3.25)

    def test_increased_image_defaults(self):
        base = {k: v for k, v in os.environ.items() if k not in ("GITHUB_EVENT_PATH", "SECONDS_PER_IMAGE", "INPUT_SECONDS_PER_IMAGE", "MAX_IMAGES_CAP", "INPUT_MAX_IMAGES_CAP", "IMAGE_COUNT")}
        with mock.patch.dict(os.environ, base, clear=True):
            cfg = eng.resolve_runtime_cfg()
        self.assertEqual(cfg["seconds_per_image"], 10)
        self.assertEqual(cfg["max_images_cap"], 100)


if __name__ == "__main__":
    unittest.main(verbosity=2)
