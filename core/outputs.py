"""
CZ: Zápis výsledku do tří formátů: čitelný .txt (s [SPEAKER_xx] při diarizaci), .json (segmenty +
    metadata) a .srt (titulky s časováním). Vrací cesty k zapsaným souborům.
EN: Writes the result in three formats: readable .txt (with [SPEAKER_xx] when diarized), .json
    (segments + metadata) and .srt (timed subtitles). Returns the written file paths.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .models import TranscriptResult


def _safe_stem(video_id: str, title: str) -> str:
    """CZ: Bezpečný název souboru z titulku + id. EN: Safe filename from title + id."""
    base = re.sub(r"[^\w\-. ]", "", title, flags=re.UNICODE).strip().replace(" ", "_")
    base = base[:80] or "video"
    return f"{base}__{video_id}"


def _srt_time(seconds: float) -> str:
    """CZ: Sekundy → 'HH:MM:SS,mmm'. EN: Seconds → 'HH:MM:SS,mmm'."""
    if seconds < 0:
        seconds = 0.0
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def to_plain_text(result: TranscriptResult) -> str:
    """CZ: Čitelný přepis; při mluvčích prefixuje řádky [SPEAKER_xx]. EN: Readable transcript."""
    lines: list[str] = []
    cur = None
    for seg in result.segments:
        text = seg.text.strip()
        if not text:
            continue
        if result.diarized and seg.speaker:
            if seg.speaker != cur:
                lines.append(f"\n[{seg.speaker}] {text}")
                cur = seg.speaker
            else:
                lines.append(text)
        else:
            lines.append(text)
    return " ".join(lines).strip() + "\n"


def to_srt(result: TranscriptResult) -> str:
    """CZ: SRT titulky. EN: SRT subtitles."""
    blocks: list[str] = []
    for i, seg in enumerate(result.segments, 1):
        text = seg.text.strip()
        if not text:
            continue
        if result.diarized and seg.speaker:
            text = f"[{seg.speaker}] {text}"
        blocks.append(f"{i}\n{_srt_time(seg.start)} --> {_srt_time(seg.end)}\n{text}\n")
    return "\n".join(blocks)


def write_all(result: TranscriptResult, out_dir: Path) -> dict[str, Path]:
    """CZ: Zapíše .txt/.json/.srt. EN: Writes .txt/.json/.srt. Vrací {'txt':…, 'json':…, 'srt':…}."""
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = _safe_stem(result.video_id, result.title)
    paths = {
        "txt": out_dir / f"{stem}.txt",
        "json": out_dir / f"{stem}.json",
        "srt": out_dir / f"{stem}.srt",
    }
    paths["txt"].write_text(to_plain_text(result), encoding="utf-8")
    paths["srt"].write_text(to_srt(result), encoding="utf-8")
    payload = {
        "video_id": result.video_id,
        "title": result.title,
        "source": result.source,
        "language_code": result.language_code,
        "source_language_code": result.source_language_code,
        "diarized": result.diarized,
        "duration_seconds": result.duration_seconds,
        "segments": [s.to_dict() for s in result.segments],
    }
    paths["json"].write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return paths
