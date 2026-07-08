"""
CZ: Sdílené datové typy. `Segment` je jednotný formát napříč oběma cestami (titulky i WhisperX),
    aby zápis výstupů (txt/json/srt) nemusel řešit, odkud data přišla.
EN: Shared data types. `Segment` is the unified format across both paths (captions and WhisperX),
    so output writing (txt/json/srt) doesn't care where the data came from.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Optional


@dataclass
class Segment:
    """CZ: Jeden úsek přepisu. EN: One transcript chunk."""
    start: float               # sekundy
    end: float                 # sekundy
    text: str
    speaker: Optional[str] = None   # např. "SPEAKER_00" (jen u diarizace)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class TranscriptResult:
    """CZ: Výsledek celého běhu pro jedno video. EN: Full run result for one video."""
    video_id: str
    title: str
    source: str                # "captions"|"captions+translate"|"whisper"|"whisper+translate"|"openai"|"openai+translate"
    language_code: str         # výsledný jazyk transkriptu (ISO 639-1)
    source_language_code: str  # jazyk zdroje před překladem
    diarized: bool
    duration_seconds: Optional[float]
    segments: list[Segment]
