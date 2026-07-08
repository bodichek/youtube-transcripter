"""
CZ: Desktopové okno (Tkinter + sv-ttk) pro tvorbu transkriptů. Přehledné taby: „Fronta" (práce)
    a „Nastavení" (vše na jednom místě). Do fronty se vloží jeden i více odkazů (YouTube i jiné
    zdroje přes yt-dlp) a zpracují se postupně po jednom; přidávat lze i za běhu. Přepis běží
    v odděleném vlákně, aby okno nezamrzlo. Při startu se appka zeptá na způsob přepisu
    (lokální model / OpenAI API) a volbu si volitelně zapamatuje.
EN: Desktop window (Tkinter + sv-ttk) for creating transcripts. Clear tabs: "Queue" (work) and
    "Settings" (all in one place). One or more links go into a queue and are processed one at a time;
    you can keep adding while it runs. Transcription runs on a worker thread. On startup the app asks
    for the transcription mode (local model / OpenAI API) and optionally remembers the choice.

Spuštění / Run:  python app.py   (v prostředí s nainstalovanými závislostmi — viz README)
"""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import ttk, filedialog, messagebox
from tkinter import font as tkfont

from config import Settings, OUTPUT_DIR, load_env, local_stt_available
from core.capabilities import capability_lines
from core.podcast_resolve import is_apple, resolve_apple
from core.sources import normalize_urls, source_label
from user_prefs import load_prefs, save_prefs

# CZ: sv-ttk je volitelné — když chybí, spadneme na výchozí ttk téma. EN: sv-ttk is optional.
try:
    import sv_ttk  # type: ignore
    _HAS_SVTTK = True
except ImportError:
    sv_ttk = None  # type: ignore
    _HAS_SVTTK = False

load_env()  # CZ: načti .env (HF_TOKEN, FFMPEG_BIN, OPENAI_API_KEY). EN: load .env upfront.

# CZ: Sentinel do fronty = „už nic nepřidávej, worker může usnout". EN: queue sentinel.
_STOP = object()

# CZ: Barvy pro klasické tk.Text widgety (log, dialogy) — ttk je netématuje. EN: colors for tk.Text.
_TEXT_DARK = ("#1b1b1b", "#d7dde3")   # (bg, fg)
_TEXT_LIGHT = ("#ffffff", "#1a1d21")
# CZ: Barvy stavů řádků ve frontě (dark_fg, light_fg). EN: queue row state colors.
_STATE_COLORS = {
    "done": ("#2ea36a", "#1f8a57"),
    "error": ("#e06c75", "#c94f5a"),
    "running": ("#e5c07b", "#b7791f"),
}

_GUIDE_TEXT = """\
JAK APPKA FUNGUJE (pro každého)

Tahle aplikace udělá z videa nebo podcastu textový přepis — a když je v cizím
jazyce, přeloží ho do češtiny. Výsledek uloží jako .txt (čitelný text),
.srt (titulky s časy) a .json (data).

── 1. KROK: Vlož odkaz ──
Na záložce „Fronta" vlož do pole odkaz na video/podcast (YouTube, Vimeo, podcast
a spousta dalších webů) a klikni „➕ Přidat do fronty". Odkazů můžeš vložit víc
najednou (oddělené mezerou nebo novým řádkem) i postupně. Objeví se v tabulce.

── 2. KROK: Spusť ──
Klikni „▶ Spustit frontu". Appka zpracuje odkazy jeden po druhém. U každého vidíš
stav: čeká → zpracovává se → hotovo ✓ (nebo chyba ✗). Přidávat další můžeš i během
zpracování. Hotové soubory najdeš přes „📂 Výstupní složka".

── Jak appka získává text ──
1) Nejdřív zkusí HOTOVÉ TITULKY (rychlé, zadarmo). Když jsou v jiném jazyce,
   přeloží je.
2) Když titulky nejsou, STÁHNE ZVUK a přepíše ho — buď lokálním modelem na tvém
   počítači (zadarmo, potřebuje výkonný počítač s grafikou), nebo přes OpenAI API
   (placené, funguje všude, potřebuje klíč).

── Nastavení (záložka „Nastavení") ──
• Cílový jazyk: do jakého jazyka chceš výsledek (výchozí čeština).
• Přepis audia: „lokální" = tvůj počítač, „openai" = cloud, „auto" = lokální
  když to jde, jinak cloud.
• OpenAI API klíč: potřeba jen pro cloudový přepis. Získáš ho na platform.openai.com.
• Preferovat titulky: zapnuté = rychlé, ale bez rozlišení mluvčích.
• Přeložit do cílového jazyka: zapne překlad, když je zdroj v jiném jazyce.
• Diarizace mluvčích: označí, kdo mluví ([SPEAKER_00]…). Jen u lokálního přepisu.

── Podcasty ──
Tlačítko „🎧 Otevřít Apple Podcasts" otevře web, kde si najdeš pořad. Jeho odkaz
pak vlož do pole a dej „➕ Přidat do fronty" — appka ho rozloží na jednotlivé díly.
Spotify kvůli ochraně (DRM) stáhnout nejde; skoro každý pořad je ale i na Apple
Podcasts nebo přes veřejné RSS — použij ten.

── Kolik to stojí ──
Lokální přepis: zdarma. Cloud (OpenAI): orientačně ~10 Kč za hodinu videa
(přepis + překlad dohromady).
"""


class App:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Video/Podcast → Transkript")
        self.root.geometry("980x780")
        self.root.minsize(860, 640)

        self.log_q: "queue.Queue[str]" = queue.Queue()
        self.ui_q: "queue.Queue" = queue.Queue()
        self.job_q: "queue.Queue" = queue.Queue()
        self.jobs: dict[str, str] = {}          # iid -> url
        self.worker: threading.Thread | None = None
        self.running = False
        self.active_settings: Settings | None = None
        self.pipeline = None
        self.last_out_dir = str(OUTPUT_DIR)
        self._seq = 0
        self._text_widgets: list[tk.Text] = []

        self.prefs = load_prefs()
        self.dark_var = tk.BooleanVar(value=bool(self.prefs.get("dark", True)))
        self._apply_theme()
        self._init_fonts()
        self._build_ui()

        self.root.after(100, self._drain)
        # CZ: Onboarding (lokální/API) až se okno vykreslí. EN: onboarding after the window is drawn.
        self.root.after(250, self._run_onboarding)

    # --- téma a fonty ---------------------------------------------------------
    def _apply_theme(self) -> None:
        theme = "dark" if self.dark_var.get() else "light"
        if _HAS_SVTTK:
            sv_ttk.set_theme(theme)
        else:
            try:
                ttk.Style().theme_use("clam")
            except tk.TclError:
                pass

    def _init_fonts(self) -> None:
        base = tkfont.nametofont("TkDefaultFont")
        family = base.actual("family")
        self.f_title = tkfont.Font(family=family, size=17, weight="bold")
        self.f_subtitle = tkfont.Font(family=family, size=10)
        self.f_h2 = tkfont.Font(family=family, size=12, weight="bold")
        self.f_hint = tkfont.Font(family=family, size=9)
        self.f_mono = tkfont.Font(family="Consolas", size=10)

    def _toggle_theme(self) -> None:
        self._apply_theme()
        self._restyle_texts()
        self._remember_dark()

    def _remember_dark(self) -> None:
        # CZ: Ulož jen pole 'dark', ostatní volby nech být. EN: persist only the 'dark' flag.
        self.prefs["dark"] = bool(self.dark_var.get())
        save_prefs(self.prefs)

    def _text_colors(self) -> tuple[str, str]:
        return _TEXT_DARK if self.dark_var.get() else _TEXT_LIGHT

    def _restyle_texts(self) -> None:
        bg, fg = self._text_colors()
        for w in self._text_widgets:
            try:
                w.configure(bg=bg, fg=fg, insertbackground=fg)
            except tk.TclError:
                pass
        if hasattr(self, "tree"):
            idx = 0 if self.dark_var.get() else 1
            for tag, cols in _STATE_COLORS.items():
                self.tree.tag_configure(tag, foreground=cols[idx])

    # --- UI -------------------------------------------------------------------
    def _build_ui(self) -> None:
        outer = ttk.Frame(self.root, padding=14)
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(1, weight=1)

        self._build_header(outer)

        self.nb = ttk.Notebook(outer)
        self.nb.grid(row=1, column=0, sticky="nsew", pady=(10, 0))
        self._build_queue_tab()
        self._build_settings_tab()

        self._restyle_texts()

    def _build_header(self, parent: ttk.Frame) -> None:
        header = ttk.Frame(parent)
        header.grid(row=0, column=0, sticky="we")
        header.columnconfigure(0, weight=1)

        left = ttk.Frame(header)
        left.grid(row=0, column=0, sticky="w")
        ttk.Label(left, text="🎙️  Video/Podcast → Transkript", font=self.f_title).pack(anchor="w")
        ttk.Label(
            left, font=self.f_subtitle,
            text="Fronta odkazů · titulky nebo přepis řeči · překlad do češtiny",
        ).pack(anchor="w")

        right = ttk.Frame(header)
        right.grid(row=0, column=1, sticky="e")
        ttk.Button(right, text="📖  Návod", command=self._show_guide).pack(side="left", padx=(0, 10))
        switch_style = "Switch.TCheckbutton" if _HAS_SVTTK else "TCheckbutton"
        ttk.Checkbutton(
            right, text="Tmavý režim", style=switch_style,
            variable=self.dark_var, command=self._toggle_theme,
        ).pack(side="left")

    # --- záložka Fronta -------------------------------------------------------
    def _build_queue_tab(self) -> None:
        tab = ttk.Frame(self.nb, padding=12)
        self.nb.add(tab, text="  🎬  Fronta  ")
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(2, weight=1)

        # Vstup
        inp = ttk.LabelFrame(tab, text="Přidat odkaz", padding=10)
        inp.grid(row=0, column=0, sticky="we")
        inp.columnconfigure(0, weight=1)
        self.url_var = tk.StringVar()
        url_entry = ttk.Entry(inp, textvariable=self.url_var)
        url_entry.grid(row=0, column=0, sticky="we", pady=(0, 6))
        url_entry.bind("<Return>", lambda _e: self._add_to_queue())
        url_entry.focus()
        row = ttk.Frame(inp)
        row.grid(row=1, column=0, sticky="w")
        ttk.Button(row, text="➕  Přidat do fronty", command=self._add_to_queue).pack(side="left")
        ttk.Button(row, text="🎧  Otevřít Apple Podcasts", command=self._open_apple_web)\
            .pack(side="left", padx=8)
        ttk.Label(
            inp, font=self.f_hint,
            text="Víc odkazů naráz odděl mezerou, čárkou nebo novým řádkem. "
                 "Apple odkaz se po přidání rozloží na epizody.",
        ).grid(row=2, column=0, sticky="w", pady=(6, 0))

        # Ovládání fronty
        ctrl = ttk.Frame(tab)
        ctrl.grid(row=1, column=0, sticky="we", pady=(10, 6))
        start_style = "Accent.TButton" if _HAS_SVTTK else "TButton"
        self.start_btn = ttk.Button(
            ctrl, text="▶  Spustit frontu", style=start_style, command=self._on_start,
        )
        self.start_btn.pack(side="left")
        ttk.Button(ctrl, text="Odebrat vybrané", command=self._remove_selected)\
            .pack(side="left", padx=6)
        ttk.Button(ctrl, text="Vyčistit hotové", command=self._clear_finished)\
            .pack(side="left", padx=6)
        ttk.Button(ctrl, text="📂  Výstupní složka", command=self._open_out)\
            .pack(side="left", padx=6)
        self.progress = ttk.Progressbar(ctrl, mode="indeterminate", length=180)
        self.progress.pack(side="right")

        # Roztažitelný split: fronta (nahoře) ↔ průběh (dole)
        paned = ttk.PanedWindow(tab, orient="vertical")
        paned.grid(row=2, column=0, sticky="nsew")

        qframe = ttk.LabelFrame(paned, text="Fronta", padding=8)
        qframe.columnconfigure(0, weight=1)
        qframe.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(
            qframe, columns=("num", "src", "state", "url"), show="headings", height=8,
        )
        self.tree.heading("num", text="#")
        self.tree.heading("src", text="Zdroj")
        self.tree.heading("state", text="Stav")
        self.tree.heading("url", text="URL")
        self.tree.column("num", width=44, anchor="center", stretch=False)
        self.tree.column("src", width=150, anchor="w", stretch=False)
        self.tree.column("state", width=150, anchor="w", stretch=False)
        self.tree.column("url", width=520, anchor="w")
        self.tree.grid(row=0, column=0, sticky="nsew")
        tscroll = ttk.Scrollbar(qframe, orient="vertical", command=self.tree.yview)
        tscroll.grid(row=0, column=1, sticky="ns")
        self.tree["yscrollcommand"] = tscroll.set
        paned.add(qframe, weight=3)

        lframe = ttk.LabelFrame(paned, text="Průběh", padding=8)
        lframe.columnconfigure(0, weight=1)
        lframe.rowconfigure(0, weight=1)
        bg, fg = self._text_colors()
        self.log_text = tk.Text(
            lframe, height=6, wrap="word", state="disabled", relief="flat",
            bg=bg, fg=fg, insertbackground=fg, font=self.f_mono,
            padx=10, pady=8, borderwidth=0, highlightthickness=0,
        )
        self.log_text.grid(row=0, column=0, sticky="nsew")
        lscroll = ttk.Scrollbar(lframe, orient="vertical", command=self.log_text.yview)
        lscroll.grid(row=0, column=1, sticky="ns")
        self.log_text["yscrollcommand"] = lscroll.set
        self._text_widgets.append(self.log_text)
        paned.add(lframe, weight=1)

    # --- záložka Nastavení ----------------------------------------------------
    def _build_settings_tab(self) -> None:
        tab = ttk.Frame(self.nb, padding=16)
        self.nb.add(tab, text="  ⚙️  Nastavení  ")
        tab.columnconfigure(0, weight=1)

        # Přepis řeči
        stt = ttk.LabelFrame(tab, text="Přepis řeči (STT)", padding=12)
        stt.grid(row=0, column=0, sticky="we", pady=(0, 12))
        stt.columnconfigure(1, weight=1)
        stt.columnconfigure(3, weight=1)
        cell = {"padx": (0, 8), "pady": 6}

        ttk.Label(stt, text="Backend:").grid(row=0, column=0, sticky="w", **cell)
        self.stt_backend_var = tk.StringVar(value=self.prefs.get("stt_backend", "auto"))
        ttk.Combobox(
            stt, textvariable=self.stt_backend_var, width=12, state="readonly",
            values=["auto", "local", "openai"],
        ).grid(row=0, column=1, sticky="w", **cell)

        ttk.Label(stt, text="OpenAI API klíč:").grid(row=0, column=2, sticky="w", **cell)
        self.openai_key_var = tk.StringVar(
            value=self.prefs.get("openai_api_key", "") or os.environ.get("OPENAI_API_KEY", "")
        )
        self.key_entry = ttk.Entry(stt, textvariable=self.openai_key_var, show="•")
        self.key_entry.grid(row=0, column=3, sticky="we", **cell)
        self.show_key_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            stt, text="Zobrazit klíč", variable=self.show_key_var,
            command=lambda: self.key_entry.configure(show="" if self.show_key_var.get() else "•"),
        ).grid(row=1, column=3, sticky="w", padx=(0, 8))

        ttk.Label(
            stt, font=self.f_hint,
            text="auto = lokální (WhisperX/GPU) když je, jinak OpenAI  ·  "
                 "local = jen WhisperX  ·  openai = vždy cloud (potřebuje klíč)",
        ).grid(row=2, column=0, columnspan=4, sticky="w", pady=(2, 0))

        # Jazyk a model
        out = ttk.LabelFrame(tab, text="Jazyk, model a výstup", padding=12)
        out.grid(row=1, column=0, sticky="we", pady=(0, 12))
        out.columnconfigure(1, weight=1)
        out.columnconfigure(3, weight=1)

        ttk.Label(out, text="Cílový jazyk (ISO):").grid(row=0, column=0, sticky="w", **cell)
        self.lang_var = tk.StringVar(value="cs")
        ttk.Entry(out, textvariable=self.lang_var, width=10).grid(row=0, column=1, sticky="w", **cell)

        ttk.Label(out, text="WhisperX model:").grid(row=0, column=2, sticky="w", **cell)
        self.model_var = tk.StringVar(value="large-v3")
        ttk.Combobox(
            out, textvariable=self.model_var, width=14, state="readonly",
            values=["large-v3", "large-v2", "medium", "small", "base"],
        ).grid(row=0, column=3, sticky="w", **cell)

        ttk.Label(out, text="Výstupní složka:").grid(row=1, column=0, sticky="w", **cell)
        self.outdir_var = tk.StringVar(value=str(OUTPUT_DIR))
        ttk.Entry(out, textvariable=self.outdir_var)\
            .grid(row=1, column=1, columnspan=2, sticky="we", **cell)
        ttk.Button(out, text="Vybrat…", command=self._choose_dir)\
            .grid(row=1, column=3, sticky="w", **cell)

        # Volby zpracování
        opt = ttk.LabelFrame(tab, text="Volby zpracování", padding=12)
        opt.grid(row=2, column=0, sticky="we")
        self.prefer_captions = tk.BooleanVar(value=True)
        self.translate = tk.BooleanVar(value=True)
        self.diarize = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            opt, text="Preferovat titulky (rychlé; bez rozlišení mluvčích)",
            variable=self.prefer_captions,
        ).grid(row=0, column=0, sticky="w", pady=3)
        ttk.Checkbutton(
            opt, text="Přeložit do cílového jazyka", variable=self.translate,
        ).grid(row=1, column=0, sticky="w", pady=3)
        ttk.Checkbutton(
            opt, text="Diarizace mluvčích (jen lokální Whisper)", variable=self.diarize,
        ).grid(row=2, column=0, sticky="w", pady=3)

    # --- onboarding (start) ---------------------------------------------------
    def _run_onboarding(self) -> None:
        """
        CZ: Uvítací dialog: zeptá se na způsob přepisu (lokální / OpenAI), u OpenAI na klíč, a jestli
            volbu zapamatovat. Zapamatované volby se předvyplní → příště stačí potvrdit.
        EN: Welcome dialog: asks for the transcription mode (local / OpenAI), the key for OpenAI, and
            whether to remember. Remembered choices are pre-filled → next time just confirm.
        """
        dlg = tk.Toplevel(self.root)
        dlg.title("Jak přepisovat řeč?")
        dlg.transient(self.root)
        dlg.resizable(False, False)
        try:
            dlg.grab_set()
        except tk.TclError:
            pass

        frame = ttk.Frame(dlg, padding=18)
        frame.pack(fill="both", expand=True)

        ttk.Label(frame, text="Jak má appka přepisovat řeč?", font=self.f_h2)\
            .grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(
            frame, font=self.f_subtitle, wraplength=440, justify="left",
            text="Přepis se použije, když video/podcast nemá hotové titulky. "
                 "Vyber, jak ho počítat:",
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 12))

        local_ok = local_stt_available()
        default_backend = self.prefs.get("stt_backend")
        if default_backend not in ("local", "openai"):
            default_backend = "local" if local_ok else "openai"
        mode_var = tk.StringVar(value=default_backend)

        local_label = "🖥️  Lokální model (zdarma, potřebuje výkonný počítač/GPU)"
        if not local_ok:
            local_label += "  — na tomto počítači nedostupný"
        ttk.Radiobutton(
            frame, text=local_label, value="local", variable=mode_var,
            command=lambda: _sync(),
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=2)
        ttk.Radiobutton(
            frame, text="☁️  OpenAI API (placené ~10 Kč/hod, funguje všude)",
            value="openai", variable=mode_var, command=lambda: _sync(),
        ).grid(row=3, column=0, columnspan=2, sticky="w", pady=2)

        key_lbl = ttk.Label(frame, text="OpenAI API klíč:")
        key_lbl.grid(row=4, column=0, sticky="w", pady=(12, 4))
        key_var = tk.StringVar(
            value=self.prefs.get("openai_api_key", "") or self.openai_key_var.get()
        )
        key_entry = ttk.Entry(frame, textvariable=key_var, show="•", width=44)
        key_entry.grid(row=4, column=1, sticky="we", pady=(12, 4))
        frame.columnconfigure(1, weight=1)

        remember_var = tk.BooleanVar(value=bool(self.prefs.get("remember", True)))
        ttk.Checkbutton(frame, text="Zapamatovat pro příště", variable=remember_var)\
            .grid(row=5, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Label(
            frame, font=self.f_hint, foreground="#8a929b",
            text="Klíč se uloží do domovské složky v čitelné podobě (jako .env). "
                 "Na sdíleném PC nezapamatovávej.",
        ).grid(row=6, column=0, columnspan=2, sticky="w", pady=(2, 12))

        def _sync() -> None:
            openai = mode_var.get() == "openai"
            state = "normal" if openai else "disabled"
            key_entry.configure(state=state)
            key_lbl.configure(foreground="" if openai else "#8a929b")

        def _confirm() -> None:
            mode = mode_var.get()
            if mode == "local" and not local_ok:
                if not messagebox.askyesno(
                    "Lokální model není k dispozici",
                    "Na tomto počítači chybí lokální přepis (WhisperX/GPU).\n\n"
                    "Chceš přesto pokračovat s lokálním režimem? "
                    "(Když nebudou titulky, přepis selže. Doporučeno: zvol OpenAI API.)",
                    parent=dlg,
                ):
                    return
            key = key_var.get().strip()
            if mode == "openai" and not key:
                messagebox.showwarning(
                    "Chybí klíč", "Pro OpenAI API vlož API klíč (platform.openai.com).",
                    parent=dlg,
                )
                return
            # CZ: Zapiš do UI (backend + klíč). EN: apply to the UI (backend + key).
            self.stt_backend_var.set(mode)
            if mode == "openai":
                self.openai_key_var.set(key)
            # CZ: Zapamatovat / nezapamatovat. EN: remember or not.
            if remember_var.get():
                self.prefs.update({
                    "stt_backend": mode,
                    "openai_api_key": key if mode == "openai" else "",
                    "remember": True,
                })
            else:
                # CZ: nezapamatovat volby přepisu — nech si jen vzhled. EN: keep only theme.
                for k in ("stt_backend", "openai_api_key"):
                    self.prefs.pop(k, None)
                self.prefs["remember"] = False
            save_prefs(self.prefs)
            dlg.destroy()

        btns = ttk.Frame(frame)
        btns.grid(row=7, column=0, columnspan=2, sticky="e")
        style = "Accent.TButton" if _HAS_SVTTK else "TButton"
        ttk.Button(btns, text="Pokračovat", style=style, command=_confirm).pack(side="right")

        _sync()
        dlg.update_idletasks()
        # CZ: Vycentruj nad hlavním oknem. EN: center over the main window.
        try:
            x = self.root.winfo_rootx() + (self.root.winfo_width() - dlg.winfo_width()) // 2
            y = self.root.winfo_rooty() + 80
            dlg.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        except tk.TclError:
            pass

    # --- Návod ----------------------------------------------------------------
    def _show_guide(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("Návod")
        win.geometry("720x640")
        win.transient(self.root)

        frame = ttk.Frame(win, padding=16)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)

        ttk.Label(frame, text="Návod k použití", font=self.f_title)\
            .grid(row=0, column=0, sticky="w", pady=(0, 10))

        body = ttk.Frame(frame)
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        bg, fg = self._text_colors()
        txt = tk.Text(
            body, wrap="word", state="normal", relief="flat",
            bg=bg, fg=fg, insertbackground=fg, font=self.f_mono,
            padx=12, pady=10, borderwidth=0, highlightthickness=0,
        )
        txt.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(body, orient="vertical", command=txt.yview)
        sb.grid(row=0, column=1, sticky="ns")
        txt["yscrollcommand"] = sb.set

        content = _GUIDE_TEXT
        try:
            caps = "\n".join(capability_lines(Settings()))
            content += "\n\n── CO APPKA PRÁVĚ UMÍ ──\n" + caps
        except Exception:  # noqa: BLE001 — přehled je bonus
            pass
        txt.insert("end", content)
        txt["state"] = "disabled"

        ttk.Button(frame, text="Zavřít", command=win.destroy)\
            .grid(row=2, column=0, pady=(12, 0))

    # --- fronta ---------------------------------------------------------------
    def _enqueue_urls(self, urls: list[str]) -> int:
        added = 0
        existing = set(self.jobs.values())
        for url in urls:
            if url in existing:
                continue
            existing.add(url)
            self._seq += 1
            iid = self.tree.insert("", "end", values=(self._seq, source_label(url), "čeká", url))
            self.jobs[iid] = url
            added += 1
            if self.running:
                self.job_q.put(iid)
        return added

    def _add_to_queue(self) -> None:
        urls = normalize_urls(self.url_var.get())
        if not urls:
            messagebox.showwarning("Chybí odkaz", "Vlož platný odkaz (http/https).")
            return
        apple = [u for u in urls if is_apple(u)]
        normal = [u for u in urls if not is_apple(u)]
        added = self._enqueue_urls(normal) if normal else 0
        self.url_var.set("")
        if added:
            self.log(f"➕ Přidáno do fronty: {added} odkaz(ů).")
        if apple:
            self._resolve_apple_async(apple)

    def _resolve_apple_async(self, apple_urls: list[str]) -> None:
        self.log("🎧 Rozkládám Apple Podcasts odkaz(y) na epizody…")

        def work() -> None:
            found: list[str] = []
            for u in apple_urls:
                try:
                    found.extend(resolve_apple(u, self.log))
                except Exception as exc:  # noqa: BLE001 — síť je nespolehlivá
                    self.log(f"🎧 Apple Podcasts: rozklad selhal ({type(exc).__name__}: {exc}).")

            def finish() -> None:
                if not found:
                    self.log("🎧 Apple Podcasts: nenašel jsem žádné audio epizody.")
                    return
                added = self._enqueue_urls(found)
                self.log(f"🎧 Apple Podcasts: přidáno {added} epizod(a) do fronty.")

            self._post(finish)

        threading.Thread(target=work, daemon=True).start()

    def _open_apple_web(self) -> None:
        url = (self.url_var.get() or "").strip()
        target = url if is_apple(url) else "https://podcasts.apple.com/"
        webbrowser.open(target)
        self.log(f"🎧 Otevírám v prohlížeči: {target}")

    def _remove_selected(self) -> None:
        for iid in self.tree.selection():
            if self.tree.set(iid, "state") == "zpracovává se":
                continue
            self.jobs.pop(iid, None)
            self.tree.delete(iid)

    def _clear_finished(self) -> None:
        for iid in list(self.tree.get_children()):
            if self.tree.set(iid, "state") in ("hotovo ✓", "chyba ✗"):
                self.jobs.pop(iid, None)
                self.tree.delete(iid)

    def _pending_iids(self) -> list[str]:
        return [iid for iid in self.tree.get_children()
                if self.tree.set(iid, "state") == "čeká"]

    def _choose_dir(self) -> None:
        d = filedialog.askdirectory(initialdir=self.outdir_var.get() or str(OUTPUT_DIR))
        if d:
            self.outdir_var.set(d)

    def _open_out(self) -> None:
        d = self.last_out_dir or self.outdir_var.get()
        if d and os.path.isdir(d):
            self._open_folder(d)
        else:
            messagebox.showinfo("Info", "Výstupní složka zatím neexistuje.")

    @staticmethod
    def _open_folder(d: str) -> None:
        if sys.platform.startswith("win"):
            os.startfile(d)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.run(["open", d], check=False)
        else:
            subprocess.run(["xdg-open", d], check=False)

    # --- logování a UI události (thread-safe) ---------------------------------
    def log(self, msg: str) -> None:
        self.log_q.put(msg)

    def _post(self, fn) -> None:
        self.ui_q.put(fn)

    def _set_state(self, iid: str, state: str, tag: str = "") -> None:
        def apply() -> None:
            if self.tree.exists(iid):
                self.tree.set(iid, "state", state)
                self.tree.item(iid, tags=(tag,) if tag else ())
        self._post(apply)

    def _drain(self) -> None:
        try:
            while True:
                msg = self.log_q.get_nowait()
                self.log_text["state"] = "normal"
                self.log_text.insert("end", msg + "\n")
                self.log_text.see("end")
                self.log_text["state"] = "disabled"
        except queue.Empty:
            pass
        try:
            while True:
                fn = self.ui_q.get_nowait()
                try:
                    fn()
                except Exception:  # noqa: BLE001 — UI update nesmí shodit smyčku
                    pass
        except queue.Empty:
            pass
        self.root.after(100, self._drain)

    # --- start a worker -------------------------------------------------------
    def _on_start(self) -> None:
        if self.running:
            return
        pending = self._pending_iids()
        if not pending:
            messagebox.showinfo("Prázdná fronta", "Nejdřív přidej aspoň jeden odkaz do fronty.")
            return

        openai_key = self.openai_key_var.get().strip()
        stt_kwargs = {"stt_backend": self.stt_backend_var.get()}
        if openai_key:
            stt_kwargs["openai_api_key"] = openai_key

        self.active_settings = Settings(
            output_dir=Path(self.outdir_var.get() or str(OUTPUT_DIR)),
            target_language=self.lang_var.get().strip() or "cs",
            prefer_captions=self.prefer_captions.get(),
            translate=self.translate.get(),
            diarize=self.diarize.get(),
            whisper_model=self.model_var.get(),
            **stt_kwargs,
        )
        self.last_out_dir = str(self.active_settings.output_dir)

        for iid in pending:
            self.job_q.put(iid)

        self.running = True
        self.start_btn["state"] = "disabled"
        self.progress.start(12)
        self.worker = threading.Thread(target=self._worker_loop, daemon=True)
        self.worker.start()

    def _worker_loop(self) -> None:
        try:
            from core.pipeline import Pipeline  # lazy: těžké importy až tady
            settings = self.active_settings
            if self.pipeline is None or self.pipeline.s.whisper_model != settings.whisper_model:
                self.pipeline = Pipeline(settings, self.log)
            else:
                self.pipeline.s = settings

            while True:
                try:
                    iid = self.job_q.get_nowait()
                except queue.Empty:
                    break
                if iid is _STOP:
                    break
                url = self.jobs.get(iid)
                if not url or not self._tree_exists(iid):
                    continue

                self._set_state(iid, "zpracovává se", "running")
                try:
                    self.pipeline.run(url)
                    self._set_state(iid, "hotovo ✓", "done")
                except Exception as exc:  # noqa: BLE001 — chyba jednoho videa nezastaví frontu
                    import traceback
                    self.log(f"✗ CHYBA u {url}: {type(exc).__name__}: {exc}")
                    self.log(traceback.format_exc())
                    self._set_state(iid, "chyba ✗", "error")
        finally:
            self._post(self._run_done)

    def _tree_exists(self, iid: str) -> bool:
        try:
            return self.tree.exists(iid)
        except tk.TclError:
            return True

    def _run_done(self) -> None:
        self.running = False
        self.progress.stop()
        self.start_btn["state"] = "normal"
        if self._pending_iids():
            self.root.after(150, self._on_start)
            return
        self.log("── Fronta dokončena.")


def main() -> None:
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
