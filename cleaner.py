"""Cleaning, NFC normalization, Devanagari<->IAST, verse segmentation.

Uses `indic-transliteration` (sanscript) when installed; otherwise falls back
to a built-in Devanagari->IAST table so the pipeline never hard-fails.
Original script is always preserved: we only *derive* the missing side.
"""
from __future__ import annotations

import hashlib
import html as html_mod
import re
import unicodedata
from dataclasses import dataclass

try:
    from indic_transliteration import sanscript as _sanscript
except Exception:  # pragma: no cover
    _sanscript = None

DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
IAST_DIACRITIC_RE = re.compile(r"[āīūṛṝḷḹṅñṭḍṇśṣḥṃṁĀĪŪṚṜḶṄÑṬḌṆŚṢḤṂ]")

BOILERPLATE_PATTERNS = [
    r"^this (gretil )?text file is for reference purposes only.*$",
    r"^this file is an? (html|plain text) transformation of.*$",
    r"^for a more extensive header.*$",
    r"^publisher:.*(gretil|göttingen register).*$",
    r"^this e-text was provided to gretil.*$",
    r"^the file will be immediately removed.*$",
    r"^text converted to unicode.*$",
    r"^unless indicated otherwise, accents have been dropped.*$",
    r"^for (a comprehensive list|further information) see:.*$",
    r"^this text is prepared by volunteers.*$",
    r"^.*to be used for personal study.*$",
    r"^send corrections to.*$",
    r"^last updated.*$",
    r"^https?://sanskritdocuments\.org/?$",
    r"^\(c\)\s.*$",
    r"^data entry:.*$",
    r"^contribution:.*$",
    r"^date of this version:.*$",
    r"^revisions?:?$",
    r"^-\s*\d{4}-\d{2}-\d{2}:.*(tei encoding|mass conversion).*$",
    r"^\|.*\|$",                       # GRETIL encoding tables
    r"^#+\s*(header|text)\s*$",
    r"^header\s*$",
]
_BOILER_RE = [re.compile(p, re.IGNORECASE) for p in BOILERPLATE_PATTERNS]

PAGE_MARKER_RE = re.compile(
    r"(\[\s*(?:p\.?|page|fol\.?)\s*[\divxlc]+\s*\]|\(\s*[A-Z]\s*\d+[ab]\s*\)|"
    r"\bp\.\s*\d+\b|\{\s*[OX]\s*\})", re.IGNORECASE)
FOOTNOTE_RE = re.compile(r"\[\d+\]|\^\d+\b")


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text or "")


def content_hash(text: str) -> str:
    """SHA-256 on whitespace-normalized lowercase NFC text (dedup key)."""
    norm = re.sub(r"\s+", " ", nfc(text).lower()).strip()
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def verse_hash(text: str) -> str:
    return content_hash(text)[:16]


# ---------------------------------------------------------------------------
# HTML / XML / ITX stripping
# ---------------------------------------------------------------------------
def strip_html(raw: str) -> str:
    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(raw, "lxml")
        for tag in soup(["script", "style", "nav", "header", "footer",
                         "form", "noscript", "iframe", "svg"]):
            tag.decompose()
        # Drop obvious navigation / boilerplate containers by class/id.
        for tag in soup.find_all(attrs={"class": re.compile(
                r"nav|menu|footer|header|sidebar|breadcrumb|printfooter|catlinks|mw-jump", re.I)}):
            tag.decompose()
        main = soup.find(id="mw-content-text") or soup.body or soup
        text = main.get_text("\n")
    except Exception:
        text = re.sub(r"(?is)<(script|style|nav|header|footer).*?</\1>", " ", raw)
        text = re.sub(r"(?s)<br\s*/?>", "\n", text)
        text = re.sub(r"(?s)</(p|div|li|tr|h[1-6])>", "\n", text)
        text = re.sub(r"(?s)<[^>]+>", " ", text)
        text = html_mod.unescape(text)
    return text


def strip_xml(raw: str) -> str:
    text = re.sub(r"(?is)<teiHeader.*?</teiHeader>", " ", raw)
    text = re.sub(r"(?s)<(lb|pb)[^>]*/>", "\n", text)
    text = re.sub(r"(?s)</(l|p|lg|div|head)>", "\n", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    return html_mod.unescape(text)


_ITX_CMD_RE = re.compile(r"\\[a-zA-Z]+(\{[^}]*\})?")
def strip_itx(raw: str) -> str:
    """SanskritDocuments .itx (ITRANS-in-LaTeX) -> plain ITRANS lines."""
    lines = []
    in_doc = "\\begin{document}" not in raw
    for line in raw.splitlines():
        if "\\begin{document}" in line:
            in_doc = True
            continue
        if "\\end{document}" in line:
            break
        if not in_doc or line.lstrip().startswith("%"):
            continue
        line = re.sub(r"\\(engtitle|itxtitle)\{([^}]*)\}", r"\2", line)
        line = line.replace("##", " ").replace("\\endtitles", " ")
        line = _ITX_CMD_RE.sub(" ", line)
        line = line.replace("{", "").replace("}", "")
        lines.append(line)
    return "\n".join(lines)


def clean_text(raw: str, kind: str = "text") -> str:
    if kind == "html":
        text = strip_html(raw)
    elif kind == "xml":
        text = strip_xml(raw)
    elif kind == "itx":
        text = strip_itx(raw)
    else:
        text = raw
    text = nfc(text)
    # GRETIL plaintext: keep only the body after the "# Text" marker.
    m = re.search(r"(?im)^#\s*Text\s*$", text)
    if m:
        text = text[m.end():]
    out: list[str] = []
    for line in text.splitlines():
        line = PAGE_MARKER_RE.sub(" ", line)
        line = FOOTNOTE_RE.sub("", line)
        line = re.sub(r"[ \t]+", " ", line).strip()
        if not line:
            if out and out[-1] != "":
                out.append("")
            continue
        if any(p.match(line) for p in _BOILER_RE):
            continue
        out.append(line)
    text = "\n".join(out)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return nfc(text)


# ---------------------------------------------------------------------------
# Transliteration
# ---------------------------------------------------------------------------
_FALLBACK_DEV2IAST = {
    "अ": "a", "आ": "ā", "इ": "i", "ई": "ī", "उ": "u", "ऊ": "ū", "ऋ": "ṛ",
    "ॠ": "ṝ", "ऌ": "ḷ", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au",
    "क": "ka", "ख": "kha", "ग": "ga", "घ": "gha", "ङ": "ṅa", "च": "ca",
    "छ": "cha", "ज": "ja", "झ": "jha", "ञ": "ña", "ट": "ṭa", "ठ": "ṭha",
    "ड": "ḍa", "ढ": "ḍha", "ण": "ṇa", "त": "ta", "थ": "tha", "द": "da",
    "ध": "dha", "न": "na", "प": "pa", "फ": "pha", "ब": "ba", "भ": "bha",
    "म": "ma", "य": "ya", "र": "ra", "ल": "la", "व": "va", "श": "śa",
    "ष": "ṣa", "स": "sa", "ह": "ha", "ळ": "ḻa",
    "ा": "ā", "ि": "i", "ी": "ī", "ु": "u", "ू": "ū", "ृ": "ṛ", "ॄ": "ṝ",
    "ॢ": "ḷ", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
    "ं": "ṃ", "ः": "ḥ", "ँ": "ṁ", "ॐ": "oṃ", "ऽ": "'", "।": "|", "॥": "||",
}
_VIRAMA = "्"


def _fallback_dev_to_iast(text: str) -> str:
    out, i, chars = [], 0, list(text)
    while i < len(chars):
        ch = chars[i]
        if ch in _FALLBACK_DEV2IAST:
            val = _FALLBACK_DEV2IAST[ch]
            nxt = chars[i + 1] if i + 1 < len(chars) else ""
            if nxt == _VIRAMA and val.endswith("a") and len(val) > 1:
                out.append(val[:-1]); i += 2; continue
            if nxt in _FALLBACK_DEV2IAST and nxt not in "अआइईउऊऋॠऌएऐओऔॐ।॥" \
                    and val.endswith("a") and len(val) > 1 and ch not in "अआइईउऊऋॠऌएऐओऔ":
                out.append(val[:-1]); i += 1; continue
            out.append(val); i += 1; continue
        if ch == _VIRAMA:
            i += 1; continue
        out.append(ch); i += 1
    return "".join(out)


def devanagari_to_iast(text: str) -> str:
    if not text or not DEVANAGARI_RE.search(text):
        return text
    if _sanscript is not None:
        try:
            return nfc(_sanscript.transliterate(
                text, _sanscript.DEVANAGARI, _sanscript.IAST))
        except Exception:
            pass
    return nfc(_fallback_dev_to_iast(text))


def iast_to_devanagari(text: str) -> str:
    if not text or DEVANAGARI_RE.search(text):
        return text
    if _sanscript is not None:
        try:
            return nfc(_sanscript.transliterate(
                text, _sanscript.IAST, _sanscript.DEVANAGARI))
        except Exception:
            pass
    return text  # honest fallback: leave IAST, caller records script


# ITRANS (SanskritDocuments) -> IAST, longest-first replacements.
_ITRANS_MAP = [
    ("R^i", "ṛ"), ("R^I", "ṝ"), ("L^i", "ḷ"), ("kSh", "kṣ"), ("j~n", "jñ"),
    ("shh", "ṣ"), ("Sh", "ṣ"), ("sh", "ś"), ("~N", "ṅ"), ("~n", "ñ"),
    ("N^", "ṇ"), ("T", "ṭ"), ("D", "ḍ"), ("N", "ṇ"), ("aa", "ā"), ("A", "ā"),
    ("ii", "ī"), ("I", "ī"), ("uu", "ū"), ("U", "ū"), ("ai", "ai"), ("au", "au"),
    ("M", "ṃ"), ("H", "ḥ"), ("OM", "oṃ"), ("oM", "oṃ"), (".m", "ṃ"),
    (".h", "ḥ"), ("~m", "ṁ"), ("chh", "ch"), ("Ch", "ch"), ("c", "c"),
]

def itrans_to_iast(text: str) -> str:
    if _sanscript is not None:
        try:
            return nfc(_sanscript.transliterate(
                text, _sanscript.ITRANS, _sanscript.IAST))
        except Exception:
            pass
    out = text
    for src, dst in _ITRANS_MAP:
        out = out.replace(src, dst)
    return nfc(out)


def both_scripts(text: str) -> tuple[str, str]:
    """Return (devanagari, iast). Whichever side the source gave us is kept
    verbatim (NFC); the other is derived."""
    text = nfc(text.strip())
    if DEVANAGARI_RE.search(text):
        return text, devanagari_to_iast(text)
    return iast_to_devanagari(text), text


# ---------------------------------------------------------------------------
# Segmentation
# ---------------------------------------------------------------------------
@dataclass
class Verse:
    chapter: str
    verse_no: str
    text: str


_CHAPTER_RE = re.compile(
    r"^(?:.*?\b)?(prathama[ḥh]?|dvitīya[ḥh]?|tṛtīya[ḥh]?|caturtha[ḥh]?|"
    r"pañcama[ḥh]?|ṣaṣṭha[ḥh]?|saptama[ḥh]?|aṣṭama[ḥh]?|navama[ḥh]?|"
    r"daśama[ḥh]?|ekādaśa[ḥh]?|dvādaśa[ḥh]?)\s+(adhyāya[ḥh]?|pāda[ḥh]?|"
    r"khaṇḍa[ḥh]?|valli|vargah?|sarga[ḥh]?|parvan?|kāṇḍa[ḥh]?)\b.*$|"
    r"^.*(अध्यायः?|पादः|खण्डः|वल्ली|सर्गः|काण्डम्?)\s*॥?\s*$", re.IGNORECASE)
_REF_RE = re.compile(r"\|\|\s*([A-Za-z_]*\s*\d+(?:\.\d+)*)\s*\|\||"
                     r"॥\s*([०-९\d]+(?:\.[०-९\d]+)*)\s*॥|"
                     r"\b([A-Za-z]{1,6}_?\d+\.\d+)\b")


def segment(text: str) -> list[Verse]:
    """Split cleaned text into chapter/verse units.

    Strategy: walk lines, track chapter headings, split on || ref || /
    ॥ n ॥ verse terminators; fall back to paragraph chunks so prose
    (bhashya, Ayurveda) still yields usable records.
    """
    verses: list[Verse] = []
    chapter = "1"
    chapter_idx = 1
    buf: list[str] = []
    auto_no = 0

    def flush(ref: str | None = None):
        nonlocal auto_no
        body = " ".join(buf).strip(" |")
        buf.clear()
        if len(body) < 3:
            return
        auto_no += 1
        verse_no = ref or str(auto_no)
        ch = chapter
        if ref and "." in ref:
            parts = re.findall(r"\d+", ref)
            if len(parts) >= 2:
                ch, verse_no = parts[0], ".".join(parts[1:])
        verses.append(Verse(chapter=str(ch), verse_no=str(verse_no), text=nfc(body)))

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            if buf and len(" ".join(buf)) > 400:   # long prose paragraph
                flush()
            continue
        if _CHAPTER_RE.match(line) and len(line) < 120:
            flush()
            chapter_idx += 1 if verses else 0
            chapter = str(chapter_idx)
            auto_no = 0
            continue
        # Split line on verse terminators, keeping the reference number.
        pos = 0
        for m in _REF_RE.finditer(line):
            seg = line[pos:m.start()].strip()
            if seg:
                buf.append(seg)
            ref = next(g for g in m.groups() if g)
            flush(ref.strip())
            pos = m.end()
        tail = line[pos:].strip()
        if tail:
            # A trailing "1.1" style reference at line end (GRETIL Gita style).
            m2 = re.search(r"\s(\d+\.\d+)\s*$", tail)
            if m2 and len(tail) > 12:
                buf.append(tail[:m2.start()].strip())
                flush(m2.group(1))
            else:
                buf.append(tail)
                if len(" ".join(buf)) > 1200:     # prose safety chunk
                    flush()
    flush()
    return verses
