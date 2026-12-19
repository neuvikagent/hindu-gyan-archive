"""GRETIL (Goettingen Register of Electronic Texts in Indian Languages).

Plaintext transformations are cleanest:
  https://gretil.sub.uni-goettingen.de/gretil/corpustei/transformations/plaintext/sa_<name>.txt
HTML transformations:
  https://gretil.uni-goettingen.de/gretil/corpustei/transformations/html/sa_<name>.htm

Discovery parses the corpus index pages for sa_*.htm links and maps each to
its plaintext twin. Curated seeds guarantee the core canon even if the index
layout changes. GRETIL asks that texts be used for reference/research with
attribution; that note is stored per book (license_note).
"""
from __future__ import annotations

import re
from urllib.parse import urljoin

from config import categorize
from fetchers.base import PoliteFetcher, QueueEntry

SOURCE = "GRETIL"
LICENSE = ("GRETIL e-text: reference/research use with attribution; "
           "underlying edition rights as in source header")
PLAIN = "https://gretil.sub.uni-goettingen.de/gretil/corpustei/transformations/plaintext/"
INDEX_URLS = [
    "https://gretil.uni-goettingen.de/gretil/corpustei/transformations/html/",
    "https://gretil.sub.uni-goettingen.de/gretil/corpustei/transformations/html/",
]

# (file stem, title, author) — verified-style stems; missing ones log & skip.
SEEDS: list[tuple[str, str, str]] = [
    ("sa_pataJjali-yogasUtra", "Patanjali Yogasutra", "Patanjali"),
    ("sa_mANDUkyopaniSad-comm", "Mandukya Upanishad with commentary", "Gaudapada / Shankara"),
    ("sa_brahmabindUpaniSad", "Brahmabindu Upanishad", ""),
    ("sa_bhagavadgItA", "Bhagavadgita", "Vyasa"),
    ("sa_Rgveda", "Rigveda Samhita", ""),
    ("sa_atharvaveda", "Atharvaveda Samhita", ""),
    ("sa_chAndogyopaniSad", "Chandogya Upanishad", ""),
    ("sa_bRhadAraNyakopaniSad", "Brihadaranyaka Upanishad", "Yajnavalkya"),
    ("sa_kaThopaniSad", "Katha Upanishad", ""),
    ("sa_kenopaniSad", "Kena Upanishad", ""),
    ("sa_praznopaniSad", "Prashna Upanishad", ""),
    ("sa_muNDakopaniSad", "Mundaka Upanishad", ""),
    ("sa_taittirIyopaniSad", "Taittiriya Upanishad", ""),
    ("sa_aitareyopaniSad", "Aitareya Upanishad", ""),
    ("sa_zvetAzvataropaniSad", "Shvetashvatara Upanishad", ""),
    ("sa_caraka-saMhitA", "Charaka Samhita", "Charaka"),
    ("sa_suzruta-saMhitA", "Sushruta Samhita", "Sushruta"),
    ("sa_aSTAGgahRdaya", "Ashtanga Hridaya", "Vagbhata"),
    ("sa_varAhamihira-bRhatsaMhitA", "Brihat Samhita", "Varahamihira"),
    ("sa_varAhamihira-bRhajjAtaka", "Brihajjataka", "Varahamihira"),
    ("sa_sUryasiddhAnta", "Surya Siddhanta", ""),
    ("sa_AryabhaTIya", "Aryabhatiya", "Aryabhata"),
    ("sa_bhAskara-lIlAvatI", "Lilavati", "Bhaskara II"),
    ("sa_haThayogapradIpikA", "Hatha Yoga Pradipika", "Svatmarama"),
    ("sa_gheraNDasaMhitA", "Gheranda Samhita", "Gheranda"),
    ("sa_zivasaMhitA", "Shiva Samhita", ""),
    ("sa_vijJAnabhairava", "Vijnana Bhairava Tantra", ""),
    ("sa_kaulajJAnanirNaya", "Kaulajnana Nirnaya", "Matsyendranatha"),
    ("sa_kulArNavatantra", "Kularnava Tantra", ""),
    ("sa_mahAnirvANatantra", "Mahanirvana Tantra", ""),
    ("sa_rudrayAmala", "Rudrayamala Tantra", ""),
    ("sa_spandakArikA", "Spanda Karika", "Vasugupta"),
    ("sa_zivasUtra", "Shiva Sutra", "Vasugupta"),
    ("sa_nyAyasUtra", "Nyaya Sutra", "Gautama"),
    ("sa_vaizeSikasUtra", "Vaisheshika Sutra", "Kanada"),
    ("sa_sAMkhyakArikA", "Samkhya Karika", "Ishvarakrishna"),
    ("sa_brahmasUtra", "Brahma Sutra", "Badarayana"),
    ("sa_mImAMsAsUtra", "Mimamsa Sutra", "Jaimini"),
    ("sa_arthazAstra", "Arthashastra", "Kautilya"),
    ("sa_mayamata", "Mayamata (Vastu)", ""),
    ("sa_mAnasAra", "Manasara (Shilpa)", ""),
    ("sa_samarAGgaNasUtradhAra", "Samarangana Sutradhara", "Bhoja"),
    ("sa_viSNupurANa", "Vishnu Purana", "Vyasa"),
    ("sa_bhAgavatapurANa", "Bhagavata Purana", "Vyasa"),
    ("sa_mArkaNdeyapurANa", "Markandeya Purana", "Vyasa"),
    ("sa_mahAbhArata", "Mahabharata", "Vyasa"),
    ("sa_rAmAyaNa", "Ramayana", "Valmiki"),
    ("sa_manusmRti", "Manusmriti", "Manu"),
    ("sa_paJcatantra", "Panchatantra", "Vishnusharma"),
    ("sa_hitopadeza", "Hitopadesha", "Narayana"),
    ("sa_nATyazAstra", "Natya Shastra", "Bharata"),
    ("sa_aSTAdhyAyI", "Ashtadhyayi", "Panini"),
]


def _entry(stem: str, title: str = "", author: str = "") -> QueueEntry:
    title = title or stem.replace("sa_", "").replace("-", " ").replace("_", " ").title()
    return QueueEntry(
        url=f"{PLAIN}{stem}.txt", title=title,
        category=categorize(stem, title), source=SOURCE, author=author,
        language="Sanskrit", script="IAST+Devanagari",
        license_note=LICENSE, kind="text")


def discover(fetcher: PoliteFetcher, limit: int | None = None) -> list[QueueEntry]:
    entries: dict[str, QueueEntry] = {}
    for stem, title, author in SEEDS:
        e = _entry(stem, title, author)
        entries[e.url] = e
    # Index discovery (best-effort; seeds already cover the core canon).
    for index in INDEX_URLS:
        html = fetcher.get(index)
        if not html:
            continue
        for href in re.findall(r'href=["\']([^"\']*sa_[^"\']+\.(?:htm|html|txt))["\']', html):
            stem = re.sub(r"\.(htm|html|txt)$", "", href.rsplit("/", 1)[-1])
            e = _entry(stem)
            entries.setdefault(e.url, e)
            if limit and len(entries) >= limit:
                break
        if len(entries) > len(SEEDS):
            break  # one working index is enough
    out = list(entries.values())
    return out[:limit] if limit else out
