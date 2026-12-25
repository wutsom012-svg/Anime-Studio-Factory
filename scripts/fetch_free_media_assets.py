# -*- coding: utf-8 -*-
"""Offline opt-in media collector for Pixabay (photo/video) and Freesound (CC0 SFX).

Intended for manual local or Colab execution only — never run inside cron workflows.
Downloads assets to local disk (no hotlinking) and writes ATTRIBUTION_LOG.json.
All log and metadata timestamps use Asia/Bangkok (UTC+7).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import sys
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
PIXABAY_PHOTO_URL = "https://pixabay.com/api/"
PIXABAY_VIDEO_URL = "https://pixabay.com/api/videos/"
FREESOUND_SEARCH_URL = "https://freesound.org/apiv2/search/"
FREESOUND_CC0_FILTER = 'license:"Creative Commons 0"'
FREESOUND_FIELDS = "id,name,license,duration,previews"
API_TIMEOUT_SEC = 10
DOWNLOAD_TIMEOUT_SEC = 30


def _now_bkk() -> datetime:
    return datetime.now(BKK_TZ)


def _log(msg: str) -> None:
    ts = _now_bkk().strftime("%Y-%m-%d %H:%M:%S+07:00")
    print(f"[{ts}] [fetch_free_media] {msg}", flush=True)


def _slugify(text: str, fallback: str = "asset", max_len: int = 36) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", (text or "").strip()).strip("_")
    return (cleaned[:max_len] or fallback).lower()


def _http_get_json(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: float = API_TIMEOUT_SEC,
) -> tuple[Any, int | None, str | None]:
    req_headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers, method="GET")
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
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            return None, None, "timeout"
        return None, None, f"URLError: {exc.reason}"
    except Exception as exc:
        return None, None, str(exc)


def _download_file(url: str, dest_path: Path, timeout: float = DOWNLOAD_TIMEOUT_SEC) -> bool:
    """Download remote media file to local disk (never hotlink)."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT}, method="GET")
    tmp_path = dest_path.with_suffix(dest_path.suffix + ".part")
    try:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200) or 200
            if status >= 400:
                return False
            with open(tmp_path, "wb") as out_fh:
                shutil.copyfileobj(resp, out_fh)
        if not tmp_path.exists() or tmp_path.stat().st_size == 0:
            tmp_path.unlink(missing_ok=True)
            return False
        os.replace(tmp_path, dest_path)
        return True
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, socket.timeout, OSError) as exc:
        _log(f"Download failed for {dest_path.name}: {exc}")
        tmp_path.unlink(missing_ok=True)
        return False
    except Exception as exc:
        _log(f"Download unexpected error for {dest_path.name}: {exc}")
        tmp_path.unlink(missing_ok=True)
        return False


def _update_attribution_log(out_dir: Path, new_entries: list[dict[str, Any]]) -> Path:
    """Append/merge downloaded asset metadata into ATTRIBUTION_LOG.json inside out_dir."""
    log_path = out_dir / "ATTRIBUTION_LOG.json"
    existing: list[dict[str, Any]] = []
    if log_path.exists():
        try:
            loaded = json.loads(log_path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                existing = [item for item in loaded if isinstance(item, dict)]
        except Exception:
            existing = []

    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for item in existing + new_entries:
        key = (str(item.get("source") or ""), str(item.get("id") or item.get("local_file") or ""))
        merged[key] = item

    out_dir.mkdir(parents=True, exist_ok=True)
    log_path.write_text(
        json.dumps(list(merged.values()), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return log_path


def _pick_pixabay_url(hit: dict[str, Any], media_type: str) -> tuple[str, str]:
    if media_type == "video":
        videos = hit.get("videos")
        if isinstance(videos, dict):
            for variant in ("medium", "small", "large", "tiny"):
                info = videos.get(variant)
                if isinstance(info, dict):
                    url = str(info.get("url") or "").strip()
                    if url:
                        return url, ".mp4"
        return "", ".mp4"

    url = str(hit.get("largeImageURL") or hit.get("webformatURL") or "").strip()
    ext = Path(urllib.parse.urlsplit(url).path).suffix.lower() if url else ".jpg"
    if ext not in (".jpg", ".jpeg", ".png", ".webp"):
        ext = ".jpg"
    return url, ext


def collect_pixabay(
    query: str,
    media_type: str = "photo",
    limit: int = 5,
    out_dir: Path = Path("assets/broll"),
    api_key: str | None = None,
) -> list[dict[str, Any]]:
    """Search Pixabay photo/video API and download assets locally into out_dir."""
    key = (api_key if api_key is not None else os.getenv("PIXABAY_API_KEY", "")).strip()
    if not key:
        _log("PIXABAY_API_KEY is not set. Please set env var PIXABAY_API_KEY before running --source pixabay.")
        return []
    if not query.strip() or limit <= 0:
        return []

    base_url = PIXABAY_VIDEO_URL if media_type == "video" else PIXABAY_PHOTO_URL
    params: dict[str, Any] = {
        "key": key,
        "q": query.strip(),
        "per_page": max(3, min(int(limit), 200)),
        "safesearch": "true",
    }
    if media_type == "photo":
        params["image_type"] = "photo"

    url = f"{base_url}?{urllib.parse.urlencode(params)}"
    payload, status, err = _http_get_json(url)
    if err or not isinstance(payload, dict):
        _log(f"Pixabay {media_type} search failed (status={status}, error={err})")
        return []

    hits = payload.get("hits")
    if not isinstance(hits, list) or not hits:
        _log(f"Pixabay returned 0 hits for query='{query}'")
        return []

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[dict[str, Any]] = []

    for hit in hits:
        if len(saved) >= limit:
            break
        if not isinstance(hit, dict):
            continue
        asset_id = hit.get("id")
        dl_url, ext = _pick_pixabay_url(hit, media_type)
        if not dl_url:
            continue
        tags_slug = _slugify(str(hit.get("tags") or query), fallback=media_type)
        filename = f"pixabay_{media_type}_{asset_id}_{tags_slug}{ext}"
        dest = out_dir / filename
        if not _download_file(dl_url, dest):
            continue

        entry = {
            "source": "pixabay",
            "media_type": media_type,
            "id": asset_id,
            "tags": str(hit.get("tags") or "").strip(),
            "user": str(hit.get("user") or "").strip(),
            "page_url": str(hit.get("pageURL") or "").strip(),
            "license": "Pixabay Content License",
            "local_file": filename,
            "downloaded_at": _now_bkk().isoformat(timespec="seconds"),
        }
        saved.append(entry)
        _log(f"Saved Pixabay {media_type} -> {dest}")

    if saved:
        _update_attribution_log(out_dir, saved)
    return saved


def _is_cc0_license(license_text: str) -> bool:
    low = (license_text or "").lower()
    return ("creative commons 0" in low) or ("publicdomain/zero" in low) or ("cc0" in low)


def collect_freesound(
    query: str,
    limit: int = 5,
    out_dir: Path = Path("assets/sfx"),
    api_key: str | None = None,
) -> list[dict[str, Any]]:
    """Search Freesound APIv2 strictly filtered to CC0 and download preview MP3s + ATTRIBUTION_LOG.json."""
    key = (api_key if api_key is not None else os.getenv("FREESOUND_API_KEY", "")).strip()
    if not key:
        _log("FREESOUND_API_KEY is not set. Please set env var FREESOUND_API_KEY before running --source freesound.")
        return []
    if not query.strip() or limit <= 0:
        return []

    params = {
        "query": query.strip(),
        "filter": FREESOUND_CC0_FILTER,
        "fields": FREESOUND_FIELDS,
        "page_size": max(1, min(int(limit), 150)),
    }
    url = f"{FREESOUND_SEARCH_URL}?{urllib.parse.urlencode(params)}"
    payload, status, err = _http_get_json(url, headers={"Authorization": f"Token {key}"})
    if err or not isinstance(payload, dict):
        _log(f"Freesound search failed (status={status}, error={err})")
        return []

    results = payload.get("results")
    if not isinstance(results, list) or not results:
        _log(f"Freesound returned 0 CC0 results for query='{query}'")
        return []

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[dict[str, Any]] = []

    for item in results:
        if len(saved) >= limit:
            break
        if not isinstance(item, dict):
            continue
        license_val = str(item.get("license") or "").strip()
        if not _is_cc0_license(license_val):
            continue
        previews = item.get("previews")
        if not isinstance(previews, dict):
            continue
        mp3_url = str(previews.get("preview-hq-mp3") or previews.get("preview-lq-mp3") or "").strip()
        if not mp3_url:
            continue

        sound_id = item.get("id")
        name = str(item.get("name") or f"sound_{sound_id}").strip()
        slug = _slugify(name, fallback="sfx")
        filename = f"freesound_{sound_id}_{slug}.mp3"
        dest = out_dir / filename
        if not _download_file(mp3_url, dest):
            continue

        entry = {
            "source": "freesound",
            "id": sound_id,
            "name": name,
            "license": license_val,
            "duration": item.get("duration"),
            "preview_url": mp3_url,
            "local_file": filename,
            "downloaded_at": _now_bkk().isoformat(timespec="seconds"),
        }
        saved.append(entry)
        _log(f"Saved Freesound CC0 preview -> {dest}")

    if saved:
        log_path = _update_attribution_log(out_dir, saved)
        _log(f"Updated attribution log -> {log_path} ({len(saved)} new item(s))")
    return saved


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Offline opt-in collector for Pixabay (photo/video) and Freesound (CC0 SFX)."
    )
    parser.add_argument("--source", required=True, choices=["pixabay", "freesound"], help="Media source")
    parser.add_argument(
        "--type",
        dest="media_type",
        choices=["photo", "video"],
        default="photo",
        help="Pixabay media type (photo or video)",
    )
    parser.add_argument("--query", required=True, help="Search query")
    parser.add_argument("--limit", type=int, default=5, help="Maximum number of files to download")
    parser.add_argument(
        "--out",
        type=str,
        default=None,
        help="Output directory (defaults to assets/broll/ for pixabay, assets/sfx/ for freesound)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.source == "pixabay":
        api_key = os.getenv("PIXABAY_API_KEY", "").strip()
        if not api_key:
            _log(
                "Missing environment variable PIXABAY_API_KEY. "
                "Set PIXABAY_API_KEY to enable Pixabay downloads. Exiting gracefully."
            )
            return 0
        out_dir = Path(args.out) if args.out else Path("assets/broll")
        collect_pixabay(
            query=args.query,
            media_type=args.media_type,
            limit=args.limit,
            out_dir=out_dir,
            api_key=api_key,
        )
        return 0

    if args.source == "freesound":
        api_key = os.getenv("FREESOUND_API_KEY", "").strip()
        if not api_key:
            _log(
                "Missing environment variable FREESOUND_API_KEY. "
                "Set FREESOUND_API_KEY to enable Freesound CC0 downloads. Exiting gracefully."
            )
            return 0
        out_dir = Path(args.out) if args.out else Path("assets/sfx")
        collect_freesound(
            query=args.query,
            limit=args.limit,
            out_dir=out_dir,
            api_key=api_key,
        )
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
