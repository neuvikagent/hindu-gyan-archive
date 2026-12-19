"""Output formatting: <slug>.md (YAML frontmatter) + <slug>.jsonl,
plus master catalog.csv / manifest.json regenerated from state.db."""
from __future__ import annotations

import csv
import json
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from cleaner import Verse, both_scripts, content_hash, verse_hash


def slugify(title: str, fallback: str = "text") -> str:
    s = unicodedata.normalize("NFKD", title or "")
    s = s.encode("ascii", "ignore").decode("ascii").lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    if not s:
        # Devanagari-only title: derive from its IAST-ish hash-safe form.
        s = re.sub(r"[^a-z0-9]+", "-", (fallback or "text").lower()).strip("-")
    return (s or "text")[:80]


def _yaml_str(value) -> str:
    v = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{v}"'


def write_book(root: Path, *, slug: str, title: str, category: str,
               author: str, source: str, language: str, script: str,
               source_url: str, license_note: str, cleaned_text: str,
               verses: list[Verse]) -> tuple[Path, Path, str, int]:
    """Write .md + .jsonl for one book. Returns (md, jsonl, sha256, bytes)."""
    folder = root / category
    folder.mkdir(parents=True, exist_ok=True)
    sha = content_hash(cleaned_text)
    md_path = folder / f"{slug}.md"
    jsonl_path = folder / f"{slug}.jsonl"

    records = []
    for i, v in enumerate(verses, 1):
        dev, iast = both_scripts(v.text)
        records.append({
            "id": f"{slug}:{v.chapter}.{v.verse_no}:{i}",
            "title": title,
            "category": category,
            "author": author,
            "source": source,
            "chapter": v.chapter,
            "verse_no": v.verse_no,
            "text_devanagari": dev,
            "text_iast": iast,
            "translation": "",
            "source_url": source_url,
            "hash": verse_hash(v.text),
        })

    frontmatter = "\n".join([
        "---",
        f"title: {_yaml_str(title)}",
        f"category: {_yaml_str(category)}",
        f"author: {_yaml_str(author)}",
        f"source: {_yaml_str(source)}",
        f"language: {_yaml_str(language)}",
        f"script: {_yaml_str(script)}",
        f"source_url: {_yaml_str(source_url)}",
        f"verse_count: {len(records)}",
        f"sha256: {_yaml_str(sha)}",
        f"license_note: {_yaml_str(license_note)}",
        "---",
        "",
        f"# {title}",
        "",
    ])
    body_lines = []
    for r in records:
        body_lines.append(f"**{r['chapter']}.{r['verse_no']}** {r['text_devanagari']}")
        if r["text_iast"] and r["text_iast"] != r["text_devanagari"]:
            body_lines.append(f"*{r['text_iast']}*")
        body_lines.append("")
    md_path.write_text(frontmatter + "\n".join(body_lines), encoding="utf-8")
    with jsonl_path.open("w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    size = md_path.stat().st_size + jsonl_path.stat().st_size
    return md_path, jsonl_path, sha, size


CATALOG_FIELDS = ["slug", "title", "category", "author", "source", "language",
                  "script", "source_url", "verse_count", "sha256",
                  "md_path", "jsonl_path", "size_bytes", "drive_path",
                  "license_note", "updated_at"]


def write_catalog_manifest(root: Path, done_rows) -> tuple[Path, Path]:
    root.mkdir(parents=True, exist_ok=True)
    catalog = root / "catalog.csv"
    manifest = root / "manifest.json"
    rows = []
    for r in done_rows:
        row = dict(r)
        row.setdefault("source_url", row.get("url", ""))
        if not row["source_url"]:
            row["source_url"] = row.get("url", "")
        rows.append(row)
    with catalog.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=CATALOG_FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in CATALOG_FIELDS})
    by_category: dict[str, int] = {}
    total_verses = 0
    for r in rows:
        by_category[r["category"]] = by_category.get(r["category"], 0) + 1
        total_verses += int(r.get("verse_count") or 0)
    manifest.write_text(json.dumps({
        "archive": root.name,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "book_count": len(rows),
        "total_verses": total_verses,
        "by_category": by_category,
        "books": [{k: r.get(k, "") for k in CATALOG_FIELDS} for r in rows],
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    return catalog, manifest
