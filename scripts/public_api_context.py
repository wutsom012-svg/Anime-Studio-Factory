# -*- coding: utf-8 -*-
"""Zero-Key fail-open public API research helpers (Wikipedia REST, The Met v1.1, Jikan v4).

Guarantees:
- Sends User-Agent: AnimeStudioFactory/1.0 (https://github.com/wutsom012-svg/Anime-Studio-Factory)
- 5-second HTTP timeout per request
- 24-hour disk cache at /tmp/asf_public_api_cache.json with stale fallback
- All dates and log timestamps use Asia/Bangkok (UTC+7)
- Fail-open: never raises network, HTTP, or JSON exceptions outside this module
"""
from __future__ import annotations

import json
import os
import socket
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

try:
    from zoneinfo import ZoneInfo

    BKK_TZ = ZoneInfo("Asia/Bangkok")
except Exception:
    BKK_TZ = timezone(timedelta(hours=7))

USER_AGENT = "AnimeStudioFactory/1.0 (https://github.com/wutsom012-svg/Anime-Studio-Factory)"
DEFAULT_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json",
}
HTTP_TIMEOUT_SEC = 5
CACHE_TTL_SEC = 24 * 60 * 60
CACHE_PATH = Path("/tmp/asf_public_api_cache.json")
MET_MAX_OBJECT_CHECKS = 5
JIKAN_RETRY_DELAY_SEC = 0.5

_CACHE_LOCK = threading.Lock()


def _now_bkk() -> datetime:
    return datetime.now(BKK_TZ)


def _log(msg: str) -> None:
    ts = _now_bkk().strftime("%Y-%m-%d %H:%M:%S+07:00")
    print(f"[{ts}] [public_api_context] {msg}", flush=True)


def _load_cache_unlocked() -> dict[str, Any]:
    try:
        if not CACHE_PATH.exists():
            return {}
        raw = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def _save_cache_unlocked(cache: dict[str, Any]) -> None:
    try:
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".asf_cache_", suffix=".tmp", dir=str(CACHE_PATH.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(cache, fh, ensure_ascii=False, indent=2)
            os.replace(tmp_name, CACHE_PATH)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
    except Exception:
        pass


def _cache_get(key: str) -> tuple[Any, bool, bool]:
    """Return (data, is_fresh, has_entry) from disk cache."""
    with _CACHE_LOCK:
        cache = _load_cache_unlocked()
        entry = cache.get(key)
        if not isinstance(entry, dict) or "data" not in entry:
            return None, False, False
        fetched_ts = entry.get("fetched_ts")
        if not isinstance(fetched_ts, (int, float)):
            return entry["data"], False, True
        is_fresh = (time.time() - float(fetched_ts)) < CACHE_TTL_SEC
        return entry["data"], is_fresh, True


def _cache_set(key: str, data: Any) -> None:
    with _CACHE_LOCK:
        cache = _load_cache_unlocked()
        cache[key] = {
            "fetched_at": _now_bkk().isoformat(timespec="seconds"),
            "fetched_ts": time.time(),
            "data": data,
        }
        _save_cache_unlocked(cache)


def _http_get_json(url: str, timeout: float = HTTP_TIMEOUT_SEC) -> tuple[Any, int | None, str | None]:
    """Fetch JSON via urllib with strict User-Agent and timeout. Never raises."""
    req = urllib.request.Request(url, headers=DEFAULT_HEADERS, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", None) or resp.getcode()
            raw = resp.read()
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            return None, status, f"JSON decode error: {exc}"
        return data, status, None
    except urllib.error.HTTPError as exc:
        return None, int(exc.code), f"HTTP {exc.code}"
    except (TimeoutError, socket.timeout):
        return None, None, "timeout"
    except urllib.error.URLError as exc:
        reason = exc.reason
        if isinstance(reason, (TimeoutError, socket.timeout)):
            return None, None, "timeout"
        return None, None, f"URLError: {reason}"
    except Exception as exc:
        return None, None, str(exc)


def fetch_wikipedia_on_this_day(
    month: int | None = None,
    day: int | None = None,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Fetch historical events for MM/DD from Wikipedia REST API (defaults to today in UTC+7)."""
    try:
        if limit <= 0:
            return []
        now = _now_bkk()
        m = now.month if month is None else int(month)
        d = now.day if day is None else int(day)
        if not (1 <= m <= 12 and 1 <= d <= 31):
            return []

        cache_key = f"wiki:onthisday:{m:02d}:{d:02d}"
        cached, is_fresh, has_stale = _cache_get(cache_key)
        if is_fresh and isinstance(cached, list):
            return cached[:limit]

        url = f"https://en.wikipedia.org/api/rest_v1/feed/onthisday/events/{m:02d}/{d:02d}"
        payload, status, err = _http_get_json(url)
        if err or not isinstance(payload, dict):
            _log(f"Wikipedia onthisday {m:02d}/{d:02d} failed ({err})")
            if has_stale and status != 404 and isinstance(cached, list):
                return cached[:limit]
            return []

        raw_events = payload.get("events")
        if not isinstance(raw_events, list):
            return []

        events: list[dict[str, Any]] = []
        for ev in raw_events:
            if not isinstance(ev, dict):
                continue
            pages = []
            for p in (ev.get("pages") or [])[:3]:
                if not isinstance(p, dict):
                    continue
                desktop_url = ""
                content_urls = p.get("content_urls")
                if isinstance(content_urls, dict) and isinstance(content_urls.get("desktop"), dict):
                    desktop_url = str(content_urls["desktop"].get("page") or "")
                pages.append(
                    {
                        "title": str(p.get("normalizedtitle") or p.get("title") or "").strip(),
                        "extract": str(p.get("extract") or "").strip(),
                        "url": desktop_url,
                    }
                )
            events.append(
                {
                    "year": ev.get("year"),
                    "text": str(ev.get("text") or "").strip(),
                    "pages": pages,
                }
            )

        _cache_set(cache_key, events)
        return events[:limit]
    except Exception as exc:
        _log(f"Wikipedia onthisday unexpected error: {exc}")
        return []


def fetch_wikipedia_summary(topic: str) -> dict[str, Any] | None:
    """Fetch a concise Wikipedia REST summary for the given topic."""
    try:
        if not isinstance(topic, str) or not topic.strip():
            return None
        clean_topic = topic.strip()
        cache_key = f"wiki:summary:{clean_topic.lower()}"
        cached, is_fresh, has_stale = _cache_get(cache_key)
        if is_fresh and isinstance(cached, dict):
            return cached

        encoded = urllib.parse.quote(clean_topic, safe="")
        url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{encoded}"
        payload, status, err = _http_get_json(url)
        if err or not isinstance(payload, dict):
            _log(f"Wikipedia summary '{clean_topic}' failed ({err})")
            if has_stale and status != 404 and isinstance(cached, dict):
                return cached
            return None

        desktop_url = ""
        content_urls = payload.get("content_urls")
        if isinstance(content_urls, dict) and isinstance(content_urls.get("desktop"), dict):
            desktop_url = str(content_urls["desktop"].get("page") or "")

        thumb_url = ""
        thumbnail = payload.get("thumbnail")
        if isinstance(thumbnail, dict):
            thumb_url = str(thumbnail.get("source") or "")

        summary = {
            "title": str(payload.get("title") or clean_topic).strip(),
            "description": str(payload.get("description") or "").strip(),
            "extract": str(payload.get("extract") or "").strip(),
            "url": desktop_url,
            "thumbnail": thumb_url,
        }
        _cache_set(cache_key, summary)
        return summary
    except Exception as exc:
        _log(f"Wikipedia summary unexpected error: {exc}")
        return None


def fetch_met_public_domain_art(query: str, limit: int = 3) -> list[dict[str, Any]]:
    """Search The Met Museum API v1.1 for public-domain artworks with images.

    Checks at most 5 candidate object IDs via /public/collection/v1/objects/{id},
    skipping 404s and keeping only items where isPublicDomain is True and
    primaryImageSmall is non-empty.
    """
    try:
        if not isinstance(query, str) or not query.strip() or limit <= 0:
            return []
        clean_query = query.strip()
        cache_key = f"met:art:{clean_query.lower()}:{limit}"
        cached, is_fresh, has_stale = _cache_get(cache_key)
        if is_fresh and isinstance(cached, list):
            return cached[:limit]

        q_encoded = urllib.parse.quote_plus(clean_query)
        search_url = (
            "https://collectionapi.metmuseum.org/public/collection/v1.1/search"
            f"?isPublicDomain=true&hasImages=true&q={q_encoded}"
        )
        search_payload, status, err = _http_get_json(search_url)
        if err or not isinstance(search_payload, dict):
            _log(f"Met v1.1 search '{clean_query}' failed ({err})")
            if has_stale and status != 404 and isinstance(cached, list):
                return cached[:limit]
            return []

        raw_ids = search_payload.get("objectIDs")
        if not isinstance(raw_ids, list) or not raw_ids:
            _cache_set(cache_key, [])
            return []

        results: list[dict[str, Any]] = []
        for oid in raw_ids[:MET_MAX_OBJECT_CHECKS]:
            if len(results) >= limit:
                break
            obj_url = f"https://collectionapi.metmuseum.org/public/collection/v1/objects/{oid}"
            obj_payload, obj_status, obj_err = _http_get_json(obj_url)
            if obj_err or not isinstance(obj_payload, dict):
                if obj_status == 404:
                    continue
                _log(f"Met object {oid} skipped ({obj_err})")
                continue
            if obj_payload.get("isPublicDomain") is not True:
                continue
            primary_small = str(obj_payload.get("primaryImageSmall") or "").strip()
            if not primary_small:
                continue
            results.append(
                {
                    "objectID": obj_payload.get("objectID", oid),
                    "title": str(obj_payload.get("title") or "").strip(),
                    "artistDisplayName": str(obj_payload.get("artistDisplayName") or "").strip(),
                    "objectDate": str(obj_payload.get("objectDate") or "").strip(),
                    "culture": str(obj_payload.get("culture") or "").strip(),
                    "department": str(obj_payload.get("department") or "").strip(),
                    "isPublicDomain": True,
                    "primaryImageSmall": primary_small,
                    "primaryImage": str(obj_payload.get("primaryImage") or "").strip(),
                    "objectURL": str(obj_payload.get("objectURL") or "").strip(),
                }
            )

        _cache_set(cache_key, results)
        return results
    except Exception as exc:
        _log(f"Met public domain art unexpected error: {exc}")
        return []


def fetch_trending_anime_jikan(limit: int = 5) -> list[dict[str, Any]]:
    """Fetch currently airing top anime from Jikan v4.

    Sleeps 0.5s before a retry on transient 500/502/503 responses.
    On HTTP 429 or 504, returns stale cache or [] immediately without retrying.
    """
    try:
        if limit <= 0:
            return []
        cache_key = f"jikan:top_airing:{limit}"
        cached, is_fresh, has_stale = _cache_get(cache_key)
        if is_fresh and isinstance(cached, list):
            return cached[:limit]

        url = f"https://api.jikan.moe/v4/top/anime?filter=airing&limit={int(limit)}"
        payload = None
        status = None
        err = None

        for attempt in range(2):
            payload, status, err = _http_get_json(url)
            if err is None and isinstance(payload, dict):
                break
            if status in (429, 504):
                _log(f"Jikan v4 HTTP {status} -> immediate fail-open (stale={has_stale})")
                return cached[:limit] if (has_stale and isinstance(cached, list)) else []
            if attempt == 0 and status in (500, 502, 503):
                _log(f"Jikan v4 transient HTTP {status} -> retry after {JIKAN_RETRY_DELAY_SEC}s")
                time.sleep(JIKAN_RETRY_DELAY_SEC)
                continue
            break

        if err or not isinstance(payload, dict):
            _log(f"Jikan v4 top anime failed ({err})")
            if has_stale and status != 404 and isinstance(cached, list):
                return cached[:limit]
            return []

        raw_items = payload.get("data")
        if not isinstance(raw_items, list):
            return []

        anime_list: list[dict[str, Any]] = []
        for item in raw_items[:limit]:
            if not isinstance(item, dict):
                continue
            genres = [
                str(g.get("name") or "").strip()
                for g in (item.get("genres") or [])
                if isinstance(g, dict) and g.get("name")
            ]
            anime_list.append(
                {
                    "mal_id": item.get("mal_id"),
                    "title": str(item.get("title") or "").strip(),
                    "title_english": str(item.get("title_english") or "").strip(),
                    "score": item.get("score"),
                    "episodes": item.get("episodes"),
                    "status": str(item.get("status") or "").strip(),
                    "synopsis": str(item.get("synopsis") or "").strip(),
                    "url": str(item.get("url") or "").strip(),
                    "genres": genres,
                }
            )

        _cache_set(cache_key, anime_list)
        return anime_list
    except Exception as exc:
        _log(f"Jikan v4 unexpected error: {exc}")
        return []
