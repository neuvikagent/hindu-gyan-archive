"""SQLite checkpoint store: resumability + SHA-256 deduplication."""
from __future__ import annotations

import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    url          TEXT PRIMARY KEY,
    slug         TEXT NOT NULL,
    title        TEXT NOT NULL,
    category     TEXT NOT NULL,
    author       TEXT DEFAULT '',
    source       TEXT NOT NULL,
    language     TEXT DEFAULT 'Sanskrit',
    script       TEXT DEFAULT 'Devanagari+IAST',
    license_note TEXT DEFAULT '',
    sha256       TEXT DEFAULT '',
    verse_count  INTEGER DEFAULT 0,
    md_path      TEXT DEFAULT '',
    jsonl_path   TEXT DEFAULT '',
    size_bytes   INTEGER DEFAULT 0,
    drive_path   TEXT DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'pending',  -- pending|done|duplicate|failed|skipped
    error        TEXT DEFAULT '',
    updated_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_items_sha ON items(sha256);
CREATE INDEX IF NOT EXISTS idx_items_status ON items(status);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Item:
    url: str
    slug: str
    title: str
    category: str
    source: str
    author: str = ""
    language: str = "Sanskrit"
    script: str = "Devanagari+IAST"
    license_note: str = ""


class State:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    # -- queue -------------------------------------------------------------
    def enqueue(self, item: Item) -> bool:
        """Insert if new. Returns True when newly queued."""
        with self._lock:
            cur = self._conn.execute(
                """INSERT OR IGNORE INTO items
                   (url, slug, title, category, author, source, language, script,
                    license_note, status, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,'pending',?)""",
                (item.url, item.slug, item.title, item.category, item.author,
                 item.source, item.language, item.script, item.license_note, _now()))
            self._conn.commit()
            return cur.rowcount > 0

    def pending(self, limit: int | None = None,
                sources: list[str] | None = None) -> list[sqlite3.Row]:
        q = "SELECT * FROM items WHERE status IN ('pending','failed')"
        args: list = []
        if sources:
            q += f" AND source IN ({','.join('?' * len(sources))})"
            args += sources
        q += " ORDER BY source, category, title"
        if limit:
            q += " LIMIT ?"
            args.append(limit)
        with self._lock:
            return list(self._conn.execute(q, args))

    def is_done(self, url: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT status FROM items WHERE url=?", (url,)).fetchone()
        return bool(row and row["status"] == "done")

    def hash_owner(self, sha256: str, exclude_url: str) -> str | None:
        """Return URL of an already-done item with identical content hash."""
        if not sha256:
            return None
        with self._lock:
            row = self._conn.execute(
                "SELECT url FROM items WHERE sha256=? AND status='done' AND url<>?",
                (sha256, exclude_url)).fetchone()
        return row["url"] if row else None

    # -- outcomes ----------------------------------------------------------
    def mark_done(self, url: str, *, sha256: str, verse_count: int,
                  md_path: str, jsonl_path: str, size_bytes: int,
                  drive_path: str = "") -> None:
        with self._lock:
            self._conn.execute(
                """UPDATE items SET status='done', sha256=?, verse_count=?,
                   md_path=?, jsonl_path=?, size_bytes=?, drive_path=?,
                   error='', updated_at=? WHERE url=?""",
                (sha256, verse_count, md_path, jsonl_path, size_bytes,
                 drive_path, _now(), url))
            self._conn.commit()

    def mark(self, url: str, status: str, error: str = "",
             sha256: str = "") -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE items SET status=?, error=?, sha256=?, updated_at=? WHERE url=?",
                (status, error[:500], sha256, _now(), url))
            self._conn.commit()

    def set_drive_path(self, url: str, drive_path: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE items SET drive_path=?, updated_at=? WHERE url=?",
                (drive_path, _now(), url))
            self._conn.commit()

    # -- reporting ---------------------------------------------------------
    def done_items(self) -> list[sqlite3.Row]:
        with self._lock:
            return list(self._conn.execute(
                "SELECT * FROM items WHERE status='done' ORDER BY category, title"))

    def counts(self) -> dict[str, int]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT status, COUNT(*) c FROM items GROUP BY status").fetchall()
        return {r["status"]: r["c"] for r in rows}

    def close(self) -> None:
        with self._lock:
            self._conn.close()
