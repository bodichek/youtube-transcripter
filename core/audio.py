"""
CZ: Práce s YouTube přes yt-dlp — získání metadat (id, titulek, délka) a stažení nejmenšího
    audia, které ffmpeg převede na 16 kHz mono WAV (formát, který Whisper interně používá).
EN: YouTube via yt-dlp — fetch metadata (id, title, duration) and download the smallest audio,
    which ffmpeg converts to 16 kHz mono WAV (the format Whisper uses internally).
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Callable

from config import AUDIO_DIR


def get_video_info(url: str) -> dict:
    """
    CZ: Vrátí metadata videa bez stahování. Validuje URL. EN: Returns video metadata without
        downloading. Validates the URL.
    """
    import yt_dlp  # noqa: PLC0415

    opts = {"quiet": True, "no_warnings": True, "skip_download": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    return {
        "id": info.get("id", ""),
        "title": info.get("title", "") or info.get("id", ""),
        "duration": info.get("duration"),
    }


def download_audio(url: str, video_id: str, log: Callable[[str], None]) -> Path:
    """
    CZ: Stáhne nejlepší audio stopu do dočasného souboru. EN: Downloads the best audio track
        to a temp file. Vrací cestu ke staženému souboru (libovolný kontejner).
    """
    import yt_dlp  # noqa: PLC0415

    out_tmpl = str(AUDIO_DIR / f"{video_id}.%(ext)s")
    opts = {
        "quiet": True,
        "no_warnings": True,
        "format": "bestaudio/best",
        "outtmpl": out_tmpl,
        "noplaylist": True,
    }
    log("  Stahuji audio (yt-dlp)…")
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        downloaded = Path(ydl.prepare_filename(info))
    if not downloaded.exists():
        # CZ: prepare_filename občas vrátí jinou příponu, než skutečně vznikla → dohledáme.
        # EN: prepare_filename can report a different ext than produced → find the real file.
        matches = list(AUDIO_DIR.glob(f"{video_id}.*"))
        if not matches:
            raise FileNotFoundError("Stažené audio nebylo nalezeno.")
        downloaded = matches[0]
    log(f"  Audio staženo: {downloaded.name}")
    return downloaded


def to_wav_16k_mono(src: Path, log: Callable[[str], None]) -> Path:
    """CZ: ffmpeg → 16 kHz mono WAV. EN: ffmpeg → 16 kHz mono WAV."""
    ffmpeg = os.environ.get("FFMPEG_BIN", "ffmpeg")
    wav = src.with_suffix(".wav")
    cmd = [ffmpeg, "-y", "-i", str(src), "-ac", "1", "-ar", "16000", "-vn", str(wav)]
    proc = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if proc.returncode != 0 or not wav.exists():
        raise RuntimeError("ffmpeg selhal při převodu na WAV.")
    log("  Audio převedeno na 16 kHz mono WAV.")
    return wav


def cleanup(*paths: Path) -> None:
    """CZ: Smaže dočasné soubory. EN: Removes temp files."""
    for p in paths:
        try:
            if p and p.exists():
                p.unlink()
        except OSError:
            pass
