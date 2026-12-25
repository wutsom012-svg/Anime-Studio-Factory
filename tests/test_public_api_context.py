# -*- coding: utf-8 -*-
"""Unit tests (mocked HTTP) and opt-in --live tests for public_api_context & fetch_free_media_assets.

Runs cleanly under both `pytest tests/test_public_api_context.py` and
`python3 -m unittest discover -s tests -v` (zero real network calls by default).
Pass `--live` (with pytest or `python3 tests/test_public_api_context.py --live`)
to run opt-in live API checks.
"""
from __future__ import annotations

import io
import json
import os
import socket
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import fetch_free_media_assets as fma  # noqa: E402
import public_api_context as pac  # noqa: E402

EXPECTED_UA = "AnimeStudioFactory/1.0 (https://github.com/wutsom012-svg/Anime-Studio-Factory)"


def _is_live_enabled() -> bool:
    return os.getenv("ASF_LIVE_API_TESTS", "").strip().lower() in ("1", "true", "yes") or ("--live" in sys.argv)


class _FakeHTTPResponse:
    """Minimal context-manager response mimicking urllib.request.urlopen."""

    def __init__(self, body: bytes, status: int = 200):
        self._buf = io.BytesIO(body)
        self.status = status

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def getcode(self) -> int:
        return self.status

    def __enter__(self) -> "_FakeHTTPResponse":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False


def _json_response(obj: object, status: int = 200) -> _FakeHTTPResponse:
    return _FakeHTTPResponse(json.dumps(obj).encode("utf-8"), status=status)


def _http_error(code: int, url: str = "https://example.test/") -> urllib.error.HTTPError:
    return urllib.error.HTTPError(url=url, code=code, msg=f"HTTP {code}", hdrs=None, fp=io.BytesIO(b""))


class TestPublicApiContextMocked(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.cache_file = Path(self._tmp.name) / "asf_public_api_cache.json"
        self._cache_patch = mock.patch.object(pac, "CACHE_PATH", self.cache_file)
        self._cache_patch.start()

    def tearDown(self) -> None:
        self._cache_patch.stop()
        self._tmp.cleanup()

    def test_wikipedia_on_this_day_defaults_to_bkk_date_and_caches(self) -> None:
        fake_bkk_now = datetime(2026, 12, 26, 1, 15, 0, tzinfo=timezone(timedelta(hours=7)))
        seen_requests = []

        def fake_urlopen(req, timeout=None):
            seen_requests.append((req.full_url, req.get_header("User-agent"), timeout))
            return _json_response(
                {
                    "events": [
                        {
                            "year": 1991,
                            "text": "Historic event A",
                            "pages": [
                                {
                                    "normalizedtitle": "Event A",
                                    "extract": "Summary A",
                                    "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Event_A"}},
                                }
                            ],
                        },
                        {"year": 1980, "text": "Historic event B", "pages": []},
                        {"year": 1970, "text": "Historic event C", "pages": []},
                    ]
                }
            )

        with mock.patch.object(pac, "_now_bkk", return_value=fake_bkk_now), mock.patch(
            "urllib.request.urlopen", side_effect=fake_urlopen
        ):
            first = pac.fetch_wikipedia_on_this_day(limit=2)
            second = pac.fetch_wikipedia_on_this_day(limit=3)

        self.assertEqual(len(first), 2)
        self.assertEqual(first[0]["year"], 1991)
        self.assertEqual(first[0]["text"], "Historic event A")
        self.assertEqual(first[0]["pages"][0]["title"], "Event A")
        # Second call hits 24h disk cache (0 additional HTTP calls) and slices cached full list
        self.assertEqual(len(second), 3)
        self.assertEqual(len(seen_requests), 1)
        url, ua, timeout = seen_requests[0]
        self.assertEqual(url, "https://en.wikipedia.org/api/rest_v1/feed/onthisday/events/12/26")
        self.assertEqual(ua, EXPECTED_UA)
        self.assertEqual(timeout, 5)
        # Verify cache file timestamp is UTC+7
        cache_data = json.loads(self.cache_file.read_text(encoding="utf-8"))
        self.assertIn("+07:00", cache_data["wiki:onthisday:12:26"]["fetched_at"])

    def test_wikipedia_on_this_day_fail_open_errors(self) -> None:
        for side_effect in (
            _http_error(404),
            _http_error(429),
            _http_error(504),
            TimeoutError("timed out"),
            socket.timeout("timed out"),
            _FakeHTTPResponse(b"{not valid json"),
        ):
            with self.subTest(error=repr(side_effect)):
                with mock.patch("urllib.request.urlopen", side_effect=lambda req, timeout=None, se=side_effect: (_ for _ in ()).throw(se) if isinstance(se, BaseException) else se):
                    res = pac.fetch_wikipedia_on_this_day(month=1, day=1, limit=5)
                self.assertEqual(res, [])

    def test_wikipedia_summary_200_and_error_cases(self) -> None:
        seen = []

        def fake_urlopen(req, timeout=None):
            seen.append((req.full_url, req.get_header("User-agent"), timeout))
            return _json_response(
                {
                    "title": "Gautama Buddha",
                    "description": "Founder of Buddhism",
                    "extract": "Siddhartha Gautama was an ancient Indian ascetic.",
                    "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Gautama_Buddha"}},
                    "thumbnail": {"source": "https://upload.wikimedia.org/thumb.jpg"},
                }
            )

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            summary = pac.fetch_wikipedia_summary("Gautama Buddha")

        self.assertIsNotNone(summary)
        self.assertEqual(summary["title"], "Gautama Buddha")
        self.assertIn("Siddhartha", summary["extract"])
        self.assertEqual(seen[0][0], "https://en.wikipedia.org/api/rest_v1/page/summary/Gautama%20Buddha")
        self.assertEqual(seen[0][1], EXPECTED_UA)
        self.assertEqual(seen[0][2], 5)

        # Error codes must return None without raising
        for err in (_http_error(404), _http_error(429), _http_error(504), TimeoutError("timeout")):
            with self.subTest(err=repr(err)):
                with mock.patch("urllib.request.urlopen", side_effect=err):
                    self.assertIsNone(pac.fetch_wikipedia_summary("Missing Topic"))

    def test_met_public_domain_art_uses_v11_caps_at_5_and_filters(self) -> None:
        called_urls = []

        def fake_urlopen(req, timeout=None):
            self.assertEqual(req.get_header("User-agent"), EXPECTED_UA)
            self.assertEqual(timeout, 5)
            url = req.full_url
            called_urls.append(url)
            if "/v1.1/search" in url:
                # 8 IDs returned, but code must check at most 5
                return _json_response({"total": 8, "objectIDs": [101, 102, 103, 104, 105, 106, 107, 108]})
            if url.endswith("/objects/101"):
                raise _http_error(404, url)
            if url.endswith("/objects/102"):
                return _json_response({"objectID": 102, "title": "Non-PD", "isPublicDomain": False, "primaryImageSmall": "https://img/102.jpg"})
            if url.endswith("/objects/103"):
                return _json_response({"objectID": 103, "title": "No-Img", "isPublicDomain": True, "primaryImageSmall": ""})
            if url.endswith("/objects/104"):
                return _json_response({"objectID": 104, "title": "Lotus Scroll", "artistDisplayName": "Master A", "isPublicDomain": True, "primaryImageSmall": "https://img/104.jpg"})
            if url.endswith("/objects/105"):
                return _json_response({"objectID": 105, "title": "Temple Bell", "artistDisplayName": "Master B", "isPublicDomain": True, "primaryImageSmall": "https://img/105.jpg"})
            raise AssertionError(f"Should never fetch beyond first 5 IDs: {url}")

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            artworks = pac.fetch_met_public_domain_art("lotus temple", limit=3)

        self.assertEqual(len(artworks), 2)
        self.assertEqual([a["objectID"] for a in artworks], [104, 105])
        self.assertTrue(all(a["isPublicDomain"] is True and a["primaryImageSmall"] for a in artworks))
        # Search MUST use v1.1 (never v1/search)
        self.assertIn("/public/collection/v1.1/search?", called_urls[0])
        self.assertIn("isPublicDomain=true", called_urls[0])
        self.assertIn("hasImages=true", called_urls[0])
        # 1 search call + at most 5 object calls = 6 total
        self.assertEqual(len(called_urls), 6)

    def test_met_public_domain_art_fail_open(self) -> None:
        for err in (_http_error(404), _http_error(429), _http_error(504), TimeoutError("timeout")):
            with self.subTest(err=repr(err)):
                with mock.patch("urllib.request.urlopen", side_effect=err):
                    self.assertEqual(pac.fetch_met_public_domain_art("buddha", limit=3), [])

    def test_jikan_200_and_429_504_stale_cache_immediate_fallback(self) -> None:
        # 1) Prime cache with a stale (>24h) entry
        stale_items = [{"mal_id": 1, "title": "Cached Anime", "score": 8.9}]
        self.cache_file.write_text(
            json.dumps(
                {
                    "jikan:top_airing:5": {
                        "fetched_at": "2026-12-20T01:00:00+07:00",
                        "fetched_ts": time.time() - (48 * 3600),
                        "data": stale_items,
                    }
                }
            ),
            encoding="utf-8",
        )

        # On 429 or 504 -> must return stale cache immediately WITHOUT sleeping/retrying
        for code in (429, 504):
            with self.subTest(status=code):
                with mock.patch("urllib.request.urlopen", side_effect=_http_error(code)) as mock_open, mock.patch.object(
                    pac.time, "sleep"
                ) as mock_sleep:
                    res = pac.fetch_trending_anime_jikan(limit=5)
                self.assertEqual(res, stale_items)
                self.assertEqual(mock_open.call_count, 1)
                mock_sleep.assert_not_called()

        # Without cache -> 429/504/timeout return [] immediately
        self.cache_file.unlink()
        for err in (_http_error(429), _http_error(504), TimeoutError("timeout")):
            with self.subTest(no_cache_err=repr(err)):
                with mock.patch("urllib.request.urlopen", side_effect=err), mock.patch.object(pac.time, "sleep") as mock_sleep:
                    self.assertEqual(pac.fetch_trending_anime_jikan(limit=5), [])
                mock_sleep.assert_not_called()

    def test_jikan_retries_after_half_second_on_503_then_succeeds(self) -> None:
        calls = {"n": 0}

        def fake_urlopen(req, timeout=None):
            self.assertEqual(req.get_header("User-agent"), EXPECTED_UA)
            self.assertEqual(timeout, 5)
            self.assertEqual(req.full_url, "https://api.jikan.moe/v4/top/anime?filter=airing&limit=3")
            calls["n"] += 1
            if calls["n"] == 1:
                raise _http_error(503, req.full_url)
            return _json_response(
                {
                    "data": [
                        {
                            "mal_id": 999,
                            "title": "Solo Leveling",
                            "title_english": "Solo Leveling",
                            "score": 8.7,
                            "episodes": 12,
                            "status": "Currently Airing",
                            "synopsis": "Hunter rises.",
                            "url": "https://myanimelist.net/anime/999",
                            "genres": [{"name": "Action"}],
                        }
                    ]
                }
            )

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen), mock.patch.object(pac.time, "sleep") as mock_sleep:
            res = pac.fetch_trending_anime_jikan(limit=3)

        self.assertEqual(calls["n"], 2)
        mock_sleep.assert_called_once_with(0.5)
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["title"], "Solo Leveling")
        self.assertEqual(res[0]["genres"], ["Action"])


class TestFetchFreeMediaAssetsMocked(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.out_dir = Path(self._tmp.name) / "downloads"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_missing_api_keys_exit_gracefully_with_env_var_notice(self) -> None:
        for source, env_var in (("pixabay", "PIXABAY_API_KEY"), ("freesound", "FREESOUND_API_KEY")):
            with self.subTest(source=source):
                buf = io.StringIO()
                with mock.patch.dict(os.environ, {env_var: ""}, clear=False), mock.patch(
                    "urllib.request.urlopen"
                ) as mock_open, redirect_stdout(buf):
                    rc = fma.main(["--source", source, "--query", "rain", "--out", str(self.out_dir)])
                self.assertEqual(rc, 0)
                mock_open.assert_not_called()
                out = buf.getvalue()
                self.assertIn(env_var, out)
                self.assertIn("+07:00", out)

    def test_pixabay_photo_and_video_download_locally(self) -> None:
        seen_urls = []

        def fake_urlopen(req, timeout=None):
            url = req.full_url
            seen_urls.append(url)
            self.assertEqual(req.get_header("User-agent"), EXPECTED_UA)
            if url.startswith("https://pixabay.com/api/videos/"):
                return _json_response(
                    {
                        "hits": [
                            {
                                "id": 77,
                                "tags": "forest rain",
                                "user": "creator_v",
                                "pageURL": "https://pixabay.com/videos/77/",
                                "videos": {"medium": {"url": "https://cdn.pixabay.test/video_77.mp4"}},
                            }
                        ]
                    }
                )
            if url.startswith("https://pixabay.com/api/"):
                return _json_response(
                    {
                        "hits": [
                            {
                                "id": 55,
                                "tags": "sunset mountain",
                                "user": "creator_p",
                                "pageURL": "https://pixabay.com/photos/55/",
                                "largeImageURL": "https://cdn.pixabay.test/photo_55.jpg",
                            }
                        ]
                    }
                )
            if url.endswith("photo_55.jpg"):
                return _FakeHTTPResponse(b"\xff\xd8\xffFAKEJPEGDATA", status=200)
            if url.endswith("video_77.mp4"):
                return _FakeHTTPResponse(b"\x00\x00\x00\x18ftypmp42FAKEVIDEO", status=200)
            raise _http_error(404, url)

        with mock.patch.dict(os.environ, {"PIXABAY_API_KEY": "test-px-key"}, clear=False), mock.patch(
            "urllib.request.urlopen", side_effect=fake_urlopen
        ):
            rc_photo = fma.main(
                ["--source", "pixabay", "--type", "photo", "--query", "sunset", "--limit", "1", "--out", str(self.out_dir)]
            )
            rc_video = fma.main(
                ["--source", "pixabay", "--type", "video", "--query", "rain", "--limit", "1", "--out", str(self.out_dir)]
            )

        self.assertEqual(rc_photo, 0)
        self.assertEqual(rc_video, 0)
        downloaded_photos = list(self.out_dir.glob("pixabay_photo_55_*.jpg"))
        downloaded_videos = list(self.out_dir.glob("pixabay_video_77_*.mp4"))
        self.assertEqual(len(downloaded_photos), 1)
        self.assertEqual(len(downloaded_videos), 1)
        self.assertTrue(downloaded_photos[0].read_bytes().startswith(b"\xff\xd8\xff"))
        self.assertIn(b"ftypmp42", downloaded_videos[0].read_bytes())

    def test_freesound_enforces_cc0_filter_downloads_mp3_and_writes_attribution_log(self) -> None:
        captured = {}

        def fake_urlopen(req, timeout=None):
            url = req.full_url
            self.assertEqual(req.get_header("User-agent"), EXPECTED_UA)
            if url.startswith("https://freesound.org/apiv2/search/"):
                captured["url"] = url
                captured["auth"] = req.get_header("Authorization")
                return _json_response(
                    {
                        "results": [
                            {
                                "id": 1001,
                                "name": "Temple Bell Soft",
                                "license": "http://creativecommons.org/publicdomain/zero/1.0/",
                                "duration": 2.4,
                                "previews": {"preview-hq-mp3": "https://cdn.freesound.test/1001-hq.mp3"},
                            },
                            {
                                "id": 1002,
                                "name": "Non CC0 Should Be Ignored",
                                "license": "https://creativecommons.org/licenses/by/4.0/",
                                "duration": 3.0,
                                "previews": {"preview-hq-mp3": "https://cdn.freesound.test/1002-hq.mp3"},
                            },
                        ]
                    }
                )
            if url.endswith("1001-hq.mp3"):
                return _FakeHTTPResponse(b"ID3FAKEMP3BYTES", status=200)
            raise _http_error(404, url)

        with mock.patch.dict(os.environ, {"FREESOUND_API_KEY": "test-fs-key"}, clear=False), mock.patch(
            "urllib.request.urlopen", side_effect=fake_urlopen
        ):
            rc = fma.main(["--source", "freesound", "--query", "bell", "--limit", "5", "--out", str(self.out_dir)])

        self.assertEqual(rc, 0)
        parsed = urllib.parse.parse_qs(urllib.parse.urlsplit(captured["url"]).query)
        self.assertEqual(parsed["filter"], ['license:"Creative Commons 0"'])
        self.assertEqual(parsed["fields"], ["id,name,license,duration,previews"])
        self.assertEqual(captured["auth"], "Token test-fs-key")

        mp3_files = list(self.out_dir.glob("freesound_1001_*.mp3"))
        self.assertEqual(len(mp3_files), 1)
        self.assertEqual(mp3_files[0].read_bytes(), b"ID3FAKEMP3BYTES")
        # Non-CC0 sound must NOT be downloaded
        self.assertEqual(list(self.out_dir.glob("freesound_1002_*.mp3")), [])

        attr_log = self.out_dir / "ATTRIBUTION_LOG.json"
        self.assertTrue(attr_log.exists())
        entries = json.loads(attr_log.read_text(encoding="utf-8"))
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["id"], 1001)
        self.assertEqual(entries[0]["source"], "freesound")
        self.assertEqual(entries[0]["local_file"], mp3_files[0].name)
        self.assertIn("+07:00", entries[0]["downloaded_at"])

    def test_collectors_handle_http_errors_and_timeouts_without_raising(self) -> None:
        for err in (_http_error(404), _http_error(429), _http_error(504), TimeoutError("timeout")):
            with self.subTest(err=repr(err)):
                with mock.patch("urllib.request.urlopen", side_effect=err):
                    self.assertEqual(
                        fma.collect_pixabay("sunset", "photo", 2, self.out_dir, api_key="k"),
                        [],
                    )
                    self.assertEqual(
                        fma.collect_freesound("whoosh", 2, self.out_dir, api_key="k"),
                        [],
                    )


@unittest.skipUnless(_is_live_enabled(), "Pass --live or set ASF_LIVE_API_TESTS=1 to run live API tests")
class TestPublicApiContextLive(unittest.TestCase):
    def test_live_zero_key_endpoints(self) -> None:
        events = pac.fetch_wikipedia_on_this_day(limit=2)
        self.assertIsInstance(events, list)

        summary = pac.fetch_wikipedia_summary("Buddhism")
        self.assertTrue(summary is None or isinstance(summary, dict))

        art = pac.fetch_met_public_domain_art("lotus", limit=2)
        self.assertIsInstance(art, list)
        for item in art:
            self.assertTrue(item.get("isPublicDomain"))
            self.assertTrue(item.get("primaryImageSmall"))

        anime = pac.fetch_trending_anime_jikan(limit=2)
        self.assertIsInstance(anime, list)


class TestPipelinePublicApiWiring(unittest.TestCase):
    def test_history_grounding_opt_in_and_fail_open(self):
        try:
            import tripitaka_audiobook_engine as eng
        except ImportError as exc:
            self.skipTest(f"tripitaka_audiobook_engine deps unavailable: {exc}")

        topic = {"title": "Pompeii", "era": "AD 79", "focus": "Mount Vesuvius"}

        # Disabled via env -> no API calls, returns ""
        with mock.patch.dict(os.environ, {"ENABLE_PUBLIC_API_CONTEXT": "false"}, clear=False):
            with mock.patch.object(pac, "fetch_wikipedia_summary") as m_sum, mock.patch.object(
                pac, "fetch_wikipedia_on_this_day"
            ) as m_otd:
                self.assertEqual(eng._build_history_public_api_grounding(topic), "")
                m_sum.assert_not_called()
                m_otd.assert_not_called()

        # Enabled happy path -> attaches Fact Sheet
        with mock.patch.dict(os.environ, {"ENABLE_PUBLIC_API_CONTEXT": "true"}, clear=False):
            with mock.patch.object(
                pac,
                "fetch_wikipedia_summary",
                return_value={"title": "Pompeii", "extract": "Ancient Roman city buried by Vesuvius."},
            ), mock.patch.object(
                pac,
                "fetch_wikipedia_on_this_day",
                return_value=[{"year": 79, "text": "Mount Vesuvius erupted."}],
            ):
                out = eng._build_history_public_api_grounding(topic)
                self.assertIn("Wikipedia Summary (Pompeii)", out)
                self.assertIn("On This Day [79] Mount Vesuvius erupted.", out)

        # Enabled fail-open (empty or exception) -> returns ""
        with mock.patch.dict(os.environ, {"ENABLE_PUBLIC_API_CONTEXT": "true"}, clear=False):
            with mock.patch.object(pac, "fetch_wikipedia_summary", side_effect=RuntimeError("boom")), mock.patch.object(
                pac, "fetch_wikipedia_on_this_day", return_value=[]
            ):
                self.assertEqual(eng._build_history_public_api_grounding(topic), "")

    def test_anime_inspiration_opt_in_and_fail_open(self):
        try:
            import auto_gen_next_ep as anime_ep
        except ImportError as exc:
            self.skipTest(f"auto_gen_next_ep deps unavailable: {exc}")

        # Disabled via env -> no API calls, returns ""
        with mock.patch.dict(os.environ, {"ENABLE_PUBLIC_API_CONTEXT": "false"}, clear=False):
            with mock.patch.object(pac, "fetch_trending_anime_jikan") as m_jikan:
                self.assertEqual(anime_ep._build_anime_public_api_inspiration(limit=5), "")
                m_jikan.assert_not_called()

        # Enabled happy path -> attaches trending inspiration
        sample = [
            {"title": "Sousou no Frieren", "title_english": "Frieren", "genres": ["Adventure", "Fantasy"], "score": 9.3},
            {"title": "Solo Leveling", "title_english": "", "genres": ["Action"], "score": 8.7},
        ]
        with mock.patch.dict(os.environ, {"ENABLE_PUBLIC_API_CONTEXT": "true"}, clear=False):
            with mock.patch.object(pac, "fetch_trending_anime_jikan", return_value=sample) as m_jikan:
                out = anime_ep._build_anime_public_api_inspiration(limit=5)
                m_jikan.assert_called_once_with(limit=5)
                self.assertIn("Frieren (Adventure, Fantasy | score 9.3)", out)
                self.assertIn("Solo Leveling (Action | score 8.7)", out)

        # Enabled fail-open (empty or exception) -> returns ""
        with mock.patch.dict(os.environ, {"ENABLE_PUBLIC_API_CONTEXT": "true"}, clear=False):
            with mock.patch.object(pac, "fetch_trending_anime_jikan", return_value=[]):
                self.assertEqual(anime_ep._build_anime_public_api_inspiration(limit=5), "")
            with mock.patch.object(pac, "fetch_trending_anime_jikan", side_effect=RuntimeError("boom")):
                self.assertEqual(anime_ep._build_anime_public_api_inspiration(limit=5), "")


if __name__ == "__main__":
    if "--live" in sys.argv:
        os.environ["ASF_LIVE_API_TESTS"] = "1"
        sys.argv = [arg for arg in sys.argv if arg != "--live"]
    unittest.main()
