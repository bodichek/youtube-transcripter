"""
CZ: Uložené uživatelské volby (mezi spuštěními) — hlavně způsob přepisu (lokální model / OpenAI API)
    a případně zapamatovaný OpenAI klíč. Ukládá se do domovské složky uživatele, takže přežije
    přesun složky s aplikací. Když soubor nejde přečíst/zapsat, appka jede dál s prázdnými volbami.
EN: Persisted user preferences (across runs) — mainly the transcription mode (local model / OpenAI
    API) and optionally a remembered OpenAI key. Stored in the user's home dir so it survives moving
    the app folder. If the file can't be read/written, the app just continues with empty prefs.

POZOR / NOTE: OpenAI klíč se ukládá v čitelné podobě (jako .env). Na sdíleném počítači ho neukládej.
"""
from __future__ import annotations

import json
from pathlib import Path

_DIR = Path.home() / ".youtube_transcripter"
_FILE = _DIR / "prefs.json"


def prefs_path() -> Path:
    """CZ: Cesta k souboru s volbami. EN: Path to the prefs file."""
    return _FILE


def load_prefs() -> dict:
    """CZ: Načte volby (nebo {} když nejsou/nelze číst). EN: Loads prefs (or {} on error)."""
    try:
        return json.loads(_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — chybějící/rozbitý soubor = žádné volby
        return {}


def save_prefs(data: dict) -> None:
    """CZ: Uloží volby (tiše, chyba nesmí shodit appku). EN: Saves prefs (silent, must not crash)."""
    try:
        _DIR.mkdir(parents=True, exist_ok=True)
        _FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:  # noqa: BLE001 — když nejde zapsat, prostě se nic nezapamatuje
        pass
