# Hindu Gyan Archive

Modular, resumable Python pipeline that collects, cleans, formats,
deduplicates, and saves Hindu scripture / shastra e-texts — Veda &
Upanishad, Jyotish & Khagol, Ayurveda/Yoga, Tantra/Agama, Darshana,
ancient Indian science/math/shilpa, Purana/Itihasa/Niti — as
Devanagari + IAST Markdown and verse-segmented JSONL.

Runs on **GitHub Actions** (public repo, scheduled resumable batches that
commit the archive + `state.db` checkpoint back to the repo). No Colab.

## Sources (phase-wise, respectful crawling)

- **Phase 1:** GRETIL plaintext transformations, SanskritDocuments.org
  (ITX/ITRANS), Muktabodha Digital Library open-access e-texts (only
  direct links its public pages expose), Sanskrit + Hindi Wikisource
  (MediaWiki API; optional `.xml.bz2` dump parser in
  `fetchers/wikisource.py`).
- **Phase 2 (optional):** Internet Archive public-domain Sanskrit/Hindi
  items, `_djvu.txt`/`.txt` text layer first; OCR hook
  (`pypdfium2` + `pytesseract`, `san+hin+eng`) in
  `fetchers/internet_archive.py`.

Every fetcher enforces `robots.txt`, a polite 1.2–2.0 s randomized
per-host delay, exponential-backoff retries on HTTP 429/5xx, forced
UTF-8 decoding, and logs failures to `failed_urls.log`.

**Rights note:** the underlying ancient texts are public domain, but
modern e-text editions carry their own terms (GRETIL: reference/research
with attribution; SanskritDocuments: personal study/research;
Wikisource: CC BY-SA; Muktabodha: research with attribution). Each book
records its `license_note` and `source_url` — keep attribution, and
check the note before any redistribution or commercial use.

## Output

```
Hindu_Gyan_Archive/
  01_Veda_Upanishad/  02_Jyotish_Khagol/  03_Ayurveda_Yoga_Chitta/
  04_Tantra_Agama/    05_Darshana_Tarka/  06_Vigyan_Ganit_Shilpa/
  07_Purana_Itihasa_Niti/
  catalog.csv  manifest.json
```

Per book: `<slug>.md` (YAML frontmatter: title, category, author,
source, language, script, source_url, verse_count, sha256,
license_note) and `<slug>.jsonl` with schema
`{id, title, category, author, source, chapter, verse_no,
text_devanagari, text_iast, translation, source_url, hash}`.
`catalog.csv` + `manifest.json` refresh after every batch.

Cleaning: HTML/XML/ITX markup and editorial boilerplate stripped,
Unicode NFC, Devanagari ⇄ IAST via `indic-transliteration`
(`sanscript`) with the source script preserved verbatim, editions
deduplicated by SHA-256 on whitespace-normalized lowercase NFC text.

## Run

```bash
pip install -r requirements.txt
python main.py --test-mode            # 5 curated texts, verified
python main.py --phase1 --limit 400   # resumable batch
python main.py --phase2 --limit 400   # + Internet Archive
python main.py --verify
```

Resumability: SQLite `state.db` tracks every URL (status, SHA-256,
output paths, size, Drive path). Re-running skips done, retries failed,
marks identical content duplicate.

Google Drive: `--drive-sync` syncs a finished batch via rclone
(`HGA_RCLONE_REMOTE`), the Muse Drive connector CLI, or Drive API v3
resumable uploads, whichever is available. `--mode colab` writes
directly to a mounted `/content/drive/MyDrive/Hindu_Gyan_Archive/`
(supported, not used by the workflow).

## Layout

`config.py` · `state.py` · `cleaner.py` · `formatter.py` ·
`drive_sync.py` · `main.py` · `fetchers/` (`base.py`, `gretil.py`,
`sanskrit_docs.py`, `muktabodha.py`, `wikisource.py`,
`internet_archive.py`) · `.github/workflows/collect.yml`
