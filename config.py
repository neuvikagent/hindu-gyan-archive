"""Central configuration for the Hindu Gyan Archive pipeline."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
ARCHIVE_NAME = "Hindu_Gyan_Archive"

CATEGORIES: dict[str, str] = {
    "01_Veda_Upanishad": "Veda & Upanishad",
    "02_Jyotish_Khagol": "Jyotish & Khagol (astronomy/astrology)",
    "03_Ayurveda_Yoga_Chitta": "Ayurveda, Yoga & Chitta",
    "04_Tantra_Agama": "Tantra & Agama",
    "05_Darshana_Tarka": "Darshana & Tarka (philosophy/logic)",
    "06_Vigyan_Ganit_Shilpa": "Vigyan, Ganit & Shilpa (science/math/architecture)",
    "07_Purana_Itihasa_Niti": "Purana, Itihasa & Niti",
}

# Keyword -> category folder. Order matters: first match wins, so specific
# traditions are listed before generic ones.
CATEGORY_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("04_Tantra_Agama", ("tantra", "agama", "saMhitA-tantra", "kula", "kaula",
                          "bhairava", "shakta", "Sakta", "srIvidyA", "pAJcarAtra",
                          "pancaratra", "shaiva", "Saiva", "shiva-sutra", "SivasUtra",
                          "spanda", "pratyabhijna", "vijJAnabhairava", "rudrayAmala",
                          "mahAnirvANa", "kulArNava", "netratantra", "svacchanda",
                          "mAlinIvijaya", "tantrAloka", "kAmakalA", "devImAhAtmya-tantra")),
    ("02_Jyotish_Khagol", ("jyotish", "jyotiSa", "bRhatsaMhitA", "brihatsamhita",
                            "bRhajjAtaka", "horA", "jAtaka", "sUryasiddhAnta",
                            "suryasiddhanta", "AryabhaTIya", "aryabhatiya",
                            "siddhAntashiromaNi", "golAdhyAya", "graha", "nakSatra",
                            "muhUrta", "phaladIpikA", "laghujAtaka", "varAhamihira",
                            "bhAskara", "lilAvatI", "bIjagaNita")),
    ("03_Ayurveda_Yoga_Chitta", ("Ayurveda", "caraka", "suSruta", "sushruta",
                                  "aSTAGgahRdaya", "ashtanga-hridaya", "vAg bhaTa",
                                  "mAdhavanidAna", "bhAvaprakAsha", "shArGgadhara",
                                  "yogasUtra", "yoga-sutra", "yogasUtra", "haThayoga",
                                  "gheraNDa", "shivasaMhitA-yoga", "yogashAstra",
                                  "yogavAsiSTha", "yogabIja", "yogacUDAmaNi",
                                  "dhyAnabindu", "nAdabindu", "yogatattva")),
    ("06_Vigyan_Ganit_Shilpa", ("gaNita", "ganita", "shulba", "SulbasUtra",
                                 "vastu", "shilpa", "Silpa", "mayamata", "mAnasAra",
                                 "samarAGgaNa", "aparAjita", "rasa", "rasArNava",
                                 "rasaratna", "kRShishAstra", "vRkSAyurveda",
                                 "arthashAstra", "arthaSAstra", "kAmasUtra")),
    ("05_Darshana_Tarka", ("darshana", "darSana", "nyAya", "vaisheshika", "vaiSeSika",
                            "sAMkhya", "samkhya", "mImAMsA", "vedAnta", "brahmasUtra",
                            "tarka", "pramANa", "kArikA", "bhASya", "shAstra",
                            "pataJjali-mahAbhASya", "aSTAdhyAyI", "vyAkaraNa",
                            "nirukta", "chandaH", "kAvya", "nATyashAstra", "alaGkAra")),
    ("07_Purana_Itihasa_Niti", ("purANa", "purana", "mahAbhArata", "rAmAyaNa",
                                 "ramayana", "bhAgavata", "viSNupurANa", "shivapurANa",
                                 "devIbhAgavata", "mArkaNdeya", "harivaMsha",
                                 "bhagavadgItA", "bhagavadgita", "gItA", "nIti",
                                 "paJcatantra", "hitopadesha", "manusmRti",
                                 "yAjJavalkya", "kathAsaritsAgara")),
    ("01_Veda_Upanishad", ("veda", "Rgveda", "rigveda", "yajurveda", "sAmaveda",
                            "atharvaveda", "upaniSad", "upanishad", "upaniShat",
                            "brAhmaNa", "AraNyaka", "saMhitA", "shrauta", "gRhya",
                            "kalpasUtra", "prAtishAkhya", "shikSA")),
]

DEFAULT_CATEGORY = "05_Darshana_Tarka"


def categorize(*hints: str) -> str:
    """Map title/slug/url hints to one of the seven archive folders."""
    hay = " ".join(h for h in hints if h)
    low = hay.lower()
    for folder, keys in CATEGORY_KEYWORDS:
        for k in keys:
            if k.lower() in low:
                return folder
    return DEFAULT_CATEGORY


@dataclass
class Config:
    mode: str = "local"                      # "local" | "colab"
    output_root: Path = field(default_factory=lambda: BASE_DIR / ARCHIVE_NAME)
    state_db: Path = field(default_factory=lambda: BASE_DIR / "state.db")
    failed_log: Path = field(default_factory=lambda: BASE_DIR / "failed_urls.log")
    user_agent: str = ("HinduGyanArchive/1.0 "
                       "(+https://github.com/neuvikagent/hindu-gyan-archive; "
                       "personal research archive, polite robots-respecting crawler)")
    delay_min: float = 1.2                   # seconds, per host
    delay_max: float = 2.0
    timeout: int = 60
    max_retries: int = 4
    batch_size: int = 25                     # catalog/manifest refresh cadence
    drive_folder_name: str = ARCHIVE_NAME
    rclone_remote: str = os.environ.get("HGA_RCLONE_REMOTE", "")  # e.g. "gdrive:"
    hatch_cli: str = "/opt/hatch/bin/hatch_gws_cli"

    def resolve_output(self) -> Path:
        if self.mode == "colab":
            root = Path("/content/drive/MyDrive") / ARCHIVE_NAME
            root.mkdir(parents=True, exist_ok=True)
            return root
        self.output_root.mkdir(parents=True, exist_ok=True)
        return self.output_root

    def ensure_layout(self, root: Path | None = None) -> Path:
        root = root or self.resolve_output()
        for folder in CATEGORIES:
            (root / folder).mkdir(parents=True, exist_ok=True)
        return root
