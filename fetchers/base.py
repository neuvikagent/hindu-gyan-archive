"""Polite HTTP layer shared by every fetcher.

- robots.txt checked per host (urllib.robotparser), cached
- 1.2-2.0s randomized delay per host between requests
- exponential backoff on HTTP 429/5xx and connection errors
- forced UTF-8 decoding
- every failure appended to failed_urls.log
"""
from __future__ import annotations

import random
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import requests


@dataclass
class QueueEntry:
    url: str
    title: str
    category: str
    source: str
    author: str = ""
    language: str = "Sanskrit"
    script: str = "Devanagari+IAST"
    license_note: str = ""
    kind: str = "text"          # html | text | xml | itx | wikisource | ia
    meta: dict | None = None    # fetcher-specific (e.g. wiki title/lang)


class PoliteFetcher:
    def __init__(self, user_agent: str, delay_min: float = 1.2,
                 delay_max: float = 2.0, timeout: int = 60,
                 max_retries: int = 4, failed_log: Path | None = None):
        self.ua = user_agent
        self.delay_min, self.delay_max = delay_min, delay_max
        self.timeout, self.max_retries = timeout, max_retries
        self.failed_log = failed_log
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": user_agent,
                                     "Accept-Encoding": "gzip"})
        self._robots: dict[str, RobotFileParser | None] = {}
        self._last_hit: dict[str, float] = {}
        self._lock = threading.Lock()

    # -- robots ------------------------------------------------------------
    def allowed(self, url: str) -> bool:
        host = urlparse(url).netloc
        with self._lock:
            if host not in self._robots:
                rp = RobotFileParser()
                rp.set_url(f"{urlparse(url).scheme}://{host}/robots.txt")
                try:
                    # Fetch robots through the session so UA/timeout apply.
                    r = self.session.get(rp.url, timeout=20)
                    if r.status_code == 200:
                        rp.parse(r.text.splitlines())
                    else:
                        rp = None  # no robots.txt -> allowed
                except Exception:
                    rp = None
                self._robots[host] = rp
            rp = self._robots[host]
        if rp is None:
            return True
        try:
            return rp.can_fetch(self.ua, url)
        except Exception:
            return True

    def crawl_delay(self, url: str) -> float:
        host = urlparse(url).netloc
        rp = self._robots.get(host)
        base = random.uniform(self.delay_min, self.delay_max)
        if rp is not None:
            try:
                cd = rp.crawl_delay(self.ua)
                if cd:
                    base = max(base, float(cd))
            except Exception:
                pass
        return base

    def _throttle(self, url: str) -> None:
        host = urlparse(url).netloc
        with self._lock:
            last = self._last_hit.get(host, 0.0)
            wait = self.crawl_delay(url) - (time.time() - last)
            self._last_hit[host] = time.time() + max(0.0, wait)
        if wait > 0:
            time.sleep(wait)

    def log_failure(self, url: str, reason: str) -> None:
        if self.failed_log:
            with self._lock:
                with open(self.failed_log, "a", encoding="utf-8") as fh:
                    fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')}\t{url}\t{reason}\n")

    # -- fetch -------------------------------------------------------------
    def get(self, url: str, params: dict | None = None) -> str | None:
        """GET with robots + throttle + backoff. Returns UTF-8 text or None."""
        if not self.allowed(url):
            self.log_failure(url, "blocked by robots.txt")
            return None
        last_err = ""
        for attempt in range(self.max_retries + 1):
            self._throttle(url)
            try:
                resp = self.session.get(url, params=params, timeout=self.timeout)
            except requests.RequestException as exc:
                last_err = f"connection error: {exc}"
                time.sleep(min(60, 2 ** attempt * 2) + random.uniform(0, 1))
                continue
            if resp.status_code == 200:
                resp.encoding = "utf-8"          # forced UTF-8
                return resp.text
            if resp.status_code in (429, 500, 502, 503, 504):
                last_err = f"HTTP {resp.status_code}"
                retry_after = resp.headers.get("Retry-After")
                wait = float(retry_after) if (retry_after or "").isdigit() \
                    else min(120, 2 ** attempt * 3) + random.uniform(0, 2)
                time.sleep(wait)
                continue
            last_err = f"HTTP {resp.status_code}"
            break
        self.log_failure(url, last_err)
        return None

    def get_json(self, url: str, params: dict | None = None):
        text = self.get(url, params=params)
        if text is None:
            return None
        try:
            import json
            return json.loads(text)
        except Exception as exc:
            self.log_failure(url, f"bad JSON: {exc}")
            return None
