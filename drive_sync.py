"""Google Drive sync for finished batches.

Modes:
- colab : archive already lives under /content/drive/MyDrive — nothing to do.
- local/github output, synced by whichever route is available, in order:
  1. rclone (HGA_RCLONE_REMOTE env, e.g. "gdrive:") — resumable, incremental
  2. Muse Drive connector CLI (/opt/hatch/bin/hatch_gws_cli) — folder
     hierarchy create/find + upload, existing files updated in place
  3. Google Drive API v3 resumable uploads (google-api-python-client +
     service-account / OAuth credentials from GOOGLE_APPLICATION_CREDENTIALS)
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from config import CATEGORIES, Config


def sync_archive(cfg: Config, root: Path, state=None) -> dict:
    if cfg.mode == "colab":
        print("drive_sync: colab mode — archive already on Drive at", root)
        return {"route": "colab", "synced": True}
    if cfg.rclone_remote and shutil.which("rclone"):
        return _sync_rclone(cfg, root)
    if Path(cfg.hatch_cli).exists():
        return _sync_hatch_cli(cfg, root, state)
    return _sync_drive_api(cfg, root)


# ---------------------------------------------------------------------------
def _sync_rclone(cfg: Config, root: Path) -> dict:
    dest = f"{cfg.rclone_remote.rstrip('/')}/{cfg.drive_folder_name}"
    cmd = ["rclone", "sync", str(root), dest,
           "--transfers", "4", "--checkers", "8", "--progress"]
    print("drive_sync rclone:", " ".join(cmd))
    proc = subprocess.run(cmd)
    return {"route": "rclone", "synced": proc.returncode == 0, "dest": dest}


# ---------------------------------------------------------------------------
class _HatchDrive:
    def __init__(self, cli: str):
        self.cli = cli

    def _run(self, *args: str) -> dict:
        proc = subprocess.run([self.cli, "drive", *args],
                              capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"drive CLI failed: {proc.stderr.strip()[:400]}")
        try:
            return json.loads(proc.stdout or "{}")
        except json.JSONDecodeError:
            return {"raw": proc.stdout}

    def find_folder(self, name: str, parent: str = "root") -> str | None:
        q = (f"name = '{name}' and '{parent}' in parents "
             f"and mimeType = 'application/vnd.google-apps.folder' "
             f"and trashed = false")
        data = self._run("files", "list", "--params",
                         json.dumps({"q": q, "pageSize": 5,
                                     "fields": "files(id,name,webViewLink)"}))
        files = data.get("files") or []
        return files[0]["id"] if files else None

    def ensure_folder(self, name: str, parent: str = "root") -> str:
        existing = self.find_folder(name, parent)
        if existing:
            return existing
        data = self._run(
            "files", "create", "--params",
            json.dumps({"ignoreDefaultVisibility": True}),
            "--json", json.dumps({
                "name": name,
                "mimeType": "application/vnd.google-apps.folder",
                "parents": [parent]}))
        return data["id"]

    def find_file(self, name: str, parent: str) -> str | None:
        q = f"name = '{name}' and '{parent}' in parents and trashed = false"
        data = self._run("files", "list", "--params",
                         json.dumps({"q": q, "pageSize": 5,
                                     "fields": "files(id,name,webViewLink)"}))
        files = data.get("files") or []
        return files[0]["id"] if files else None

    def upload(self, path: Path, parent: str) -> dict:
        existing = self.find_file(path.name, parent)
        if existing:  # update in place, keep ID/link
            return self._run("files", "update", "--params",
                             json.dumps({"fileId": existing}),
                             "--upload", str(path.resolve()))
        return self._run("+upload", str(path.resolve()),
                         "--parent", parent, "--name", path.name)


def _sync_hatch_cli(cfg: Config, root: Path, state=None) -> dict:
    drive = _HatchDrive(cfg.hatch_cli)
    root_id = drive.ensure_folder(cfg.drive_folder_name, "root")
    print(f"drive_sync: {cfg.drive_folder_name} folder id={root_id}")
    uploaded = []
    for name in ("catalog.csv", "manifest.json"):
        p = root / name
        if p.exists():
            drive.upload(p, root_id)
            uploaded.append(name)
            print(f"  uploaded {name}")
    for category in CATEGORIES:
        folder = root / category
        files = sorted(folder.glob("*.md")) + sorted(folder.glob("*.jsonl")) \
            if folder.exists() else []
        if not files:
            continue
        cat_id = drive.ensure_folder(category, root_id)
        for p in files:
            drive.upload(p, cat_id)
            uploaded.append(f"{category}/{p.name}")
            print(f"  uploaded {category}/{p.name}")
    return {"route": "hatch_cli", "synced": True,
            "root_folder_id": root_id, "uploaded": uploaded}


# ---------------------------------------------------------------------------
def _sync_drive_api(cfg: Config, root: Path) -> dict:
    """Drive API v3 resumable uploads (needs google-api-python-client +
    GOOGLE_APPLICATION_CREDENTIALS). Honest no-op with reason if absent."""
    creds_path = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "")
    try:
        from google.oauth2 import service_account
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaFileUpload
    except Exception:
        print("drive_sync: no rclone / connector CLI / google-api-client — "
              "archive stays local at", root)
        return {"route": "none", "synced": False}
    if not creds_path or not Path(creds_path).exists():
        print("drive_sync: GOOGLE_APPLICATION_CREDENTIALS not set — "
              "archive stays local at", root)
        return {"route": "drive_api", "synced": False}
    creds = service_account.Credentials.from_service_account_file(
        creds_path, scopes=["https://www.googleapis.com/auth/drive.file"])
    service = build("drive", "v3", credentials=creds)

    def ensure_folder(name, parent="root"):
        q = (f"name='{name}' and '{parent}' in parents and "
             "mimeType='application/vnd.google-apps.folder' and trashed=false")
        found = service.files().list(q=q, fields="files(id)").execute()
        if found.get("files"):
            return found["files"][0]["id"]
        return service.files().create(
            body={"name": name,
                  "mimeType": "application/vnd.google-apps.folder",
                  "parents": [parent]}, fields="id").execute()["id"]

    root_id = ensure_folder(cfg.drive_folder_name)
    uploaded = []
    targets = [(root / n, root_id) for n in ("catalog.csv", "manifest.json")]
    for category in CATEGORIES:
        folder = root / category
        if folder.exists() and any(folder.iterdir()):
            cat_id = ensure_folder(category, root_id)
            targets += [(p, cat_id) for p in sorted(folder.iterdir())
                        if p.suffix in (".md", ".jsonl")]
    for path, parent in targets:
        if not path.exists():
            continue
        media = MediaFileUpload(str(path), resumable=True)
        service.files().create(
            body={"name": path.name, "parents": [parent]},
            media_body=media, fields="id").execute()
        uploaded.append(path.name)
    return {"route": "drive_api", "synced": True, "uploaded": uploaded}
