"""
CZ: CI smoke test — ověří, že na daném OS (hlavně macOS) projde API-only cesta: base závislosti
    se nainstalují, všechny moduly se naimportují BEZ torch/whisperx, ffmpeg je dostupný (přes
    imageio-ffmpeg) a základní logika (zdroje, resolver, přehled) funguje. GUI okno NEspouští
    (CI runner nemá desktop), jen importuje.
EN: CI smoke test — verifies the API-only path on the given OS (mainly macOS): base deps install,
    all modules import WITHOUT torch/whisperx, ffmpeg is available (via imageio-ffmpeg) and the basic
    logic (sources, resolver, overview) works. Does NOT open a GUI window (CI has no desktop).

Spuštění / Run:  python scripts/ci_smoke.py
"""
from __future__ import annotations

import importlib
import os
import shutil
import sys
import traceback
from pathlib import Path

# CZ: Kořen projektu na sys.path (skript je v podsložce scripts/). EN: put project root on sys.path.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)


def check_imports() -> None:
    """CZ: Všechny moduly musí jít naimportovat bez těžkých závislostí. EN: modules import w/o heavy deps."""
    mods = [
        "config", "user_prefs",
        "core.sources", "core.captions", "core.podcast_resolve", "core.capabilities",
        "core.cloud_stt", "core.translate", "core.pipeline",
        "cli", "app",
    ]
    for m in mods:
        importlib.import_module(m)
        print("  import OK:", m)


def check_ffmpeg() -> None:
    """CZ: ffmpeg musí být dostupný (systémový nebo z imageio-ffmpeg). EN: ffmpeg must be available."""
    import config
    config.load_env()
    ff = os.environ.get("FFMPEG_BIN") or shutil.which("ffmpeg")
    assert ff and os.path.isfile(ff), f"ffmpeg nenalezen (FFMPEG_BIN/which): {ff!r}"
    print("  ffmpeg OK:", ff)


def check_logic() -> None:
    """CZ: Rychlé ověření základní logiky bez sítě. EN: quick offline logic checks."""
    from core.sources import normalize_urls, is_youtube
    assert is_youtube("https://youtu.be/x")
    assert normalize_urls("https://a/1 https://a/1, https://b/2") == ["https://a/1", "https://b/2"]

    from core.podcast_resolve import is_apple, resolve
    assert is_apple("https://podcasts.apple.com/us/podcast/x/id123")
    assert resolve("https://youtu.be/x", lambda _m: None) == ["https://youtu.be/x"]

    from config import Settings
    from core.capabilities import capability_lines
    assert capability_lines(Settings()), "capability_lines vrátil prázdný přehled"
    print("  logic OK")


def main() -> int:
    for name, fn in (("IMPORTY", check_imports), ("FFMPEG", check_ffmpeg), ("LOGIKA", check_logic)):
        print(f"── {name} ──")
        fn()
    print("\n✅ VŠECHNY SMOKE KONTROLY PROŠLY")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001 — vypiš a spadni s nenulovým kódem pro CI
        traceback.print_exc()
        sys.exit(1)
