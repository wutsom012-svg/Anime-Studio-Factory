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

import numpy as np  # noqa: E402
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


class TestVoxCpm2ColabWorkerAndExternalAudio(unittest.TestCase):
    def _import_worker(self):
        colab_dir = str(ROOT / "colab")
        if colab_dir not in sys.path:
            sys.path.insert(0, colab_dir)
        import voxcpm2_audiobook_worker as vw
        return vw

    def test_parse_dialogue_maps_mom_ajarn_son_phipan_and_strips_prefixes(self):
        vw = self._import_worker()
        raw = (
            "----------------------\n"
            "แม่: ลูกจ๋า วันนี้เป็นอย่างไรบ้าง\n"
            "ลูก: แม่จ๋า วันนี้ลูกเหนื่อยมากครับ แม่: พักหายใจสักครู่นะลูก\n"
            "phipan: ขอบคุณครับแม่\n"
            "ajarn: ค่อย ๆ เดินต่อไปนะจ๊ะ"
        )
        entries = vw.parse_dialogue_segments(raw, max_chars=320)
        self.assertEqual([e["speaker"] for e in entries], ["ajarn", "phipan", "ajarn", "phipan", "ajarn"])
        self.assertEqual([e["id"] for e in entries], ["001", "002", "003", "004", "005"])
        self.assertEqual([e["file"] for e in entries], [
            "001_ajarn.wav", "002_phipan.wav", "003_ajarn.wav", "004_phipan.wav", "005_ajarn.wav"
        ])
        joined = "\n".join(e["text"] for e in entries)
        for bad in ("แม่:", "ลูก:", "phipan:", "ajarn:", "------"):
            self.assertNotIn(bad, joined)

    def test_batch_by_speaker_order_resume_and_repair_ids(self):
        vw = self._import_worker()
        with tempfile.TemporaryDirectory() as td:
            ep_dir = Path(td)
            ref_aj = ep_dir / "ref_ajarn.wav"
            ref_ph = ep_dir / "ref_phipan.wav"
            _write_sine_wav(ref_aj, 1.0, sr=44100)
            _write_sine_wav(ref_ph, 1.0, sr=44100)

            manifest_path = ep_dir / "manifest.json"
            manifest = [
                {"id": "001", "speaker": "ajarn", "text": "ประโยคแม่หนึ่ง", "file": "001_ajarn.wav", "status": "pending"},
                {"id": "002", "speaker": "phipan", "text": "ประโยคลูกสอง", "file": "002_phipan.wav", "status": "pending"},
                {"id": "003", "speaker": "ajarn", "text": "ประโยคแม่สาม", "file": "003_ajarn.wav", "status": "pending"},
                {"id": "004", "speaker": "phipan", "text": "ประโยคลูกสี่", "file": "004_phipan.wav", "status": "pending"},
            ]
            vw.save_manifest_atomic(manifest_path, manifest)

            call_order = []

            def fake_loader(model_id):
                return object(), 24000

            def fake_synth(model, text, ref_wav, ref_text="", **kw):
                call_order.append((ref_wav.name, text))
                return np.full(24000, 0.25, dtype=np.float32)

            cache_clears = []
            with mock.patch.object(vw, "_clear_cuda_cache", side_effect=lambda: cache_clears.append("clear")):
                stats = vw.synthesize_batch_by_speaker(
                    ep_dir, manifest, manifest_path,
                    ref_wavs={"ajarn": ref_aj, "phipan": ref_ph},
                    ref_texts={"ajarn": "", "phipan": ""},
                    normalize_thai=False,
                    model_loader=fake_loader,
                    synth_fn=fake_synth,
                )

            self.assertEqual(stats, {"generated": 4, "skipped": 0, "errors": 0})
            # All ajarn segments MUST run before all phipan segments
            self.assertEqual(
                [r for r, _ in call_order],
                ["ref_ajarn.wav", "ref_ajarn.wav", "ref_phipan.wav", "ref_phipan.wav"],
            )
            self.assertGreaterEqual(len(cache_clears), 2)

            # Resume run must skip all 4 done segments (0 generated)
            call_order.clear()
            reloaded = vw.load_manifest(manifest_path)
            stats2 = vw.synthesize_batch_by_speaker(
                ep_dir, reloaded, manifest_path,
                ref_wavs={"ajarn": ref_aj, "phipan": ref_ph},
                ref_texts={"ajarn": "", "phipan": ""},
                normalize_thai=False,
                model_loader=fake_loader,
                synth_fn=fake_synth,
            )
            self.assertEqual(stats2, {"generated": 0, "skipped": 4, "errors": 0})
            self.assertEqual(call_order, [])

            # Repair mode: regenerate ONLY 002 and 003 (still Batch-by-Speaker: 003 ajarn -> 002 phipan)
            call_order.clear()
            r_ids = vw.normalize_repair_ids("2,003")
            self.assertEqual(r_ids, ["002", "003"])
            stats3 = vw.synthesize_batch_by_speaker(
                ep_dir, reloaded, manifest_path,
                ref_wavs={"ajarn": ref_aj, "phipan": ref_ph},
                ref_texts={"ajarn": "", "phipan": ""},
                target_ids=r_ids,
                normalize_thai=False,
                model_loader=fake_loader,
                synth_fn=fake_synth,
            )
            self.assertEqual(stats3, {"generated": 2, "skipped": 2, "errors": 0})
            self.assertEqual(call_order, [("ref_ajarn.wav", "ประโยคแม่สาม"), ("ref_phipan.wav", "ประโยคลูกสอง")])

            # Verify build_master_audio re-concatenates all 4 segments in manifest order with speaker-turn silence
            captured_wavs = []

            def fake_concat(wav_paths, out_wav, **kw):
                captured_wavs.extend([Path(p).name for p in wav_paths])
                _write_sine_wav(out_wav, 6.0, sr=44100)
                return out_wav

            with mock.patch.object(smc, "concat_wav_files", side_effect=fake_concat):
                master_p = vw.build_master_audio(ep_dir, reloaded, turn_silence_sec=0.65)
            self.assertEqual(master_p.name, "master_audio.wav")
            self.assertEqual(
                captured_wavs,
                [
                    "001_ajarn.wav", "_sil_turn.wav",
                    "002_phipan.wav", "_sil_turn.wav",
                    "003_ajarn.wav", "_sil_turn.wav",
                    "004_phipan.wav",
                ],
            )

    def test_trigger_audiobook_workflow_dispatch(self):
        vw = self._import_worker()
        resp = mock.Mock(status_code=204, text="")
        with mock.patch.dict(os.environ, {"GH_TOKEN": "ghp_test_token_only"}, clear=False), \
                mock.patch.object(vw.requests, "post", return_value=resp) as m_post:
            ok = vw.trigger_audiobook_workflow(
                "https://drive.google.com/file/d/ABC123XYZ/view?usp=sharing",
                book_file="ep01.docx",
            )
        self.assertTrue(ok)
        args, kwargs = m_post.call_args
        self.assertIn("/actions/workflows/audiobook_factory.yml/dispatches", args[0])
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer ghp_test_token_only")
        self.assertEqual(kwargs["json"]["ref"], "main")
        self.assertEqual(kwargs["json"]["inputs"]["external_audio_url"], "https://drive.google.com/file/d/ABC123XYZ/view?usp=sharing")
        self.assertEqual(kwargs["json"]["inputs"]["book_file"], "ep01.docx")

    def test_external_audio_cfg_and_local_loader(self):
        import dharma_pure_60s_engine as pure_eng

        urls = eng._normalize_external_audio_urls("https://drive.google.com/file/d/1AbCdEfGhIj/view?usp=sharing")
        self.assertEqual(len(urls), 2)
        self.assertIn("id=1AbCdEfGhIj", urls[0])

        base = {k: v for k, v in os.environ.items() if not k.endswith("EXTERNAL_AUDIO_URL") and not k.endswith("EXTERNAL_AUDIO_PATH") and k != "GITHUB_EVENT_PATH"}
        with mock.patch.dict(os.environ, {**base, "EXTERNAL_AUDIO_URL": "https://example.invalid/master.wav"}, clear=True):
            cfg = eng.resolve_runtime_cfg()
        self.assertEqual(cfg["external_audio_url"], "https://example.invalid/master.wav")
        self.assertEqual(cfg["external_audio_path"], "")

        with tempfile.TemporaryDirectory() as td:
            src_wav = Path(td) / "master_audio.wav"
            _write_sine_wav(src_wav, 4.0, sr=44100)
            audio_dir = Path(td) / "audio"
            segs = ["ประโยคแรกของแม่", "ประโยคที่สองของลูก"]
            seg_wavs, seg_durs, master_p, lbl = eng._load_external_master_audio("", str(src_wav), segs, audio_dir, pure_eng)
            self.assertEqual(len(seg_wavs), 2)
            self.assertTrue(master_p.exists())
            self.assertEqual(master_p.name, "episode_voice_master.wav")
            self.assertAlmostEqual(sum(seg_durs), 4.0, delta=0.05)
            self.assertIn("External Master Audio", lbl)


class TestTwoStageDraftFinalBrandingAndElevenLabs(unittest.TestCase):
    def _make_memory_wav_bytes(self, dur_sec: float = 0.5, freq: float = 330.0, sr: int = 44100) -> bytes:
        import io as _io

        n = int(sr * dur_sec)
        t = np.arange(n, dtype=np.float32) / float(sr)
        pcm = (np.sin(2.0 * np.pi * freq * t) * 9000.0).astype(np.int16)
        buf = _io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(pcm.tobytes())
        return buf.getvalue()

    def test_draft_vs_final_flag_routing_and_iqc_grid_bypass(self):
        import audiobook_qc_agent as qc_ag
        import dharma_pure_60s_engine as pure_eng
        import elevenlabs_tts as el_tts
        import tripitaka_84000_engine as trip_eng

        clean_env = {
            k: v for k, v in os.environ.items()
            if k not in (
                "GITHUB_EVENT_PATH", "PIPELINE_MODE", "INPUT_MODE", "DRAFT_RUN_ID",
                "AUDIO_SOURCE", "EXTERNAL_AUDIO_URL", "EXTERNAL_AUDIO_PATH", "ENABLE_AUDIOBOOK_QC",
            )
        }
        clean_env["ENABLE_AUDIOBOOK_QC"] = "true"

        with mock.patch.dict(os.environ, clean_env, clear=True):
            draft_cfg = eng.resolve_runtime_cfg(["--mode", "DRAFT", "--branding-dir", "assets/branding"])
            draft_plan = eng.build_pipeline_plan(draft_cfg)
            self.assertEqual(draft_plan["pipeline_mode"], "DRAFT")
            self.assertEqual(draft_plan["audio_source"], "free")
            self.assertTrue(draft_plan["run_image_generation"])
            self.assertTrue(draft_plan["run_iqc_grid"])
            self.assertTrue(draft_plan["export_draft_bundle"])
            self.assertFalse(draft_plan["require_draft_bundle"])
            self.assertFalse(draft_plan["advance_book_cursor"])

            final_cfg = eng.resolve_runtime_cfg([
                "--mode", "FINAL",
                "--draft-run-id", "778899",
                "--audio-source", "elevenlabs",
                "--branding-dir", "assets/branding",
            ])
            final_plan = eng.build_pipeline_plan(final_cfg)
            self.assertEqual(final_plan["pipeline_mode"], "FINAL")
            self.assertEqual(final_plan["audio_source"], "elevenlabs")
            self.assertFalse(final_plan["run_image_generation"])
            self.assertFalse(final_plan["run_iqc_grid"])
            self.assertFalse(final_plan["run_audio_qc"])
            self.assertFalse(final_plan["export_draft_bundle"])
            self.assertTrue(final_plan["require_draft_bundle"])
            self.assertTrue(final_plan["advance_book_cursor"])

        # End-to-end orchestration check: DRAFT runs FLUX + IQC Grid and exports bundle; FINAL reuses bundle & skips FLUX + IQC Grid
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            books_dir = td_p / "books"
            books_dir.mkdir(parents=True, exist_ok=True)
            book_f = books_dir / "บทพูดแม่ลูก บทที่ 9.txt"
            book_f.write_text(
                "บทที่ 9 ความสงบในใจ\n\n"
                "ลูก: แม่ครับ เวลาใจวุ่นวายควรเริ่มตรงไหนก่อนครับ\n\n"
                "แม่: เริ่มจากรู้ลมหายใจเบาๆ แล้วค่อยวางเรื่องหนักลงทีละเรื่องนะลูก\n",
                encoding="utf-8",
            )
            hf_dir = td_p / "_hf_project"
            bundle_dir = hf_dir / "draft_bundle"
            cursor_p = td_p / "cursor.json"
            empty_brand_dir = td_p / "empty_branding"

            def fake_synth_free(segs, a_dir, _cfg, _pe):
                a_dir.mkdir(parents=True, exist_ok=True)
                ws, ds = [], []
                for idx, _ in enumerate(segs, start=1):
                    wp = a_dir / f"seg_{idx:03d}.wav"
                    _write_sine_wav(wp, 3.0, sr=44100)
                    ws.append(wp)
                    ds.append(3.0)
                m_wav = a_dir / "episode_voice_master.wav"
                _write_sine_wav(m_wav, 3.0 * len(ws), sr=44100)
                return ws, ds, m_wav, "Free Mock TTS"

            def fake_flux(prompt, out_p, size, idx, timeout, fb):
                out_p.parent.mkdir(parents=True, exist_ok=True)
                Image.new("RGB", size, (120, 140, 160)).save(out_p, format="JPEG")
                return True

            def fake_bgm(_hf, a_dir, total_d, bgm_vol=0.14):
                out_m = a_dir / "master_mixed.wav"
                _write_sine_wav(out_m, max(1.0, total_d), sr=44100)
                return out_m

            rendered_calls = []

            def fake_render(segs, durs, shots, m_wav, out_mp4, _cfg, _pe, _wd, seg_wavs=None, branding=None):
                rendered_calls.append({"shots": list(shots), "durs": list(durs), "segs": list(segs)})
                out_mp4.write_bytes(b"\x00" * 150_000)
                return out_mp4

            draft_env = {
                **clean_env,
                "GITHUB_RUN_ID": "556677",
                "SOURCE_MODE": "BOOK_FILE",
                "BOOK_FILE": book_f.name,
                "CLIP_LENGTH": "WHOLE_CHAPTER",
            }
            with mock.patch.dict(os.environ, draft_env, clear=True), \
                    mock.patch.object(eng, "REPO_ROOT", td_p), \
                    mock.patch.object(eng, "BOOKS_DIR", books_dir), \
                    mock.patch.object(eng, "HF_PROJECT_DIR", hf_dir), \
                    mock.patch.object(eng, "BOOK_CURSOR_PATH", cursor_p), \
                    mock.patch.object(eng, "_synthesize_audiobook_segments", side_effect=fake_synth_free), \
                    mock.patch.object(eng, "_v126_plan_scene_matched_prompts", return_value=["p1", "p2"]), \
                    mock.patch.object(smc, "generate_flux_image_failfast", side_effect=fake_flux) as m_flux_draft, \
                    mock.patch.object(qc_ag, "qc_and_repair_audio_segments", return_value={"total_segments": 3, "repaired": [], "still_bad": []}), \
                    mock.patch.object(qc_ag, "qc_and_repair_shots_vision", return_value={"status": "PASS", "grids_ok": 1, "grids_total": 1, "checked": 2, "total_shots": 2, "repaired_count": 0, "still_bad": []}) as m_iqc_draft, \
                    mock.patch.object(pure_eng, "_build_master_audio_wav", side_effect=fake_bgm), \
                    mock.patch.object(pure_eng, "_log_to_dharma_sheet"), \
                    mock.patch.object(eng, "_render_long_video_ffmpeg", side_effect=fake_render):
                eng.run_tripitaka_audiobook_mode(
                    pure_eng,
                    trip_eng,
                    cli_argv=[
                        "--mode", "DRAFT",
                        "--draft-assets-dir", str(bundle_dir),
                        "--branding-dir", str(empty_brand_dir),
                    ],
                )

            self.assertGreater(m_flux_draft.call_count, 0)
            self.assertEqual(m_iqc_draft.call_count, 1)
            self.assertTrue((bundle_dir / "storyboard.json").is_file())
            self.assertFalse(cursor_p.exists(), "DRAFT must not advance book cursor prematurely")

            # Now run FINAL mode pulling from bundle_dir with ElevenLabs TTS
            def fake_elevenlabs_synth(script_or_pairs, out_dir, **kwargs):
                out_dir = Path(out_dir)
                out_dir.mkdir(parents=True, exist_ok=True)
                w1 = out_dir / "turn_001_ajarn.wav"
                w2 = out_dir / "turn_002_phipan.wav"
                w3 = out_dir / "turn_003_ajarn.wav"
                for wp, d in ((w1, 4.5), (w2, 5.5), (w3, 6.0)):
                    _write_sine_wav(wp, d, sr=44100)
                m_wav = out_dir / "episode_voice_master.wav"
                _write_sine_wav(m_wav, 16.0, sr=44100)
                return {
                    "master_wav": m_wav,
                    "episode_voice_master_wav": m_wav,
                    "seg_wavs": [w1, w2, w3],
                    "seg_durs": [4.5, 5.5, 6.0],
                    "seg_texts": ["บทที่ 9 ความสงบในใจ", "แม่ครับ เวลาใจวุ่นวายควรเริ่มตรงไหนก่อนครับ", "เริ่มจากรู้ลมหายใจเบาๆ แล้วค่อยวางเรื่องหนักลงทีละเรื่องนะลูก"],
                    "turns": [
                        {"id": 1, "role": "MOM", "speaker": "ajarn", "text": "บทที่ 9 ความสงบในใจ"},
                        {"id": 2, "role": "SON", "speaker": "phipan", "text": "แม่ครับ เวลาใจวุ่นวายควรเริ่มตรงไหนก่อนครับ"},
                        {"id": 3, "role": "MOM", "speaker": "ajarn", "text": "เริ่มจากรู้ลมหายใจเบาๆ แล้วค่อยวางเรื่องหนักลงทีละเรื่องนะลูก"},
                    ],
                    "total_duration_sec": 16.0,
                    "voice_label": "ElevenLabs Dual-Speaker Mock",
                }

            final_env = {
                **draft_env,
                "GITHUB_RUN_ID": "556688",
                "ELEVENLABS_API_KEY": "el_test_key",
                "ELEVENLABS_VOICE_AJARN": "voice_ajarn_test",
                "ELEVENLABS_VOICE_PHIPAN": "voice_phipan_test",
            }
            rendered_calls.clear()
            with mock.patch.dict(os.environ, final_env, clear=True), \
                    mock.patch.object(eng, "REPO_ROOT", td_p), \
                    mock.patch.object(eng, "BOOKS_DIR", books_dir), \
                    mock.patch.object(eng, "HF_PROJECT_DIR", hf_dir), \
                    mock.patch.object(eng, "BOOK_CURSOR_PATH", cursor_p), \
                    mock.patch.object(el_tts, "synthesize_dual_speaker_audiobook", side_effect=fake_elevenlabs_synth) as m_el, \
                    mock.patch.object(smc, "generate_flux_image_failfast", side_effect=fake_flux) as m_flux_final, \
                    mock.patch.object(qc_ag, "qc_and_repair_shots_vision") as m_iqc_final, \
                    mock.patch.object(qc_ag, "qc_and_repair_audio_segments") as m_aqc_final, \
                    mock.patch.object(pure_eng, "_build_master_audio_wav", side_effect=fake_bgm), \
                    mock.patch.object(pure_eng, "_log_to_dharma_sheet"), \
                    mock.patch.object(eng, "_render_long_video_ffmpeg", side_effect=fake_render):
                eng.run_tripitaka_audiobook_mode(
                    pure_eng,
                    trip_eng,
                    cli_argv=[
                        "--mode", "FINAL",
                        "--draft-run-id", "556677",
                        "--draft-assets-dir", str(bundle_dir),
                        "--audio-source", "elevenlabs",
                        "--branding-dir", str(empty_brand_dir),
                    ],
                )

            self.assertEqual(m_flux_final.call_count, 0, "FINAL mode must completely skip image generation")
            self.assertEqual(m_iqc_final.call_count, 0, "FINAL mode must completely skip IQC Grid Vision QC")
            self.assertEqual(m_aqc_final.call_count, 0, "FINAL mode must skip draft Audio QC")
            self.assertEqual(m_el.call_count, 1)
            self.assertEqual(len(rendered_calls), 1)
            self.assertEqual(rendered_calls[0]["durs"], [4.5, 5.5, 6.0])
            self.assertTrue(cursor_p.exists(), "FINAL mode should save updated book cursor")

    def test_final_mode_failfast_before_elevenlabs_when_draft_missing(self):
        import dharma_pure_60s_engine as pure_eng
        import elevenlabs_tts as el_tts
        import tripitaka_84000_engine as trip_eng

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            env_vars = {
                "ELEVENLABS_API_KEY": "el_test_key",
                "ELEVENLABS_VOICE_AJARN": "voice_ajarn_id",
                "ELEVENLABS_VOICE_PHIPAN": "voice_phipan_id",
            }
            with mock.patch.dict(os.environ, env_vars, clear=False), \
                    mock.patch.object(eng, "REPO_ROOT", td_p), \
                    mock.patch.object(eng, "HF_PROJECT_DIR", td_p / "_hf_project"), \
                    mock.patch.object(el_tts, "synthesize_dual_speaker_audiobook") as m_el:
                # Missing draft_run_id
                with self.assertRaises(RuntimeError):
                    eng.run_tripitaka_audiobook_mode(
                        pure_eng,
                        trip_eng,
                        cli_argv=["--mode", "FINAL", "--audio-source", "elevenlabs"],
                    )
                self.assertEqual(m_el.call_count, 0)

                # Missing draft_bundle directory
                with self.assertRaises(RuntimeError):
                    eng.run_tripitaka_audiobook_mode(
                        pure_eng,
                        trip_eng,
                        cli_argv=[
                            "--mode", "FINAL",
                            "--draft-run-id", "123456",
                            "--draft-assets-dir", str(td_p / "nonexistent_bundle"),
                            "--audio-source", "elevenlabs",
                        ],
                    )
                self.assertEqual(m_el.call_count, 0, "ElevenLabs must NEVER be called when draft assets are missing")

    def test_branding_assets_graceful_fallback_and_presence(self):
        import contextlib
        import io as _io

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            missing_dir = td_p / "no_such_branding_dir"
            work_dir = td_p / "work"

            out_buf = _io.StringIO()
            with contextlib.redirect_stdout(out_buf):
                res_missing = eng.resolve_branding_assets(missing_dir, work_dir=work_dir, width=1280, height=720)
            logs = out_buf.getvalue()
            self.assertIsNone(res_missing["intro_cover"])
            self.assertIsNone(res_missing["prepared_intro_jpg"])
            self.assertIsNone(res_missing["logo"])
            self.assertIsNone(res_missing["prepared_logo_png"])
            self.assertIn("+07:00]", logs)
            self.assertIn("intro_cover.png", logs)
            self.assertIn("logo_luktham_maetob.png", logs)

            # Create valid RGBA branding assets and verify clean preparation
            present_dir = td_p / "branding"
            present_dir.mkdir(parents=True, exist_ok=True)
            Image.new("RGBA", (1600, 900), (40, 60, 80, 255)).save(present_dir / "intro_cover.png", format="PNG")
            logo_im = Image.new("RGBA", (400, 200), (0, 0, 0, 0))
            for x in range(100, 300):
                for y in range(50, 150):
                    logo_im.putpixel((x, y), (255, 215, 0, 220))
            logo_im.save(present_dir / "logo_luktham_maetob.png", format="PNG")

            res_ok = eng.resolve_branding_assets(present_dir, work_dir=work_dir, width=1280, height=720)
            self.assertIsNotNone(res_ok["prepared_intro_jpg"])
            self.assertTrue(res_ok["prepared_intro_jpg"].is_file())
            with Image.open(res_ok["prepared_intro_jpg"]) as im_intro:
                self.assertEqual(im_intro.size, (1280, 720))
                self.assertEqual(im_intro.mode, "RGB")

            self.assertIsNotNone(res_ok["prepared_logo_png"])
            self.assertTrue(res_ok["prepared_logo_png"].is_file())
            with Image.open(res_ok["prepared_logo_png"]) as im_logo:
                self.assertEqual(im_logo.mode, "RGBA")
                self.assertEqual(im_logo.getpixel((0, 0))[3], 0, "Logo transparency must be preserved")

    def test_elevenlabs_speaker_routing_and_mocked_http_retry(self):
        import json
        import elevenlabs_tts as el_tts

        # Missing env secrets must raise RuntimeError (no hardcoded fallback)
        with self.assertRaises(RuntimeError):
            el_tts.load_elevenlabs_config_from_env(env={})

        script_text = (
            "บทที่ 1 ต้นไม้แห่งความเข้าใจ\n\n"
            "ลูก: แม่ครับ ทำไมใจคนเราถึงเหนื่อยง่ายจัง\n\n"
            "แม่: เพราะเราแบกสิ่งที่ยังมาไม่ถึงไว้ตลอดเวลาไงลูก\n\n"
            "ลูกถาม: แล้วเราจะวางลงยังไงครับแม่\n\n"
            "แม่ตอบ: หายใจเข้าลึกๆ แล้วกลับมาอยู่กับตรงนี้นะลูก\n"
        )
        turns = el_tts.parse_dialogue_turns(
            script_text,
            voice_ajarn="VOICE_ID_AJARN_ENV",
            voice_phipan="VOICE_ID_PHIPAN_ENV",
        )
        self.assertEqual([t["speaker"] for t in turns], ["ajarn", "phipan", "ajarn", "phipan", "ajarn"])
        self.assertEqual(
            [t["voice_id"] for t in turns],
            [
                "VOICE_ID_AJARN_ENV",
                "VOICE_ID_PHIPAN_ENV",
                "VOICE_ID_AJARN_ENV",
                "VOICE_ID_PHIPAN_ENV",
                "VOICE_ID_AJARN_ENV",
            ],
        )
        for t in turns:
            self.assertFalse(t["text"].startswith(("แม่:", "ลูก:", "แม่ตอบ:", "ลูกถาม:")))

        # Mock HTTP responses with transient 429 + 503 on first turn to verify retry + exponential backoff
        wav_bytes = self._make_memory_wav_bytes(dur_sec=0.50)
        http_calls = []
        sleeps = []
        attempt_counter = {"n": 0}

        def fake_post(url, headers=None, params=None, json=None, timeout=None):
            attempt_counter["n"] += 1
            http_calls.append({"url": url, "headers": dict(headers or {}), "json": dict(json or {})})
            if attempt_counter["n"] == 1:
                return mock.Mock(status_code=429, text="rate_limited", headers={})
            if attempt_counter["n"] == 2:
                return mock.Mock(status_code=503, text="service_unavailable", headers={})
            return mock.Mock(status_code=200, content=wav_bytes, text="", headers={})

        env_mock = {
            "ELEVENLABS_API_KEY": "xi_secret_env_only",
            "ELEVENLABS_VOICE_AJARN": "VOICE_ID_AJARN_ENV",
            "ELEVENLABS_VOICE_PHIPAN": "VOICE_ID_PHIPAN_ENV",
        }
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "el_audio"
            res = el_tts.synthesize_dual_speaker_audiobook(
                script_text,
                out_dir,
                turn_silence_sec=0.60,
                base_backoff_sec=1.5,
                env=env_mock,
                post_fn=fake_post,
                sleep_fn=lambda s: sleeps.append(s),
            )
            self.assertEqual(sleeps, [1.5, 3.0])
            # 2 failed retries on turn 1 + 5 successful turns = 7 HTTP calls
            self.assertEqual(len(http_calls), 7)
            succ_urls = [http_calls[2]["url"], http_calls[3]["url"], http_calls[4]["url"], http_calls[5]["url"], http_calls[6]["url"]]
            self.assertEqual(
                succ_urls,
                [
                    "https://api.elevenlabs.io/v1/text-to-speech/VOICE_ID_AJARN_ENV",
                    "https://api.elevenlabs.io/v1/text-to-speech/VOICE_ID_PHIPAN_ENV",
                    "https://api.elevenlabs.io/v1/text-to-speech/VOICE_ID_AJARN_ENV",
                    "https://api.elevenlabs.io/v1/text-to-speech/VOICE_ID_PHIPAN_ENV",
                    "https://api.elevenlabs.io/v1/text-to-speech/VOICE_ID_AJARN_ENV",
                ],
            )
            self.assertEqual(http_calls[2]["headers"]["xi-api-key"], "xi_secret_env_only")

            master_wav = res["master_wav"]
            self.assertTrue(master_wav.is_file())
            self.assertEqual(master_wav.name, "master_audio.wav")
            with wave.open(str(master_wav), "rb") as wf:
                self.assertEqual(wf.getframerate(), 44100)
                self.assertEqual(wf.getnchannels(), 1)
                self.assertEqual(wf.getsampwidth(), 2)
                wav_dur = wf.getnframes() / float(wf.getframerate())
            self.assertAlmostEqual(wav_dur, res["total_duration_sec"], delta=0.03)

            ts_data = json.loads(res["timestamps_path"].read_text(encoding="utf-8"))
            self.assertEqual(ts_data["total_turns"], 5)
            self.assertIn("+07:00", ts_data["generated_at"])
            self.assertAlmostEqual(ts_data["turns"][0]["silence_after_sec"], 0.60, places=2)


class TestLukthamNatureAndSuttaCentralUpgrades(unittest.TestCase):
    def test_luktham_prompt_builder_enforces_nature_theme_and_forbids_humans_animals(self):
        import dharma_pure_60s_engine as pure_eng
        import gemini_client

        captured_llm_prompts = []

        def fake_rot(prompt, **kwargs):
            captured_llm_prompts.append(str(prompt))
            val = [
                "misty morning hills with soft golden sunrise light drifting over quiet valleys",
                "calm lotus pond reflecting warm sunset clouds beside a quiet wooden garden bench",
            ]
            return "", {"ok": True, "value": val, "model": "mock-gemini"}

        with mock.patch.object(pure_eng, "_get_gemini_keys", return_value=["AIzaFakeKey1"]), \
                mock.patch.object(gemini_client, "generate_content_with_rotation", side_effect=fake_rot):
            luktham_prompts = eng._v126_plan_scene_matched_prompts(
                ["ลูกถามเรื่องความสบายใจ", "แม่เล่าเรื่องธรรมชาติยามเช้า"],
                [10.0, 10.0],
                2,
                pure_eng,
                is_landscape=True,
                is_book=True,
                is_luktham_nature=True,
            )

        self.assertEqual(len(captured_llm_prompts), 1)
        llm_p = captured_llm_prompts[0].lower()
        self.assertIn("oil pastel", llm_p)
        self.assertIn("crayon", llm_p)
        self.assertIn("oil painting", llm_p)
        self.assertIn("zero humans", llm_p)
        self.assertIn("zero animals", llm_p)

        self.assertEqual(len(luktham_prompts), 2)
        for p in luktham_prompts:
            low = p.lower()
            self.assertIn("oil pastel and oil painting illustration", low)
            self.assertIn("soft crayon texture", low)
            self.assertIn("no people", low)
            self.assertIn("no human figures", low)
            self.assertIn("no silhouettes", low)
            self.assertIn("no animals", low)
            self.assertIn("no birds", low)
            self.assertIn("no insects", low)
            self.assertIn("no text, no watermark, no letters", low)

        # Zero-LLM planner in Luktham mode must also enforce nature prefix + hard exclusion
        zero_llm = eng._plan_visual_prompts_zero_llm(3, is_landscape=True, is_luktham_nature=True)
        self.assertEqual(len(zero_llm), 3)
        for zp in zero_llm:
            low = zp.lower()
            self.assertIn("oil pastel and oil painting illustration", low)
            self.assertIn("no people", low)
            self.assertIn("no animals", low)

    def test_non_luktham_tripitaka_prompts_remain_unchanged(self):
        import dharma_pure_60s_engine as pure_eng
        import gemini_client

        captured_llm_prompts = []

        def fake_rot(prompt, **kwargs):
            captured_llm_prompts.append(str(prompt))
            val = [
                "ancient Indian forest monastery grove with sacred Bodhi tree and glowing clay oil lamp",
                "quiet lotus pond inside sandstone temple courtyard at dusty-indigo twilight",
            ]
            return "", {"ok": True, "value": val, "model": "mock-gemini"}

        with mock.patch.object(pure_eng, "_get_gemini_keys", return_value=["AIzaFakeKey1"]), \
                mock.patch.object(gemini_client, "generate_content_with_rotation", side_effect=fake_rot):
            trip_prompts = eng._v126_plan_scene_matched_prompts(
                ["พระผู้มีพระภาคประทับ ณ พระเชตวัน", "พระองค์ตรัสสอนเรื่องสติ"],
                [10.0, 10.0],
                2,
                pure_eng,
                is_landscape=True,
                is_book=False,
                is_luktham_nature=False,
            )

        self.assertEqual(len(captured_llm_prompts), 1)
        self.assertIn("Tripitaka", captured_llm_prompts[0])
        self.assertNotIn("ZERO HUMANS", captured_llm_prompts[0])
        for tp in trip_prompts:
            self.assertIn("ancient Indian forest monastery", tp)
            self.assertIn("saffron-ochre traditional robes", tp)
            self.assertNotIn("no animals, no birds", tp.lower())

    def test_vision_qc_rubric_luktham_vs_non_luktham(self):
        import audiobook_qc_agent as qc_ag

        with tempfile.TemporaryDirectory() as td:
            shot_p = Path(td) / "shot_01.jpg"
            Image.new("RGB", (640, 360), (140, 170, 130)).save(shot_p, format="JPEG")

            captured_prompts = []
            repair_flux_prompts = []

            def fake_rot(parts=None, **kwargs):
                txt = str((parts or [{}])[0].get("text") or "")
                captured_prompts.append(txt)
                # Round 1 flags shot 1 so repair prompt composition is also verified
                if len(captured_prompts) == 1:
                    return "", {
                        "ok": True,
                        "value": [{"shot": 1, "reason": "human silhouette detected", "fix_prompt": "calm sunlit meadow with wildflowers"}],
                        "model": "mock-vision",
                    }
                return "", {"ok": True, "value": [], "model": "mock-vision"}

            class FakeSMC:
                def generate_flux_image_failfast(self, prompt, out_p, size, idx, timeout, fb):
                    repair_flux_prompts.append(str(prompt))
                    Image.new("RGB", size, (160, 180, 140)).save(out_p, format="JPEG")
                    return True

            # 1) is_luktham_nature=True: must forbid humans/animals/photorealism, NOT fail for lacking characters, and never mention clothing in repairs
            with mock.patch.object(qc_ag, "generate_content_with_rotation", side_effect=fake_rot):
                res_luk = qc_ag.qc_and_repair_shots_vision(
                    [shot_p],
                    ["แม่ตอบลูกเรื่องใจสงบ"],
                    f"wide 16:9 panoramic landscape, {eng.LUKTHAM_NATURE_HARD_EXCLUSION}",
                    f"{eng.LUKTHAM_NATURE_STYLE_PREFIX}, misty hills, {eng.LUKTHAM_NATURE_HARD_EXCLUSION}",
                    is_book=True,
                    width=1280,
                    height=720,
                    keys=["AIzaFakeKey1"],
                    smc=FakeSMC(),
                    max_rounds=2,
                    is_luktham_nature=True,
                )
            self.assertEqual(res_luk["status"], "OK")
            luk_rubric = captured_prompts[0].lower()
            self.assertIn("zero humans", luk_rubric)
            self.assertIn("zero animals", luk_rubric)
            self.assertIn("photorealistic", luk_rubric)
            self.assertIn("do not fail images for lacking characters", luk_rubric)
            self.assertEqual(len(repair_flux_prompts), 1)
            rep_low = repair_flux_prompts[0].lower()
            self.assertIn("oil pastel and oil painting illustration", rep_low)
            self.assertIn("no people", rep_low)
            self.assertIn("no animals", rep_low)
            self.assertNotIn("cotton clothing", rep_low)
            self.assertNotIn("robes", rep_low)

            # 2) is_luktham_nature=False (Tripitaka): existing rubric and saffron-robe guard remain untouched
            captured_prompts.clear()
            repair_flux_prompts.clear()
            with mock.patch.object(qc_ag, "generate_content_with_rotation", side_effect=fake_rot):
                qc_ag.qc_and_repair_shots_vision(
                    [shot_p],
                    ["พระสูตรโบราณ"],
                    "ancient Indian forest monastery, no text, no watermark, no letters",
                    "ancient Indian forest clearing, no text, no watermark, no letters",
                    is_book=False,
                    width=1280,
                    height=720,
                    keys=["AIzaFakeKey1"],
                    smc=FakeSMC(),
                    max_rounds=2,
                    is_luktham_nature=False,
                )
            non_luk_rubric = captured_prompts[0]
            self.assertIn("People/monks are ALLOWED", non_luk_rubric)
            self.assertNotIn("ZERO HUMANS & ZERO ANIMALS", non_luk_rubric)
            self.assertEqual(len(repair_flux_prompts), 1)
            self.assertIn("saffron-ochre traditional robes", repair_flux_prompts[0])

    def test_udana_uid_formatting_parsing_and_sc_data_vagga_fallback(self):
        import tripitaka_84000_engine as trip_eng

        self.assertEqual(trip_eng.format_sutta_uid("ud", 1), "ud1.1")
        self.assertEqual(trip_eng.format_sutta_uid("ud", 10), "ud1.10")
        self.assertEqual(trip_eng.format_sutta_uid("ud", 11), "ud2.1")
        self.assertEqual(trip_eng.format_sutta_uid("ud", 13), "ud2.3")
        self.assertEqual(trip_eng.format_sutta_uid("ud", 80), "ud8.10")
        self.assertEqual(trip_eng.format_sutta_uid("mn", 1), "mn1")
        self.assertEqual(trip_eng.format_sutta_uid("dn", 16), "dn16")
        self.assertEqual(trip_eng.format_sutta_uid("iti", 5), "iti5")

        base_cursor = dict(trip_eng.DEFAULT_CURSOR)
        with mock.patch.dict(os.environ, {}, clear=False):
            nk, num, part, _ed, _note = trip_eng.parse_target_sutta("ud2.3", "", base_cursor)
            self.assertEqual((nk, num, part), ("ud", 13, 1))

            nk2, num2, part2, _, _ = trip_eng.parse_target_sutta("ud2.3:2", "", base_cursor)
            self.assertEqual((nk2, num2, part2), ("ud", 13, 2))

            nk3, num3, part3, _, _ = trip_eng.parse_target_sutta("https://suttacentral.net/ud1.1/th/siam_rath", "", base_cursor)
            self.assertEqual((nk3, num3, part3), ("ud", 1, 1))

        # Verify GitHub sc-data fallback tries kn/ud/vagga2/ud2.3.html
        tried_urls = []
        thai_body = "<article><h1>ทัณฑสูตร</h1><p>" + ("ข้าพเจ้าได้สดับมาอย่างนี้ สมัยหนึ่งพระผู้มีพระภาคประทับอยู่ ณ พระเชตวัน " * 5) + "</p></article>"

        def fake_get(url, headers=None, timeout=None):
            tried_urls.append(url)
            if "/kn/ud/vagga2/ud2.3.html" in url:
                return mock.Mock(status_code=200, text=thai_body)
            return mock.Mock(status_code=404, text="")

        with mock.patch.object(trip_eng.requests, "get", side_effect=fake_get):
            res = trip_eng._fetch_sutta_from_suttacentral("ud2.3")
        self.assertEqual(res["uid"], "ud2.3")
        self.assertTrue(any("/kn/ud/vagga2/ud2.3.html" in u for u in tried_urls))

    def test_grounded_sutta_storytelling_cfg_and_fallback(self):
        import dharma_pure_60s_engine as pure_eng
        import gemini_client

        clean_env = {k: v for k, v in os.environ.items() if k not in ("GITHUB_EVENT_PATH", "SUTTA_SCRIPT_MODE", "INPUT_SCRIPT_MODE")}
        with mock.patch.dict(os.environ, {**clean_env, "SUTTA_SCRIPT_MODE": "✨ ดึงเป๊ะ + เจาะเกลาเล่าเรื่อง (GROUNDED_STORYTELLING)"}, clear=True):
            self.assertEqual(eng.resolve_runtime_cfg()["sutta_script_mode"], "GROUNDED_STORYTELLING")
        with mock.patch.dict(os.environ, {**clean_env, "SUTTA_SCRIPT_MODE": "VERBATIM"}, clear=True):
            self.assertEqual(eng.resolve_runtime_cfg()["sutta_script_mode"], "VERBATIM")

        sample_thai = "ครั้งหนึ่งพระผู้มีพระภาคประทับอยู่ ณ พระเชตวัน อารามของอนาถบิณฑิกเศรษฐี ใกล้เมืองสาวัตถี " * 6
        raw_src = "ข้าพเจ้าได้สดับมาอย่างนี้ สมัยหนึ่งพระผู้มีพระภาคประทับอยู่ ณ พระเชตวัน..."

        def fake_rot_ok(prompt, **kwargs):
            val = kwargs["validator"]("### บทนำ\n- **เล่าเรื่อง**: " + sample_thai + " พระองค์ทรงชี้ถึงความไม่ประมาท")
            self.assertTrue(val[0])
            return "", {"ok": True, "value": val[1], "model": "mock-gemini"}

        with mock.patch.object(pure_eng, "_get_gemini_keys", return_value=["AIzaFakeKey1"]), \
                mock.patch.object(gemini_client, "generate_content_with_rotation", side_effect=fake_rot_ok):
            story, ok = eng._build_grounded_sutta_storytelling(raw_src, "ud1.1", "โพธิสูตรที่ 1", "Paṭhamabodhisutta", "", pure_eng)
        self.assertTrue(ok)
        self.assertNotIn("###", story)
        self.assertNotIn("**", story)
        self.assertNotIn("ทรงชี้ถึง", story)

        # Failure falls back cleanly to verbatim source text
        with mock.patch.object(pure_eng, "_get_gemini_keys", return_value=["AIzaFakeKey1"]), \
                mock.patch.object(gemini_client, "generate_content_with_rotation", return_value=("", {"ok": False, "error": "quota"})):
            fb_txt, ok_fb = eng._build_grounded_sutta_storytelling(raw_src, "ud1.1", "โพธิสูตรที่ 1", "", "", pure_eng)
        self.assertFalse(ok_fb)
        self.assertEqual(fb_txt, raw_src)


class TestRound1MultiChannelFactory(unittest.TestCase):
    def _env(self, **kw):
        base = {k: v for k, v in os.environ.items() if k not in (
            "SOURCE_MODE", "TOPIC_PROMPT", "EXECUTION_STAGE", "CEFR_LEVEL", "PIPELINE_MODE", "DRIVE_SUBFOLDER")}
        base.update(kw)
        return mock.patch.dict(os.environ, base, clear=True)

    def test_tiers_exported(self):
        self.assertEqual(gc.TIER_STORY_SCRIPT, ("gemini-4-helium", "gemini-3.8-flash", "gemini-3.1-flash-lite", "gemini-2.5-flash"))
        self.assertEqual(gc.TIER_VISION_QC, ("gemini-4-helium", "gemini-3.8-flash", "gemini-3.1-flash-lite", "gemini-2.5-flash"))
        self.assertEqual(gc.TIER_PROMPT_BATCH[0], "gemini-3.8-flash")
        self.assertEqual(len(gc.TIER_PROMPT_BATCH), 4)

    def test_new_modes_resolve(self):
        for mode in ("PROMPT_HISTORY", "DUAL_EN_AB"):
            with self._env(SOURCE_MODE=mode):
                self.assertEqual(eng.resolve_runtime_cfg([])["source_mode"], mode)
                self.assertTrue(eng.should_handle_current_run())

    def test_english_parser_strips_labels_and_wraps_on_words(self):
        raw = "A: Good morning, how are you?\nB: Speaker A: I am fine.\nSpeaker B: A good walk helps."
        turns = eng.parse_english_ab_dialogue(raw)
        self.assertTrue(turns)
        for _, t in turns:
            self.assertFalse(re.match(r"^(Speaker\s+)?[AB]\s*:", t))
        self.assertTrue(any(t.startswith("A good walk") for _, t in turns))
        text = "This is a reasonably long English subtitle sentence about extraordinary everyday conversations"
        words = set(text.split())
        cues = eng._split_english_sub_cues(text, 30)
        self.assertGreater(len(cues), 1)
        self.assertEqual(" ".join(cues).split(), text.split())
        for cue in cues:
            self.assertTrue(set(cue.split()) <= words)
            plain = re.sub(r"<[^>]+>", " ", eng._format_english_sub_two_lines(cue))
            self.assertTrue(set(plain.split()) <= words)

    def test_cursor_rules(self):
        self.assertFalse(eng.should_advance_topic_cursor({"topic_prompt": "x", "exec_stage": "FULL_VIDEO"}))
        self.assertFalse(eng.should_advance_topic_cursor({"topic_prompt": "", "exec_stage": "DRAFT"}))
        self.assertFalse(eng.should_advance_topic_cursor({"topic_prompt": "", "exec_stage": "SCRIPT_ONLY_REVIEW"}))
        self.assertTrue(eng.should_advance_topic_cursor({"topic_prompt": "", "exec_stage": "FULL_VIDEO"}))
        import json
        with tempfile.TemporaryDirectory() as td:
            cp = Path(td) / "c.json"
            cp.write_text(json.dumps({"index": 0, "episode_no": 1, "topics": ["Topic number one"]}), encoding="utf-8")
            self.assertFalse(eng.advance_and_save_channel_cursor(cp, {"index": 0, "episode_no": 1}, {"topic_prompt": "", "exec_stage": "DRAFT"}, "E", "t"))
            self.assertEqual(json.loads(cp.read_text(encoding="utf-8"))["index"], 0)
            self.assertTrue(eng.advance_and_save_channel_cursor(cp, {"index": 0, "episode_no": 1}, {"topic_prompt": "", "exec_stage": "FULL_VIDEO"}, "E", "t"))
            self.assertEqual(json.loads(cp.read_text(encoding="utf-8"))["index"], 1)

    def test_cursor_replenish_and_failfast(self):
        import json
        pure = mock.Mock()
        pure._get_gemini_keys.return_value = ["k"]
        fresh = [{"title": f"Fresh history topic {i}", "era": "x", "focus": "y"} for i in range(10)]
        with tempfile.TemporaryDirectory() as td:
            cp = Path(td) / "c.json"
            cp.write_text(json.dumps({"index": 1, "episode_no": 2, "topics": [{"title": "Old topic one", "era": "", "focus": ""}]}), encoding="utf-8")
            with mock.patch.object(gc, "generate_content_with_rotation", return_value=("", {"ok": True, "value": fresh, "model": "m"})):
                topic, data, _ = eng.select_topic_for_channel("PROMPT_HISTORY", {"topic_prompt": ""}, pure, cursor_path=cp)
            self.assertEqual(len(data["topics"]), 11)
            self.assertEqual(topic["title"], "Fresh history topic 0")
            with mock.patch.object(gc, "generate_content_with_rotation", return_value=("", {"ok": False, "error": "boom"})):
                with self.assertRaises(RuntimeError):
                    eng.select_topic_for_channel("PROMPT_HISTORY", {"topic_prompt": ""}, pure, cursor_path=cp)

    def test_cursor_seed_files(self):
        import json
        h = json.loads((ROOT / "episodes/history_topics_cursor.json").read_text(encoding="utf-8"))
        e = json.loads((ROOT / "episodes/english_dialogue_cursor.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(h["topics"]), 15)
        self.assertGreaterEqual(len(e["topics"]), 15)
        self.assertTrue(all(t["cefr_level"] in ("A2", "B1", "B2") for t in e["topics"]))

    def test_drive_subfolder_env(self):
        with self._env(DRIVE_SUBFOLDER="05_ประวัติศาสตร์_ยาว_YT"):
            self.assertEqual(dds.resolve_drive_subfolder("TRIPITAKA_SERIES", "ud1.1"), "05_ประวัติศาสตร์_ยาว_YT")
        with self._env():
            self.assertTrue(dds.resolve_drive_subfolder("TRIPITAKA_SERIES", "ud1.1"))

    def test_qc_profile_signatures(self):
        import inspect
        for fn in (qc._analyze_wav_health, qc._vision_inspect_grid, qc.qc_and_repair_shots_vision, qc.qc_and_repair_audio_segments):
            p = inspect.signature(fn).parameters.get("qc_profile")
            self.assertIsNotNone(p)
            self.assertEqual(p.default, "")

    def test_workflow_gates(self):
        import yaml
        wf = ROOT / ".github/workflows"
        scheduled = (
            ("history_longform.yml", "ENABLE_HISTORY_LONGFORM"),
            ("english_dialogue_ab.yml", "ENABLE_ENGLISH_DIALOGUE_AB"),
            ("tripitaka_series.yml", "ENABLE_TRIPITAKA_UD"),
            ("arcade_asmr_factory.yml", "ENABLE_ARCADE_ASMR"),
            ("psych_comedy_2d.yml", "ENABLE_PSYCH_COMEDY_2D"),
            ("dharma_friends_2d.yml", "ENABLE_DHARMA_FRIENDS_2D"),
            ("shadian_2d_story.yml", "ENABLE_SHADIAN_2D"),
            ("auto_compilation.yml", "ENABLE_AUTO_COMPILATION"),
            ("auto_anime_factory.yml", "ENABLE_ANIME_FACTORY"),
        )
        for name, var in scheduled:
            txt = (wf / name).read_text(encoding="utf-8")
            self.assertIn("vars.MASTER_ENABLED == 'true'", txt, name)
            self.assertIn(f"vars.{var} == 'true'", txt, name)
        self.assertNotIn("|| true", (wf / "history_longform.yml").read_text(encoding="utf-8").split("Commit Cursor")[1])
        ctl = yaml.safe_load((wf / "automation_controller.yml").read_text(encoding="utf-8"))
        opts = ctl[True]["workflow_dispatch"]["inputs"]["channel"]["options"]
        self.assertIn("⚡ สวิตช์หลักทั้งโรงงาน (Master)", opts)
        self.assertEqual(len(opts), 10)
        # No duplicate leading workflow numbers (e.g. 91 vs 93)
        wf_nums = []
        for yml in sorted(wf.glob("*.yml")):
            doc = yaml.safe_load(yml.read_text(encoding="utf-8"))
            m_num = re.match(r"^(\d+)\s", str(doc.get("name") or ""))
            self.assertIsNotNone(m_num, f"Missing numeric prefix in {yml.name}")
            wf_nums.append(m_num.group(1))
        self.assertEqual(len(wf_nums), len(set(wf_nums)), f"Duplicate workflow numbers found: {wf_nums}")
        fetch_doc = yaml.safe_load((wf / "fetch_free_media.yml").read_text(encoding="utf-8"))
        self.assertEqual(fetch_doc["name"], "93 📥 โหลดคลังภาพ/เสียงฟรี (Pixabay + Freesound)")


class TestRound2Channels(unittest.TestCase):
    def test_profile_loader(self):
        import channel_profile_loader as cpl
        for n in ("PSYCH_COMEDY", "DHARMA_CAST_B", "SHADIAN_2D"):
            prof = cpl.load_channel_profile(n)
            self.assertTrue(prof.get("drive_subfolder"), n)
        self.assertEqual(cpl.load_channel_profile("psych_comedy")["drive_subfolder"], "05_จิตวิทยาเรื่องรอบตัว_2D")
        self.assertEqual(cpl.load_channel_profile("dharma_cast_b")["drive_subfolder"], "06_ธรรมะ2D_เณรน้อย_พี่ธรรม")
        self.assertEqual(cpl.load_channel_profile("shadian_2d")["drive_subfolder"], "07_นิทาน2D_Shadian")
        self.assertEqual(cpl.load_channel_profile(""), {})
        self.assertEqual(cpl.load_channel_profile("NOPE"), {})
        self.assertEqual(cpl.apply_profile_to_topic({}, "x"), "x")
        self.assertIn("แนวช่อง", cpl.apply_profile_to_topic(cpl.load_channel_profile("PSYCH_COMEDY"), ""))

    def test_expression_generator(self):
        import generate_character_expressions as gce
        calls = []

        def fake(prompt, out_path, target_size=None, shot_idx=1, seed=None, **kw):
            calls.append((prompt, seed))
            Image.new("RGB", (8, 8), "white").save(out_path)
            return True

        with tempfile.TemporaryDirectory() as td:
            files = gce.generate_all("ton_psych", "red hoodie, black hair", None, "", Path(td), fake)
            self.assertEqual(sorted(p.name for p in files), sorted(f"ton_psych_{m}.png" for m in ("happy", "shock", "angry", "sad", "think", "point")))
        self.assertEqual(len(calls), 6)
        self.assertEqual({sd for _, sd in calls}, {gce.default_seed("ton_psych")})
        self.assertTrue(all("red hoodie, black hair" in pr and pr.endswith("generous margins") for pr, _ in calls))
        with self.assertRaises(ValueError):
            gce.generate_all("bad id!", "x", None, "", Path(tempfile.gettempdir()), fake)

    def _bundle(self, td, secs=6.0, amp=0.4):
        proj = Path(td) / "_hf_project"
        proj.mkdir()
        wav = proj / "master_audio.wav"
        _write_sine_wav(wav, secs, amp=amp)
        (proj / "meta.json").write_text('{"audio_wav": "%s", "title": "t"}' % str(wav).replace("\\", "/"), encoding="utf-8")
        (proj / "index.html").write_text("<html>characters/ton.png</html>", encoding="utf-8")
        return proj

    def _char(self, d, name="ton", alpha=True):
        d.mkdir(exist_ok=True)
        im = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        for x in range(16, 48):
            for y in range(16, 48):
                im.putpixel((x, y), (200, 50, 50, 255))
        (im if alpha else im.convert("RGB")).save(d / f"{name}.png")

    def test_qc_2d_bundle(self):
        import qc_2d_bundle as q
        with tempfile.TemporaryDirectory() as td:
            proj = self._bundle(td)
            cdir = Path(td) / "chars"
            self._char(cdir)
            with mock.patch.dict(os.environ, {"USE_GITHUB_CHARACTERS": "true"}):
                self.assertEqual(q.run_qc(proj, cdir), [])
                self._char(cdir, alpha=False)
                self.assertTrue(any("alpha" in e for e in q.run_qc(proj, cdir)))
            wav = proj / "master_audio.wav"
            _write_sine_wav(wav, 6.0, amp=0.0)
            self.assertTrue(any("silent" in e for e in q.run_qc(proj)))
            _write_sine_wav(wav, 1.0)
            self.assertTrue(any("too short" in e for e in q.run_qc(proj)))
            wav.unlink()
            self.assertTrue(any("audio missing" in e for e in q.run_qc(proj)))
            (proj / "meta.json").write_text("", encoding="utf-8")
            self.assertTrue(any("meta.json" in e for e in q.run_qc(proj)))

    def test_new_workflows(self):
        import yaml
        wf = ROOT / ".github/workflows"
        for name, var in (("psych_comedy_2d.yml", "ENABLE_PSYCH_COMEDY_2D"), ("dharma_friends_2d.yml", "ENABLE_DHARMA_FRIENDS_2D"), ("shadian_2d_story.yml", "ENABLE_SHADIAN_2D")):
            txt = (wf / name).read_text(encoding="utf-8")
            self.assertIn(f"vars.{var} == 'true'", txt)
            self.assertLess(txt.index("qc_2d_bundle.py"), txt.index("hf_render_runner.mjs"))
            self.assertIn("CHANNEL_PROFILE:", txt)
            yaml.safe_load(txt)

    def test_workflow_python_scripts_exist(self):
        wf_dir = ROOT / ".github/workflows"
        pat = re.compile(r"\bpython3?\s+(scripts/[^\s\"'`|;&)]+)")
        missing = []
        found_any = False
        for yml in sorted(wf_dir.glob("*.yml")):
            txt = yml.read_text(encoding="utf-8")
            for m in pat.finditer(txt):
                found_any = True
                rel_path = m.group(1)
                if not (ROOT / rel_path).is_file():
                    missing.append(f"{yml.name}: {rel_path}")
        self.assertTrue(found_any, "Expected at least one python scripts/* invocation in workflows")
        self.assertEqual(missing, [], f"Missing scripts referenced in workflows: {missing}")


class Round3Tests(unittest.TestCase):
    def test_chapters(self):
        import auto_compile_longform as acl
        self.assertEqual(acl.format_chapter_timestamp(0), "00:00:00")
        self.assertEqual(acl.format_chapter_timestamp(3725), "01:02:05")
        txt = acl.build_chapters_text([("A", 65.0), ("B", 3600.0), ("C", 10)])
        self.assertEqual(txt.splitlines(), ["00:00:00 A", "00:01:05 B", "01:01:05 C"])

    def test_filter_compatible(self):
        import auto_compile_longform as acl
        p = {"vcodec": "h264", "width": 1280, "height": 720, "fps": 30.0, "acodec": "aac", "sample_rate": "44100", "duration": 5}
        bad_fps = dict(p, fps=24.0)
        bad_res = dict(p, width=720, height=1280)
        kept, skipped = acl.filter_compatible_clips([("a", p), ("b", bad_fps), ("c", dict(p)), ("d", bad_res), ("e", None)])
        self.assertEqual([n for n, _ in kept], ["a", "c"])
        self.assertEqual(sorted(skipped), ["b", "d", "e"])

    def test_sync_filter_and_skip(self):
        import subprocess
        import sync_repo_to_drive as srd
        self.assertTrue(srd.is_syncable("scripts/x.py", 100))
        self.assertFalse(srd.is_syncable("a/b.mp4", 100))
        self.assertFalse(srd.is_syncable("a/b.wav"))
        self.assertFalse(srd.is_syncable("node_modules/x.js"))
        self.assertFalse(srd.is_syncable("big.json", 2 * 1024 * 1024))
        env = {k: v for k, v in os.environ.items() if k != "SYNC_DRIVE_GAS_URL"}
        r = subprocess.run([sys.executable, str(SCRIPTS / "sync_repo_to_drive.py")], env=env, capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(r.returncode, 0)


class TestDriveSubfoldersAndUploadReliability(unittest.TestCase):
    def _clean_env(self, **extra):
        base = {k: v for k, v in os.environ.items() if k not in ("DRIVE_SUBFOLDER", "STORY_MODE", "GITHUB_EVENT_PATH")}
        base.update(extra)
        return mock.patch.dict(os.environ, base, clear=True)

    def test_resolve_drive_subfolder_all_11_channels_and_drafts(self):
        cases = [
            # 01
            ("AUDIOBOOK", "", "01_ลูกถามแม่ตอบ_หนังสือเสียง"),
            ("DUAL_MOM_SON", "", "01_ลูกถามแม่ตอบ_หนังสือเสียง"),
            ("", "BOOK-CH01", "01_ลูกถามแม่ตอบ_หนังสือเสียง"),
            # 02
            ("TRIPITAKA_SERIES", "", "02_พระไตรปิฎก_SuttaCentral"),
            ("GROUNDED_STORYTELLING", "", "02_พระไตรปิฎก_SuttaCentral"),
            ("", "TIPITAKA-ud1.1", "02_พระไตรปิฎก_SuttaCentral"),
            # 03
            ("HISTORY_LONGFORM", "", "03_ประวัติศาสตร์ยาว_YouTube"),
            ("PROMPT_HISTORY", "", "03_ประวัติศาสตร์ยาว_YouTube"),
            ("", "HIST-001", "03_ประวัติศาสตร์ยาว_YouTube"),
            # 04
            ("ENGLISH_DIALOGUE_AB", "", "04_บทสนทนาอังกฤษ_AB"),
            ("DUAL_EN_AB", "", "04_บทสนทนาอังกฤษ_AB"),
            ("", "ENAB-001", "04_บทสนทนาอังกฤษ_AB"),
            # 05
            ("PSYCH_COMEDY_2D", "", "05_จิตวิทยาเรื่องรอบตัว_2D"),
            ("", "PSYCH-01", "05_จิตวิทยาเรื่องรอบตัว_2D"),
            # 06
            ("DHARMA_FRIENDS_2D", "", "06_ธรรมะ2D_เณรน้อย_พี่ธรรม"),
            ("WALK_TON_FRIEND", "", "06_ธรรมะ2D_เณรน้อย_พี่ธรรม"),
            ("COMIC_TON_FRIEND", "", "06_ธรรมะ2D_เณรน้อย_พี่ธรรม"),
            ("WALK_NEN_DHARMA", "", "06_ธรรมะ2D_เณรน้อย_พี่ธรรม"),
            # 07
            ("SHADIAN_ASSET_DIRECTOR", "", "07_นิทาน2D_Shadian"),
            ("SHADIAN_2D", "", "07_นิทาน2D_Shadian"),
            ("", "SHADIAN-07", "07_นิทาน2D_Shadian"),
            # 08
            ("ARCADE_ASMR", "", "08_เกมฟิสิกส์_ASMR"),
            ("PHYSICS_ASMR", "", "08_เกมฟิสิกส์_ASMR"),
            ("", "ARCADE-08", "08_เกมฟิสิกส์_ASMR"),
            # 09
            ("AUTO_ANIME", "", "09_อนิเมะเรื่องยาว_ตำนานลึกลับ"),
            ("ANIME", "", "09_อนิเมะเรื่องยาว_ตำนานลึกลับ"),
            ("ANIME_MYSTERY_LEGEND", "", "09_อนิเมะเรื่องยาว_ตำนานลึกลับ"),
            ("", "ANIME_EP12", "09_อนิเมะเรื่องยาว_ตำนานลึกลับ"),
            # 10
            ("DHARMA_60S_PURE", "", "10_Dharma_Studio_รันมือ"),
            ("CLASSIC_STORY_PREMIUM", "", "10_Dharma_Studio_รันมือ"),
            ("HOOK_TRIPITAKA", "", "10_Dharma_Studio_รันมือ"),
            ("SURREAL_DHARMA_ART", "", "10_Dharma_Studio_รันมือ"),
            ("TON_FREESTYLE_TALK", "", "10_Dharma_Studio_รันมือ"),
            # 92
            ("AUTO_COMPILATION", "", "92_รวมคลิปรายสัปดาห์"),
            ("", "COMPILATION_WEEK1", "92_รวมคลิปรายสัปดาห์"),
        ]
        with self._clean_env():
            seen_folders = set()
            for mode, ep, expected in cases:
                with self.subTest(mode=mode, ep=ep):
                    got = dds.resolve_drive_subfolder(mode, ep)
                    self.assertEqual(got, expected)
                    seen_folders.add(got)
            self.assertEqual(len(seen_folders), 11)
            # Every folder has a unique leading numeric prefix
            prefixes = [f.split("_", 1)[0] for f in seen_folders]
            self.assertEqual(len(prefixes), len(set(prefixes)))

            # _DRAFT routing appends /Drafts
            self.assertEqual(
                dds.resolve_drive_subfolder("AUDIOBOOK", "BOOK-CH1_DRAFT_999"),
                "01_ลูกถามแม่ตอบ_หนังสือเสียง/Drafts",
            )
            self.assertEqual(
                dds.resolve_drive_subfolder("TRIPITAKA_SERIES", "TIPITAKA-ud1_DRAFT"),
                "02_พระไตรปิฎก_SuttaCentral/Drafts",
            )

        # Even with DRIVE_SUBFOLDER env override, _DRAFT routes into /Drafts
        with self._clean_env(DRIVE_SUBFOLDER="01_ลูกถามแม่ตอบ_หนังสือเสียง"):
            self.assertEqual(
                dds.resolve_drive_subfolder("AUDIOBOOK", "BOOK-CH2_DRAFT_12345"),
                "01_ลูกถามแม่ตอบ_หนังสือเสียง/Drafts",
            )
            self.assertEqual(
                dds.resolve_drive_subfolder("AUDIOBOOK", "BOOK-CH2"),
                "01_ลูกถามแม่ตอบ_หนังสือเสียง",
            )

    def test_upload_mp4_to_drive_retries_timeout_and_uses_tuple_timeout(self):
        timeouts_seen = []
        sleeps = []
        ok_resp = mock.Mock(status_code=200, text="ok")
        ok_resp.json.return_value = {"ok": True, "file_url": "https://drive.google.com/file/d/xyz/view"}

        attempts = {"n": 0}

        def fake_post(url, json=None, timeout=None):
            attempts["n"] += 1
            timeouts_seen.append(timeout)
            if attempts["n"] == 1:
                raise TimeoutError("The write operation timed out")
            if attempts["n"] == 2:
                raise dds.requests.exceptions.ConnectionError("reset by peer")
            return ok_resp

        with tempfile.TemporaryDirectory() as td:
            mp4 = Path(td) / "clip.mp4"
            mp4.write_bytes(b"\x00" * 100_000)
            with self._clean_env(DHARMA_GAS_URL="https://gas.invalid/exec"), \
                    mock.patch.object(dds.requests, "post", side_effect=fake_post), \
                    mock.patch.object(dds.time, "sleep", side_effect=lambda s: sleeps.append(s)):
                url = dds.upload_mp4_to_drive("BOOK-01_DRAFT_77", mp4, story_mode="AUDIOBOOK")

        self.assertEqual(url, "https://drive.google.com/file/d/xyz/view")
        self.assertEqual(attempts["n"], 3)
        self.assertEqual(sleeps, [5, 15])
        self.assertEqual(timeouts_seen, [(30, 300), (30, 300), (30, 300)])

    def test_send_telegram_video_retries_write_timeout_and_returns_false_without_crashing(self):
        timeouts_seen = []
        sleeps = []

        def always_timeout(url, data=None, files=None, timeout=None):
            timeouts_seen.append(timeout)
            raise TimeoutError("The write operation timed out")

        with tempfile.TemporaryDirectory() as td:
            mp4 = Path(td) / "clip.mp4"
            mp4.write_bytes(b"\x00" * 100_000)
            with mock.patch.object(smc, "ffprobe_video_meta", return_value=(1280, 720, 60)), \
                    mock.patch.object(smc, "make_tg_thumbnail", return_value=None), \
                    mock.patch.object(smc.requests, "post", side_effect=always_timeout), \
                    mock.patch.object(smc.time, "sleep", side_effect=lambda s: sleeps.append(s)):
                ok = smc.send_telegram_video(mp4, "caption", "tok123", "chat456")

        self.assertFalse(ok)
        self.assertEqual(timeouts_seen, [(30, 300), (30, 300), (30, 300)])
        self.assertEqual(sleeps, [5, 15])

    def test_thai_inputs_resolve_in_audiobook_engine_via_event_json(self):
        import json as _json
        with tempfile.TemporaryDirectory() as td:
            ev_p = Path(td) / "event.json"
            ev_p.write_text(_json.dumps({
                "inputs": {
                    "mode": "🎬 ตัวจริงพากย์เสียง (ใช้ภาพจากร่าง)",
                    "audio_source": "🎙️ ElevenLabs เสียงแม่-ลูกจริง",
                    "aspect_ratio": "📱 แนวตั้ง 9:16 (Shorts/Reels)",
                    "clip_length": "🎬 คลิปยาว 10 นาที (แนะนำ)",
                    "voice_mode": "👩 เสียงแม่คนเดียว",
                    "tg_target": "📖 กลุ่มพระไตรปิฎก",
                    "cefr_level": "📕 ระดับสูง B2",
                    "execution_stage": "🧪 โหมดร่าง (เช็กภาพก่อน)",
                }
            }), encoding="utf-8")
            with self._clean_env(GITHUB_EVENT_PATH=str(ev_p)):
                cfg = eng.resolve_runtime_cfg([])
        self.assertEqual(cfg["pipeline_mode"], "FINAL")
        self.assertEqual(cfg["audio_source"], "elevenlabs")
        self.assertEqual(cfg["aspect_ratio"], "9:16")
        self.assertEqual(cfg["clip_length"], "LONG_10M")
        self.assertEqual(cfg["voice_mode"], "SINGLE_MOM")
        self.assertEqual(cfg["tg_target"], "TRIPITAKA")
        self.assertEqual(cfg["cefr_level"], "B2")
        self.assertEqual(cfg["exec_stage"], "DRAFT")


if __name__ == "__main__":
    unittest.main(verbosity=2)
