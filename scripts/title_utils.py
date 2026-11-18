#!/usr/bin/env python3
"""
Deterministic SEO title and description helpers.

These helpers are used by the deterministic fallback generators and as a safety
net when the AI output omits or violates the title rules. They never invent
funding facts: every value comes from a normalized deal field.
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, Iterable, List, Optional

try:
    import yaml
except ImportError:  # pragma: no cover - pyyaml is in requirements.txt
    yaml = None

CONFIG_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "config",
    "channel.yaml",
)

DEFAULT_CHANNEL: Dict[str, Any] = {
    "name": "The Africa Startup Ledger",
    "preferred_handle": "@AfricaStartupLedger",
    "tagline": "90-second funding news from across Africa.",
    "description": (
        "The Africa Startup Ledger tracks African startup funding rounds, the "
        "founders building high-growth companies, and the investors backing them."
    ),
    "keywords": [
        "African startups",
        "startup funding Africa",
        "Africa tech news",
        "venture capital Africa",
    ],
    "hashtags": [
        "#AfricanStartups",
        "#StartupFunding",
        "#AfricaTech",
        "#VentureCapital",
    ],
    "brand": {
        "short_name": "ASL",
        "colors": {
            "ink": "#071A2B",
            "gold": "#E8B44A",
            "ivory": "#F6EEDC",
            "teal": "#1C9C8F",
        },
        "assets": {
            "logo_mark_svg": "assets/brand/logo-mark.svg",
            "logo_mark_transparent_svg": "assets/brand/logo-mark-transparent.svg",
            "logo_mark_mono_ink_svg": "assets/brand/logo-mark-mono-ink.svg",
            "logo_mark_mono_ivory_svg": "assets/brand/logo-mark-mono-ivory.svg",
            "logo_horizontal_svg": "assets/brand/logo-horizontal.svg",
            "logo_stacked_svg": "assets/brand/logo-stacked.svg",
            "logo_mark_png": "assets/brand/logo-mark-1024.png",
            "logo_horizontal_png": "assets/brand/logo-horizontal-4096.png",
            "logo_stacked_png": "assets/brand/logo-stacked-2048.png",
            "end_card_1080p": "assets/brand/end-card-1920x1080.png",
            "end_card_4k": "assets/brand/end-card-3840x2160.png",
        },
        "music_theme": "assets/audio/ledger-theme-miromax-loop.mp3",
    },
    "title": {
        "target_min_chars": 55,
        "target_max_chars": 70,
        "hard_max_chars": 80,
    },
}

TITLE_FORMULAS = (
    "well_known_company",
    "emerging_company",
    "notable_investor",
    "analysis",
    "roundup",
)

_FORMULA_ALIASES = {
    "known_company": "well_known_company",
    "well_known": "well_known_company",
    "wellknown": "well_known_company",
    "known": "well_known_company",
    "emerging": "emerging_company",
    "unknown_company": "emerging_company",
    "investor": "notable_investor",
    "notable_lead_investor": "notable_investor",
    "analysis_piece": "analysis",
}

_BANNED_TITLE_PATTERNS = (
    r"you\s+won'?t\s+believe",
    r"\bshocking\b",
    r"\binsane\b",
    r"\bgame[\s-]?changer\b",
    r"\bmust[\s-]?see\b",
    r"here'?s\s+why",
    r"\bclick\b",
    r"\bviral\b",
)

_CURRENCY_SYMBOLS = {
    "NGN": "\u20a6",
    "KES": "KSh ",
    "GHS": "GH\u20b5",
    "ZAR": "R",
    "EGP": "E\u00a3",
    "MAD": "MAD ",
    "TND": "TND ",
    "RWF": "RWF ",
    "UGX": "UGX ",
    "TZS": "TZS ",
    "XOF": "CFA ",
    "XAF": "FCFA ",
}


def load_channel_metadata(path: Optional[str] = None) -> Dict[str, Any]:
    """Load channel metadata from config/channel.yaml with safe defaults."""
    config_path = path or CONFIG_PATH
    data: Dict[str, Any] = {}
    if yaml and os.path.exists(config_path):
        with open(config_path, encoding="utf-8") as fh:
            loaded = yaml.safe_load(fh) or {}
        if isinstance(loaded, dict):
            data = loaded.get("channel") or {}

    channel = dict(DEFAULT_CHANNEL)
    channel.update(data)
    title_defaults = dict(DEFAULT_CHANNEL["title"])
    title_defaults.update(channel.get("title") or {})
    channel["title"] = title_defaults

    # Merge nested brand maps so adding one color or asset does not erase the
    # rest of the defaults.
    brand_defaults = dict(DEFAULT_CHANNEL["brand"])
    configured_brand = channel.get("brand") or {}
    if isinstance(configured_brand, dict):
        brand_defaults.update(configured_brand)
        for key in ("colors", "assets"):
            merged = dict(DEFAULT_CHANNEL["brand"].get(key) or {})
            merged.update(configured_brand.get(key) or {})
            brand_defaults[key] = merged
    channel["brand"] = brand_defaults

    channel.setdefault("hashtags", [])
    channel.setdefault("keywords", [])
    return channel


def _val(deal: Dict[str, Any], *keys: str, default: Any = "") -> Any:
    for key in keys:
        if key in deal:
            value = deal.get(key)
            if value is not None and str(value).strip() != "":
                return value
    return default


def _text(value: Any) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def _as_list(value: Any) -> List[str]:
    if isinstance(value, (list, tuple, set)):
        return [_text(item) for item in value if _text(item)]
    text = _text(value)
    if not text:
        return []
    return [part.strip() for part in re.split(r"[,;|]", text) if part.strip()]


def _parse_number(value: Any) -> Optional[float]:
    if isinstance(value, (int, float)):
        return float(value)
    text = _text(value).replace(",", "").replace("$", "")
    # Tolerate source strings such as "USD 12M", "US$ 1.5B", or "KSh 500M".
    text = re.sub(r"^[^0-9.]+", "", text)
    if not text:
        return None
    match = re.match(r"^([0-9]+(?:\.[0-9]+)?)\s*([A-Za-z]+)?$", text)
    if not match:
        return None
    number = float(match.group(1))
    suffix = (match.group(2) or "").lower()
    multipliers = {
        "k": 1e3,
        "thousand": 1e3,
        "m": 1e6,
        "mn": 1e6,
        "million": 1e6,
        "b": 1e9,
        "bn": 1e9,
        "billion": 1e9,
    }
    return number * multipliers.get(suffix, 1)


def _trim_number(value: float) -> str:
    if abs(value - round(value)) < 0.05:
        return str(int(round(value)))
    return f"{value:.1f}".rstrip("0").rstrip(".")


def _is_usd(currency: Any) -> bool:
    code = _text(currency).upper()
    return code in ("", "USD", "US$", "$", "DOLLAR", "DOLLARS", "US DOLLAR", "US DOLLARS")


def _currency_prefix(currency: Any) -> str:
    code = _text(currency).upper()
    if _is_usd(code):
        return "$"
    return _CURRENCY_SYMBOLS.get(code, f"{code} " if code else "$")


def _amount_numbers(deal: Dict[str, Any]) -> tuple:
    """Return (number, prefix). Prefer a verified USD equivalent when present."""
    amount_usd = _val(deal, "Amount USD", "amount_usd")
    usd_number = _parse_number(amount_usd)
    if usd_number and usd_number > 0:
        return usd_number, "$"

    amount = _val(deal, "Amount", "amount")
    number = _parse_number(amount)
    if number is None or number <= 0:
        return None, "$"
    return number, _currency_prefix(_val(deal, "Currency", "currency"))


def format_amount_short(amount: Any = None, currency: Any = "USD", amount_usd: Any = None) -> str:
    """Format a funding amount for a title, e.g. ``$12M`` or ``KSh 500M``."""
    deal = {"Amount": amount, "Currency": currency, "Amount USD": amount_usd}
    number, prefix = _amount_numbers(deal)
    if number is None:
        return ""
    if number >= 1e9:
        return f"{prefix}{_trim_number(number / 1e9)}B"
    if number >= 1e6:
        return f"{prefix}{_trim_number(number / 1e6)}M"
    if number >= 1e3:
        return f"{prefix}{_trim_number(number / 1e3)}K"
    return f"{prefix}{int(number):,}"


def format_amount_long(amount: Any = None, currency: Any = "USD", amount_usd: Any = None) -> str:
    """Format a funding amount for a description, e.g. ``$12 million``."""
    deal = {"Amount": amount, "Currency": currency, "Amount USD": amount_usd}
    number, prefix = _amount_numbers(deal)
    if number is None:
        return ""
    if number >= 1e9:
        return f"{prefix}{_trim_number(number / 1e9)} billion"
    if number >= 1e6:
        return f"{prefix}{_trim_number(number / 1e6)} million"
    if number >= 1e3:
        return f"{prefix}{int(number):,}"
    return f"{prefix}{int(number):,}"


def _company_name(deal: Dict[str, Any]) -> str:
    return _text(
        _val(
            deal,
            "Startup Name",
            "canonical_company_name",
            "startup_name",
            "Company",
            "company",
        )
    )


def _round_label(deal: Dict[str, Any]) -> str:
    label = _text(_val(deal, "Round", "round"))
    if not label:
        return ""
    if label.lower() in ("funding", "undisclosed", "n/a", "none", "-"):
        return ""
    label = re.sub(r"\s+round$", "", label, flags=re.I).strip()
    return label


def _country(deal: Dict[str, Any]) -> str:
    countries = _as_list(_val(deal, "Countries", "countries_of_operation", "countries"))
    if not countries:
        return ""
    country = re.split(r"[/()]", countries[0])[0].strip().rstrip(".")
    return country


def _sector(deal: Dict[str, Any]) -> str:
    sector = _text(_val(deal, "Sector", "sector"))
    if not sector:
        return ""
    sector = re.split(r"[,/()]", sector)[0].strip().rstrip(".")
    if len(sector) > 24:
        sector = " ".join(sector.split()[:2])
    return sector


def _investors(deal: Dict[str, Any]) -> List[str]:
    return _as_list(_val(deal, "Investors", "investors"))


def _lead_investor(deal: Dict[str, Any]) -> str:
    lead = _text(_val(deal, "Lead Investor", "lead_investor"))
    if lead:
        return lead
    investors = _investors(deal)
    return investors[0] if investors else ""


_OUTCOME_STOPWORDS = {
    "across",
    "and",
    "as",
    "at",
    "by",
    "for",
    "from",
    "in",
    "into",
    "on",
    "through",
    "to",
    "while",
    "with",
}


def _outcome(deal: Dict[str, Any]) -> str:
    outcome = _text(
        _val(deal, "Use Of Funds", "use_of_funds", "Funding Purpose", "funding_purpose")
    )
    if not outcome:
        return ""
    outcome = re.sub(
        r"^(the\s+)?(funding|round|capital|investment)\s+(will|is|was)\s+(be\s+)?(used\s+)?(to\s+)?",
        "",
        outcome,
        flags=re.I,
    )
    outcome = re.sub(r"^to\s+", "", outcome, flags=re.I).rstrip(".")
    words = outcome.split()
    # Keep the phrase short and complete: cut before a later preposition rather
    # than chopping a purpose clause mid-thought.
    if len(words) > 6:
        for index, word in enumerate(words):
            if index >= 2 and word.lower().strip(".,;:") in _OUTCOME_STOPWORDS:
                words = words[:index]
                break
    if len(words) > 6:
        return ""
    return " ".join(words).strip(" ,")


def _normalize_formula(value: Any) -> str:
    formula = re.sub(r"[\s-]+", "_", _text(value).lower())
    formula = _FORMULA_ALIASES.get(formula, formula)
    return formula if formula in TITLE_FORMULAS else ""


def choose_title_formula(deal: Dict[str, Any]) -> str:
    """Choose the title formula from research, then from available facts."""
    recommended = _normalize_formula(
        _val(deal, "Recommended Title Formula", "recommended_title_formula")
    )
    if recommended and recommended != "roundup":
        # Trust the research only when the formula's required facts exist.
        if recommended == "notable_investor" and not (
            _lead_investor(deal) and format_amount_short(
                _val(deal, "Amount", "amount"),
                _val(deal, "Currency", "currency") or "USD",
                _val(deal, "Amount USD", "amount_usd"),
            )
        ):
            recommended = ""
        elif recommended == "emerging_company" and not (_country(deal) and _sector(deal)):
            recommended = ""
        elif recommended == "analysis" and not _sector(deal):
            recommended = ""
        elif recommended == "well_known_company" and not _company_name(deal):
            recommended = ""
        if recommended:
            return recommended

    awareness = re.sub(
        r"[\s-]+", "_", _text(_val(deal, "Company Awareness", "company_awareness")).lower()
    )
    notability = re.sub(
        r"[\s-]+",
        "_",
        _text(_val(deal, "Lead Investor Notability", "lead_investor_notability")).lower(),
    )

    if awareness in ("well_known", "wellknown", "known"):
        return "well_known_company"
    if notability in ("notable", "well_known", "wellknown", "tier_1") and _lead_investor(deal):
        return "notable_investor"
    if _country(deal) and _sector(deal):
        return "emerging_company"
    return "well_known_company"


def _clean_title(title: Any) -> str:
    text = re.sub(r"\s+", " ", _text(title))
    text = re.sub(r"\s+([,.;:])", r"\1", text)
    text = re.sub(r"\s+", " ", text).strip(" .,;:-")
    if text and text[0].islower():
        text = text[0].upper() + text[1:]
    return text


def _sentence(*parts: Any) -> str:
    return re.sub(r"\s+", " ", " ".join(_text(part) for part in parts if _text(part))).strip()


def _candidate_titles(deal: Dict[str, Any], formula: str) -> List[str]:
    name = _company_name(deal)
    if not name:
        return []

    amount = format_amount_short(
        _val(deal, "Amount", "amount"),
        _val(deal, "Currency", "currency") or "USD",
        _val(deal, "Amount USD", "amount_usd"),
    )
    round_label = _round_label(deal)
    country = _country(deal)
    sector = _sector(deal)
    investor = _lead_investor(deal)
    outcome = _outcome(deal)

    round_part = f" {round_label}" if round_label else ""
    outcome_part = f" to {outcome}" if outcome else ""
    amount_part = amount or ""

    candidates: List[str] = []
    if not amount_part:
        if country and sector:
            candidates.append(_sentence(country, sector, "Startup", name, "Raises Funding"))
        candidates.append(_sentence(name, round_label, "Funding Round"))
        candidates.append(_sentence(name, "Raises Funding"))
        return [_clean_title(item) for item in candidates if _clean_title(item)]

    if formula == "notable_investor" and investor:
        candidates.extend(
            [
                _sentence(
                    investor,
                    "Leads",
                    amount_part + round_part,
                    "in",
                    name + outcome_part,
                ),
                _sentence(investor, "Leads", amount_part + round_part, "in", name),
                _sentence(investor, "Backs", name, "in", amount_part + round_part),
                _sentence(name, "Raises", amount_part + round_part),
            ]
        )
    elif formula == "analysis" and sector:
        if country:
            candidates.append(
                _sentence(
                    f"What {name}'s {amount_part}{round_part} Means for",
                    sector,
                    "in",
                    country,
                )
            )
        candidates.extend(
            [
                _sentence(f"What {name}'s {amount_part}{round_part} Means for", sector),
                _sentence(f"{name}'s {amount_part}{round_part}: What It Means for", sector),
            ]
        )
    elif formula == "emerging_company" and country and sector:
        candidates.extend(
            [
                _sentence(
                    country,
                    sector,
                    "Startup",
                    name,
                    "Raises",
                    amount_part + round_part + outcome_part,
                ),
                _sentence(country, sector, "Startup", name, "Raises", amount_part + round_part),
                _sentence(country, sector, "Startup", name, "Raises", amount_part),
                _sentence(name, "Raises", amount_part + round_part),
            ]
        )
    else:
        candidates.extend(
            [
                _sentence(name, "Raises", amount_part + round_part + outcome_part),
                _sentence(name, "Raises", amount_part + round_part),
                _sentence(name, "Raises", amount_part),
            ]
        )

    cleaned: List[str] = []
    for candidate in candidates:
        title = _clean_title(candidate)
        if title and title.lower() not in {item.lower() for item in cleaned}:
            cleaned.append(title)
    return cleaned


def build_seo_title(
    deal: Dict[str, Any],
    channel: Optional[Dict[str, Any]] = None,
    avoid: Optional[Iterable[str]] = None,
) -> str:
    """Build a factual SEO title using the researched formula.

    ``avoid`` lets callers prevent duplicate titles already present in the sheet.
    """
    channel = channel or load_channel_metadata()
    title_cfg = channel.get("title") or {}
    target_max = int(title_cfg.get("target_max_chars", 70))
    hard_max = int(title_cfg.get("hard_max_chars", 80))
    avoid_set = {_text(item).lower() for item in (avoid or []) if _text(item)}

    formula = choose_title_formula(deal)
    candidates = _candidate_titles(deal, formula)

    for candidate in candidates:
        if len(candidate) <= target_max and candidate.lower() not in avoid_set:
            return candidate

    for candidate in candidates:
        if len(candidate) <= hard_max and candidate.lower() not in avoid_set:
            return candidate

    if candidates:
        fallback = candidates[0]
        if len(fallback) > hard_max:
            fallback = fallback[:hard_max].rsplit(" ", 1)[0].rstrip(" ,.;:-")
        return fallback
    return ""


def build_youtube_description(
    deal: Dict[str, Any], channel: Optional[Dict[str, Any]] = None
) -> str:
    """Build a factual description from normalized fields only."""
    channel = channel or load_channel_metadata()
    name = _company_name(deal)
    if not name:
        return ""

    amount = format_amount_long(
        _val(deal, "Amount", "amount"),
        _val(deal, "Currency", "currency") or "USD",
        _val(deal, "Amount USD", "amount_usd"),
    )
    round_label = _round_label(deal)
    country = _country(deal)
    sector = _sector(deal)
    investor = _lead_investor(deal)
    investors = _investors(deal)
    description = _text(_val(deal, "Description", "description"))
    outcome = _outcome(deal)
    source_url = _text(_val(deal, "URL", "url", "Source URL", "source_url"))

    sentences: List[str] = []
    if amount:
        if round_label:
            sentences.append(f"{name} has raised {amount} in its {round_label} funding round.")
        else:
            sentences.append(f"{name} has raised {amount} in new funding.")
    else:
        sentences.append(f"{name} has announced a new funding round.")

    if description:
        if description.lower().startswith(name.lower()):
            sentences.append(description.rstrip(".") + ".")
        else:
            sentences.append(f"{name} {description.rstrip('.')}.")

    if investor:
        others = [item for item in investors if item.lower() != investor.lower()]
        if others:
            sentences.append(
                f"The round was led by {investor}, with participation from "
                f"{', '.join(others[:2])}."
            )
        else:
            sentences.append(f"The round was led by {investor}.")
    elif investors:
        sentences.append(f"Investors included {', '.join(investors[:3])}.")

    if country or sector:
        sentences.append(
            f"The company operates in {country or 'Africa'}"
            f"{(' in the ' + sector + ' sector') if sector else ''}."
        )

    if outcome:
        sentences.append(f"The funding will support efforts to {outcome}.")

    if source_url:
        sentences.append(f"Source: {source_url}")

    tagline = _text(channel.get("tagline"))
    if tagline:
        sentences.append(tagline)

    text = " ".join(sentence for sentence in sentences if sentence).strip()
    if len(text) > 4500:
        text = text[:4500].rsplit(" ", 1)[0] + "..."

    hashtags = " ".join(_as_list(channel.get("hashtags")))
    if hashtags:
        text = f"{text}\n\n{hashtags}"
    return text


def build_roundup_title(
    deals: List[Dict[str, Any]], channel: Optional[Dict[str, Any]] = None
) -> str:
    """Build the weekly roundup title, e.g. ``...: $12M Across 4 Deals``."""
    channel = channel or load_channel_metadata()
    count = len(deals)
    total = 0.0
    missing_usd = 0
    for deal in deals:
        usd = _parse_number(_val(deal, "Amount USD", "amount_usd"))
        if usd:
            total += usd
            continue
        if _is_usd(_val(deal, "Currency", "currency")):
            number = _parse_number(_val(deal, "Amount", "amount"))
            if number:
                total += number
                continue
        missing_usd += 1

    # Do not add different currencies together: only show a total when every
    # deal has a verified USD value.
    if total > 0 and missing_usd == 0:
        title = (
            f"This Week in African Startup Funding: "
            f"{format_amount_short(total)} Across {count} Deals"
        )
    else:
        title = f"This Week in African Startup Funding: {count} Deals to Know"

    max_len = int((channel.get("title") or {}).get("target_max_chars", 70))
    if len(title) > max_len:
        title = f"This Week in African Startup Funding: {count} Deals"
    return _clean_title(title)


def build_roundup_description(
    deals: List[Dict[str, Any]], channel: Optional[Dict[str, Any]] = None
) -> str:
    channel = channel or load_channel_metadata()
    count = len(deals)
    names = [name for name in (_company_name(deal) for deal in deals) if name]
    summary = (
        f"This week's African startup funding roundup covers {count} "
        f"deal{'s' if count != 1 else ''}."
    )
    if names:
        summary += f" Companies include {', '.join(names[:5])}."
    tagline = _text(channel.get("tagline"))
    if tagline:
        summary += f" {tagline}"
    hashtags = " ".join(_as_list(channel.get("hashtags")))
    return f"{summary}\n\n{hashtags}" if hashtags else summary


def validate_title(
    title: str, channel: Optional[Dict[str, Any]] = None
) -> List[str]:
    """Return a list of SEO problems. An empty list means the title is clean."""
    channel = channel or load_channel_metadata()
    title_cfg = channel.get("title") or {}
    target_max = int(title_cfg.get("target_max_chars", 70))
    hard_max = int(title_cfg.get("hard_max_chars", 80))
    text = _clean_title(title)
    issues: List[str] = []

    if not text:
        return ["empty"]
    if len(text) > hard_max:
        issues.append(f"too_long:{len(text)}>{hard_max}")
    elif len(text) > target_max:
        issues.append(f"over_target:{len(text)}>{target_max}")
    if len(text) < 30:
        issues.append(f"too_short:{len(text)}")
    if "#" in text:
        issues.append("hashtag_in_title")
    if re.search(r"[!?]", text):
        issues.append("punctuation_bait")
    if text.isupper():
        issues.append("all_caps")
    for pattern in _BANNED_TITLE_PATTERNS:
        if re.search(pattern, text, re.I):
            issues.append("clickbait")
            break
    return issues


def title_formula_label(formula: str) -> str:
    """Human-readable label for the sheet's Title Formula column."""
    labels = {
        "well_known_company": "Well-known company",
        "emerging_company": "Emerging company",
        "notable_investor": "Notable investor",
        "analysis": "Analysis",
        "roundup": "Roundup",
    }
    return labels.get(_normalize_formula(formula), _text(formula))


if __name__ == "__main__":
    import json

    sample = {
        "Startup Name": "KoboPay",
        "Amount": "12000000",
        "Currency": "USD",
        "Round": "Series A",
        "Countries": "Nigeria",
        "Sector": "Fintech",
        "Lead Investor": "Partech",
        "Lead Investor Notability": "notable",
        "Use Of Funds": "expand across West Africa",
    }
    channel = load_channel_metadata()
    title = build_seo_title(sample, channel)
    print(json.dumps(
        {
            "channel": channel["name"],
            "formula": choose_title_formula(sample),
            "title": title,
            "title_length": len(title),
            "issues": validate_title(title, channel),
            "description": build_youtube_description(sample, channel),
        },
        indent=2,
        ensure_ascii=False,
    ))
