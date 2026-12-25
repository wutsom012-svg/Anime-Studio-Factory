#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Sync files changed in the last commit to Drive via scripts/gas_repo_sync.gs."""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
from pathlib import Path

ALLOWED_EXT = {".py", ".yml", ".yaml", ".json", ".js", ".mjs", ".md", ".txt", ".gs"}
MAX_BYTES = 1024 * 1024
EXCLUDED_PARTS = {".git", "node_modules"}
BATCH_BYTES = 3 * 1024 * 1024


def is_syncable(path: str, size: int | None = None) -> bool:
    p = Path(path)
    if EXCLUDED_PARTS & set(p.parts):
        return False
    if p.suffix.lower() not in ALLOWED_EXT:
        return False
    return size is None or size <= MAX_BYTES


def changed_files(repo: str = ".") -> list[tuple[str, str]]:
    def run(args):
        return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    r = run(["diff", "--name-status", "HEAD~1", "HEAD"])
    if r.returncode != 0:  # shallow / single-commit: treat all files in HEAD as added
        r = run(["ls-tree", "-r", "--name-only", "HEAD"])
        return [("A", l) for l in r.stdout.splitlines() if l] if r.returncode == 0 else []
    out = []
    for line in r.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        st = parts[0][0]
        if st == "R":
            out += [("D", parts[1]), ("A", parts[2])]
        else:
            out.append(("D" if st == "D" else "M", parts[1]))
    return out


def build_payload_files(changes, repo: str = ".") -> list[dict]:
    files = []
    for st, path in changes:
        if not is_syncable(path):
            continue
        if st == "D":
            files.append({"path": path, "status": "deleted", "content_b64": ""})
            continue
        f = Path(repo) / path
        if not f.is_file() or f.stat().st_size > MAX_BYTES:
            continue
        files.append({"path": path, "status": "added" if st == "A" else "modified",
                      "content_b64": base64.b64encode(f.read_bytes()).decode("ascii")})
    return files


def batches(files: list[dict]):
    cur, size = [], 0
    for f in files:
        n = len(f["content_b64"]) + 200
        if cur and size + n > BATCH_BYTES:
            yield cur
            cur, size = [], 0
        cur.append(f)
        size += n
    if cur:
        yield cur


def main() -> int:
    url = os.environ.get("SYNC_DRIVE_GAS_URL", "").strip()
    if not url:
        print("ℹ️ SYNC_DRIVE_GAS_URL ไม่ได้ตั้งค่า -> ข้ามการซิงก์ Drive (exit 0)", flush=True)
        return 0
    import requests
    token = os.environ.get("SYNC_DRIVE_TOKEN", "").strip()
    files = build_payload_files(changed_files())
    if not files:
        print("ℹ️ ไม่มีไฟล์โค้ดที่ต้องซิงก์", flush=True)
        return 0
    bad = 0
    for b in batches(files):
        try:
            r = requests.post(url, json={"token": token, "action": "sync_files",
                                         "root_folder": "Anime-Studio-Factory", "files": b}, timeout=120)
            ok = r.status_code == 200 and bool(r.json().get("ok"))
        except Exception as e:
            print(f"⚠️ batch error: {str(e)[:100]}", flush=True)
            ok = False
        if not ok:
            bad += 1
    print(f"☁️ ซิงก์ {len(files)} ไฟล์ ({bad} batch ล้มเหลว)", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
