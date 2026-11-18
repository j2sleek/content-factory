"""Deterministic quality checks for generated voiceover scripts.

Opencode writes the copy; this module only rejects output that is clearly
templated, too short, or missing the founder and investor names the research
stage already verified. It never rewrites the script: a failure is sent back to
opencode as corrective feedback, and an unfixable script is dropped instead of
being voiced.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict, List, Sequence

MIN_WORDS = 170
MAX_WORDS = 280

# Phrases that make a script interchangeable with any other funding story.
BANNED_PATTERNS = (
    (r"this funding round highlights", "templated closing about the round"),
    (r"continued investor confidence", "generic investor-confidence claim"),
    (r"potential for growth", "generic growth claim"),
    (r"the funding will support the company", "generic use-of-funds sentence"),
    (r"scale its platform, expand its operations", "stacked generic growth list"),
    (r"reach more customers across", "generic market-expansion claim"),
    (r"positions? the company for growth", "generic positioning claim"),
    (r"poised for (?:growth|expansion)", "generic positioning claim"),
    (r"well[- ]positioned", "generic positioning claim"),
    (r"signals? (?:strong )?investor confidence", "generic investor-confidence claim"),
    (r"underscores? (?:the )?(?:strong )?investor confidence", "generic investor-confidence claim"),
    (r"reflects? growing demand", "generic demand claim"),
    (r"game[- ]changer", "hype language"),
    (r"\band others\b", "vague investor reference"),
    (r"\bseveral investors\b", "vague investor reference"),
    (r"\ba group of (?:investors|backers)\b", "vague investor reference"),
    (r"\bleverag(?:e|es|ing) (?:technology|its platform)\b", "filler phrase"),
    (r"revolutioni[sz]", "hype language"),
    (r"not (?:disclosed|specified) in the available information", "meta sentence about missing facts"),
    (r"in the available information", "meta sentence about missing facts"),
    (r"details about .{0,60}(?:were|was) not (?:disclosed|specified)", "meta sentence about missing facts"),
    (r"enters this next phase", "templated closer"),
    (r"now moves forward", "templated closer"),
    (r"the company (?:aims|plans|seeks) to", "filler sentence opener"),
    (r"\?\?\?", "unresolved placeholder"),
    (r"\[[^\]]{1,40}\]", "unresolved placeholder"),
)

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return ", ".join(str(item) for item in value if str(item).strip())
    return str(value)


_STOPWORDS = {
    "others",
    "other",
    "undisclosed",
    "unknown",
    "several",
    "various",
    "et al",
    "angels",
    "investors",
    "backers",
}


def split_names(value: Any) -> List[str]:
    """Split a founder or investor field into individual names."""
    text = _as_text(value).strip()
    if not text:
        return []
    parts = re.split(r",|;|\band\b|&", text)
    names = []
    for part in parts:
        name = part.strip(" .")
        if not name or len(name) < 3 or name.lower() in _STOPWORDS:
            continue
        names.append(name)
    return names


def _significant_token(name: str) -> str:
    """Return the most distinctive word of a name for a presence check."""
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z'’-]+", name) if len(w) > 2]
    if not words:
        return name.strip()
    return max(words, key=len)


def _surname(name: str) -> str:
    words = re.findall(r"[A-Za-z][A-Za-z'’-]+", name)
    return words[-1] if words else name.strip()


def _contains(text: str, needle: str) -> bool:
    if not needle:
        return True
    return needle.lower() in text.lower()


def sentence_openings(text: str) -> List[str]:
    sentences = [s.strip() for s in _SENTENCE_SPLIT.split(text) if s.strip()]
    return [" ".join(s.split()[:2]).strip('",').lower() for s in sentences]


def validate_script(entry: Dict[str, Any], deal: Dict[str, Any]) -> List[str]:
    """Return the problems with one generated script. Empty list means valid."""
    issues: List[str] = []
    text = str(entry.get("voiceover_script") or "").strip()
    if not text:
        return ["voiceover_script is empty"]

    words = text.split()
    if len(words) < MIN_WORDS:
        issues.append(
            f"script is {len(words)} words; write {MIN_WORDS}-{MAX_WORDS} words with more facts"
        )
    elif len(words) > MAX_WORDS:
        issues.append(f"script is {len(words)} words; trim to at most {MAX_WORDS}")

    for pattern, label in BANNED_PATTERNS:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            issues.append(f"banned phrasing ({label}): \"{match.group(0)}\"")

    company = _as_text(deal.get("Startup Name")).strip()
    if company and not _contains(text, _significant_token(company)):
        issues.append(f"company name is missing: {company}")

    founders = split_names(deal.get("Founders"))[:3]
    missing_founders = [name for name in founders if not _contains(text, _surname(name))]
    if missing_founders:
        issues.append(
            "founders from the research are not named: " + ", ".join(missing_founders)
        )

    lead = _as_text(deal.get("Lead Investor")).strip()
    if lead and not _contains(text, _significant_token(lead)):
        issues.append(f"lead investor is not named: {lead}")

    # A 200-word script cannot list every follower cheque, so require the lead
    # plus the first two named participants.
    investors = split_names(deal.get("Investors"))[:3]
    missing_investors = [
        name
        for name in investors
        if name.lower() != lead.lower() and not _contains(text, _significant_token(name))
    ]
    if missing_investors:
        issues.append(
            "participating investors from the research are not named: "
            + ", ".join(missing_investors)
        )

    openings = sentence_openings(text)
    repeated = [opening for opening, count in Counter(openings).items() if count > 2]
    if repeated:
        issues.append(
            "too many sentences start the same way: "
            + ", ".join(f"'{opening}'" for opening in repeated)
        )
    for first, second in zip(openings, openings[1:]):
        if first == second:
            issues.append(f"two consecutive sentences start with '{first}'")
            break

    missing_fact_sentences = re.findall(
        r"[^.]*\b(?:not disclosed|not specified|did not disclose|undisclosed)\b[^.]*\.",
        text,
        flags=re.IGNORECASE,
    )
    if len(missing_fact_sentences) > 1:
        issues.append(
            "more than one sentence is about missing information; drop them and "
            "use the space for verified facts"
        )

    return issues


def format_feedback(failures: Sequence[tuple[str, Sequence[str]]]) -> str:
    """Build the corrective message sent back to opencode."""
    lines = [
        "The scripts below failed automated quality checks. Rewrite only these entries.",
        "Add verified company-specific facts and remove the quoted phrasing.",
    ]
    for entry_id, issues in failures:
        lines.append(f"- {entry_id}:")
        lines.extend(f"  - {issue}" for issue in issues)
    return "\n".join(lines)
