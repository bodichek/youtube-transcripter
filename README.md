# Video/Podcast → Transkript (CZ)

Desktopová aplikace, která z **videa i podcastu** (YouTube i další weby) vytvoří transkript
v češtině. Do **fronty** vložíš jeden i víc odkazů (i za běhu) a zpracují se postupně po jednom.

1. **Nejdřív zkusí titulky** (u YouTube přes `youtube-transcript-api`, u ostatních zdrojů přes
   titulky z `yt-dlp`). Jsou-li k dispozici v cílovém jazyce, stáhne je; když jsou jen
   cizojazyčné, **přeloží je**.
2. **Když titulky nejsou**, stáhne audio (`yt-dlp`) a přepíše ho — buď **lokálně WhisperX
   `large-v3`** s **diarizací mluvčích** (pyannote), nebo přes **OpenAI API** (macOS / bez GPU) —
   a výsledek případně **přeloží do češtiny**.

Výstup: `output/<název>__<id>.txt` (čitelný), `.json` (segmenty + metadata), `.srt` (titulky).

Lokální cesta běží **na GPU bez API klíčů** (kromě HuggingFace tokenu pro pyannote diarizaci, který
se automaticky přebírá z Vimeo projektu na tomto stroji). Cloudová cesta potřebuje `OPENAI_API_KEY`.

## Tok

```
URL (video / podcast)
  ├─ (A) titulky?  ── ano ──► youtube-transcript-api / yt-dlp titulky ─► [cizí jazyk?] ─► překlad ─┐
  │                                                                                                 ├─► output/*.txt/.json/.srt
  └─ (B) bez titulků ───────► yt-dlp (audio) ─► WhisperX+pyannote  NEBO  OpenAI API ─► překlad ────┘
```

## Rozhraní

- **Desktop okno:** `run.bat` (Windows) / `run.command` (macOS), nebo `python app.py`. Přehledné
  taby **🎬 Fronta** (přidávání odkazů, tabulka fronty, průběh — se zdrojem a stavem u každého,
  roztažitelný předěl mezi frontou a logem) a **⚙️ Nastavení** (vše na jednom místě). Po startu se
  appka zeptá na způsob přepisu (lokální / OpenAI API) a volbu si volitelně zapamatuje. Tlačítko
  **📖 Návod** vysvětlí ovládání a ukáže, co appka právě umí zpracovat.
- **CLI / dávka:** `python cli.py "URL1" "URL2" … --lang cs`

## Zdroje

Audio/video se stahuje přes **yt-dlp**, který umí **stovky webů bez přihlášení/klíče**. Titulková
zkratka (`youtube-transcript-api`) funguje jen pro **YouTube**; u ostatních zdrojů se titulky zkouší
přes `yt-dlp`, a když nejsou, jde se přes audio → přepis.

- **Video (bez klíčů):** YouTube (i Shorts/live), Vimeo, Dailymotion, Twitch (VOD/klipy), Rumble,
  Odysee, Bilibili, Reddit, X/Twitter, TikTok, Facebook (veřejné), ČT iVysílání, Stream.cz,
  Seznam Zprávy.
- **Titulky:** YouTube (`youtube-transcript-api`) i ostatní zdroje přes titulky z `yt-dlp`.
- **Podcasty (volně stažitelné):** cokoli s **veřejným RSS / přímým MP3** — Apple Podcasts,
  SoundCloud, Podbean, Buzzsprout, Libsyn, Megaphone, Acast, Simplecast, Spreaker, mujRozhlas
  (Český rozhlas). Stačí vložit odkaz na epizodu, RSS, nebo přímo `…/epizoda.mp3`.
  - **Apple Podcasts:** tlačítko **🎧 Otevřít Apple Podcasts** otevře `podcasts.apple.com`
    v prohlížeči (nebo přímo odkaz z pole, když už tam Apple odkaz je), ať si show/epizodu najdeš.
    Odkaz pak vlož do pole a dej **➕ Přidat do fronty** — appka Apple odkaz automaticky přes veřejné
    iTunes API rozloží na přímé audio URL jednotlivých epizod (u show poslední epizody, u epizody
    jen tu jednu). Běžná videa / RSS / MP3 přidávej stejným tlačítkem, přidají se rovnou.
- **Nefunguje volně (DRM / přihlášení):** **Spotify** (zvuk je chráněný DRM, nelze stáhnout ani
  přepsat), Apple Music, Audible. Tip: pokud je podcast i na Spotify, skoro vždy má i veřejné
  RSS / Apple Podcasts — najdi show tam a použij to.

## Přepis audia / STT backend

Když zdroj nemá titulky, přepíše se audio. Backend vybereš volbou **Přepis audia** v okně
(nebo `STT_BACKEND` v `.env`):

- **`auto`** (výchozí) — použije **lokální WhisperX**, když je nainstalovaný (GPU/CPU); jinak spadne
  na **OpenAI API** (je-li nastaven klíč). Když není ani jedno, projdou jen zdroje s titulky.
- **`local`** — **jen** lokální WhisperX (vyžaduje `requirements-local.txt` + GPU/torch). Jako jediný
  umí **diarizaci mluvčích**.
- **`openai`** — **vždy** cloud přes OpenAI API (typicky macOS / stroj bez GPU). Bez diarizace.

**OpenAI API klíč** zadáš buď do pole **OpenAI API klíč** v okně (má přednost), nebo přes
`OPENAI_API_KEY` v souboru `.env` vedle `app.py` (pole se z něj předvyplní). Model se řídí
`OPENAI_STT_MODEL` (výchozí **`gpt-4o-transcribe`**); pro potřebné přesné časování segmentů se
automaticky degraduje na **`whisper-1`**.

## Spuštění na tomto stroji (Windows, nejjednodušší)

Aplikace využívá **existující venv** Vimeo projektu
(`…\scaleupboard_BR\transcription\.venv`), který už má `whisperx`, `torch cu128` a `pyannote`.
Doinstalované byly jen `yt-dlp`, `youtube-transcript-api`, `sentencepiece`.

```bat
run.bat
```

Modely se sdílejí z HuggingFace cache (`~/.cache/huggingface`) — `faster-whisper-large-v3`
a diarizace už jsou stažené. Překladač **NLLB-200** (~2,4 GB) se stáhne automaticky při 1. překladu.

## macOS

Na Macu se nejede lokální WhisperX (bez CUDA / lokálního modelu) — **přepis běží přes OpenAI API**.
Spuštění je „klikni a jede":

1. **Dvojklik na `run.command`** ve Finderu. Skript sám vytvoří `.venv` a při 1. spuštění
   doinstaluje lehké závislosti (`requirements-base.txt`) — **včetně ffmpeg** (přes `imageio-ffmpeg`,
   žádný Homebrew netřeba). Další spuštění jsou okamžitá (instalace se přeskočí).
2. **1. spuštění – Gatekeeper:** když Finder řekne „nelze otevřít / neznámý vývojář", klikni na
   `run.command` **pravým tlačítkem → Otevřít → Otevřít**. Poté už stačí dvojklik.
   (Pokud dvojklik nic nedělá, spusť jednou v Terminálu: `chmod +x run.command`.)
3. **Klíč:** OpenAI API klíč zadej **přímo v okně** do pole „OpenAI API klíč" — nemusíš editovat
   žádné soubory. (Volitelně jde klíč dát i do `.env` vedle `app.py`: `OPENAI_API_KEY=sk-...`.)

Potřebný je jen **Python 3** — když chybí, `run.command` na to upozorní a poradí instalaci
(`xcode-select --install` nebo python.org).

### Rozdělení závislostí

- **`requirements-base.txt`** — cross-platform, lehké (yt-dlp, youtube-transcript-api, openai,
  requests). Stačí pro macOS / API-only režim.
- **`requirements-local.txt`** — těžké GPU/lokální (whisperx, pyannote, transformers, sentencepiece
  + torch/torchaudio zvlášť). Určeno pro Windows/Linux s NVIDIA GPU.

## Samostatný venv na Windows/Linux s GPU (volitelné)

```bat
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-base.txt -r requirements-local.txt
REM torch pro Blackwell (RTX 5080) AŽ NAKONEC:
pip install --force-reinstall --no-deps torch==2.8.0 torchaudio==2.8.0 --index-url https://download.pytorch.org/whl/cu128
```

Ověření GPU: `python -c "import torch; print(torch.cuda.is_available(), torch.cuda.get_arch_list())"`
→ musí vrátit `True` a v arch listu `sm_120`.

## Volby v okně

| Volba | Význam |
|---|---|
| **Cílový jazyk** | ISO kód (výchozí `cs`). |
| **WhisperX model** | `large-v3` (nejlepší) … `base` (nejrychlejší). Platí pro lokální přepis. |
| **Přepis audia (STT backend)** | `auto` (lokální když je, jinak OpenAI) / `local` (jen WhisperX) / `openai` (vždy cloud). |
| **OpenAI API klíč** | Klíč pro cloudový přepis; má přednost před `OPENAI_API_KEY` z `.env`. |
| **Preferovat titulky z YouTube** | Rychlé; ale stažené titulky **nemají mluvčí**. Odškrtni, chceš-li vždy Whisper + diarizaci. |
| **Přeložit do cílového jazyka** | Přeloží zdroj (titulky i přepis), když není v cílovém jazyce. |
| **Diarizace mluvčích** | `[SPEAKER_xx]` — jen u lokálního přepisu Whisperem (OpenAI API ji neumí). |

## Poznámky

- **Diarizace + titulky:** stažené titulky neobsahují informaci o mluvčích, a **OpenAI API** ji taky
  nedělá. Chceš-li rozlišení mluvčích, použij lokální WhisperX (`local`/`auto` s GPU) a odškrtni
  „Preferovat titulky".
- **Kvalita překladu:** lokální NLLB-200 distilled 600M je rychlý kompromis. Pro vyšší kvalitu nastav
  `NLLB_MODEL=facebook/nllb-200-1.3B` v `.env` (větší, pomalejší, přesnější).
- **IP bloky:** YouTube občas blokuje titulkové API z cloudových IP; z domácí sítě to typicky funguje.
