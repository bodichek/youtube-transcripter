"""
CZ: Konfigurace aplikace — cesty, načtení .env, sdílení HuggingFace cache s Vimeo projektem
    (aby se modely nestahovaly znovu) a výchozí nastavení WhisperX / NLLB.
EN: App configuration — paths, .env loading, sharing the HuggingFace cache with the Vimeo
    project (so models are not re-downloaded), and WhisperX / NLLB defaults.
"""
from __future__ import annotations

import importlib.util
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUTPUT_DIR = HERE / "output"
AUDIO_DIR = HERE / "_audio_tmp"

# CZ: Sourozenecký (Vimeo) projekt na tomto stroji — z něj přebíráme HF_TOKEN a FFMPEG_BIN,
#     když nejsou v našem .env. Sdílíme i HuggingFace cache modelů (výchozí ~/.cache/huggingface).
# EN: The sibling (Vimeo) project on this machine — we reuse its HF_TOKEN and FFMPEG_BIN if
#     ours are unset. The HuggingFace model cache (default ~/.cache/huggingface) is shared too.
VIMEO_ENV_FALLBACK = Path(
    r"C:\Users\brona\Documents\scaleupboard_BR\transcription\.env"
)


def _parse_env_file(path: Path) -> dict[str, str]:
    """CZ: Jednoduchý parser .env (bez závislosti). EN: Minimal .env parser (no dependency)."""
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def load_env() -> None:
    """
    CZ: Načte náš .env do os.environ; chybějící HF_TOKEN/FFMPEG_BIN doplní z Vimeo .env.
    EN: Loads our .env into os.environ; fills missing HF_TOKEN/FFMPEG_BIN from the Vimeo .env.
    """
    for k, v in _parse_env_file(HERE / ".env").items():
        os.environ.setdefault(k, v)

    fallback = _parse_env_file(VIMEO_ENV_FALLBACK)
    for key in ("HF_TOKEN", "FFMPEG_BIN", "OPENAI_API_KEY"):
        if not os.environ.get(key) and fallback.get(key):
            os.environ[key] = fallback[key]

    _ensure_ffmpeg()


def _ensure_ffmpeg() -> None:
    """
    CZ: Zajistí dostupnost ffmpeg (audio → WAV, dělení velkých souborů pro OpenAI). Pořadí:
        1) FFMPEG_BIN z .env, když ukazuje na existující soubor;
        2) systémový `ffmpeg` v PATH;
        3) jako záchrana pip balíček `imageio-ffmpeg`, který přibaluje ffmpeg binárku
           (na macOS/Windows tak stačí `pip install` — žádný Homebrew ani ruční stažení).
        Nalezenou binárku předřadíme do PATH (whisperx volá holé `ffmpeg`).
    EN: Ensures ffmpeg is available (audio → WAV, splitting big files for OpenAI). Order:
        1) FFMPEG_BIN from .env if it points to an existing file; 2) system `ffmpeg` on PATH;
        3) fallback to the `imageio-ffmpeg` pip package (bundles an ffmpeg binary) — so a plain
        `pip install` is enough on macOS/Windows, no Homebrew or manual download needed.
    """
    ffbin = os.environ.get("FFMPEG_BIN")
    if ffbin and os.path.isfile(ffbin):
        os.environ["PATH"] = os.path.dirname(ffbin) + os.pathsep + os.environ.get("PATH", "")
        return
    if shutil.which("ffmpeg"):
        return  # CZ: systémový ffmpeg stačí. EN: system ffmpeg is enough.
    try:
        import imageio_ffmpeg  # noqa: PLC0415 — volitelná záloha; nemusí být nainstalováno
        exe = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001 — balíček nemusí být / může selhat; ffmpeg pak prostě chybí
        return
    if exe and os.path.isfile(exe):
        os.environ["FFMPEG_BIN"] = exe
        os.environ["PATH"] = os.path.dirname(exe) + os.pathsep + os.environ.get("PATH", "")


def device_auto() -> str:
    """
    CZ: Autodetekce výpočetního zařízení. Vrátí "cuda" (NVIDIA GPU), jinak "mps" (Apple Silicon),
        jinak "cpu". Nesmí spadnout, když torch není nainstalován → v tom případě vrátí "cpu".
        torch se importuje lazy uvnitř funkce, aby import config zůstal rychlý a bezzávislostní.
    EN: Auto-detect the compute device. Returns "cuda" (NVIDIA GPU), else "mps" (Apple Silicon),
        else "cpu". Must not crash when torch is missing → returns "cpu" in that case.
        torch is imported lazily inside the function to keep importing config fast and dependency-free.
    """
    try:
        import torch  # noqa: PLC0415
    except Exception:  # noqa: BLE001 — torch nemusí být nainstalován (macOS/API-only)
        return "cpu"
    try:
        if torch.cuda.is_available():
            return "cuda"
    except Exception:  # noqa: BLE001
        pass
    try:
        if getattr(torch.backends, "mps", None) is not None and torch.backends.mps.is_available():
            return "mps"
    except Exception:  # noqa: BLE001
        pass
    return "cpu"


def local_stt_available() -> bool:
    """
    CZ: True jen když jsou k dispozici balíčky pro lokální přepis (whisperx i torch). Zjišťuje se
        přes importlib.util.find_spec BEZ skutečného importu těžkých modulů (kvůli rychlosti startu).
    EN: True only when the local-transcription packages (whisperx and torch) are installed. Checked
        via importlib.util.find_spec WITHOUT actually importing the heavy modules (for fast startup).
    """
    try:
        return all(importlib.util.find_spec(mod) is not None for mod in ("whisperx", "torch"))
    except Exception:  # noqa: BLE001 — find_spec může vyhodit u rozbitých balíčků
        return False


@dataclass
class Settings:
    """CZ: Runtime nastavení jednoho běhu. EN: Runtime settings for one run."""
    # --- výstup ---
    output_dir: Path = OUTPUT_DIR
    target_language: str = "cs"          # cílový jazyk transkriptu (ISO 639-1)
    # --- volba zdroje ---
    prefer_captions: bool = True         # zkusit nejdřív titulky z YouTube
    translate: bool = True               # přeložit do target_language, když je zdroj jiný
    diarize: bool = True                 # rozlišit mluvčí (jen u WhisperX cesty)
    # --- volba STT backendu (přepisu řeči) ---
    # CZ: "auto" = lokální WhisperX když je k dispozici, jinak OpenAI; "local" = jen WhisperX;
    #     "openai" = vždy OpenAI API (typicky macOS bez CUDA). EN: see CZ.
    stt_backend: str = field(default_factory=lambda: os.environ.get("STT_BACKEND", "auto"))
    openai_api_key: str = field(default_factory=lambda: os.environ.get("OPENAI_API_KEY", ""))
    openai_stt_model: str = field(
        default_factory=lambda: os.environ.get("OPENAI_STT_MODEL", "gpt-4o-transcribe")
    )
    # --- WhisperX ---
    whisper_model: str = field(default_factory=lambda: os.environ.get("WHISPER_MODEL", "large-v3"))
    # CZ: env DEVICE má přednost; jinak autodetekce (cuda/mps/cpu). EN: env DEVICE wins; else auto.
    device: str = field(default_factory=lambda: os.environ.get("DEVICE") or device_auto())
    compute_type: str = field(default_factory=lambda: os.environ.get("COMPUTE_TYPE", "float16"))
    batch_size: int = field(default_factory=lambda: int(os.environ.get("BATCH_SIZE", "16")))
    diarize_model: str = field(
        default_factory=lambda: os.environ.get(
            "DIARIZE_MODEL", "pyannote/speaker-diarization-community-1"
        )
    )
    # --- NLLB překladač ---
    nllb_model: str = field(
        default_factory=lambda: os.environ.get("NLLB_MODEL", "facebook/nllb-200-distilled-600M")
    )
    hf_token: str = field(default_factory=lambda: os.environ.get("HF_TOKEN", ""))

    def ensure_dirs(self) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        AUDIO_DIR.mkdir(parents=True, exist_ok=True)
