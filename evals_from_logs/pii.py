"""Stage 2: scrub PII-shaped strings with regular expressions.

This is a pattern filter, not a privacy guarantee. It misses a name with no
introducing phrase and anything phrased in a way the patterns did not expect. The
report measures its recall on planted fake strings.
"""

from __future__ import annotations

import re

from .logs import LogRecord

# Order matters: card before phone, so a card number is not half-eaten as a phone.
PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")),
    ("EMAIL", re.compile(r"\b[a-z0-9_-]+(?:\s+dot\s+[a-z0-9_-]+)*\s+at\s+[a-z0-9_-]+(?:\s+dot\s+[a-z]{2,})+\b", re.I)),
    ("CARD", re.compile(r"\b(?:\d[ -]?){13,19}\b")),
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("PHONE", re.compile(r"(?:\+?\d{1,2}[ .-]?)?(?:\(\d{3}\)[ .-]?|\b\d{3}[ .-])\d{3}[ .-]\d{4}\b")),
    ("PHONE", re.compile(r"(?:\(\d{3}\)[ .-]?)?\b\d{3}[ .-]\d{4}\b")),
    ("PHONE", re.compile(r"\b\d{10,12}\b")),
    ("ADDRESS", re.compile(r"\b\d{1,5}\s+[A-Z][a-z]+\s+(?:Street|St|Road|Rd|Avenue|Ave|Lane|Ln|Drive|Dr|Court|Ct|Way)\b")),
    ("NAME", re.compile(r"(?<=\b[Mm]y name is )[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?")),
]


def scrub_text(text: str) -> tuple[str, dict[str, int]]:
    """Return (scrubbed text, redaction count per kind)."""
    counts: dict[str, int] = {}
    for kind, pattern in PATTERNS:
        text, n = pattern.subn(f"[{kind}]", text)
        if n:
            counts[kind] = counts.get(kind, 0) + n
    return text, counts


def find_pii(text: str) -> dict[str, int]:
    """Count PII-shaped strings without changing the text. Used for privacy checks."""
    return scrub_text(text)[1]


def scrub(records: list[LogRecord]) -> dict:
    """Return the scrubbed records. Downstream stages read only this."""
    out = []
    totals: dict[str, int] = {}
    touched = 0
    for record in records:
        prompt, c1 = scrub_text(record.prompt)
        response, c2 = scrub_text(record.response)
        if c1 or c2:
            touched += 1
        for counts in (c1, c2):
            for kind, n in counts.items():
                totals[kind] = totals.get(kind, 0) + n
        out.append({"id": record.id, "source": record.source, "prompt": prompt, "response": response})
    return {
        "stage": "pii_scrub",
        "note": "Pattern filter. Not a privacy guarantee. Review before sharing.",
        "records": out,
        "stats": {"records_changed": touched, "redactions_by_kind": dict(sorted(totals.items()))},
    }
