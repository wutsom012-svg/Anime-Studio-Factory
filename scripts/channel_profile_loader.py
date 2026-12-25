# -*- coding: utf-8 -*-
"""Tiny loader for config/channel_profiles.json (additive: empty/unknown name -> {})."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict

PROFILES_PATH = Path(__file__).resolve().parent.parent / "config" / "channel_profiles.json"


def load_channel_profile(name: str = "", path: Path | None = None) -> Dict[str, Any]:
    key = str(name or "").strip().upper()
    if not key:
        return {}
    try:
        data = json.loads(Path(path or PROFILES_PATH).read_text(encoding="utf-8"))
    except Exception:
        return {}
    prof = data.get(key) if isinstance(data, dict) else None
    return dict(prof) if isinstance(prof, dict) else {}


def active_profile() -> Dict[str, Any]:
    """Profile selected by the CHANNEL_PROFILE env var ({} when unset)."""
    return load_channel_profile(os.environ.get("CHANNEL_PROFILE", ""))


def apply_profile_to_topic(profile: Dict[str, Any], user_topic: str = "") -> str:
    """Merge profile guidance with the user's topic. No profile -> user topic unchanged."""
    topic = str(user_topic or "").strip()
    if not profile:
        return topic
    guide = str(profile.get("topic_guidance") or "").strip()
    if not guide:
        return topic
    if topic:
        return f"{topic}\n\n[แนวช่อง] {guide}"
    return f"[แนวช่อง] {guide}"
