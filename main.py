#!/usr/bin/env python3
"""Hindu Gyan Archive pipeline — collect, clean, format, dedupe, save.

Examples:
  python main.py --test-mode                 # 5 curated texts, verified
  python main.py --phase1 --limit 500        # resumable Phase-1 batch
  python main.py --phase1 --sources gretil,wikisource
  python main.py --phase2 --limit 50         # + Internet Archive
  python main.py --verify                    # check outputs on disk
  python main.py --phase1 --drive-sync       # also sync batch to Drive

Re-running resumes from state.db: done URLs are skipped, failed ones retry,
identical content (SHA-256) is marked duplicate instead of rewritten.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cleaner import clean_text, content_hash, itrans_to_iast, segment
from config import Config, categorize
from fetchers import gretil, internet_archive, muktabodha, sanskrit_docs, wikisource
from fetchers.base import PoliteFetcher, QueueEntry
from formatter import slugify, write_book, write_catalog_manifest
from state import Item, State

FETCHERS = {
    "gretil": gretil,
    "sanskrit_docs": sanskrit_docs,
    "muktabodha": muktabodha,
    "wikisource": wikisource,
    "internet_archive": internet_archive,
}
PHASE1 = ["gretil", "sanskrit_docs", "muktabodha", "wikisource", "internet_archive"]


def test_entries() -> list[QueueEntry]:
    """5 curated samples across GRETIL, SanskritDocuments, Wikisource."""
    return [
        QueueEntry(
            url=gretil.PLAIN + "sa_pataJjali-yogasUtra.txt",
            title="Patanjali Yogasutra", author="Patanjali",
            category="03_Ayurveda_Yoga_Chitta", source=gretil.SOURCE,
            script="IAST+Devanagari", license_note=gretil.LICENSE, kind="text"),
        QueueEntry(
            url=gretil.PLAIN + "sa_mANDUkyopaniSad-comm.txt",
            title="Mandukya Upanishad with commentary",
            author="Gaudapada / Shankara", category="01_Veda_Upanishad",
            source=gretil.SOURCE, script="IAST+Devanagari",
            license_note=gretil.LICENSE, kind="text"),
        QueueEntry(
            url=sanskrit_docs.BASE + "doc_upanishhat/krishnopan.itx",
            title="Krishna Upanishad", category="01_Veda_Upanishad",
            source=sanskrit_docs.SOURCE, script="ITRANS->IAST+Devanagari",
            license_note=sanskrit_docs.LICENSE, kind="itx"),
        QueueEntry(
            url=wikisource.page_url("sa", "ईशोपनिषत्"),
            title="ईशोपनिषत् (Isha Upanishad)", category="01_Veda_Upanishad",
            source="Wikisource (sa)", license_note=wikisource.LICENSE,
            kind="wikisource", meta={"lang": "sa", "title": "ईशोपनिषत्"}),
        QueueEntry(
            url=wikisource.page_url("hi", "श्रीमद्भगवद्गीता"),
            title="श्रीमद्भगवद्गीता (Bhagavad Gita, Hindi Wikisource)", author="व्यास",
            category="07_Purana_Itihasa_Niti", source="Wikisource (hi)",
            language="Hindi", license_note=wikisource.LICENSE,
            kind="wikisource", meta={"lang": "hi", "title": "श्रीमद्भगवद्गीता"}),
    ]


def fetch_raw(fetcher: PoliteFetcher, entry: QueueEntry) -> str | None:
    if entry.kind == "wikisource":
        meta = entry.meta or {}
        return wikisource.fetch_wikitext(fetcher, meta.get("lang", "sa"),
                                         meta.get("title", entry.title))
    if entry.kind == "ia":
        return internet_archive.fetch_text(
            fetcher, (entry.meta or {}).get("identifier", ""))
    raw = fetcher.get(entry.url)
    if raw is None and entry.url.endswith(".itx"):
        # SanskritDocuments sometimes 403s the .itx; the .html twin carries
        # the same text in Devanagari.
        html_url = entry.url[:-4] + ".html"
        raw = fetcher.get(html_url)
        if raw is not None:
            entry.kind = "html"
    return raw


def process_entry(fetcher: PoliteFetcher, state: State, root: Path,
                  entry: QueueEntry) -> str:
    """Returns done|duplicate|failed|skipped."""
    if state.is_done(entry.url):
        return "skipped"
    raw = fetch_raw(fetcher, entry)
    if not raw:
        state.mark(entry.url, "failed", "fetch returned nothing (see failed_urls.log)")
        return "failed"
    kind = entry.kind if entry.kind in ("html", "xml", "itx") else "text"
    cleaned = clean_text(raw, kind=kind)
    if entry.kind == "itx":
        cleaned = itrans_to_iast(cleaned)
    if len(cleaned) < 200:
        state.mark(entry.url, "failed",
                   f"cleaned text too short ({len(cleaned)} chars)")
        fetcher.log_failure(entry.url, f"cleaned too short: {len(cleaned)} chars")
        return "failed"
    sha = content_hash(cleaned)
    owner = state.hash_owner(sha, exclude_url=entry.url)
    if owner:
        state.mark(entry.url, "duplicate", f"identical content to {owner}", sha256=sha)
        return "duplicate"
    verses = segment(cleaned)
    if not verses:
        state.mark(entry.url, "failed", "segmentation produced 0 verses")
        return "failed"
    slug = slugify(entry.title, fallback=entry.url.rsplit("/", 1)[-1])
    # Slug collision with a different book: disambiguate by hash prefix.
    existing = root / entry.category / f"{slug}.md"
    if existing.exists() and sha[:8] not in existing.read_text(
            encoding="utf-8", errors="ignore")[:2000]:
        slug = f"{slug}-{sha[:6]}"
    md, jsonl, sha, size = write_book(
        root, slug=slug, title=entry.title, category=entry.category,
        author=entry.author, source=entry.source, language=entry.language,
        script=entry.script, source_url=entry.url,
        license_note=entry.license_note, cleaned_text=cleaned, verses=verses)
    state.mark_done(entry.url, sha256=sha, verse_count=len(verses),
                    md_path=str(md.relative_to(root)),
                    jsonl_path=str(jsonl.relative_to(root)), size_bytes=size,
                    drive_path=f"{root.name}/{entry.category}/{slug}")
    print(f"  done  {entry.title}  verses={len(verses)}  -> {entry.category}/{slug}")
    return "done"


def enqueue(state: State, entries: list[QueueEntry]) -> int:
    new = 0
    for e in entries:
        slug = slugify(e.title, fallback=e.url.rsplit("/", 1)[-1])
        if state.enqueue(Item(url=e.url, slug=slug, title=e.title,
                              category=e.category, source=e.source,
                              author=e.author, language=e.language,
                              script=e.script, license_note=e.license_note)):
            new += 1
    return new


def run_queue(fetcher, state, root, entries, cfg, limit=None) -> dict:
    counts = {"done": 0, "duplicate": 0, "failed": 0, "skipped": 0}
    todo = entries[:limit] if limit else entries
    for i, entry in enumerate(todo, 1):
        result = process_entry(fetcher, state, root, entry)
        counts[result] += 1
        if i % cfg.batch_size == 0:
            write_catalog_manifest(root, state.done_items())
            print(f"  [batch {i}/{len(todo)}] {counts}")
    write_catalog_manifest(root, state.done_items())
    return counts


def entries_from_state(state: State, sources: list[str] | None,
                       limit: int | None) -> list[QueueEntry]:
    """Rebuild QueueEntry objects for pending rows (kind re-inferred)."""
    rows = state.pending(limit=limit)
    out = []
    for r in rows:
        if sources and not any(r["source"].startswith(
                FETCHERS[s].SOURCE) for s in sources if s in FETCHERS):
            continue
        url = r["url"]
        kind, meta = "text", None
        if url.endswith(".itx"):
            kind = "itx"
        elif url.endswith(".xml"):
            kind = "xml"
        elif url.endswith((".htm", ".html")):
            kind = "html"
        elif "wikisource.org/wiki/" in url:
            lang = url.split("://", 1)[1].split(".", 1)[0]
            from urllib.parse import unquote
            title = unquote(url.rsplit("/wiki/", 1)[-1])
            kind, meta = "wikisource", {"lang": lang, "title": title}
        elif "archive.org/details/" in url:
            kind = "ia"
            meta = {"identifier": url.rstrip("/").rsplit("/", 1)[-1]}
        out.append(QueueEntry(
            url=url, title=r["title"], category=r["category"],
            source=r["source"], author=r["author"], language=r["language"],
            script=r["script"], license_note=r["license_note"],
            kind=kind, meta=meta))
    return out


def verify(root: Path, state: State) -> bool:
    ok = True
    rows = state.done_items()
    print(f"verify: {len(rows)} done books in state.db")
    required = {"id", "title", "category", "author", "source", "chapter",
                "verse_no", "text_devanagari", "text_iast", "translation",
                "source_url", "hash"}
    for r in rows:
        md, jsonl = root / r["md_path"], root / r["jsonl_path"]
        for p in (md, jsonl):
            if not p.exists() or p.stat().st_size == 0:
                print(f"  MISSING/EMPTY {p}"); ok = False
        if jsonl.exists():
            lines = jsonl.read_text(encoding="utf-8").splitlines()
            if len(lines) != r["verse_count"]:
                print(f"  COUNT MISMATCH {jsonl}: {len(lines)} != {r['verse_count']}")
                ok = False
            for line in lines[:3]:
                rec = json.loads(line)
                if set(rec) != required:
                    print(f"  SCHEMA MISMATCH {jsonl}: {sorted(rec)}"); ok = False
                    break
        if md.exists() and "sha256:" not in md.read_text(
                encoding="utf-8", errors="ignore")[:1500]:
            print(f"  NO FRONTMATTER SHA {md}"); ok = False
    for name in ("catalog.csv", "manifest.json"):
        p = root / name
        if not p.exists() or p.stat().st_size == 0:
            print(f"  MISSING {p}"); ok = False
    if (root / "manifest.json").exists():
        m = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        print(f"  manifest: books={m['book_count']} verses={m['total_verses']} "
              f"by_category={m['by_category']}")
    print("verify:", "OK" if ok else "FAILED")
    return ok


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--test-mode", action="store_true",
                    help="download/clean/format/verify 5 curated texts")
    ap.add_argument("--phase1", action="store_true",
                    help="GRETIL + SanskritDocuments + Muktabodha + Wikisource")
    ap.add_argument("--phase2", action="store_true",
                    help="Phase 1 + Internet Archive")
    ap.add_argument("--sources", default="",
                    help="comma list: gretil,sanskrit_docs,muktabodha,wikisource,internet_archive")
    ap.add_argument("--limit", type=int, default=None,
                    help="max books to process this run (resumable)")
    ap.add_argument("--discover-limit", type=int, default=None,
                    help="max URLs to discover per source")
    ap.add_argument("--mode", choices=["local", "colab", "github"],
                    default="local",
                    help="colab=/content/drive mount; github/local=repo folder")
    ap.add_argument("--output", default="",
                    help="output root (default ./Hindu_Gyan_Archive)")
    ap.add_argument("--drive-sync", action="store_true",
                    help="sync finished batch to Google Drive after run")
    ap.add_argument("--verify", action="store_true")
    args = ap.parse_args()

    cfg = Config(mode="colab" if args.mode == "colab" else "local")
    if args.output:
        cfg.output_root = Path(args.output)
    root = cfg.ensure_layout()
    state = State(cfg.state_db)
    fetcher = PoliteFetcher(cfg.user_agent, cfg.delay_min, cfg.delay_max,
                            cfg.timeout, cfg.max_retries, cfg.failed_log)
    print(f"archive root: {root}  mode={args.mode}  state={state.counts()}")

    try:
        if args.verify and not (args.test_mode or args.phase1 or args.phase2):
            return 0 if verify(root, state) else 1

        if args.test_mode:
            entries = test_entries()
            enqueue(state, entries)
            counts = run_queue(fetcher, state, root, entries, cfg)
            print("test-mode:", counts, "state:", state.counts())
            ok = verify(root, state)
            # Partial success is still progress for a resumable batch:
            # failures stay in state.db/failed_urls.log and retry next run.
            progressed = counts["done"] + counts["duplicate"] + counts["skipped"]
            return 0 if ok and progressed > 0 else 1

        sources = [s.strip() for s in args.sources.split(",") if s.strip()]
        if not sources:
            sources = PHASE1 + (["internet_archive"] if args.phase2 else [])
        if not (args.phase1 or args.phase2 or sources):
            ap.print_help()
            return 2

        for name in sources:
            mod = FETCHERS[name]
            print(f"discover: {name} ...")
            found = mod.discover(fetcher, limit=args.discover_limit)
            new = enqueue(state, found)
            print(f"  {name}: {len(found)} found, {new} newly queued")
        print("state after discovery:", state.counts())

        pending = entries_from_state(state, sources, limit=None)
        print(f"processing {min(len(pending), args.limit or len(pending))} "
              f"of {len(pending)} pending (limit={args.limit})")
        counts = run_queue(fetcher, state, root, pending, cfg, limit=args.limit)
        print("run:", counts, "state:", state.counts())
        ok = verify(root, state)

        if args.drive_sync:
            from drive_sync import sync_archive
            sync_archive(cfg, root, state)
        return 0 if ok else 1
    finally:
        state.close()


if __name__ == "__main__":
    raise SystemExit(main())
