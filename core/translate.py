"""
CZ: Lokální překlad přes NLLB-200 (Meta) — plně offline na GPU, bez API klíče. Překládá jednotlivé
    segmenty a zachovává jejich časování/mluvčího. Model se načte jednou a recykluje. Používá se
    pro obě cesty: přeložení cizojazyčných titulků i výstupu Whisperu do češtiny.
EN: Local translation via NLLB-200 (Meta) — fully offline on GPU, no API key. Translates individual
    segments while preserving their timing/speaker. Model loads once and is reused. Used for both
    paths: translating foreign captions and Whisper output into Czech.
"""
from __future__ import annotations

import importlib.util
import os
import re
from typing import Callable

from config import Settings
from .langmap import to_flores, base_iso
from .models import Segment

# CZ: Anglické názvy jazyků pro prompt OpenAI překladu (fallback, když není lokální NLLB/torch).
# EN: English language names for the OpenAI translation prompt (fallback when local NLLB/torch is missing).
_ISO_TO_NAME: dict[str, str] = {
    "cs": "Czech", "sk": "Slovak", "en": "English", "de": "German", "pl": "Polish",
    "ru": "Russian", "uk": "Ukrainian", "es": "Spanish", "fr": "French", "it": "Italian",
    "pt": "Portuguese", "nl": "Dutch", "sv": "Swedish", "da": "Danish", "no": "Norwegian",
    "fi": "Finnish", "hu": "Hungarian", "ro": "Romanian", "bg": "Bulgarian", "hr": "Croatian",
    "sr": "Serbian", "sl": "Slovenian", "el": "Greek", "tr": "Turkish", "ar": "Arabic",
    "he": "Hebrew", "hi": "Hindi", "ja": "Japanese", "ko": "Korean", "vi": "Vietnamese",
    "th": "Thai", "id": "Indonesian", "ms": "Malay", "fa": "Persian", "zh": "Chinese",
}


def _local_translate_available() -> bool:
    """
    CZ: True jen když jdou importovat balíčky pro lokální NLLB překlad (torch i transformers).
        Zjišťuje se přes find_spec BEZ skutečného importu (kvůli rychlosti).
    EN: True only when the local NLLB translation packages (torch and transformers) are installed.
        Checked via find_spec WITHOUT actually importing them (for speed).
    """
    try:
        return all(importlib.util.find_spec(m) is not None for m in ("torch", "transformers"))
    except Exception:  # noqa: BLE001
        return False


def _language_name(iso: str) -> str:
    """CZ: ISO kód → anglický název jazyka. EN: ISO code → English language name."""
    return _ISO_TO_NAME.get(base_iso(iso), iso or "English")


class Translator:
    """CZ: NLLB překladač se sdíleným načteným modelem. EN: NLLB translator with a shared loaded model."""

    def __init__(self, settings: Settings, log: Callable[[str], None]) -> None:
        self.s = settings
        self.log = log
        self._tok = None
        self._model = None
        self._device = None

    def _load(self):
        if self._model is not None:
            return
        import torch  # noqa: PLC0415
        from transformers import AutoTokenizer, AutoModelForSeq2SeqLM  # noqa: PLC0415

        self._device = "cuda" if (self.s.device == "cuda" and torch.cuda.is_available()) else "cpu"
        dtype = torch.float16 if self._device == "cuda" else torch.float32
        self.log(f"  Načítám překladač NLLB '{self.s.nllb_model}' ({self._device})…")
        self._tok = AutoTokenizer.from_pretrained(self.s.nllb_model)
        self._model = AutoModelForSeq2SeqLM.from_pretrained(self.s.nllb_model, torch_dtype=dtype)
        self._model.to(self._device)
        self._model.eval()

    def translate_texts(self, texts: list[str], src_iso: str, tgt_iso: str) -> list[str]:
        """CZ: Přeloží seznam textů. EN: Translates a list of texts."""
        import torch  # noqa: PLC0415
        self._load()
        src_flores = to_flores(src_iso)
        tgt_flores = to_flores(tgt_iso)
        self._tok.src_lang = src_flores
        bos_id = self._tok.convert_tokens_to_ids(tgt_flores)

        out: list[str] = []
        batch = 16
        total = len(texts)
        for i in range(0, total, batch):
            chunk = texts[i:i + batch]
            enc = self._tok(chunk, return_tensors="pt", padding=True,
                            truncation=True, max_length=512).to(self._device)
            with torch.no_grad():
                gen = self._model.generate(
                    **enc, forced_bos_token_id=bos_id, max_length=512, num_beams=1
                )
            out.extend(self._tok.batch_decode(gen, skip_special_tokens=True))
            self.log(f"  Překlad {min(i + batch, total)}/{total} segmentů…")
        return out

    def translate_segments(self, segments: list[Segment], src_iso: str, tgt_iso: str) -> list[Segment]:
        """
        CZ: Přeloží texty segmentů, zachová start/end/speaker. Když je zdroj == cíl, vrátí beze změny.
        EN: Translates segment texts, keeps start/end/speaker. If source == target, returns unchanged.
        """
        if base_iso(src_iso) == base_iso(tgt_iso):
            return segments
        texts = [s.text for s in segments]
        # CZ: Když lokální NLLB/torch není k dispozici (typicky macOS API-only) a máme OpenAI klíč,
        #     přeložíme přes OpenAI chat model. Jinak jede beze změny lokální NLLB cesta.
        # EN: If local NLLB/torch is missing (typically macOS API-only) and we have an OpenAI key,
        #     translate via an OpenAI chat model. Otherwise the local NLLB path runs unchanged.
        if not _local_translate_available() and self.s.openai_api_key:
            self.log("  Lokální překladač (torch/transformers) není k dispozici → překládám přes OpenAI…")
            translated = self._translate_texts_openai(texts, src_iso, tgt_iso)
        else:
            translated = self.translate_texts(texts, src_iso, tgt_iso)
        return [
            Segment(start=s.start, end=s.end, text=t.strip(), speaker=s.speaker)
            for s, t in zip(segments, translated)
        ]

    def _translate_texts_openai(self, texts: list[str], src_iso: str, tgt_iso: str) -> list[str]:
        """
        CZ: Fallback překlad přes OpenAI chat model (lazy import openai). Posílá číslované řádky
            po dávkách a vynucuje stejný počet výstupních řádků, aby seděly na segmenty. Model lze
            přepsat přes env OPENAI_TRANSLATE_MODEL (výchozí gpt-4o-mini).
        EN: Fallback translation via an OpenAI chat model (lazy import openai). Sends numbered lines
            in batches and enforces the same output line count so they map onto segments. The model
            can be overridden via env OPENAI_TRANSLATE_MODEL (default gpt-4o-mini).
        """
        from openai import OpenAI  # noqa: PLC0415 — lazy import těžké knihovny

        client = OpenAI(api_key=self.s.openai_api_key)
        model = os.environ.get("OPENAI_TRANSLATE_MODEL", "gpt-4o-mini")
        tgt_name = _language_name(tgt_iso)
        src_name = _language_name(src_iso)

        out: list[str] = []
        batch = 20
        total = len(texts)
        for i in range(0, total, batch):
            chunk = texts[i:i + batch]
            numbered = "\n".join(f"{j + 1}. {t}" for j, t in enumerate(chunk))
            resp = client.chat.completions.create(
                model=model,
                temperature=0,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            f"You are a professional subtitle translator translating from {src_name} "
                            f"into {tgt_name}. Translate each numbered line. Return ONLY the "
                            f"translations, one per line, with the SAME leading numbering and EXACTLY "
                            f"the same number of lines as the input. Never merge, split, drop or add "
                            f"lines, and add no commentary."
                        ),
                    },
                    {"role": "user", "content": numbered},
                ],
            )
            content = (resp.choices[0].message.content or "") if resp.choices else ""
            out.extend(_parse_numbered(content, len(chunk)))
            self.log(f"  Překlad (OpenAI) {min(i + batch, total)}/{total} segmentů…")
        return out


def _parse_numbered(content: str, n: int) -> list[str]:
    """
    CZ: Z odpovědi vytáhne přeložené řádky (odstraní vedoucí číslování) a zarovná na přesně `n`
        položek — přebytek zkrátí, chybějící doplní prázdnými, aby zip se segmenty žádný nezahodil.
    EN: Extracts translated lines from the reply (strips leading numbering) and aligns to exactly `n`
        items — truncates the excess, pads the shortfall with empties so the zip drops no segment.
    """
    lines = [ln for ln in content.splitlines() if ln.strip()]
    cleaned = [re.sub(r"^\s*\d+[\.\)]\s*", "", ln).strip() for ln in lines]
    if len(cleaned) == n:
        return cleaned
    if len(cleaned) > n:
        return cleaned[:n]
    return cleaned + [""] * (n - len(cleaned))
