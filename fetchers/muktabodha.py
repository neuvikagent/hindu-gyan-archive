"""Muktabodha Digital Library — open-access searchable e-texts
(Shaiva/Shakta/Sri Vidya/Pancaratra/Natha Yoga traditions).

The new interface lives at muktabodha-digital-library.org and offers the
e-text collection + metadata as a one-click download; the legacy catalogue
is at muktalib7.com. This fetcher is deliberately conservative: it only
queues direct e-text download links (.txt/.xml/.pdf) that the public pages
themselves expose, respecting robots.txt. If no direct links are exposed
(JS-only UI), discovery returns [] and logs why — it never fabricates URLs
or bypasses a login. Drop the official bulk download into
Hindu_Gyan_Archive/_inbox/ and re-run with --ingest-inbox to fold it in.
"""
from __future__ import annotations

import re
from urllib.parse import urljoin

from config import categorize
from fetchers.base import PoliteFetcher, QueueEntry

SOURCE = "Muktabodha Digital Library"
LICENSE = ("Muktabodha e-text: freely available for research with attribution; "
           "see library terms")
PAGES = [
    "https://muktabodha-digital-library.org/",
    "https://muktabodha.org/digital-library/",
]
TEXT_LINK_RE = re.compile(
    r'href=["\']([^"\']+\.(?:txt|xml))["\']', re.IGNORECASE)


def discover(fetcher: PoliteFetcher, limit: int | None = None) -> list[QueueEntry]:
    entries: dict[str, QueueEntry] = {}
    for page in PAGES:
        html = fetcher.get(page)
        if not html:
            continue
        for href in TEXT_LINK_RE.findall(html):
            url = urljoin(page, href)
            stem = url.rsplit("/", 1)[-1].rsplit(".", 1)[0]
            title = stem.replace("-", " ").replace("_", " ").title()
            kind = "xml" if url.lower().endswith(".xml") else "text"
            entries.setdefault(url, QueueEntry(
                url=url, title=title, category=categorize(stem, "tantra agama"),
                source=SOURCE, language="Sanskrit",
                script="IAST+Devanagari", license_note=LICENSE, kind=kind))
            if limit and len(entries) >= limit:
                return list(entries.values())
    if not entries:
        fetcher.log_failure(
            PAGES[0],
            "muktabodha: no direct e-text links exposed on public pages "
            "(JS UI / bulk-download only); use --ingest-inbox with the "
            "official collection download")
    out = list(entries.values())
    return out[:limit] if limit else out
