#!/usr/bin/env python3
"""Convert a written news script into clean text for text-to-speech.

The script prompt already asks opencode to write spoken prose. This module is a
deterministic safety net: it removes production markup and expands the symbols
that TTS engines most often misread. It never adds facts and never changes a
company, amount, round, investor, or country.
"""
from __future__ import annotations

import math
import re
from typing import Iterable, List


CURRENCY_WORDS = {
    "$": ("dollar", "dollars"),
    "US$": ("US dollar", "US dollars"),
    "USD": ("US dollar", "US dollars"),
    "KSh": ("Kenyan shilling", "Kenyan shillings"),
    "KES": ("Kenyan shilling", "Kenyan shillings"),
    "NGN": ("naira", "naira"),
    "\u20a6": ("naira", "naira"),
    "GHS": ("Ghanaian cedi", "Ghanaian cedis"),
    "GH\u20b5": ("Ghanaian cedi", "Ghanaian cedis"),
    "ZAR": ("South African rand", "South African rand"),
    "EGP": ("Egyptian pound", "Egyptian pounds"),
    "E\u00a3": ("Egyptian pound", "Egyptian pounds"),
    "MAD": ("Moroccan dirham", "Moroccan dirhams"),
    "TND": ("Tunisian dinar", "Tunisian dinars"),
    "RWF": ("Rwandan franc", "Rwandan francs"),
    "UGX": ("Ugandan shilling", "Ugandan shillings"),
    "TZS": ("Tanzanian shilling", "Tanzanian shillings"),
    "XOF": ("West African CFA franc", "West African CFA francs"),
    "XAF": ("Central African CFA franc", "Central African CFA francs"),
    "CFA": ("CFA franc", "CFA francs"),
    "FCFA": ("CFA franc", "CFA francs"),
    "R": ("South African rand", "South African rand"),
}

_CURRENCY_WORDS_LOWER = {key.lower(): value for key, value in CURRENCY_WORDS.items()}

# Longest prefixes first so US$ wins over $ and KSh wins over K.
_CURRENCY_PREFIX = (
    r"US\$|USD|KSh|KES|NGN|GHS|GH\u20b5|ZAR|EGP|E\u00a3|MAD|TND|RWF|"
    r"UGX|TZS|XOF|XAF|FCFA|CFA|\u20a6|\$|(?<![A-Za-z])R(?=\s*\d)"
)

_CURRENCY_RE = re.compile(
    rf"(?P<prefix>{_CURRENCY_PREFIX})\s*"
    r"(?P<number>\d[\d,]*(?:\.\d+)?)"
    r"(?:\s*(?P<suffix>thousand|million|billion|trillion|[KMBT]))?",
    re.IGNORECASE,
)

_SCALE_WORDS = {
    "k": "thousand",
    "m": "million",
    "b": "billion",
    "t": "trillion",
    "thousand": "thousand",
    "million": "million",
    "billion": "billion",
    "trillion": "trillion",
}

_STAGE_DIRECTIONS = re.compile(
    r"\((?:pause|music|beat|upbeat|excited|serious|warmly|laughs?|sighs?|"
    r"applause|sound effect|sfx|inaudible|crosstalk|whispers?)[^)]*\)",
    re.IGNORECASE,
)

_ABBREVIATIONS = (
    (re.compile(r"\be\.g\.", re.IGNORECASE), "for example"),
    (re.compile(r"\bi\.e\.", re.IGNORECASE), "that is"),
    (re.compile(r"\bvs\.", re.IGNORECASE), "versus"),
    (re.compile(r"\bapprox\.", re.IGNORECASE), "approximately"),
    (re.compile(r"\betc\.", re.IGNORECASE), "et cetera"),
    (re.compile(r"\bNo\.\s*(?=\d)", re.IGNORECASE), "number "),
    (re.compile(r"\bDr\.", re.IGNORECASE), "Doctor"),
    (re.compile(r"\bMr\.", re.IGNORECASE), "Mister"),
    (re.compile(r"\bMrs\.", re.IGNORECASE), "Missus"),
    (re.compile(r"\bMs\.", re.IGNORECASE), "Miss"),
)

_PRODUCTION_LABELS = re.compile(
    r"\b(?:INTRO|OUTRO|HOOK|CTA|VO|NARRATOR|MUSIC|SFX|READ MORE|WATCH|"
    r"SUBSCRIBE|FOLLOW|LINKS?)\s*:\s*",
    re.IGNORECASE,
)


def _trim_number(value: float) -> str:
    if abs(value - round(value)) < 0.05:
        return str(int(round(value)))
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _spoken_amount(number_text: str, suffix: str | None) -> str:
    """Return a spoken quantity, e.g. ``12 million`` or ``3,800,000``."""
    number_text = number_text.replace(",", "")
    try:
        value = float(number_text)
    except ValueError:
        return number_text

    if suffix:
        scale = _SCALE_WORDS.get(suffix.lower())
        if scale:
            return f"{_trim_number(value)} {scale}"

    if value >= 1_000_000_000:
        return f"{_trim_number(value / 1_000_000_000)} billion"
    if value >= 1_000_000:
        return f"{_trim_number(value / 1_000_000)} million"
    if value >= 1_000 and value % 1_000 == 0:
        return f"{_trim_number(value / 1_000)} thousand"

    # Below one million, plain numerals are clearer than "1.5 thousand".
    if value >= 1_000:
        return f"{value:,.0f}"
    return _trim_number(value)


def _currency_word(prefix: str, quantity_word: str) -> str:
    singular, plural = _CURRENCY_WORDS_LOWER.get(
        prefix.lower(), ("dollar", "dollars")
    )
    # "1 million dollars" is correct; only use the singular for exactly one.
    if quantity_word == "1":
        return singular
    return plural


def _replace_currency(match: re.Match[str]) -> str:
    prefix = match.group("prefix")
    quantity = _spoken_amount(match.group("number"), match.group("suffix"))
    return f"{quantity} {_currency_word(prefix, quantity)}"


def remove_markup(text: str) -> str:
    """Strip Markdown, links, hashtags, and production labels."""
    text = re.sub(r"```.*?```", " ", text, flags=re.DOTALL)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"\bwww\.\S+", " ", text)
    # Email addresses are metadata; do not read them aloud.
    text = re.sub(r"\b[\w.+-]+@[\w.-]+\.\w+\b", " ", text)
    text = re.sub(r"^\s{0,3}#{1,6}\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"(\*\*|__)(.*?)\1", r"\2", text)
    text = re.sub(r"(?<!\w)(\*|_)(.*?)\1(?!\w)", r"\2", text)
    text = re.sub(r"^\s*[-+*]\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s*\d+[.)]\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s*>\s?", "", text, flags=re.MULTILINE)
    text = _PRODUCTION_LABELS.sub("", text)

    # Bracketed text is normally a stage direction, citation, or on-screen cue.
    text = re.sub(r"\[[^\]]*\]", " ", text)
    text = re.sub(r"\{[^}]*\}", " ", text)
    text = _STAGE_DIRECTIONS.sub(" ", text)

    # Keep factual parentheses as a spoken clause rather than reading brackets.
    text = re.sub(r"\(([^)]*)\)", r", \1, ", text)

    # Hashtags are metadata, not narration. A leading #123 is read as a number.
    text = re.sub(r"#\s*(\d+)", r"number \1", text)
    text = re.sub(r"#\w+", " ", text)
    return text


def normalize_symbols(text: str) -> str:
    """Expand symbols and abbreviations that TTS engines commonly misread."""
    text = _CURRENCY_RE.sub(_replace_currency, text)
    for pattern, replacement in _ABBREVIATIONS:
        text = pattern.sub(replacement, text)
    text = text.replace("&", " and ")
    text = text.replace("%", " percent")
    text = text.replace("+", " plus ")
    text = text.replace("=", " equals ")
    text = text.replace("@", " at ")
    return text


def tidy_punctuation(text: str) -> str:
    """Collapse whitespace and normalise sentence spacing."""
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    # Keep decimals together ("1.5") while spacing normal sentence punctuation.
    text = re.sub(r"([,.;:!?])(?=[^\s\"')\]}\d])", r"\1 ", text)
    text = re.sub(r",\s*,+", ",", text)
    text = re.sub(r"\.\s*\.+", ".", text)
    text = re.sub(r"\s+", " ", text).strip(" ,;:-")
    if text and text[-1] not in ".!?":
        text += "."
    return text


def prepare_tts_text(text: str) -> str:
    """Return clean, spoken-plain text suitable for an ElevenLabs request."""
    if not text:
        return ""
    text = remove_markup(str(text))
    text = normalize_symbols(text)
    return tidy_punctuation(text)


def _split_oversized(sentence: str, max_chars: int) -> Iterable[str]:
    if len(sentence) <= max_chars:
        yield sentence
        return
    # Prefer clause boundaries, then word boundaries.
    parts = re.split(r"(?<=[,;:])\s+", sentence)
    current = ""
    for part in parts:
        if len(part) > max_chars:
            if current:
                yield current
                current = ""
            words = part.split()
            for word in words:
                if not current:
                    current = word
                elif len(current) + 1 + len(word) <= max_chars:
                    current += " " + word
                else:
                    yield current
                    current = word
            continue
        if not current:
            current = part
        elif len(current) + 1 + len(part) <= max_chars:
            current += " " + part
        else:
            yield current
            current = part
    if current:
        yield current


def chunk_text(text: str, max_chars: int = 4500) -> List[str]:
    """Split prepared text at sentence boundaries for the TTS character limit."""
    if not text:
        return []
    if max_chars < 250:
        raise ValueError("max_chars must be at least 250")

    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    chunks: List[str] = []
    current = ""
    for sentence in sentences:
        for piece in _split_oversized(sentence, max_chars):
            if not current:
                current = piece
            elif len(current) + 1 + len(piece) <= max_chars:
                current += " " + piece
            else:
                chunks.append(current.strip())
                current = piece
    if current.strip():
        chunks.append(current.strip())
    return chunks


def estimate_duration_seconds(text: str, words_per_minute: int = 155) -> float:
    """Rough duration estimate used to choose the music-bed length."""
    words = len(re.findall(r"\b[\w'’-]+\b", text))
    if not words:
        return 0.0
    return max(0.0, words / max(1, words_per_minute) * 60.0)


__all__ = [
    "chunk_text",
    "estimate_duration_seconds",
    "normalize_symbols",
    "prepare_tts_text",
    "remove_markup",
    "tidy_punctuation",
]
