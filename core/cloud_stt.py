"""
CZ: Cloudový přepis řeči přes OpenAI Audio Transcriptions API. Slouží jako fallback, když nejsou
    titulky a uživatel nemá lokální model (typicky macOS = jen přes API). Vrací segmenty s časováním
    (kvůli SRT výstupu), BEZ diarizace. Pro časování používá `whisper-1` (verbose_json + segment
    timestamps) — modely `gpt-4o-transcribe`/`gpt-4o-mini-transcribe` umí jen `json` bez časů, takže
    když je nastaven takový model, elegantně degradujeme na `whisper-1` (a zalogujeme to). Velké
    soubory (>25 MB, limit OpenAI) rozsekáme ffmpeg-em na časové úseky a segmenty poskládáme s posunem.
EN: Cloud speech-to-text via the OpenAI Audio Transcriptions API. Used as a fallback when there are
    no captions and the user has no local model (typically macOS = API-only). Returns time-stamped
    segments (for SRT output), WITHOUT diarization. For timing it uses `whisper-1` (verbose_json +
    segment timestamps) — `gpt-4o-transcribe`/`gpt-4o-mini-transcribe` only support `json` without
    times, so if such a model is configured we gracefully degrade to `whisper-1` (and log it). Large
    files (>25 MB, OpenAI limit) are split into time chunks via ffmpeg and stitched with offsets.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Callable

from config import Settings
from .models import Segment

# CZ: Bezpečný limit pod 25 MB hranicí OpenAI. EN: Safety limit below OpenAI's 25 MB boundary.
_SIZE_LIMIT = 24 * 1024 * 1024

# CZ: whisper verbose_json vrací `language` jako anglický NÁZEV (např. "english"), ne ISO kód;
#     pipeline ale očekává ISO 639-1. EN: whisper verbose_json returns `language` as an English
#     NAME (e.g. "english"), not an ISO code; the pipeline expects ISO 639-1.
_NAME_TO_ISO: dict[str, str] = {
    "english": "en", "czech": "cs", "slovak": "sk", "german": "de", "polish": "pl",
    "russian": "ru", "ukrainian": "uk", "spanish": "es", "french": "fr", "italian": "it",
    "portuguese": "pt", "dutch": "nl", "swedish": "sv", "danish": "da", "norwegian": "no",
    "finnish": "fi", "hungarian": "hu", "romanian": "ro", "bulgarian": "bg", "croatian": "hr",
    "serbian": "sr", "slovenian": "sl", "greek": "el", "turkish": "tr", "arabic": "ar",
    "hebrew": "he", "hindi": "hi", "japanese": "ja", "korean": "ko", "vietnamese": "vi",
    "thai": "th", "indonesian": "id", "malay": "ms", "persian": "fa", "chinese": "zh",
}


def _lang_to_iso(lang: str) -> str:
    """CZ: Anglický název jazyka nebo ISO → ISO 639-1. EN: English language name or ISO → ISO 639-1."""
    if not lang:
        return ""
    key = lang.strip().lower()
    if key in _NAME_TO_ISO:
        return _NAME_TO_ISO[key]
    # CZ: Když už dostaneme ISO kód (např. "en", "cs"), vrátíme základ. EN: Already an ISO code.
    return key.split("-")[0]


def _get(obj, name: str, default=None):
    """CZ: Přečte pole z objektu i dictu (SDK vrací pydantic objekty). EN: Read field from obj or dict."""
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


class CloudTranscriber:
    """CZ: Přepis přes OpenAI API. EN: Transcription via the OpenAI API."""

    def __init__(self, settings: Settings, log: Callable[[str], None]) -> None:
        self.s = settings
        self.log = log

    # --- veřejné API ----------------------------------------------------------
    def transcribe(self, audio: Path, log: Callable[[str], None] | None = None) -> tuple[list[Segment], str]:
        """
        CZ: Přepíše audio → (segmenty s časováním, detekovaný_zdrojový_jazyk_ISO). BEZ diarizace.
        EN: Transcribes audio → (time-stamped segments, detected_source_language_ISO). NO diarization.
        """
        log = log or self.log
        if not self.s.openai_api_key:
            raise RuntimeError(
                "Chybí OPENAI_API_KEY — bez klíče nelze přepsat audio přes OpenAI. "
                "Nastav ho v .env (OPENAI_API_KEY=…)."
            )

        from openai import OpenAI  # noqa: PLC0415 — lazy import těžké knihovny

        client = OpenAI(api_key=self.s.openai_api_key)
        audio = Path(audio)
        size = audio.stat().st_size

        if size <= _SIZE_LIMIT:
            return self._transcribe_one(client, audio, 0.0, log)

        log(f"  Audio {size / 1e6:.1f} MB přesahuje limit OpenAI (25 MB) → dělím na části (ffmpeg)…")
        return self._transcribe_chunked(client, audio, log)

    # --- interní --------------------------------------------------------------
    def _transcribe_one(
        self, client, path: Path, offset: float, log: Callable[[str], None]
    ) -> tuple[list[Segment], str]:
        """CZ: Přepíše jeden soubor, časy posune o `offset`. EN: Transcribes one file, shifts times by `offset`."""
        raw, lang = self._call_api(client, path, log)
        segments = [
            Segment(start=round(s + offset, 3), end=round(e + offset, 3), text=t)
            for (s, e, t) in raw
        ]
        return segments, lang

    def _call_api(
        self, client, path: Path, log: Callable[[str], None]
    ) -> tuple[list[tuple[float, float, str]], str]:
        """
        CZ: Zavolá OpenAI. Zkusí nakonfigurovaný model s verbose_json (segmenty s časy); když ho
            model nepodporuje (gpt-4o-transcribe umí jen `json`), degraduje na whisper-1 a zaloguje.
        EN: Calls OpenAI. Tries the configured model with verbose_json (time-stamped segments); if the
            model doesn't support it (gpt-4o-transcribe supports only `json`), degrades to whisper-1.
        """
        model = (self.s.openai_stt_model or "gpt-4o-transcribe").strip()
        resp = None
        with open(path, "rb") as fh:
            try:
                resp = client.audio.transcriptions.create(
                    model=model,
                    file=fh,
                    response_format="verbose_json",
                    timestamp_granularities=["segment"],
                )
            except Exception as exc:  # noqa: BLE001 — model bez podpory verbose_json/časů
                if model == "whisper-1":
                    raise
                log(
                    f"  Model '{model}' nevrací časování segmentů → přepínám na 'whisper-1'. "
                    f"({type(exc).__name__})"
                )
                fh.seek(0)
                resp = client.audio.transcriptions.create(
                    model="whisper-1",
                    file=fh,
                    response_format="verbose_json",
                    timestamp_granularities=["segment"],
                )

        lang = _lang_to_iso(_get(resp, "language", "") or "")
        raw_segments = _get(resp, "segments", None) or []
        out: list[tuple[float, float, str]] = []
        for seg in raw_segments:
            text = (_get(seg, "text", "") or "").strip()
            if not text:
                continue
            start = float(_get(seg, "start", 0.0) or 0.0)
            end = float(_get(seg, "end", 0.0) or 0.0)
            out.append((start, end, text))

        if not out:
            # CZ: Model nevrátil segmenty s časy → hrubý fallback: jeden segment z celého textu.
            # EN: No time-stamped segments → coarse fallback: a single segment from the whole text.
            text = (_get(resp, "text", "") or "").strip()
            if text:
                log("  ⚠ OpenAI nevrátil segmenty s časy → jeden hrubý segment bez přesného časování.")
                out.append((0.0, 0.0, text))
        return out, lang

    def _transcribe_chunked(
        self, client, audio: Path, log: Callable[[str], None]
    ) -> tuple[list[Segment], str]:
        """
        CZ: Rozseká velké audio ffmpeg-em na časové úseky < limit, přepíše po částech a poskládá
            segmenty s posunutými časy. Dočasné soubory uklidí.
        EN: Splits large audio via ffmpeg into time chunks < limit, transcribes each and stitches
            segments with shifted times. Cleans up temp files.
        """
        ffmpeg = os.environ.get("FFMPEG_BIN") or "ffmpeg"
        duration = _probe_duration(audio, ffmpeg)
        if not duration:
            raise RuntimeError("Nepodařilo se zjistit délku audia pro rozdělení (ffmpeg/ffprobe).")

        size = audio.stat().st_size
        bytes_per_sec = size / duration
        # CZ: 90 % limitu jako rezerva na kontejner/metadata. EN: 90 % of limit as container overhead margin.
        chunk_sec = max(60.0, (_SIZE_LIMIT * 0.9) / bytes_per_sec)
        suffix = audio.suffix or ".mp3"

        all_segments: list[Segment] = []
        lang = ""
        tmpdir = Path(tempfile.mkdtemp(prefix="openai_stt_"))
        try:
            start = 0.0
            idx = 0
            while start < duration:
                chunk = tmpdir / f"chunk_{idx:03d}{suffix}"
                if not _cut(ffmpeg, audio, start, chunk_sec, chunk):
                    raise RuntimeError(f"ffmpeg nedokázal vyříznout část audia (od {start:.0f}s).")
                log(f"  Přepis části {idx + 1} (od {start:.0f}s)…")
                segs, lng = self._transcribe_one(client, chunk, start, log)
                all_segments.extend(segs)
                lang = lang or lng
                chunk.unlink(missing_ok=True)
                start += chunk_sec
                idx += 1
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
        return all_segments, lang


def _cut(ffmpeg: str, src: Path, start: float, length: float, dst: Path) -> bool:
    """
    CZ: Vyřízne úsek [start, start+length] z audia. Nejdřív zkusí rychlé kopírování kodeku
        (-c copy); když selže (některé formáty/offsety), přeenkóduje na mono 16 kHz mp3.
    EN: Cuts the [start, start+length] slice from audio. First tries fast stream copy (-c copy);
        on failure (some formats/offsets) re-encodes to mono 16 kHz mp3.
    """
    base = [ffmpeg, "-y", "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(src)]
    try:
        subprocess.run(
            base + ["-c", "copy", str(dst)],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        if dst.exists() and dst.stat().st_size > 0:
            return True
    except Exception:  # noqa: BLE001
        pass
    try:
        subprocess.run(
            base + ["-ac", "1", "-ar", "16000", str(dst)],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        return dst.exists() and dst.stat().st_size > 0
    except Exception:  # noqa: BLE001
        return False


def _probe_duration(audio: Path, ffmpeg: str) -> float:
    """
    CZ: Zjistí délku audia v sekundách. Zkusí ffprobe (odvozený z FFMPEG_BIN i holý z PATH),
        jinak parsuje 'Duration:' ze stderr `ffmpeg -i`. Vrátí 0.0, když se nepodaří.
    EN: Determines audio duration in seconds. Tries ffprobe (derived from FFMPEG_BIN and bare on
        PATH), else parses 'Duration:' from `ffmpeg -i` stderr. Returns 0.0 on failure.
    """
    candidates: list[str] = []
    base = os.path.basename(ffmpeg)
    if "ffmpeg" in base:
        candidates.append(os.path.join(os.path.dirname(ffmpeg), base.replace("ffmpeg", "ffprobe")))
    candidates.append("ffprobe")
    for probe in candidates:
        try:
            res = subprocess.run(
                [probe, "-v", "error", "-show_entries", "format=duration",
                 "-of", "default=noprint_wrappers=1:nokey=1", str(audio)],
                capture_output=True, text=True, check=True,
            )
            val = res.stdout.strip()
            if val:
                return float(val)
        except Exception:  # noqa: BLE001
            continue
    # Fallback: parse ffmpeg -i stderr
    try:
        res = subprocess.run([ffmpeg, "-i", str(audio)], capture_output=True, text=True)
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", res.stderr)
        if m:
            h, mi, s = m.groups()
            return int(h) * 3600 + int(mi) * 60 + float(s)
    except Exception:  # noqa: BLE001
        pass
    return 0.0
