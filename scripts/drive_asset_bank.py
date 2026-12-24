# -*- coding: utf-8 -*-
# Anime-Studio-Factory V9.3 — Unified Drive & Repo Asset Bank Scanner (scripts/drive_asset_bank.py)
from __future__ import annotations

import argparse
import base64
import json
import os
import random
import re
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

# ปลอดภัยทั้งตอนรันเป็นไฟล์ .py ปกติ และตอนรัน/ทดสอบใน Jupyter/Colab
if "__file__" in globals():
    REPO_ROOT = Path(__file__).resolve().parent.parent
elif Path("/content/Anime-Studio-Factory").exists():
    REPO_ROOT = Path("/content/Anime-Studio-Factory").resolve()
else:
    REPO_ROOT = Path.cwd().resolve()

DEFAULT_CATALOG_PATH = REPO_ROOT / "assets" / "asset_catalog.json"
DEFAULT_CACHE_DIR = REPO_ROOT / "_asset_cache"

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".svg"}
LEGACY_BG_RE = re.compile(r"^(?:bg|scene|shot|img)[_-]?\d+(?:[_-]s?\d+)*$", re.IGNORECASE)

REPO_SCAN_MAP = [
    ("characters", "dharma", REPO_ROOT / "assets" / "characters"),
    ("characters", "github", REPO_ROOT / "assets" / "characters_github" / "active_rig"),
    ("characters", "anime_ref", REPO_ROOT / "assets" / "chars" / "anime"),
    ("characters", "dharma_ref", REPO_ROOT / "assets" / "chars" / "dharma"),
    ("characters", "custom", REPO_ROOT / "assets" / "asset_bank" / "characters"),
    ("backgrounds", "shared", REPO_ROOT / "assets" / "backgrounds"),
    ("backgrounds", "shared", REPO_ROOT / "assets" / "asset_bank" / "backgrounds"),
    ("props", "shared", REPO_ROOT / "assets" / "props"),
    ("props", "shared", REPO_ROOT / "assets" / "asset_bank" / "props"),
    ("comic_fx", "comic", REPO_ROOT / "assets" / "comic_fx"),
]

TIME_TAGS = ("day", "night", "sunset", "evening", "morning", "dawn", "rain", "dark")


def parse_semantic_metadata(file_name: str, category: str, parent_hint: str = "", domain: str = "") -> Dict[str, Any]:
    p = Path(file_name)
    stem = p.stem
    low_stem = stem.lower()
    is_legacy = bool(LEGACY_BG_RE.match(low_stem))

    clean_stem = re.sub(r"^(bg|prop|char|fx)[_-]+", "", low_stem)
    tokens = [t for t in re.split(r"[^a-z0-9\u0E00-\u0E7F]+", clean_stem) if t and not t.isdigit()]

    lighting = next((t for t in tokens if t in TIME_TAGS), "neutral")
    meta: Dict[str, Any] = {
        "name": p.name,
        "stem": stem,
        "category": category,
        "tags": list(dict.fromkeys(tokens)),
        "lighting": lighting,
        "is_legacy_name": is_legacy,
    }

    if category == "characters":
        pose_suffixes = ("_idle", "_step", "_talk", "_blink", "_walk", "_run", "_angry", "_shock", "_smirk", "_back", "_front", "_closeup", "_grab", "_ko")
        if domain in ("anime_ref", "dharma_ref"):
            actor = low_stem
            pose = "ref"
        elif parent_hint and parent_hint.lower() not in ("characters", "active_rig", "anime", "dharma", "raw"):
            actor = parent_hint.lower()
            pose = low_stem
        elif any(low_stem.endswith(suf) for suf in pose_suffixes):
            idx_u = low_stem.rfind("_")
            actor = low_stem[:idx_u]
            pose = low_stem[idx_u + 1 :]
        else:
            actor = low_stem
            pose = "idle"
        meta["actor"] = actor
        meta["pose"] = pose
        meta["angle"] = "back" if "back" in low_stem else ("closeup" if "closeup" in low_stem else "front")
    elif category == "props":
        meta["layer"] = "foreground"

    return meta


class GoogleDriveClient:
    DRIVE_API = "https://www.googleapis.com/drive/v3"
    UPLOAD_API = "https://www.googleapis.com/upload/drive/v3/files"

    def __init__(self) -> None:
        self.access_token: str = self._resolve_access_token()

    @property
    def is_ready(self) -> bool:
        return bool(self.access_token)

    def _resolve_access_token(self) -> str:
        direct = os.environ.get("GDRIVE_ACCESS_TOKEN", "").strip()
        if direct:
            return direct

        rt = os.environ.get("GDRIVE_REFRESH_TOKEN", "").strip()
        cid = os.environ.get("GDRIVE_CLIENT_ID", "").strip()
        csec = os.environ.get("GDRIVE_CLIENT_SECRET", "").strip()
        if rt and cid and csec:
            try:
                r = requests.post(
                    "https://oauth2.googleapis.com/token",
                    data={
                        "client_id": cid,
                        "client_secret": csec,
                        "refresh_token": rt,
                        "grant_type": "refresh_token",
                    },
                    timeout=20,
                )
                if r.status_code == 200 and r.json().get("access_token"):
                    return str(r.json()["access_token"])
            except Exception as ex:
                print(f"⚠️ [Drive Auth] refresh_token failed: {str(ex)[:80]}", flush=True)

        sa_raw = (
            os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
            or os.environ.get("GDRIVE_SERVICE_ACCOUNT_JSON", "").strip()
        )
        if sa_raw:
            try:
                from google.oauth2 import service_account
                from google.auth.transport.requests import Request as GoogleAuthRequest

                info = json.loads(sa_raw) if sa_raw.startswith("{") else json.loads(Path(sa_raw).read_text(encoding="utf-8"))
                creds = service_account.Credentials.from_service_account_info(
                    info, scopes=["https://www.googleapis.com/auth/drive"]
                )
                creds.refresh(GoogleAuthRequest())
                if creds.token:
                    return str(creds.token)
            except Exception as ex:
                print(f"⚠️ [Drive Auth] service_account skip: {str(ex)[:80]}", flush=True)

        return ""

    def _headers(self) -> Dict[str, str]:
        return {"Authorization": f"Bearer {self.access_token}"}

    def list_children(self, folder_id: str) -> List[Dict[str, Any]]:
        if not self.is_ready or not folder_id:
            return []
        results: List[Dict[str, Any]] = []
        page_token = ""
        q = f"'{folder_id}' in parents and trashed = false"
        while True:
            params: Dict[str, Any] = {
                "q": q,
                "fields": "nextPageToken, files(id, name, mimeType, size, modifiedTime)",
                "pageSize": 100,
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
            }
            if page_token:
                params["pageToken"] = page_token
            r = requests.get(f"{self.DRIVE_API}/files", headers=self._headers(), params=params, timeout=25)
            if r.status_code != 200:
                print(f"⚠️ [Drive List] HTTP {r.status_code}: {r.text[:120]}", flush=True)
                break
            data = r.json()
            results.extend(data.get("files") or [])
            page_token = data.get("nextPageToken") or ""
            if not page_token:
                break
        return results

    def scan_folder_recursive(self, root_folder_id: str, max_depth: int = 3) -> List[Dict[str, Any]]:
        collected: List[Dict[str, Any]] = []

        def _walk(fid: str, rel_parts: List[str], depth: int) -> None:
            if depth > max_depth:
                return
            for item in self.list_children(fid):
                mime = str(item.get("mimeType") or "")
                name = str(item.get("name") or "")
                if mime == "application/vnd.google-apps.folder":
                    _walk(str(item["id"]), rel_parts + [name], depth + 1)
                else:
                    if Path(name).suffix.lower() in IMAGE_EXTS:
                        collected.append({
                            "drive_id": str(item["id"]),
                            "name": name,
                            "rel_path": "/".join(rel_parts + [name]),
                            "folder_parts": rel_parts,
                            "size_bytes": int(item.get("size") or 0),
                            "modified_time": str(item.get("modifiedTime") or ""),
                        })

        _walk(root_folder_id, [], 0)
        return collected

    def download_file(self, file_id: str, dest_path: Path) -> bool:
        if not self.is_ready or not file_id:
            return False
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        r = requests.get(
            f"{self.DRIVE_API}/files/{file_id}",
            headers=self._headers(),
            params={"alt": "media", "supportsAllDrives": "true"},
            timeout=45,
        )
        if r.status_code == 200 and len(r.content) > 200:
            dest_path.write_bytes(r.content)
            return True
        return False

    def rename_file(self, file_id: str, new_name: str) -> bool:
        if not self.is_ready or not file_id:
            return False
        r = requests.patch(
            f"{self.DRIVE_API}/files/{file_id}",
            headers={**self._headers(), "Content-Type": "application/json"},
            params={"supportsAllDrives": "true"},
            json={"name": new_name},
            timeout=20,
        )
        return r.status_code == 200

    def upload_image(self, local_path: Path, parent_folder_id: str, target_name: str = "") -> Optional[str]:
        if not self.is_ready or not parent_folder_id or not local_path.exists():
            return None
        boundary = "asf_v93_boundary_7719"
        fname = target_name or local_path.name
        mime = "image/png" if fname.lower().endswith(".png") else "image/jpeg"
        meta_json = json.dumps({"name": fname, "parents": [parent_folder_id]}, ensure_ascii=False).encode("utf-8")
        img_bytes = local_path.read_bytes()
        body = (
            f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode("utf-8")
            + meta_json
            + f"\r\n--{boundary}\r\nContent-Type: {mime}\r\n\r\n".encode("utf-8")
            + img_bytes
            + f"\r\n--{boundary}--\r\n".encode("utf-8")
        )
        r = requests.post(
            f"{self.UPLOAD_API}?uploadType=multipart&supportsAllDrives=true",
            headers={**self._headers(), "Content-Type": f"multipart/related; boundary={boundary}"},
            data=body,
            timeout=60,
        )
        if r.status_code in (200, 201):
            return str(r.json().get("id") or "")
        return None


def _infer_category_from_parts(parts: List[str], filename: str) -> str:
    joined = "/".join(parts).lower()
    low_fn = filename.lower()
    if any(k in joined for k in ("character", "actor", "rig", "hero", "villain", "char")):
        return "characters"
    if any(k in joined for k in ("prop", "foreground", "desk", "counter", "overlay")):
        return "props"
    if any(k in joined for k in ("comic_fx", "sticker", "sfx_svg", "effect")):
        return "comic_fx"
    if any(k in joined for k in ("background", "bg", "location", "scene", "rnd-")):
        return "backgrounds"
    if low_fn.startswith(("prop_", "fg_")):
        return "props"
    return "backgrounds"


def scan_repo_assets(repo_root: Path = REPO_ROOT) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    seen_rel: set = set()
    for category, domain, base_dir in REPO_SCAN_MAP:
        target_dir = base_dir if repo_root == REPO_ROOT else (repo_root / base_dir.relative_to(REPO_ROOT))
        if not target_dir.exists():
            continue
        for fp in sorted(target_dir.rglob("*")):
            if not fp.is_file() or fp.suffix.lower() not in IMAGE_EXTS or fp.stat().st_size < 150:
                continue
            rel = str(fp.relative_to(repo_root)).replace("\\", "/")
            if rel in seen_rel:
                continue
            seen_rel.add(rel)
            meta = parse_semantic_metadata(fp.name, category=category, parent_hint=fp.parent.name, domain=domain)
            meta.update({"source": "repo", "domain": domain, "local_path": rel, "drive_id": "", "size_bytes": fp.stat().st_size})
            entries.append(meta)
    return entries


def scan_mounted_drive_folder(mount_dir: Path) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    if not mount_dir or not mount_dir.exists():
        return entries
    for fp in sorted(mount_dir.rglob("*")):
        if not fp.is_file() or fp.suffix.lower() not in IMAGE_EXTS or fp.stat().st_size < 150:
            continue
        rel_parts = list(fp.relative_to(mount_dir).parts[:-1])
        category = _infer_category_from_parts(rel_parts, fp.name)
        meta = parse_semantic_metadata(fp.name, category=category, parent_hint=fp.parent.name, domain="drive")
        meta.update({
            "source": "drive_mount",
            "domain": "drive",
            "local_path": str(fp),
            "drive_id": "",
            "drive_rel_path": "/".join(rel_parts + [fp.name]),
            "size_bytes": fp.stat().st_size,
        })
        entries.append(meta)
    return entries


def scan_drive_api_folder(folder_id: str, client: Optional[GoogleDriveClient] = None) -> List[Dict[str, Any]]:
    drv = client or GoogleDriveClient()
    if not drv.is_ready or not folder_id:
        return []
    entries: List[Dict[str, Any]] = []
    for item in drv.scan_folder_recursive(folder_id):
        parts = item.get("folder_parts") or []
        category = _infer_category_from_parts(parts, item["name"])
        parent_hint = parts[-1] if parts else ""
        meta = parse_semantic_metadata(item["name"], category=category, parent_hint=parent_hint, domain="drive")
        meta.update({
            "source": "drive_api",
            "domain": "drive",
            "local_path": "",
            "drive_id": item["drive_id"],
            "drive_rel_path": item["rel_path"],
            "size_bytes": item["size_bytes"],
            "modified_time": item["modified_time"],
        })
        entries.append(meta)
    return entries


def build_asset_catalog(
    repo_root: Path = REPO_ROOT,
    drive_folder_id: str = "",
    drive_mount_dir: Optional[Path] = None,
    out_path: Optional[Path] = DEFAULT_CATALOG_PATH,
) -> Dict[str, Any]:
    fid = drive_folder_id or os.environ.get("GDRIVE_ASSET_BANK_FOLDER_ID", "").strip()
    mnt = drive_mount_dir
    if mnt is None and os.environ.get("GDRIVE_MOUNT_DIR", "").strip():
        mnt = Path(os.environ["GDRIVE_MOUNT_DIR"].strip())

    raw_items: List[Dict[str, Any]] = []
    raw_items.extend(scan_repo_assets(repo_root))
    if mnt and mnt.exists():
        raw_items.extend(scan_mounted_drive_folder(mnt))
    if fid:
        raw_items.extend(scan_drive_api_folder(fid))

    characters_by_actor: Dict[str, Dict[str, Dict[str, Any]]] = {}
    backgrounds: List[Dict[str, Any]] = []
    props: List[Dict[str, Any]] = []
    comic_fx: List[Dict[str, Any]] = []
    legacy_unnamed: List[Dict[str, Any]] = []

    for it in raw_items:
        cat = it["category"]
        if it.get("is_legacy_name") and cat == "backgrounds":
            legacy_unnamed.append(it)
        if cat == "characters":
            actor = it.get("actor") or "unknown"
            pose = it.get("pose") or it["stem"]
            characters_by_actor.setdefault(actor, {})
            if pose not in characters_by_actor[actor]:
                characters_by_actor[actor][pose] = it
        elif cat == "backgrounds":
            backgrounds.append(it)
        elif cat == "props":
            props.append(it)
        elif cat == "comic_fx":
            comic_fx.append(it)

    catalog = {
        "version": "v9.3-asset-bank",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "summary": {
            "total_assets": len(raw_items),
            "actors": len(characters_by_actor),
            "character_poses": sum(len(v) for v in characters_by_actor.values()),
            "backgrounds": len(backgrounds),
            "props": len(props),
            "comic_fx": len(comic_fx),
            "legacy_unnamed_bgs": len(legacy_unnamed),
        },
        "characters": characters_by_actor,
        "backgrounds": backgrounds,
        "props": props,
        "comic_fx": comic_fx,
        "legacy_unnamed": legacy_unnamed,
    }

    if out_path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")

    s = catalog["summary"]
    print(
        f"📦 [Asset Bank] สแกนครบ {s['total_assets']} ไฟล์ "
        f"(ตัวละคร {s['actors']} ตัว/{s['character_poses']} ท่า | ฉากหลัง {s['backgrounds']} | "
        f"Props {s['props']} | Comic FX {s['comic_fx']} | ฉากรอตั้งชื่อใหม่ {s['legacy_unnamed_bgs']})",
        flush=True,
    )
    return catalog


def format_catalog_for_prompt(catalog: Dict[str, Any], domain: str = "comic", max_bgs: int = 35) -> str:
    dom = str(domain or "comic").strip().lower()
    if dom == "anime":
        allowed_char_domains = {"anime_ref", "custom", "drive"}
    else:
        allowed_char_domains = {"dharma", "github", "custom", "drive"}

    lines = [f"=== AVAILABLE ASSET BANK (domain={dom} | ตัวละครใช้ซ้ำ 100% | ฉากหลังใช้ซ้ำ ~70% + เจนใหม่ ~30%) ==="]
    chars = catalog.get("characters") or {}
    filtered_chars = {}
    for actor, poses in sorted(chars.items()):
        valid_poses = [
            pose_k for pose_k, info in sorted(poses.items())
            if str(info.get("domain") or "") in allowed_char_domains
        ]
        if valid_poses:
            filtered_chars[actor] = valid_poses

    if filtered_chars:
        lines.append("\n[1. CHARACTERS & POSES]")
        for actor, pose_list in filtered_chars.items():
            lines.append(f"- {actor}: [{', '.join(pose_list)}]")

    bgs = [b for b in (catalog.get("backgrounds") or []) if not b.get("is_legacy_name")]
    if bgs:
        lines.append("\n[2. BACKGROUNDS — ตรงสถานที่ใส่ชื่อไฟล์ใน 'bg'; ไม่มีค่อยใส่ 'bg': 'NEW' + 'bg_prompt' + 'bg_save_name']")
        for b in bgs[:max_bgs]:
            lines.append(f"- {b['name']} (tags: {', '.join(b.get('tags') or [])} | light: {b.get('lighting', 'neutral')})")
    else:
        lines.append("\n[2. BACKGROUNDS — ยังไม่มีฉากแบบ Semantic ให้ใส่ 'bg': 'NEW' + 'bg_prompt' + 'bg_save_name']")

    props = catalog.get("props") or []
    if props:
        lines.append("\n[3. FOREGROUND PROPS — เลเยอร์บังช่วงล่างตัวละคร]")
        for pr in props[:20]:
            lines.append(f"- {pr['name']} (tags: {', '.join(pr.get('tags') or [])})")

    if dom in ("comic", "anime"):
        fxs = catalog.get("comic_fx") or []
        if fxs:
            lines.append(f"\n[4. COMIC FX STICKERS]: {', '.join(f['stem'] for f in fxs[:15])}")

    return "\n".join(lines)


def resolve_asset_to_local(
    query_name: str,
    catalog: Dict[str, Any],
    category: str = "backgrounds",
    actor: str = "",
    repo_root: Path = REPO_ROOT,
    cache_dir: Path = DEFAULT_CACHE_DIR,
    drive_client: Optional[GoogleDriveClient] = None,
) -> Optional[Path]:
    if not query_name or str(query_name).strip().upper() == "NEW":
        return None
    q_low = Path(str(query_name).strip()).name.lower()
    q_stem = Path(q_low).stem

    candidates: List[Dict[str, Any]] = []
    if category == "characters":
        chars = catalog.get("characters") or {}
        if actor and actor.lower() in chars:
            poses = chars[actor.lower()]
            if q_stem in poses:
                candidates.append(poses[q_stem])
            candidates.extend(poses.values())
        else:
            for poses in chars.values():
                candidates.extend(poses.values())
    else:
        candidates = list(catalog.get(category) or [])

    hit = next((c for c in candidates if c.get("name", "").lower() == q_low or c.get("stem", "").lower() == q_stem), None)
    if hit is None:
        q_tokens = {t for t in re.split(r"[^a-z0-9\u0E00-\u0E7F]+", q_stem) if len(t) >= 2 and t != "bg"}
        best_score = 0
        for c in candidates:
            sc = len(q_tokens & set(c.get("tags") or []))
            if sc > best_score and sc >= max(1, len(q_tokens) // 2):
                best_score, hit = sc, c

    if not hit:
        return None

    lp = hit.get("local_path") or ""
    if lp:
        p = Path(lp)
        if not p.is_absolute():
            p = repo_root / p
        if p.exists():
            return p

    did = hit.get("drive_id") or ""
    if did:
        cached = cache_dir / category / f"{did[:8]}_{hit['name']}"
        if cached.exists() and cached.stat().st_size > 200:
            return cached
        drv = drive_client or GoogleDriveClient()
        if drv.download_file(did, cached):
            return cached
    return None


def register_new_background(
    image_path: Path,
    semantic_name: str,
    repo_root: Path = REPO_ROOT,
    upload_drive_folder_id: str = "",
    catalog_path: Path = DEFAULT_CATALOG_PATH,
) -> Path:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", Path(semantic_name).stem.lower()).strip("_")
    if not slug.startswith("bg_"):
        slug = "bg_" + slug
    ext = image_path.suffix.lower() if image_path.suffix.lower() in IMAGE_EXTS else ".png"
    final_name = f"{slug}{ext}"

    dest_dir = repo_root / "assets" / "backgrounds"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / final_name
    shutil.copy2(image_path, dest_path)

    fid = upload_drive_folder_id or os.environ.get("GDRIVE_BG_UPLOAD_FOLDER_ID", "").strip()
    if fid:
        drv = GoogleDriveClient()
        if drv.is_ready:
            drv.upload_image(dest_path, fid, target_name=final_name)

    if catalog_path:
        build_asset_catalog(repo_root=repo_root, out_path=catalog_path)
    return dest_path


def suggest_semantic_bg_name_with_gemini(image_path: Path) -> Optional[str]:
    raw_keys = os.environ.get("GEMINI_API_KEYS", "") or os.environ.get("GEMINI_API_KEY", "")
    keys = [k.strip() for k in re.split(r"[\s,;]+", raw_keys) if k.strip() and not k.strip().endswith("NOXA")]
    if not keys or not image_path.exists():
        return None
    random.shuffle(keys)

    b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
    mime = "image/png" if image_path.suffix.lower() == ".png" else "image/jpeg"
    prompt = (
        "Look at this anime/cartoon background image and reply ONLY with a short lowercase English filename "
        "in the exact format: bg_<location>_<time_of_day> (2 to 4 words max, underscores only, no extension). "
        "Examples: bg_rooftop_sunset, bg_alley_day, bg_office_night."
    )
    for api_key in keys[:4]:
        try:
            r = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}",
                json={"contents": [{"parts": [{"text": prompt}, {"inline_data": {"mime_type": mime, "data": b64}}]}]},
                timeout=25,
            )
            if r.status_code != 200:
                continue
            parts = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
            txt = "\n".join(
                p.get("text", "") for p in parts if isinstance(p, dict) and p.get("thought") is not True and p.get("text")
            ).strip()
            slug = re.sub(r"[^a-z0-9_]+", "_", txt.strip().lower()).strip("_")
            if slug and not slug.startswith("bg_"):
                slug = "bg_" + slug
            if len(slug) >= 6:
                return f"{slug[:42]}{image_path.suffix.lower()}"
        except Exception:
            continue
    return None


def auto_rename_legacy_folder(target_dir: Path, apply_rename: bool = False) -> List[Tuple[str, str]]:
    plan: List[Tuple[str, str]] = []
    if not target_dir.exists():
        return plan
    used_names = {p.name.lower() for p in target_dir.iterdir() if p.is_file()}
    for fp in sorted(target_dir.iterdir()):
        if not fp.is_file() or fp.suffix.lower() not in IMAGE_EXTS:
            continue
        if not LEGACY_BG_RE.match(fp.stem.lower()):
            continue
        suggested = suggest_semantic_bg_name_with_gemini(fp)
        if not suggested:
            continue
        cand, n = suggested, 2
        while cand.lower() in used_names:
            cand = f"{Path(suggested).stem}_{n:02d}{Path(suggested).suffix}"
            n += 1
        used_names.add(cand.lower())
        plan.append((fp.name, cand))
        if apply_rename:
            fp.rename(fp.with_name(cand))
            print(f"✏️ รีเนมแล้ว: {fp.name} -> {cand}", flush=True)
        else:
            print(f"🔎 [Dry-Run] แนะนำรีเนม: {fp.name} -> {cand}", flush=True)
        time.sleep(0.4)
    return plan


def main() -> None:
    ap = argparse.ArgumentParser(description="Anime-Studio-Factory Unified Drive/Repo Asset Bank Scanner")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_scan = sub.add_parser("scan")
    p_scan.add_argument("--drive-folder-id", default="")
    p_scan.add_argument("--drive-mount", default="")
    p_scan.add_argument("--out", default=str(DEFAULT_CATALOG_PATH))
    p_prompt = sub.add_parser("prompt")
    p_prompt.add_argument("--catalog", default=str(DEFAULT_CATALOG_PATH))
    p_prompt.add_argument("--domain", default="comic", choices=["comic", "anime", "dharma"])
    p_res = sub.add_parser("resolve")
    p_res.add_argument("name")
    p_res.add_argument("--category", default="backgrounds", choices=["backgrounds", "characters", "props", "comic_fx"])
    p_res.add_argument("--actor", default="")
    p_res.add_argument("--catalog", default=str(DEFAULT_CATALOG_PATH))
    p_tag = sub.add_parser("auto-tag")
    p_tag.add_argument("--dir", required=True)
    p_tag.add_argument("--apply", action="store_true")

    args = ap.parse_args()
    if args.cmd == "scan":
        mnt = Path(args.drive_mount) if args.drive_mount else None
        build_asset_catalog(drive_folder_id=args.drive_folder_id, drive_mount_dir=mnt, out_path=Path(args.out))
    elif args.cmd == "prompt":
        cp = Path(args.catalog)
        cat = json.loads(cp.read_text(encoding="utf-8")) if cp.exists() else build_asset_catalog(out_path=cp)
        print(format_catalog_for_prompt(cat, domain=args.domain))
    elif args.cmd == "resolve":
        cp = Path(args.catalog)
        cat = json.loads(cp.read_text(encoding="utf-8")) if cp.exists() else build_asset_catalog(out_path=cp)
        resolved = resolve_asset_to_local(args.name, cat, category=args.category, actor=args.actor)
        print(f"Resolved: {resolved}" if resolved else f"❌ ไม่พบไฟล์ '{args.name}'")
    elif args.cmd == "auto-tag":
        auto_rename_legacy_folder(Path(args.dir), apply_rename=bool(args.apply))


if __name__ == "__main__":
    main()
