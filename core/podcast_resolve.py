"""
CZ: Resolver podcastů z Apple Podcasts na přímé audio (MP3) BEZ přihlašování a klíčů.
    Apple Podcasts = veřejné RSS: z odkazu na show (…/id123456789) vytáhneme ID a přes veřejné
    iTunes Lookup API (bez klíče) získáme feedUrl (RSS). Z RSS pak MP3 enclosures. Ostatní odkazy
    necháváme projít beze změny — poradí si s nimi yt-dlp. Vše přes `requests` (lazy import) s
    timeoutem; síťové chyby polykáme a vracíme `[]` místo výjimky.
EN: Resolver turning Apple Podcasts links into direct audio (MP3) URLs WITHOUT login or keys.
    Apple Podcasts = public RSS: from a show link (…/id123456789) we extract the ID and get the
    feedUrl (RSS) via the public iTunes Lookup API (no key). MP3 enclosures come from the RSS. Any
    other link is passed through unchanged — yt-dlp handles it. Everything via `requests` (lazy
    import) with a timeout; network errors are swallowed and return `[]` instead of raising.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Callable
from urllib.parse import parse_qs, urlparse

# CZ: Společná hlavička — některé endpointy bez UA vrací HTML/403.
# EN: Shared header — some endpoints return HTML/403 without a UA.
_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) youtube-transcripter/1.0 (+podcast-resolver)"
_TIMEOUT = 15

# CZ: Typ logovací funkce jako jinde v projektu. EN: Log function type as elsewhere in the project.
Log = Callable[[str], None]


def _host(url: str) -> str:
    """CZ: Vrátí lowercase host bez 'www.'. EN: Returns lowercase host without 'www.'."""
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def is_apple(url: str) -> bool:
    """CZ: True pro odkazy na Apple Podcasts. EN: True for Apple Podcasts links."""
    host = _host(url)
    return host == "podcasts.apple.com" or host.endswith(".podcasts.apple.com")


def _http_get(url: str, log: Log, *, params: dict | None = None):
    """
    CZ: Bezpečné GET přes lazy-importnutý `requests` s timeoutem a UA. Při jakékoli chybě
        zaloguje CZ hlášku a vrátí None (volající řeší fallback).
    EN: Safe GET via lazy-imported `requests` with timeout and UA. On any error logs a CZ
        message and returns None (caller handles fallback).
    """
    try:
        import requests  # CZ: lazy import, ať modul jde načíst i bez requests. EN: lazy import.
    except ImportError:
        log("  Podcast resolver: chybí knihovna 'requests' — přeskočeno.")
        return None
    try:
        resp = requests.get(
            url, params=params, timeout=_TIMEOUT, headers={"User-Agent": _UA}
        )
        resp.raise_for_status()
        return resp
    except Exception as exc:  # noqa: BLE001 — CZ: síť je nespolehlivá, chytáme vše. EN: catch-all.
        log(f"  Podcast resolver: síťová chyba při načítání ({type(exc).__name__}: {exc}).")
        return None


def _localname(tag: str) -> str:
    """CZ: Zahodí XML namespace ('{ns}item' → 'item'). EN: Strips XML namespace prefix."""
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def parse_feed(feed_url: str, log: Log) -> list[dict]:
    """
    CZ: Stáhne a naparsuje RSS feed. Vrátí epizody jako
        [{"title": str, "audio_url": str, "published": str}, …] podle pořadí v RSS
        (RSS bývá od nejnovější). Audio bere z <item><enclosure url=… type="audio/…">.
        Při chybě vrací [].
    EN: Downloads and parses an RSS feed. Returns episodes as
        [{"title": str, "audio_url": str, "published": str}, …] in RSS order (newest first).
        Audio taken from <item><enclosure url=… type="audio/…">. Returns [] on error.
    """
    resp = _http_get(feed_url, log)
    if resp is None:
        return []
    try:
        root = ET.fromstring(resp.content)
    except ET.ParseError as exc:
        log(f"  Podcast resolver: RSS se nepodařilo naparsovat ({exc}).")
        return []

    episodes: list[dict] = []
    # CZ: Projdeme všechny <item> bez ohledu na namespace. EN: Walk all <item> regardless of ns.
    for item in root.iter():
        if _localname(item.tag) != "item":
            continue
        title = ""
        published = ""
        audio_url = ""
        for child in item:
            name = _localname(child.tag)
            if name == "title" and child.text:
                title = child.text.strip()
            elif name == "pubDate" and child.text:
                published = child.text.strip()
            elif name == "enclosure":
                etype = (child.get("type") or "").lower()
                eurl = child.get("url") or ""
                # CZ: Bereme audio enclosure; když typ chybí, akceptujeme dle přípony.
                # EN: Take audio enclosure; if type missing, accept by extension.
                if eurl and (etype.startswith("audio/") or (
                    not etype and re.search(
                        r"\.(mp3|m4a|aac|wav|ogg|opus|flac)(\?|$)", eurl, re.IGNORECASE
                    )
                )):
                    audio_url = eurl.strip()
        if audio_url:
            episodes.append(
                {"title": title, "audio_url": audio_url, "published": published}
            )
    return episodes


def _apple_show_id(url: str) -> str:
    """
    CZ: Vytáhne numerické ID show z Apple odkazu (…/id123456789). EN: Extracts numeric show ID
        from an Apple link (…/id123456789).
    """
    m = re.search(r"/id(\d+)", url)
    return m.group(1) if m else ""


def _apple_episode_id(url: str) -> str:
    """
    CZ: Vytáhne ID konkrétní epizody z query '?i=<id>'. EN: Extracts specific episode id from
        the '?i=<id>' query.
    """
    try:
        qs = parse_qs(urlparse(url).query)
    except ValueError:
        return ""
    vals = qs.get("i") or []
    return vals[0].strip() if vals else ""


def _norm_title(text: str) -> str:
    """
    CZ: Normalizace názvu pro fuzzy porovnání (malá písmena, jen alfanumerika a mezery).
    EN: Title normalization for fuzzy matching (lowercase, alphanumerics and spaces only).
    """
    text = (text or "").lower()
    text = re.sub(r"[^\w\s]", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


def _title_similarity(a: str, b: str) -> float:
    """
    CZ: Jednoduchá podobnost názvů přes překryv slov (Jaccard nad množinou slov), 0..1.
        Bez nových závislostí. EN: Simple title similarity via word overlap (Jaccard over word
        sets), 0..1. No new dependencies.
    """
    sa = set(_norm_title(a).split())
    sb = set(_norm_title(b).split())
    if not sa or not sb:
        return 0.0
    inter = len(sa & sb)
    union = len(sa | sb)
    return inter / union if union else 0.0


def resolve_apple(url: str, log: Log, max_episodes: int = 20) -> list[str]:
    """
    CZ: Apple Podcasts → seznam URL na audio. Z odkazu vezme show ID a přes veřejné iTunes
        Lookup API (bez klíče) získá feedUrl (RSS). Pro odkaz na konkrétní epizodu ('?i=<id>')
        se pokusí vrátit jen tu jednu (spárování názvu z Lookupu s RSS). Pro odkaz na show vrátí
        audio posledních `max_episodes` epizod. Když RSS/parsování selže, fallback = feedUrl
        (yt-dlp si s RSS i Apple URL poradí). Chyby polyká, vrací [] místo výjimky.
    EN: Apple Podcasts → list of audio URLs. Extracts the show ID and gets feedUrl (RSS) via the
        public iTunes Lookup API (no key). For a specific-episode link ('?i=<id>') it tries to
        return only that one (matching the Lookup title against RSS). For a show link it returns
        audio of the last `max_episodes` episodes. If RSS/parsing fails, fallback = feedUrl
        (yt-dlp handles both RSS and Apple URLs). Swallows errors, returns [] instead of raising.
    """
    show_id = _apple_show_id(url)
    if not show_id:
        log("  Apple Podcasts: v odkazu nenacházím ID show (…/id<číslo>).")
        return []

    resp = _http_get(
        "https://itunes.apple.com/lookup",
        log,
        params={"id": show_id, "entity": "podcast"},
    )
    if resp is None:
        return []
    try:
        data = resp.json()
    except ValueError:
        log("  Apple Podcasts: iTunes Lookup nevrátil validní JSON.")
        return []

    results = data.get("results") or []
    feed_url = ""
    for r in results:
        if r.get("feedUrl"):
            feed_url = r["feedUrl"]
            break
    if not feed_url:
        log(f"  Apple Podcasts: iTunes Lookup nevrátil feedUrl pro show id={show_id}.")
        return []
    log(f"  Apple Podcasts: nalezen RSS feed → {feed_url}")

    episode_id = _apple_episode_id(url)
    episodes = parse_feed(feed_url, log)
    if not episodes:
        # CZ: RSS nešlo naparsovat → necháme yt-dlp zkusit feed přímo. EN: fall back to feed.
        log("  Apple Podcasts: RSS bez použitelných epizod → fallback na samotný feed URL.")
        return [feed_url]

    # CZ: Konkrétní epizoda — zkusíme dohledat její název přes Lookup a spárovat v RSS.
    # EN: Specific episode — try to fetch its title via Lookup and match it in the RSS.
    if episode_id:
        ep_resp = _http_get(
            "https://itunes.apple.com/lookup", log, params={"id": episode_id}
        )
        ep_title = ""
        if ep_resp is not None:
            try:
                ep_results = (ep_resp.json() or {}).get("results") or []
            except ValueError:
                ep_results = []
            for r in ep_results:
                if r.get("kind") == "podcast-episode" or r.get("trackName"):
                    ep_title = r.get("trackName") or ""
                    if ep_title:
                        break
        if ep_title:
            best = max(episodes, key=lambda e: _title_similarity(e["title"], ep_title))
            if _title_similarity(best["title"], ep_title) >= 0.5:
                log(f"  Apple Podcasts: epizoda spárována podle názvu → {best['title']!r}.")
                return [best["audio_url"]]
            log(
                "  Apple Podcasts: konkrétní epizodu se nepodařilo spárovat v RSS "
                "→ vracím nejnovější epizody."
            )
        else:
            log(
                "  Apple Podcasts: název epizody se nepodařilo zjistit "
                "→ vracím nejnovější epizody."
            )

    limited = episodes[: max(1, max_episodes)]
    log(f"  Apple Podcasts: vracím {len(limited)} epizod (z {len(episodes)} v RSS).")
    return [e["audio_url"] for e in limited]


def resolve(url: str, log: Log, max_episodes: int = 20) -> list[str]:
    """
    CZ: Dispatcher — Apple → resolve_apple, jinak vrať [url] beze změny (ostatní zdroje si
        vyřídí yt-dlp sám). EN: Dispatcher — Apple → resolve_apple, otherwise return [url]
        unchanged (yt-dlp handles the rest).
    """
    if is_apple(url):
        return resolve_apple(url, log, max_episodes=max_episodes)
    return [url]
