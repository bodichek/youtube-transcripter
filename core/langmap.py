"""
CZ: Mapování ISO 639-1 jazykových kódů (které vrací YouTube i WhisperX) na FLORES-200 kódy,
    které používá překladový model NLLB-200 (např. 'en' -> 'eng_Latn', 'cs' -> 'ces_Latn').
EN: Maps ISO 639-1 language codes (as returned by YouTube and WhisperX) to the FLORES-200
    codes used by the NLLB-200 translation model (e.g. 'en' -> 'eng_Latn', 'cs' -> 'ces_Latn').
"""
from __future__ import annotations

# CZ: Nejběžnější jazyky YouTube. Neúplný seznam → fallback na angličtinu (viz to_flores).
# EN: The most common YouTube languages. Incomplete → falls back to English (see to_flores).
ISO_TO_FLORES: dict[str, str] = {
    "cs": "ces_Latn", "sk": "slk_Latn", "en": "eng_Latn", "de": "deu_Latn",
    "pl": "pol_Latn", "ru": "rus_Cyrl", "uk": "ukr_Cyrl", "es": "spa_Latn",
    "fr": "fra_Latn", "it": "ita_Latn", "pt": "por_Latn", "nl": "nld_Latn",
    "sv": "swe_Latn", "da": "dan_Latn", "no": "nob_Latn", "nb": "nob_Latn",
    "fi": "fin_Latn", "hu": "hun_Latn", "ro": "ron_Latn", "bg": "bul_Cyrl",
    "hr": "hrv_Latn", "sr": "srp_Cyrl", "sl": "slv_Latn", "el": "ell_Grek",
    "tr": "tur_Latn", "ar": "arb_Arab", "he": "heb_Hebr", "iw": "heb_Hebr",
    "hi": "hin_Deva", "ja": "jpn_Jpan", "ko": "kor_Hang", "vi": "vie_Latn",
    "th": "tha_Thai", "id": "ind_Latn", "ms": "zsm_Latn", "fa": "pes_Arab",
    "zh": "zho_Hans", "zh-hans": "zho_Hans", "zh-hant": "zho_Hant",
    "zh-cn": "zho_Hans", "zh-tw": "zho_Hant",
}


def to_flores(iso_code: str) -> str:
    """
    CZ: Převede ISO kód (i s regionem, např. 'en-US') na FLORES-200. Neznámé → 'eng_Latn'.
    EN: Converts an ISO code (region-aware, e.g. 'en-US') to FLORES-200. Unknown → 'eng_Latn'.
    """
    if not iso_code:
        return "eng_Latn"
    code = iso_code.lower().strip()
    if code in ISO_TO_FLORES:
        return ISO_TO_FLORES[code]
    base = code.split("-")[0]
    return ISO_TO_FLORES.get(base, "eng_Latn")


def base_iso(iso_code: str) -> str:
    """CZ: Vrátí základní ISO kód bez regionu ('en-US' -> 'en'). EN: Base ISO code ('en-US' -> 'en')."""
    return (iso_code or "").lower().split("-")[0]
