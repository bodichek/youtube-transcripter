"""
CZ: WhisperX přepis z audia + volitelná diarizace mluvčích (pyannote). Modely se načtou jednou
    a recyklují (drahé importy torch/whisperx). Jazyk se autodetekuje. Diarizace se přiřazuje
    k segmentům podle časového překryvu (robustní i bez word-level alignmentu pro daný jazyk).
EN: WhisperX transcription from audio + optional speaker diarization (pyannote). Models load once
    and are reused (heavy torch/whisperx imports). Language is auto-detected. Diarization is assigned
    to segments by time overlap (robust even without a word-level alignment model for the language).
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from config import Settings
from .models import Segment


class WhisperEngine:
    """CZ: Drží načtené modely přes více běhů. EN: Holds loaded models across multiple runs."""

    def __init__(self, settings: Settings, log: Callable[[str], None]) -> None:
        self.s = settings
        self.log = log
        self._asr = None
        self._diarizer = None

    # --- lazy loadery ---------------------------------------------------------
    def _load_asr(self):
        if self._asr is None:
            import whisperx  # noqa: PLC0415
            self.log(f"  Načítám WhisperX '{self.s.whisper_model}' ({self.s.device}, {self.s.compute_type})…")
            # CZ: language=None → autodetekce z audia. EN: language=None → auto-detect from audio.
            self._asr = whisperx.load_model(
                self.s.whisper_model, self.s.device, compute_type=self.s.compute_type
            )
        return self._asr

    def _load_diarizer(self):
        if self._diarizer is None:
            from whisperx.diarize import DiarizationPipeline  # noqa: PLC0415
            self.log(f"  Načítám pyannote diarizaci ({self.s.diarize_model})…")
            self._diarizer = DiarizationPipeline(
                model_name=self.s.diarize_model, token=self.s.hf_token, device=self.s.device
            )
        return self._diarizer

    # --- veřejné API ----------------------------------------------------------
    def transcribe(
        self, wav: Path, diarize: bool, log: Optional[Callable[[str], None]] = None
    ) -> tuple[list[Segment], str]:
        """
        CZ: Přepíše WAV → (segmenty, detekovaný_jazyk_ISO). Diarizace volitelně.
        EN: Transcribes WAV → (segments, detected_language_iso). Diarization optional.
        """
        import whisperx  # noqa: PLC0415
        log = log or self.log

        asr = self._load_asr()
        audio = whisperx.load_audio(str(wav))
        log("  Přepisuji (WhisperX)…")
        result = asr.transcribe(audio, batch_size=self.s.batch_size)
        language = result.get("language", "") or ""
        log(f"  Detekovaný jazyk: {language or '?'}")

        raw_segments = result.get("segments", [])

        if diarize:
            try:
                diarizer = self._load_diarizer()
                log("  Diarizace (kdo mluví)…")
                diar_df = diarizer(audio)
                raw_segments = _assign_speakers_by_overlap(raw_segments, diar_df)
            except Exception as exc:  # noqa: BLE001
                log(f"  ⚠ Diarizace selhala ({type(exc).__name__}: {exc}) → pokračuji bez mluvčích.")

        segments = [
            Segment(
                start=float(s.get("start", 0.0)),
                end=float(s.get("end", 0.0)),
                text=(s.get("text") or "").strip(),
                speaker=s.get("speaker"),
            )
            for s in raw_segments
            if (s.get("text") or "").strip()
        ]
        return segments, language


def _assign_speakers_by_overlap(segments: list[dict], diar_df) -> list[dict]:
    """
    CZ: Ke každému segmentu přiřadí mluvčího, jehož diarizační úsek s ním nejvíc časově překrývá.
        Nezávisí na word-level alignmentu → funguje pro libovolný jazyk. `diar_df` je pandas
        DataFrame z pyannote se sloupci start/end/speaker.
    EN: Assigns to each segment the speaker whose diarization turn overlaps it most in time.
        Independent of word-level alignment → works for any language. `diar_df` is a pyannote
        pandas DataFrame with start/end/speaker columns.
    """
    turns = []
    try:
        for row in diar_df.itertuples(index=False):
            turns.append((float(row.start), float(row.end), str(row.speaker)))
    except Exception:  # noqa: BLE001 — kdyby diar_df nebyl DataFrame
        return segments

    for seg in segments:
        s0, s1 = float(seg.get("start", 0.0)), float(seg.get("end", 0.0))
        best_spk, best_ov = None, 0.0
        for t0, t1, spk in turns:
            ov = min(s1, t1) - max(s0, t0)
            if ov > best_ov:
                best_ov, best_spk = ov, spk
        if best_spk is not None:
            seg["speaker"] = best_spk
    return segments
