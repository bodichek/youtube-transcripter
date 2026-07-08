"""
CZ: Příkazová řádka nad stejným pipeline jako GUI — pro dávkování a testování bez okna.
    Příklad:
      python cli.py "https://www.youtube.com/watch?v=..." --lang cs
      python cli.py URL --no-captions --no-diarize        (vynutí WhisperX bez mluvčích)
      python cli.py URL1 URL2 URL3                         (více videí za sebou)
EN: Command line over the same pipeline as the GUI — for batching and headless testing.
"""
from __future__ import annotations

import argparse
import sys

# CZ: Konzole Windows bývá cp1250 → přepni výstup na UTF-8, ať projdou ✓/✗ i diakritika.
# EN: Windows console is often cp1250 → force UTF-8 output so ✓/✗ and accents pass through.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

from config import Settings, OUTPUT_DIR, load_env


def main() -> int:
    load_env()
    ap = argparse.ArgumentParser(description="Video/podcast → transkript (titulky nebo WhisperX + NLLB překlad).")
    ap.add_argument("urls", nargs="+", help="Jedna nebo více URL (YouTube i další zdroje podporované yt-dlp).")
    ap.add_argument("--lang", default="cs", help="Cílový jazyk (ISO 639-1). Výchozí cs.")
    ap.add_argument("--out", default=str(OUTPUT_DIR), help="Výstupní složka.")
    ap.add_argument("--model", default="large-v3", help="WhisperX model (large-v3, medium, …).")
    ap.add_argument("--no-captions", action="store_true", help="Nepoužívat titulky z YT → vždy WhisperX.")
    ap.add_argument("--no-translate", action="store_true", help="Nepřekládat (ponechat původní jazyk).")
    ap.add_argument("--no-diarize", action="store_true", help="Vypnout diarizaci mluvčích.")
    args = ap.parse_args()

    from pathlib import Path
    from core.pipeline import Pipeline

    settings = Settings(
        output_dir=Path(args.out),
        target_language=args.lang,
        prefer_captions=not args.no_captions,
        translate=not args.no_translate,
        diarize=not args.no_diarize,
        whisper_model=args.model,
    )

    def log(msg: str) -> None:
        print(msg, flush=True)

    pipe = Pipeline(settings, log)
    results = pipe.run_many(args.urls)
    failed = sum(1 for _url, _res, exc in results if exc is not None)
    if len(results) > 1:
        log(f"── Fronta hotova: {len(results) - failed}/{len(results)} úspěšně, {failed} chyb.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
