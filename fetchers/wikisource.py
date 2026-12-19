"""Sanskrit + Hindi Wikisource via MediaWiki API (CC BY-SA).

Fetch path: action=query, prop=revisions, rvprop=content (wikitext),
then strip templates/links. Title lookup falls back to generator=search
so a slightly different page title still resolves. An optional
.xml.bz2 dump parser is included for bulk/offline runs.
"""
from __future__ import annotations

import bz2
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import quote

from config import categorize
from fetchers.base import PoliteFetcher, QueueEntry

SOURCE = "Wikisource"
LICENSE = "Wikisource: CC BY-SA (attribution + share-alike); underlying text public domain"

# (lang, title, author, category-hint)
SEEDS: list[tuple[str, str, str, str]] = [
    ("sa", "ईशोपनिषत्", "", "upanishad"),
    ("sa", "केनोपनिषत्", "", "upanishad"),
    ("sa", "कठोपनिषत्", "", "upanishad"),
    ("sa", "मुण्डकोपनिषत्", "", "upanishad"),
    ("sa", "माण्डूक्योपनिषत्", "", "upanishad"),
    ("sa", "भगवद्गीता", "व्यास", "gita purana"),
    ("sa", "योगसूत्राणि", "पतञ्जलि", "yogasutra"),
    ("sa", "ऋग्वेदः", "", "rigveda"),
    ("sa", "श्रीमद्भागवतम्", "व्यास", "bhagavata purana"),
    ("sa", "रामायणम्", "वाल्मीकि", "ramayana"),
    ("sa", "मनुस्मृतिः", "मनु", "manusmriti niti"),
    ("sa", "चाणक्यनीतिः", "चाणक्य", "niti"),
    ("hi", "रामचरितमानस", "तुलसीदास", "ramayana purana"),
    ("hi", "श्रीमद्भगवद्गीता", "व्यास", "gita"),
    ("hi", "हनुमान चालीसा", "तुलसीदास", "purana niti"),
]


def api_url(lang: str) -> str:
    return f"https://{lang}.wikisource.org/w/api.php"


def page_url(lang: str, title: str) -> str:
    return f"https://{lang}.wikisource.org/wiki/{quote(title)}"


def discover(fetcher: PoliteFetcher, limit: int | None = None) -> list[QueueEntry]:
    entries = []
    for lang, title, author, hint in SEEDS:
        entries.append(QueueEntry(
            url=page_url(lang, title), title=title,
            category=categorize(hint, title), source=f"{SOURCE} ({lang})",
            author=author, language="Sanskrit" if lang == "sa" else "Hindi",
            script="Devanagari+IAST", license_note=LICENSE,
            kind="wikisource", meta={"lang": lang, "title": title}))
    return entries[:limit] if limit else entries


def _resolve_title(fetcher: PoliteFetcher, lang: str, title: str) -> str | None:
    data = fetcher.get_json(api_url(lang), params={
        "action": "query", "format": "json", "titles": title,
        "redirects": 1})
    if data:
        pages = (data.get("query") or {}).get("pages") or {}
        for page in pages.values():
            if "missing" not in page:
                return page.get("title", title)
    # Fallback: full-text search for the title.
    data = fetcher.get_json(api_url(lang), params={
        "action": "query", "format": "json", "list": "search",
        "srsearch": title, "srlimit": 1})
    hits = ((data or {}).get("query") or {}).get("search") or []
    return hits[0]["title"] if hits else None


def fetch_wikitext(fetcher: PoliteFetcher, lang: str, title: str) -> str | None:
    resolved = _resolve_title(fetcher, lang, title) or title
    data = fetcher.get_json(api_url(lang), params={
        "action": "query", "format": "json", "prop": "revisions",
        "rvprop": "content", "rvslots": "main", "titles": resolved,
        "redirects": 1})
    if data:
        for page in ((data.get("query") or {}).get("pages") or {}).values():
            for rev in page.get("revisions") or []:
                content = ((rev.get("slots") or {}).get("main") or {}).get("*")
                if content:
                    return wikitext_to_plain(content)
    # Fallback: Special:Export (robots.txt on Wikimedia wikis disallows
    # /w/api.php for generic agents but allows /wiki/ paths). Returns the
    # page as MediaWiki XML; pull the <text> node out of it.
    export_url = (f"https://{lang}.wikisource.org/wiki/Special:Export/"
                  f"{quote(resolved)}")
    xml = fetcher.get(export_url)
    if xml:
        m = re.search(r"(?s)<text[^>]*>(.*?)</text>", xml)
        if m and len(m.group(1)) > 100:
            import html as _html
            return wikitext_to_plain(_html.unescape(m.group(1)))
    fetcher.log_failure(page_url(lang, title),
                        "wikisource: API and Special:Export both empty/blocked")
    return None


def wikitext_to_plain(wikitext: str) -> str:
    text = wikitext
    text = re.sub(r"(?is)<ref[^>]*>.*?</ref>", " ", text)
    text = re.sub(r"(?is)<[^>]+>", " ", text)
    # Templates {{...}} (nested, iterate), tables, files/categories.
    for _ in range(6):
        new = re.sub(r"\{\{[^{}]*\}\}", " ", text)
        if new == text:
            break
        text = new
    text = re.sub(r"(?is)\{\|.*?\|\}", " ", text)
    text = re.sub(r"\[\[(?:File|Image|Category|श्रेणी|चित्र):[^\]]*\]\]", " ", text)
    text = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"\[https?://\S+\s+([^\]]*)\]", r"\1", text)
    text = re.sub(r"^=+\s*(.*?)\s*=+$", r"\1", text, flags=re.M)
    text = text.replace("'''", "").replace("''", "")
    text = re.sub(r"__\w+__", " ", text)
    return text


def parse_dump(dump_path: Path, title_filter: str = ""):
    """Yield (title, plain_text) from a Wikisource .xml.bz2 dump."""
    ns = {"mw": "http://www.mediawiki.org/xml/export-0.11/"}
    with bz2.open(dump_path, "rb") as fh:
        for _event, elem in ET.iterparse(fh, events=("end",)):
            if elem.tag.endswith("}page"):
                title_el = elem.find("mw:title", ns)
                text_el = elem.find(".//mw:text", ns)
                title = title_el.text if title_el is not None else ""
                if title and (not title_filter or title_filter in title) \
                        and text_el is not None and text_el.text:
                    yield title, wikitext_to_plain(text_el.text)
                elem.clear()
