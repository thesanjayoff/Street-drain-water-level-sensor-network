"""Central configuration for Neermattam.

The application name lives in a single configurable constant (APP_NAME / APP_NAME_TA)
so the system can be renamed across backend, API, alerts, and dashboard UI from one place.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


# Single source of truth for application branding.
APP_NAME: str = os.getenv("NEERMATTAM_APP_NAME", "Neermattam")
APP_NAME_TA: str = os.getenv("NEERMATTAM_APP_NAME_TA", "நீர்மட்டம்")
APP_TAGLINE_EN: str = "Community Street-Drain Water-Level Advisory Network"
APP_TAGLINE_TA: str = "சமூக தெரு வடிகால் நீர்மட்ட ஆலோசனை வலையமைப்பு"
OPEN_DATA_LICENSE: str = "CC BY 4.0 (Data) / MIT (Code)"
OPEN_DATA_LICENSE_URL: str = "https://creativecommons.org/licenses/by/4.0/"


@dataclass(frozen=True)
class VerifiedEmergencyNumber:
    label_en: str
    label_ta: str
    number: str
    source: str
    verified_date: str


# Verified against Greater Chennai Corporation (GCC), TNSDMA, and Indianhelpline
# records on 2026-12-12. Verify locally before every monsoon deployment.
EMERGENCY_NUMBERS_VERIFIED_DATE: str = "2026-12-12"
VERIFIED_EMERGENCY_NUMBERS: tuple[VerifiedEmergencyNumber, ...] = (
    VerifiedEmergencyNumber(
        label_en="GCC 24x7 Flood & Civic Helpline",
        label_ta="சென்னை மாநகராட்சி 24x7 வெள்ள உதவி எண்",
        number="1913",
        source="Greater Chennai Corporation (chennaicorporation.gov.in)",
        verified_date=EMERGENCY_NUMBERS_VERIFIED_DATE,
    ),
    VerifiedEmergencyNumber(
        label_en="TN State Emergency Control Room (TNSDMA)",
        label_ta="தமிழ்நாடு மாநில அவசர கட்டுப்பாட்டு அறை",
        number="1070",
        source="Tamil Nadu State Disaster Management Authority",
        verified_date=EMERGENCY_NUMBERS_VERIFIED_DATE,
    ),
    VerifiedEmergencyNumber(
        label_en="Chennai District Emergency Control Room",
        label_ta="சென்னை மாவட்ட அவசர கட்டுப்பாட்டு அறை",
        number="1077",
        source="Chennai District Collectorate / TNSDMA",
        verified_date=EMERGENCY_NUMBERS_VERIFIED_DATE,
    ),
    VerifiedEmergencyNumber(
        label_en="Metrowater Sewage Overflow Helpline",
        label_ta="மெட்ரோவாட்டர் கழிவுநீர் வழிந்தோடல் உதவி",
        number="044-4567 4567",
        source="CMWSSB / TNSDMA Directory",
        verified_date=EMERGENCY_NUMBERS_VERIFIED_DATE,
    ),
    VerifiedEmergencyNumber(
        label_en="Pan-India Emergency Response",
        label_ta="இந்தியா அவசர உதவி எண்",
        number="112",
        source="National Emergency Response System (India)",
        verified_date=EMERGENCY_NUMBERS_VERIFIED_DATE,
    ),
    VerifiedEmergencyNumber(
        label_en="TANGEDCO Power / Downed Line",
        label_ta="மின்சாரம் / அறுந்த மின்கம்பி (TANGEDCO)",
        number="1912",
        source="TANGEDCO / TNSDMA Emergency Directory",
        verified_date=EMERGENCY_NUMBERS_VERIFIED_DATE,
    ),
)

OFFICIAL_PORTALS: tuple[dict[str, str], ...] = (
    {
        "name_en": "Greater Chennai Corporation Official Portal",
        "name_ta": "சென்னை மாநகராட்சி அதிகாரப்பூர்வ தளம்",
        "url": "https://chennaicorporation.gov.in/",
    },
    {
        "name_en": "Tamil Nadu State Disaster Management Authority (TNSDMA)",
        "name_ta": "தமிழ்நாடு மாநில பேரிடர் மேலாண்மை ஆணையம்",
        "url": "https://tnsdma.tn.gov.in/",
    },
    {
        "name_en": "India Meteorological Department (Chennai Regional Centre)",
        "name_ta": "இந்திய வானிலை ஆய்வு மையம் (சென்னை)",
        "url": "https://mausam.imd.gov.in/chennai/",
    },
)


@dataclass
class Settings:
    app_name: str = APP_NAME
    app_name_ta: str = APP_NAME_TA
    db_path: str = os.getenv("NEERMATTAM_DB_PATH", "data/neermattam.db")
    ingest_secret: str = os.getenv("NEERMATTAM_INGEST_SECRET", "dev-ingest-secret-change-me")
    jwt_secret: str = os.getenv("NEERMATTAM_JWT_SECRET", "dev-jwt-secret-change-me-at-least-32-bytes")
    downlink_hmac_secret: str = os.getenv("NEERMATTAM_DOWNLINK_SECRET", "dev-downlink-secret-change-me")
    stale_after_minutes: int = int(os.getenv("NEERMATTAM_STALE_MINUTES", "45"))
    alert_cooldown_minutes: int = int(os.getenv("NEERMATTAM_ALERT_COOLDOWN_MINUTES", "30"))
    public_rate_limit_per_min: int = int(os.getenv("NEERMATTAM_PUBLIC_RPM", "120"))
    enable_open_meteo: bool = os.getenv("NEERMATTAM_ENABLE_OPEN_METEO", "true").lower() == "true"
    lorawan_region: str = "IN865"
    in865_default_channels_mhz: tuple[float, ...] = (865.0625, 865.4025, 865.9850)
    privacy_coord_decimals: int = 3  # ~110m generalization for hidden/private-property sites
    volunteer_retention_days: int = 365
    raw_retention_days: int = 180
    no_ads_no_tracking: bool = True
    seed_demo_on_startup: bool = os.getenv("NEERMATTAM_SEED_DEMO", "true").lower() == "true"
    extra_config: dict[str, str] = field(default_factory=dict)


settings = Settings()
