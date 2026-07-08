"""
CZ: Přehled schopností aplikace pro dané nastavení — jaké zdroje umí stáhnout, odkud vezme titulky
    a která cesta přepisu řeči (STT) je právě aktivní (lokální WhisperX vs. OpenAI API vs. nic).
    Slouží GUI k vypsání potvrzovacího okna, ať UI jen zobrazí hotové řádky.
EN: A capability overview for the given settings — which sources can be downloaded, where captions
    come from, and which speech-to-text path is currently active (local WhisperX vs. OpenAI API vs.
    none). Used by the GUI to render a confirmation dialog, so the UI just prints ready-made lines.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

import config

if TYPE_CHECKING:
    from config import Settings

# CZ: Lidsky čitelný výčet podporovaných zdrojů (audio stahuje yt-dlp, bez klíčů).
# EN: Human-readable list of supported sources (audio downloaded by yt-dlp, no keys).
_VIDEO_SOURCES: list[str] = [
    "YouTube (i Shorts/live)", "Vimeo", "Dailymotion", "Twitch (VOD/klipy)", "Rumble",
    "Odysee", "Bilibili", "Reddit", "X/Twitter", "TikTok", "Facebook (veřejné)",
    "ČT iVysílání", "Stream.cz", "Seznam Zprávy",
]

# CZ: Podcasty s veřejným RSS/MP3. EN: Podcasts with public RSS/MP3.
_PODCAST_SOURCES: list[str] = [
    "Apple Podcasts", "SoundCloud", "Podbean", "Buzzsprout", "Libsyn", "Megaphone",
    "Acast", "Simplecast", "Spreaker", "mujRozhlas / Český rozhlas",
]

_SUBTITLE_SOURCES: list[str] = [
    "YouTube (youtube-transcript-api)",
    "ostatní zdroje přes yt-dlp titulky",
]


def _active_stt(settings: "Settings", local_available: bool, openai_available: bool) -> str:
    """
    CZ: Zvolí aktivní STT cestu stejnou logikou jako pipeline. EN: Picks the active STT path with the
        same logic as the pipeline.
    """
    backend = (settings.stt_backend or "auto").lower()
    if backend == "openai":
        return "openai"
    if backend == "local":
        return "local"
    # auto
    if local_available:
        return "local"
    if openai_available:
        return "openai"
    return "none"


def capabilities(settings: "Settings") -> dict:
    """
    CZ: Vrátí strukturovaný přehled schopností pro dané nastavení.
    EN: Returns a structured capability overview for the given settings.
    """
    local_available = config.local_stt_available()
    openai_available = bool(settings.openai_api_key)
    active = _active_stt(settings, local_available, openai_available)

    notes: list[str] = []
    if active == "local":
        notes.append("Přepis řeči: lokální WhisperX (GPU/CPU) s diarizací mluvčích.")
    elif active == "openai":
        notes.append("Přepis řeči: OpenAI API (bez diarizace mluvčích).")
    else:
        notes.append(
            "Bez lokálního modelu i bez OpenAI klíče nelze přepsat audio — projdou jen zdroje s titulky."
        )
    notes.append("Spotify / Apple Music / Audible nefungují (DRM/přihlášení).")

    return {
        "video_sources": _VIDEO_SOURCES + _PODCAST_SOURCES,
        "subtitle_sources": list(_SUBTITLE_SOURCES),
        "stt": {
            "local_available": local_available,
            "openai_available": openai_available,
            "active": active,
        },
        "notes": notes,
    }


def capability_lines(settings: "Settings") -> list[str]:
    """
    CZ: Hotové řádky textu pro potvrzovací okno v GUI (nadpisy + odrážky). UI je jen vypíše.
    EN: Ready-made text lines for the GUI confirmation dialog (headings + bullets). The UI just prints them.
    """
    cap = capabilities(settings)
    stt = cap["stt"]
    lines: list[str] = []

    lines.append("Podporované zdroje videa/audia (stahuje yt-dlp, bez klíčů):")
    for src in _VIDEO_SOURCES:
        lines.append(f"  • {src}")
    lines.append("Podcasty s veřejným RSS / přímým MP3:")
    for src in _PODCAST_SOURCES:
        lines.append(f"  • {src}")

    lines.append("")
    lines.append("Titulky:")
    for src in cap["subtitle_sources"]:
        lines.append(f"  • {src}")

    lines.append("")
    lines.append("Přepis řeči (STT):")
    lines.append(
        f"  • Lokální WhisperX: {'k dispozici' if stt['local_available'] else 'nedostupný'}"
    )
    lines.append(
        f"  • OpenAI API: {'k dispozici (klíč nastaven)' if stt['openai_available'] else 'bez klíče'}"
    )
    active_label = {
        "local": "lokální WhisperX (s diarizací)",
        "openai": "OpenAI API (bez diarizace)",
        "none": "žádný",
    }[stt["active"]]
    lines.append(f"  • Aktivní režim přepisu: {active_label}")

    if stt["active"] == "none":
        lines.append("")
        lines.append(
            "⚠ Varování: bez titulků a bez lokálního modelu / OpenAI klíče nelze přepsat audio."
        )

    return lines
