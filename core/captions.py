"""
CZ: Stažení EXISTUJÍCÍCH titulků z YouTube přes youtube-transcript-api (v1.2, instanční API).
    Preferuje ručně vytvořené titulky v cílovém jazyce, pak generované, pak nejlepší cizojazyčný
    zdroj (ten pak překládá pipeline přes NLLB). Vrací jednotný seznam Segmentů, nebo None když
    video žádné titulky nemá (pak se použije WhisperX fallback).
EN: Fetches EXISTING YouTube captions via youtube-transcript-api (v1.2, instance API). Prefers
    manually created captions in the target language, then generated, then the best foreign-language
    source (which the pipeline then translates via NLLB). Returns a unified Segment list, or None if
    the video has no captions (then the WhisperX fallback is used).
"""
from __future__ import annotations

import re
from typing import Callable, Optional

from .langmap import base_iso
from .models import Segment

# CZ: Když v cílovém jazyce titulky nejsou, zkoušíme zdroj v tomto pořadí priorit.
# EN: When target-language captions are missing, we try a source in this priority order.
SOURCE_PREFERENCE = ["en", "de", "es", "fr", "sk", "pl", "ru", "uk", "it", "pt"]


def _snippets_to_segments(fetched) -> list[Segment]:
    """CZ: FetchedTranscript → seznam Segmentů. EN: FetchedTranscript → list of Segments."""
    segs: list[Segment] = []
    for sn in fetched:  # FetchedTranscriptSnippet(text, start, duration)
        text = (sn.text or "").strip()
        if not text:
            continue
        start = float(sn.start)
        dur = float(sn.duration or 0.0)
        segs.append(Segment(start=start, end=start + dur, text=text))
    return segs


def fetch_captions(
    video_id: str,
    target_language: str,
    log: Callable[[str], None],
) -> Optional[tuple[list[Segment], str, bool]]:
    """
    CZ: Vrátí (segmenty, jazyk_zdroje_ISO, is_generated) nebo None, když titulky nejsou dostupné.
        Sám NEpřekládá — když je jazyk_zdroje != target, překlad zajistí pipeline (NLLB).
    EN: Returns (segments, source_language_iso, is_generated) or None if no captions are available.
        Does NOT translate itself — if source lang != target, the pipeline handles it (NLLB).
    """
    # CZ: Import až tady, ať start GUI nebrzdí. EN: Import here so GUI startup stays fast.
    from youtube_transcript_api import (
        YouTubeTranscriptApi,
        TranscriptsDisabled,
        NoTranscriptFound,
        CouldNotRetrieveTranscript,
        VideoUnavailable,
    )

    api = YouTubeTranscriptApi()
    try:
        tlist = api.list(video_id)
    except (TranscriptsDisabled, NoTranscriptFound, VideoUnavailable) as exc:
        log(f"  Titulky nedostupné ({type(exc).__name__}).")
        return None
    except CouldNotRetrieveTranscript as exc:
        log(f"  Titulky se nepodařilo načíst: {exc}")
        return None
    except Exception as exc:  # noqa: BLE001 — např. RequestBlocked/IpBlocked
        log(f"  Chyba při čtení titulků: {type(exc).__name__}: {exc}")
        return None

    # CZ: Vypiš, co je k dispozici (pomáhá při ladění). EN: List what's available (aids debugging).
    available = [(t.language_code, t.is_generated) for t in tlist]
    listed = ", ".join(f"{c}(auto)" if g else c for c, g in available) or "—"
    log(f"  Dostupné titulky: {listed}")

    tgt = base_iso(target_language)

    # 1) CZ: Titulky přímo v cílovém jazyce (ruční > generované). EN: Target-language captions (manual > generated).
    try:
        t = tlist.find_transcript([tgt])
        log(f"  ✓ Nalezeny titulky v cílovém jazyce '{t.language_code}'"
            f"{' (auto-generované)' if t.is_generated else ''}.")
        return _snippets_to_segments(t.fetch()), t.language_code, t.is_generated
    except NoTranscriptFound:
        pass

    # 2) CZ: Nejlepší cizojazyčný zdroj dle preferencí; jinak první dostupný. EN: Best foreign source.
    codes = [c for c, _ in available]
    ordered = [c for c in SOURCE_PREFERENCE if c in codes] + \
              [c for c in codes if c not in SOURCE_PREFERENCE]
    if not ordered:
        return None
    try:
        t = tlist.find_transcript(ordered)
    except NoTranscriptFound:
        # CZ: fallback — vezmi úplně první transkript v seznamu. EN: fallback — take the very first.
        t = next(iter(tlist))
    log(f"  ✓ Zdrojové titulky '{t.language_code}'"
        f"{' (auto-generované)' if t.is_generated else ''} — přeložíme do '{tgt}'.")
    return _snippets_to_segments(t.fetch()), t.language_code, t.is_generated


# ---------------------------------------------------------------------------
# CZ: Titulky z libovolného zdroje přes yt-dlp (i ne-YouTube). Stáhne existující
#     titulky (ruční/auto), naparsuje VTT/SRT ručně na Segmenty a uklidí soubory.
# EN: Captions from any source via yt-dlp (incl. non-YouTube). Downloads existing
#     subtitles (manual/auto), parses VTT/SRT by hand into Segments, cleans up files.
# ---------------------------------------------------------------------------

# CZ: Inline tagy ve VTT (<c>, <00:00:01.000>, <v Speaker>). EN: Inline VTT tags.
_TAG_RE = re.compile(r"<[^>]*>")
# CZ: Řádek s časováním cue "…start --> end…". EN: Cue timing line "…start --> end…".
_TIMING_RE = re.compile(r"([0-9][0-9:.,]*)\s*-->\s*([0-9][0-9:.,]*)")
# CZ: Základní HTML entity, které se v titulcích běžně objeví. EN: Common HTML entities.
_ENTITIES = {
    "&nbsp;": " ", "&amp;": "&", "&lt;": "<", "&gt;": ">",
    "&quot;": '"', "&#39;": "'", "&apos;": "'",
}


def _parse_ts(ts: str) -> float:
    """
    CZ: "HH:MM:SS.mmm" / "MM:SS.mmm" / SRT "HH:MM:SS,mmm" → sekundy (float).
    EN: "HH:MM:SS.mmm" / "MM:SS.mmm" / SRT "HH:MM:SS,mmm" → seconds (float).
    """
    ts = ts.strip().replace(",", ".")
    secs = 0.0
    for part in ts.split(":"):
        if part == "":
            continue
        try:
            secs = secs * 60.0 + float(part)
        except ValueError:
            return secs
    return secs


def _clean_cue_text(lines: list[str]) -> str:
    """CZ: Spojí řádky cue, odstraní tagy/entity, sjednotí mezery. EN: Joins cue lines, strips tags/entities."""
    text = " ".join(ln.strip() for ln in lines if ln.strip())
    text = _TAG_RE.sub("", text)
    for ent, rep in _ENTITIES.items():
        text = text.replace(ent, rep)
    return re.sub(r"\s+", " ", text).strip()


def _parse_vtt_or_srt(raw: str) -> list[Segment]:
    """
    CZ: Naparsuje obsah VTT nebo SRT na seznam Segmentů. Přeskočí WEBVTT hlavičku,
        NOTE bloky a prázdné cue; spojí víceřádkové cue a sloučí bezprostředně se
        opakující text (rolling auto-titulky) do jednoho úseku.
    EN: Parses VTT or SRT content into a list of Segments. Skips the WEBVTT header,
        NOTE blocks and empty cues; joins multi-line cues and merges immediately
        repeating text (rolling auto-captions) into one segment.
    """
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    segs: list[Segment] = []
    last_text: Optional[str] = None
    for block in re.split(r"\n[ \t]*\n", raw):
        lines = block.split("\n")
        timing_idx = None
        for i, ln in enumerate(lines):
            if "-->" in ln:
                timing_idx = i
                break
        if timing_idx is None:
            continue  # CZ: WEBVTT hlavička, NOTE, STYLE apod. EN: header/NOTE/STYLE etc.
        m = _TIMING_RE.search(lines[timing_idx])
        if not m:
            continue
        start = _parse_ts(m.group(1))
        end = _parse_ts(m.group(2))
        text = _clean_cue_text(lines[timing_idx + 1:])
        if not text:
            continue
        # CZ: Sluč opakující se cue (auto-titulky) → jen prodluž konec. EN: Merge repeats.
        if text == last_text and segs:
            prev = segs[-1]
            segs[-1] = Segment(start=prev.start, end=max(prev.end, end), text=prev.text)
            continue
        segs.append(Segment(start=start, end=end, text=text))
        last_text = text
    return segs


def _parse_subtitle_file(path: str, log: Callable[[str], None]) -> list[Segment]:
    """CZ: Načte VTT/SRT soubor a naparsuje na Segmenty. EN: Reads a VTT/SRT file and parses it."""
    from pathlib import Path

    try:
        raw = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        log(f"  Titulkový soubor nelze přečíst: {type(exc).__name__}: {exc}")
        return []
    return _parse_vtt_or_srt(raw)


def _find_sub_file(workdir, lang: str) -> Optional[str]:
    """CZ: Dohledá stažený titulkový soubor podle jazyka. EN: Locates a downloaded subtitle file by language."""
    from pathlib import Path

    base = base_iso(lang)
    patterns = [f"*.{lang}.vtt", f"*.{lang}.srt", f"*.{base}.vtt", f"*.{base}.srt"]
    for pat in patterns:
        matches = sorted(Path(workdir).glob(pat))
        if matches:
            return str(matches[0])
    return None


def fetch_captions_ytdlp(
    url: str,
    target_language: str,
    log: Callable[[str], None],
) -> Optional[tuple[list[Segment], str, bool]]:
    """
    CZ: Stáhne EXISTUJÍCÍ titulky přes yt-dlp pro libovolný zdroj (i ne-YouTube) a vrátí
        (segmenty, zdrojový_jazyk_ISO, is_generated), nebo None když titulky nejsou / stažení
        selže. Preferuje ruční titulky před automatickými a jazyk vybírá podle: přesná shoda
        cílového jazyka > preferenční seznam (SOURCE_PREFERENCE) > první dostupný. Sám NEpřekládá
        — případný překlad do cíle řeší pipeline (NLLB). Chybějící titulky nikdy nevyhodí ven.
    EN: Downloads EXISTING captions via yt-dlp for any source (incl. non-YouTube) and returns
        (segments, source_language_iso, is_generated), or None if there are no captions / the
        download fails. Prefers manual over automatic captions and picks the language by: exact
        target match > preference list (SOURCE_PREFERENCE) > first available. Does NOT translate
        itself — the pipeline handles translation (NLLB). Missing captions never raise.
    """
    # CZ: Lazy importy, ať start GUI nebrzdí. EN: Lazy imports so GUI startup stays fast.
    import shutil
    import tempfile
    from pathlib import Path

    import yt_dlp  # noqa: PLC0415

    from config import AUDIO_DIR

    tgt = base_iso(target_language)

    # CZ: Preferuj cílový jazyk, pak preferenční seznam, a "all" jako fallback.
    # EN: Prefer target language, then the preference list, with "all" as a fallback.
    wanted: list[str] = []
    for code in [tgt, *SOURCE_PREFERENCE]:
        if code and code not in wanted:
            wanted.append(code)
    wanted.append("all")

    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    workdir = Path(tempfile.mkdtemp(prefix="ytsub_", dir=str(AUDIO_DIR)))
    opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "writesubtitles": True,
        "writeautomaticsub": True,
        "subtitlesformat": "vtt/srt/best",
        "subtitleslangs": wanted,
        "outtmpl": str(workdir / "%(id)s.%(ext)s"),
        "noplaylist": True,
    }

    try:
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
        except Exception as exc:  # noqa: BLE001 — chybějící titulky/síť nesmí spadnout ven
            log(f"  Titulky přes yt-dlp se nepodařilo stáhnout: {type(exc).__name__}: {exc}")
            return None

        if info and "entries" in info:
            entries = [e for e in (info.get("entries") or []) if e]
            if not entries:
                log("  yt-dlp nevrátil žádnou položku.")
                return None
            info = entries[0]

        manual = info.get("subtitles") or {}
        auto = info.get("automatic_captions") or {}
        requested = info.get("requested_subtitles") or {}

        log(f"  Titulky (yt-dlp) — ruční: {', '.join(sorted(manual)) or '—'}; "
            f"auto: {', '.join(sorted(auto)) or '—'}")

        if not requested:
            log("  yt-dlp nestáhl žádné titulky.")
            return None

        def _is_generated(lang: str) -> bool:
            b = base_iso(lang)
            return not any(base_iso(k) == b for k in manual)

        def _rank(lang: str) -> tuple[int, bool]:
            b = base_iso(lang)
            if b == tgt:
                lr = 0
            elif b in SOURCE_PREFERENCE:
                lr = 1 + SOURCE_PREFERENCE.index(b)
            else:
                lr = 100
            # CZ: nejdřív jazyk, při shodě ruční (False) před auto (True). EN: lang first, manual before auto.
            return (lr, _is_generated(lang))

        for lang in sorted(requested.keys(), key=_rank):
            sub = requested.get(lang) or {}
            path = sub.get("filepath")
            if not path or not Path(path).exists():
                path = _find_sub_file(workdir, lang)
            if not path:
                continue
            segs = _parse_subtitle_file(path, log)
            if not segs:
                continue
            gen = _is_generated(lang)
            log(f"  ✓ Titulky (yt-dlp) '{lang}'{' (auto-generované)' if gen else ''}"
                f" — {len(segs)} segmentů.")
            return segs, base_iso(lang), gen

        log("  Stažené titulky se nepodařilo zpracovat.")
        return None
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
