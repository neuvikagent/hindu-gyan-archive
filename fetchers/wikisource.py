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
    # हनुमान चालीसा page was deleted from hi.wikisource (Dec 2024).
]


def api_url(lang: str) -> str:
    return f"https://{lang}.wikisource.org/w/api.php"


def page_url(lang: str, title: str) -> str:
    return f"https://{lang}.wikisource.org/wiki/{quote(title)}"


CATEGORIES = [
    ("sa", "श्रेणी:उपनिषद्"), ("sa", "श्रेणी:वेदः"), ("sa", "श्रेणी:पुराणम्"),
    ("sa", "श्रेणी:दर्शनम्"), ("sa", "श्रेणी:तन्त्रम्"), ("sa", "श्रेणी:योगः"),
    ("sa", "श्रेणी:आयुर्वेदः"), ("sa", "श्रेणी:ज्योतिषम्"),
    ("hi", "श्रेणी:पुराण"), ("hi", "श्रेणी:उपनिषद"), ("hi", "श्रेणी:वेद"),
    ("hi", "श्रेणी:योग"), ("hi", "श्रेणी:आयुर्वेद"), ("hi", "श्रेणी:ज्योतिष"),
]


def discover(fetcher: PoliteFetcher, limit: int | None = None) -> list[QueueEntry]:
    entries = []
    seen = set()
    # Category crawl via article-space category pages (robots-allowed).
    for lang, cat in CATEGORIES:
        html = fetcher.get(page_url(lang, cat))
        if not html:
            continue
        for href in re.findall(r'href="/wiki/([^"#?]+)"', html):
            from urllib.parse import unquote
            title = unquote(href).replace("_", " ")
            if ":" in title or title in seen:
                continue
            seen.add(title)
            entries.append(QueueEntry(
                url=page_url(lang, title), title=title,
                category=categorize(cat + " " + title, title),
                source=f"{SOURCE} ({lang})", author="",
                language="Sanskrit" if lang == "sa" else "Hindi",
                script="Devanagari+IAST", license_note=LICENSE,
                kind="wikisource", meta={"lang": lang, "title": title}))
    for lang, title, author, hint in SEEDS:
        entries.append(QueueEntry(
            url=page_url(lang, title), title=title,
            category=categorize(hint, title), source=f"{SOURCE} ({lang})",
            author=author, language="Sanskrit" if lang == "sa" else "Hindi",
            script="Devanagari+IAST", license_note=LICENSE,
            kind="wikisource", meta={"lang": lang, "title": title}))
    return entries[:limit] if limit else entries


def fetch_wikitext(fetcher: PoliteFetcher, lang: str, title: str) -> str | None:
    """Fetch the article page HTML.

    Wikimedia robots.txt disallows /w/ (api.php) and /wiki/Special: for
    generic agents but allows article pages under /wiki/, so the polite
    route is the article HTML itself, parsed down to the content div.
    """
    html = fetcher.get(page_url(lang, title))
    if not html:
        fetcher.log_failure(page_url(lang, title),
                            "wikisource: article page fetch failed")
        return None
    try:
        from bs4 import BeautifulSoup
        try:
            soup = BeautifulSoup(html, "lxml")
        except Exception:
            soup = BeautifulSoup(html, "html.parser")
        content = soup.select_one(".mw-parser-output") or soup.body
        if content is None:
            return None
        for tag in content.select(
                ".mw-editsection, .navbox, .noprint, table.metadata, "
                ".reference, sup.reference, style, script"):
            tag.decompose()
        text = content.get_text("\n")
    except Exception:
        text = re.sub(r"(?is)<script.*?</script>|<style.*?</style>", " ", html)
        text = re.sub(r"(?s)<[^>]+>", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text if len(text) > 100 else None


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
