"""
CZ: Detekce zdroje z URL a normalizace vstupu. Appka stahuje audio přes yt-dlp, který umí
    stovky webů bez klíče — titulková zkratka (youtube-transcript-api) ale funguje jen pro
    YouTube, takže podle hostitele rozhodujeme, jestli ji vůbec zkoušet.
EN: URL source detection and input normalization. The app downloads audio via yt-dlp, which
    supports hundreds of sites without a key — the caption shortcut (youtube-transcript-api)
    only works for YouTube, so we use the host to decide whether to even attempt it.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

# CZ: Přátelské názvy zdrojů podle domény (jen pro zobrazení ve frontě). EN: Friendly source
#     names by domain (display-only in the queue).
_HOST_LABELS: list[tuple[str, str]] = [
    ("youtube.com", "YouTube"),
    ("youtu.be", "YouTube"),
    ("vimeo.com", "Vimeo"),
    ("dailymotion.com", "Dailymotion"),
    ("dai.ly", "Dailymotion"),
    ("facebook.com", "Facebook"),
    ("fb.watch", "Facebook"),
    ("instagram.com", "Instagram"),
    ("tiktok.com", "TikTok"),
    ("twitch.tv", "Twitch"),
    ("twitter.com", "X/Twitter"),
    ("x.com", "X/Twitter"),
    ("reddit.com", "Reddit"),
    ("rumble.com", "Rumble"),
    ("odysee.com", "Odysee"),
    ("bilibili.com", "Bilibili"),
    ("soundcloud.com", "SoundCloud"),
    ("bandcamp.com", "Bandcamp"),
    ("podcasts.apple.com", "Apple Podcasts"),
    ("podbean.com", "Podbean"),
    ("buzzsprout.com", "Buzzsprout"),
    ("libsyn.com", "Libsyn"),
    ("megaphone.fm", "Megaphone"),
    ("acast.com", "Acast"),
    ("simplecast.com", "Simplecast"),
    ("spreaker.com", "Spreaker"),
    ("iheart.com", "iHeartRadio"),
    ("castbox.fm", "Castbox"),
    ("pod.link", "pod.link"),
    ("overcast.fm", "Overcast"),
    ("anchor.fm", "Spotify for Podcasters"),
    ("spotify.com", "Spotify"),
    ("audioboom.com", "Audioboom"),
    ("mujrozhlas.cz", "mujRozhlas"),
    ("rozhlas.cz", "Český rozhlas"),
    ("stream.cz", "Stream.cz"),
    ("ceskatelevize.cz", "ČT iVysílání"),
    ("seznamzpravy.cz", "Seznam Zprávy"),
]


def _host(url: str) -> str:
    """CZ: Vrátí lowercase host bez 'www.'. EN: Returns lowercase host without 'www.'."""
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def is_youtube(url: str) -> bool:
    """CZ: True pro YouTube odkazy (kde má smysl zkoušet titulky). EN: True for YouTube links."""
    host = _host(url)
    return host.endswith("youtube.com") or host == "youtu.be" or host.endswith(".youtu.be")


def source_label(url: str) -> str:
    """CZ: Přátelský název zdroje pro UI. EN: Friendly source name for the UI."""
    host = _host(url)
    if not host:
        # CZ: Přímý odkaz na MP3 apod. bez hostitele (nemělo by nastat). EN: rare, no host.
        return "soubor"
    for needle, label in _HOST_LABELS:
        if host == needle or host.endswith("." + needle):
            return label
    # CZ: Přímé audio (RSS/MP3) — hezčí štítek. EN: Direct audio (RSS/MP3).
    if re.search(r"\.(mp3|m4a|aac|wav|ogg|opus|flac)(\?|$)", url, re.IGNORECASE):
        return "audio"
    return host


def normalize_urls(text: str) -> list[str]:
    """
    CZ: Rozseká vstup (víc řádků / mezery / čárky / středníky) na jednotlivé http(s) odkazy,
        zachová pořadí a odstraní duplicity. EN: Splits input (newlines/spaces/commas/semicolons)
        into individual http(s) URLs, preserving order and removing duplicates.
    """
    parts = re.split(r"[\s,;]+", (text or "").strip())
    seen: set[str] = set()
    out: list[str] = []
    for p in parts:
        p = p.strip()
        if not p or not re.match(r"^https?://", p, re.IGNORECASE):
            continue
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out
