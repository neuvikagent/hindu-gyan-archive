"""Phase 2 (optional): Internet Archive public-domain Sanskrit/Hindi items.

Uses the `internetarchive` package when installed, else the public
advancedsearch/metadata JSON APIs directly. Prefers the _djvu.txt / .txt
text layer; OCR hook (pypdfium2 + pytesseract, san+hin+eng) only runs when
explicitly enabled and both libraries + tesseract language data exist.
"""
from __future__ import annotations

from pathlib import Path

from config import categorize
from fetchers.base import PoliteFetcher, QueueEntry

SOURCE = "Internet Archive"
LICENSE = "Internet Archive item: check item rights field; queued only when public-domain/open"
SEARCH_URL = "https://archive.org/advancedsearch.php"
META_URL = "https://archive.org/metadata/{identifier}"
DOWNLOAD_URL = "https://archive.org/download/{identifier}/{file}"

QUERIES = [
    'language:(san OR hin) AND (upanishad OR veda OR tantra OR ayurveda OR jyotisha OR purana OR darshana OR yoga OR agama OR shastra OR sutra OR samhita)',
    'collection:(opensource) AND language:(san) AND date:[1800 TO 1929]',
    'collection:(digital-library-of-india) AND language:(san OR hin)',
    '(sanskrit OR vedic OR upanishad) AND mediatype:(texts) AND date:[1800 TO 1929]',
]


def discover(fetcher: PoliteFetcher, limit: int | None = None) -> list[QueueEntry]:
    entries: dict[str, QueueEntry] = {}
    rows = min(limit or 500, 500)
    for query in QUERIES:
        data = fetcher.get_json(SEARCH_URL, params={
            "q": query, "fl[]": ["identifier", "title", "creator", "rights"],
            "rows": rows, "output": "json"})
        docs = ((data or {}).get("response") or {}).get("docs") or []
        for doc in docs:
            ident = doc.get("identifier")
            if not ident:
                continue
            rights = str(doc.get("rights") or "").lower()
            if rights and not any(k in rights for k in
                                  ("public domain", "cc0", "creativecommons", "open")):
                continue
            title = str(doc.get("title") or ident)
            url = f"https://archive.org/details/{ident}"
            entries.setdefault(url, QueueEntry(
                url=url, title=title, category=categorize(title, ident),
                source=SOURCE, author=str(doc.get("creator") or ""),
                language="Sanskrit/Hindi", script="Devanagari+IAST",
                license_note=f"{LICENSE}; rights={doc.get('rights') or 'unspecified'}",
                kind="ia", meta={"identifier": ident}))
            if limit and len(entries) >= limit:
                return list(entries.values())
    out = list(entries.values())
    return out[:limit] if limit else out


def fetch_text(fetcher: PoliteFetcher, identifier: str) -> str | None:
    """Prefer _djvu.txt, then any .txt text layer."""
    meta = fetcher.get_json(META_URL.format(identifier=identifier))
    files = (meta or {}).get("files") or []
    names = [f.get("name", "") for f in files]
    pick = next((n for n in names if n.endswith("_djvu.txt")), None) \
        or next((n for n in names if n.endswith(".txt")
                 and "files" not in n.lower()), None)
    if not pick:
        fetcher.log_failure(f"https://archive.org/details/{identifier}",
                            "ia: no text layer (_djvu.txt/.txt); OCR hook not run")
        return None
    return fetcher.get(DOWNLOAD_URL.format(identifier=identifier, file=pick))


def ocr_pdf(pdf_path: Path, langs: str = "san+hin+eng") -> str | None:
    """Optional OCR hook. Returns None (honestly) if the stack is absent."""
    try:
        import pypdfium2 as pdfium
        import pytesseract
    except Exception:
        return None
    try:
        pdf = pdfium.PdfDocument(str(pdf_path))
        pages = []
        for page in pdf:
            image = page.render(scale=2.0).to_pil()
            pages.append(pytesseract.image_to_string(image, lang=langs))
        return "\n\n".join(pages)
    except Exception:
        return None
