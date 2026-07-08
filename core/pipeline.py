"""
CZ: Orchestrace celého procesu pro jedno video (YouTube i další weby přes yt-dlp):
      1) metadata (yt-dlp)
      2) pokud jsou k dispozici titulky a uživatel je preferuje → stáhnout (a případně přeložit)
         - YouTube: youtube-transcript-api
         - ostatní weby: yt-dlp titulky (fetch_captions_ytdlp)
      3) jinak → stáhnout audio → přepis přes zvolený STT backend (lokální WhisperX +
         diarizace, nebo cloud OpenAI) → případně přeložit (NLLB / OpenAI)
      4) zapsat výstupy (txt/json/srt)
    Modely (WhisperX, NLLB) i cloud klient se drží mezi běhy → druhé video už je bez re-loadu.
EN: Orchestrates the whole process for one video (YouTube and other sites via yt-dlp):
      1) metadata (yt-dlp)
      2) if captions exist and the user prefers them → download (and translate if needed)
         - YouTube: youtube-transcript-api
         - other sites: yt-dlp captions (fetch_captions_ytdlp)
      3) otherwise → download audio → transcribe via the selected STT backend (local WhisperX +
         diarization, or cloud OpenAI) → translate if needed (NLLB / OpenAI)
      4) write outputs (txt/json/srt)
    Models (WhisperX, NLLB) and the cloud client are kept between runs → the second video needs no reload.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, TYPE_CHECKING

import config
from config import Settings
from .audio import get_video_info, download_audio, to_wav_16k_mono, cleanup
from .captions import fetch_captions, fetch_captions_ytdlp
from .langmap import base_iso
from .models import TranscriptResult
from .outputs import write_all
from .sources import is_youtube, source_label
from .translate import Translator
from .whisper_engine import WhisperEngine

if TYPE_CHECKING:  # CZ: jen pro typy, běh nezávisí na cloud_stt. EN: typing only, runtime-independent.
    from .cloud_stt import CloudTranscriber


class Pipeline:
    """CZ: Drží načtené modely přes více videí. EN: Holds loaded models across multiple videos."""

    def __init__(self, settings: Settings, log: Callable[[str], None]) -> None:
        self.s = settings
        self.log = log
        self._engine: WhisperEngine | None = None
        self._translator: Translator | None = None
        self._cloud: "CloudTranscriber | None" = None

    @property
    def engine(self) -> WhisperEngine:
        if self._engine is None:
            self._engine = WhisperEngine(self.s, self.log)
        return self._engine

    @property
    def translator(self) -> Translator:
        if self._translator is None:
            self._translator = Translator(self.s, self.log)
        return self._translator

    @property
    def cloud(self) -> "CloudTranscriber":
        """CZ: Líný cloud (OpenAI) přepisovač, drží se mezi běhy. EN: Lazy cloud (OpenAI) transcriber, kept across runs."""
        from .cloud_stt import CloudTranscriber  # noqa: PLC0415
        if self._cloud is None:
            self._cloud = CloudTranscriber(self.s, self.log)
        return self._cloud

    def _select_stt_backend(self) -> str:
        """
        CZ: Rozhodne, kterým STT backendem přepsat audio — vrací "local" nebo "openai".
            "openai" → vynuceně cloud (vyžaduje openai_api_key, jinak srozumitelná chyba).
            "local"  → vynuceně lokální WhisperX.
            "auto"   → lokální, pokud je dostupný; jinak cloud (je-li klíč); jinak chyba.
        EN: Decides which STT backend to use — returns "local" or "openai".
            "openai" → forced cloud (needs openai_api_key, otherwise a clear error).
            "local"  → forced local WhisperX.
            "auto"   → local if available; else cloud (if key present); else error.
        """
        backend = (self.s.stt_backend or "auto").lower()
        if backend == "openai":
            if not self.s.openai_api_key:
                raise RuntimeError(
                    "STT backend 'openai' je vyžadován, ale chybí OpenAI API klíč "
                    "(nastav openai_api_key / OPENAI_API_KEY)."
                )
            return "openai"
        if backend == "local":
            return "local"
        # backend == "auto" (i pro neznámé hodnoty se chováme jako auto)
        if config.local_stt_available():
            return "local"
        if self.s.openai_api_key:
            self.log("  Lokální STT není dostupné → používám cloud OpenAI.")
            return "openai"
        raise RuntimeError(
            "Přepis audia není možný: lokální STT (WhisperX) není dostupné a není nastaven "
            "OpenAI API klíč. Nainstaluj WhisperX, nebo nastav openai_api_key / OPENAI_API_KEY."
        )

    def run(self, url: str) -> tuple[TranscriptResult, dict[str, Path]]:
        """CZ: Zpracuje jedno video. EN: Processes one video."""
        self.s.ensure_dirs()
        tgt = base_iso(self.s.target_language)

        self.log(f"Získávám metadata [{source_label(url)}]: {url}")
        info = get_video_info(url)
        video_id, title, duration = info["id"], info["title"], info["duration"]
        self.log(f"  {title}  (id={video_id}, délka={duration or '?'} s)")

        segments = None
        source = ""
        src_lang = ""
        diarized = False

        # --- 1) cesta přes titulky --------------------------------------------------
        # CZ: YouTube přes youtube-transcript-api; ostatní weby přes yt-dlp titulky.
        # EN: YouTube via youtube-transcript-api; other sites via yt-dlp captions.
        if self.s.prefer_captions and is_youtube(url):
            self.log("Zkouším titulky z YouTube…")
            cap = fetch_captions(video_id, tgt, self.log)
            if cap is not None:
                segments, src_lang, _is_generated = cap
                if base_iso(src_lang) == tgt:
                    source = "captions"
                elif self.s.translate:
                    self.log(f"Překládám titulky {src_lang} → {tgt}…")
                    segments = self.translator.translate_segments(segments, src_lang, tgt)
                    source = "captions+translate"
                else:
                    source = "captions"  # ponechán původní jazyk
            else:
                self.log("  Titulky nejsou k dispozici → přejdu na přepis z audia.")
        elif self.s.prefer_captions and not is_youtube(url):
            self.log("Zkouším titulky přes yt-dlp…")
            cap = fetch_captions_ytdlp(url, tgt, self.log)
            if cap is not None:
                segments, src_lang, _is_generated = cap
                if base_iso(src_lang) == tgt:
                    source = "captions"
                elif self.s.translate:
                    self.log(f"Překládám titulky {src_lang} → {tgt}…")
                    segments = self.translator.translate_segments(segments, src_lang, tgt)
                    source = "captions+translate"
                else:
                    source = "captions"  # ponechán původní jazyk
            else:
                self.log("  Titulky nejsou k dispozici → přejdu na přepis z audia.")

        # --- 2) cesta přes audio (fallback nebo vynuceně) -------------------------
        # CZ: Backend zvolí _select_stt_backend() → "local" (WhisperX) nebo "openai" (cloud).
        # EN: _select_stt_backend() picks "local" (WhisperX) or "openai" (cloud).
        if segments is None:
            backend = self._select_stt_backend()
            src = wav = None
            try:
                src = download_audio(url, video_id, self.log)
                wav = to_wav_16k_mono(src, self.log)
                if backend == "openai":
                    self.log("Přepis z audia (OpenAI)…")
                    segments, src_lang = self.cloud.transcribe(wav, self.log)
                    diarized = False  # CZ: cloud diarizaci nedělá. EN: cloud has no diarization.
                    translate_suffix = "openai"
                else:
                    self.log("Přepis z audia (WhisperX)…")
                    segments, src_lang = self.engine.transcribe(
                        wav, diarize=self.s.diarize, log=self.log
                    )
                    diarized = self.s.diarize and any(s.speaker for s in segments)
                    translate_suffix = "whisper"
                if self.s.translate and base_iso(src_lang) != tgt:
                    self.log(f"Překládám přepis {src_lang} → {tgt}…")
                    segments = self.translator.translate_segments(segments, src_lang, tgt)
                    source = f"{translate_suffix}+translate"
                else:
                    source = translate_suffix
            finally:
                cleanup(*(p for p in (src, wav) if p is not None))

        # --- 3) výsledný jazyk + zápis -------------------------------------------
        final_lang = tgt if source.endswith("+translate") or base_iso(src_lang) == tgt else base_iso(src_lang)
        result = TranscriptResult(
            video_id=video_id,
            title=title,
            source=source,
            language_code=final_lang,
            source_language_code=base_iso(src_lang),
            diarized=diarized,
            duration_seconds=duration,
            segments=segments or [],
        )
        paths = write_all(result, self.s.output_dir)
        self.log(f"✓ Hotovo — {len(result.segments)} segmentů, zdroj='{source}', jazyk='{final_lang}'.")
        for kind, p in paths.items():
            self.log(f"    {kind.upper()}: {p}")
        return result, paths

    def run_many(
        self,
        urls: list[str],
        on_event: Callable[[str, str, object], None] | None = None,
    ) -> list[tuple[str, TranscriptResult | None, Exception | None]]:
        """
        CZ: Zpracuje frontu URL po jedné, chyba jednoho videa nezastaví ostatní. Modely se
            drží mezi videi. `on_event(phase, url, payload)` hlásí průběh:
              phase='start' (payload=None), 'done' (payload=(result, paths)), 'error' (payload=Exception).
            Vrací seznam (url, result|None, exception|None).
        EN: Processes a queue of URLs one by one; one video's error won't stop the rest. Models are
            kept across videos. `on_event(phase, url, payload)` reports progress. Returns per-URL results.
        """
        results: list[tuple[str, TranscriptResult | None, Exception | None]] = []
        total = len(urls)
        for i, url in enumerate(urls, 1):
            self.log(f"── [{i}/{total}] {url}")
            if on_event:
                on_event("start", url, None)
            try:
                result, paths = self.run(url)
                results.append((url, result, None))
                if on_event:
                    on_event("done", url, (result, paths))
            except Exception as exc:  # noqa: BLE001 — izoluj chybu jednoho videa
                import traceback
                self.log(f"✗ CHYBA u {url}: {type(exc).__name__}: {exc}")
                self.log(traceback.format_exc())
                results.append((url, None, exc))
                if on_event:
                    on_event("error", url, exc)
        return results
