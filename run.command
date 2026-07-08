#!/usr/bin/env bash
# CZ: macOS spouštěč aplikace Video/Podcast → Transkript. Dvojklikem ve Finderu (nebo `./run.command`).
#     Sám vytvoří .venv, doinstaluje lehké závislosti (vč. ffmpeg) a spustí okno appky.
#     Na macOS běží přepis řeči přes OpenAI API — klíč zadej přímo v okně do pole „OpenAI API klíč"
#     (nebo volitelně do souboru .env vedle app.py: OPENAI_API_KEY=sk-...).
#     POZOR při 1. spuštění: když Finder řekne „nelze otevřít / neznámý vývojář", klikni na skript
#     pravým tlačítkem → Otevřít → Otevřít (Gatekeeper). Poté už stačí dvojklik.
# EN: macOS launcher for the Video/Podcast → Transcript app. Double-click in Finder (or `./run.command`).
#     Creates .venv, installs the lightweight deps (incl. ffmpeg) and starts the app window.
#     On macOS speech-to-text runs via the OpenAI API — enter the key in the app's "OpenAI API klíč"
#     field (or optionally in a .env next to app.py: OPENAI_API_KEY=sk-...).
set -euo pipefail

# CZ: Přejdi do složky skriptu (Finder jinak spouští z domovské složky). EN: cd into script's dir.
cd "$(dirname "$0")"

# CZ: Při chybě nech okno otevřené, ať uživatel vidí, co se stalo. EN: keep window open on error.
on_error() {
  echo ""
  echo "‼️  Něco se nepovedlo (viz hlášky výše)."
  echo "    Zkus skript spustit znovu; pokud problém přetrvá, ozvi se o pomoc."
  echo ""
  read -r -n 1 -s -p "Stiskni libovolnou klávesu pro zavření…"
  echo ""
}
trap on_error ERR

# --- Python 3 -----------------------------------------------------------------
PYBIN=""
if command -v python3 >/dev/null 2>&1; then
  PYBIN="python3"
elif command -v python >/dev/null 2>&1; then
  PYBIN="python"
fi
if [ -z "$PYBIN" ]; then
  echo "❌ Nenašel jsem Python 3 — appka ho potřebuje."
  echo "   Nainstaluj ho a spusť skript znovu, jedním z těchto způsobů:"
  echo "     • v Terminálu:  xcode-select --install"
  echo "     • nebo stáhni instalátor: https://www.python.org/downloads/macos/"
  echo ""
  read -r -n 1 -s -p "Stiskni libovolnou klávesu pro zavření…"
  echo ""
  exit 1
fi

# --- Virtuální prostředí ------------------------------------------------------
if [ ! -d ".venv" ]; then
  echo "📦 Vytvářím virtuální prostředí (.venv)…"
  "$PYBIN" -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate

# --- Závislosti: instaluj jen při 1. běhu nebo když se změnil seznam ----------
STAMP=".venv/.deps-installed"
if [ ! -f "$STAMP" ] || [ requirements-base.txt -nt "$STAMP" ]; then
  echo "⬇️  Instaluji závislosti (jednorázově, chvíli to potrvá)…"
  python -m pip install --upgrade pip >/dev/null
  python -m pip install -r requirements-base.txt
  touch "$STAMP"
else
  echo "✅ Závislosti jsou připravené."
fi

echo "🚀 Spouštím aplikaci…"
python app.py
