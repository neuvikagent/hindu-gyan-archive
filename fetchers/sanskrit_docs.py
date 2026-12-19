"""SanskritDocuments.org — volunteer-prepared e-texts (HTML + ITX/ITRANS).

Site terms: prepared by volunteers for personal study and research; that
note is stored per book. We fetch the .itx source (clean ITRANS, no nav
noise) and convert ITRANS -> IAST -> Devanagari in the cleaner.
Discovery parses the site's category index pages for doc_*/*.itx links.
"""
from __future__ import annotations

import re

from config import categorize
from fetchers.base import PoliteFetcher, QueueEntry

SOURCE = "SanskritDocuments.org"
LICENSE = ("SanskritDocuments.org volunteer e-text: personal study/research; "
           "attribution to source and transliterator")
BASE = "https://sanskritdocuments.org/"

# (path, title, author)
SEEDS: list[tuple[str, str, str]] = [
    ("doc_upanishhat/krishnopan.itx", "Krishna Upanishad", ""),
    ("doc_upanishhat/gopIchandanopaniShat.itx", "Gopichandana Upanishad", ""),
    ("doc_upanishhat/IshAvAsyopanishadshAnkarabhAShya.itx",
     "Ishavasya Upanishad with Shankara Bhashya", "Shankaracharya"),
    ("doc_upanishhat/ishabhashyaGM.itx", "Isha Upanishad Bhashya", "Ganapati Muni"),
]

INDEX_PATHS = [
    "doc_upanishhat/", "doc_giitaa/", "doc_yoga/", "doc_shiva/",
    "doc_vishhnu/", "doc_devii/", "doc_z_misc_major_works/",
    "doc_veda/", "doc_puraana/", "doc_darshana/",
]


def _entry(path: str, title: str = "", author: str = "") -> QueueEntry:
    stem = path.rsplit("/", 1)[-1].replace(".itx", "")
    title = title or stem.replace("_", " ").title()
    return QueueEntry(
        url=BASE + path.lstrip("/"), title=title,
        category=categorize(path, title), source=SOURCE, author=author,
        language="Sanskrit", script="ITRANS->IAST+Devanagari",
        license_note=LICENSE, kind="itx")


def discover(fetcher: PoliteFetcher, limit: int | None = None) -> list[QueueEntry]:
    entries: dict[str, QueueEntry] = {}
    for path, title, author in SEEDS:
        e = _entry(path, title, author)
        entries[e.url] = e
    for index_path in INDEX_PATHS:
        html = fetcher.get(BASE + index_path)
        if not html:
            continue
        for href in re.findall(r'href=["\']([^"\']+\.itx)["\']', html):
            if href.startswith("http"):
                if "sanskritdocuments.org" not in href:
                    continue
                path = href.split("sanskritdocuments.org/", 1)[-1]
            elif href.startswith("/"):
                path = href.lstrip("/")
            else:
                path = index_path + href
            e = _entry(path)
            entries.setdefault(e.url, e)
            if limit and len(entries) >= limit:
                return list(entries.values())
    out = list(entries.values())
    return out[:limit] if limit else out
