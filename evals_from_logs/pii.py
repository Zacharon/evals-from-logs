"""Stage 2: scrub strings shaped like personal data or secrets with regular expressions.

This is a pattern filter, not a privacy guarantee. It misses a name with no
introducing phrase and anything phrased in a way the patterns did not expect. The
report measures its recall on planted fake personal data. Recall on secrets is not measured.
"""

from __future__ import annotations

import re

from .logs import LogRecord
from .text import STOPWORDS

# Repeats are bounded, here and below, so a very long word cannot stall the scrub.
# The label beside a secret, such as DB_PASSWORD. NOPASSWD is a sudoers keyword, so it is not one.
_LABEL = (
    r"[\w-]{0,40}(?:api[_-]?key|access[_-]?key|private[_-]?key|auth[_-]?key|token|secret|(?<!no)passw(?:or)?d|passphrase|pwd|credentials?)"
    r"(?:[_-][\w-]{0,40}|\d{1,4}|key|value)?"
)
_QUOTE = r"""(?:\\{0,3}["'`]|\*{1,2})?"""
_BOLD = r"(?:\*{1,2}(?=\s))?"
_HEADER = rf"\s*[:=]{_BOLD}\s*{_QUOTE}"
_SCHEME = r"(?:bearer|basic|token|digest|negotiate|api-?key|key)"
_REAL_VALUE = r"""(?!\\{0,3}["']?(?:[$<\[{(]|\*{1,2}(?:\s|\Z)|(?:true|false|null|none|undefined)\b))"""
# A quoted value runs to its closing quote, past any that are escaped inside it. Without quotes it runs to a space, to
# ; or &, which end it in a command and in an address, or to a comma or quote that ends it: one before a closing
# bracket, another of them or the next name. In a shell a backslash before a closing single quote is part of the value.
_LABELLED_VALUE = (
    _REAL_VALUE + r"""(?:"(?:[^"\\\n]|\\[^\n])+|'(?:[^'\\\n]|\\(?!'(?:[\s;&|)]|\Z))[^\n])+"""
    r"""|(?P<deep>\\{1,3})"(?:[^"\\\n]|(?!(?P=deep)")\\+"?)+|(?P<deeper>\\{1,3})'(?:[^'\\\n]|(?!(?P=deeper)')\\+'?)+"""
    r"""|(?:[^\s"',;&]|(?<=[^\s"',;&])["',](?![\s"',;&)\]}]|[\w.-]{1,40}["']?[=:]|\Z))+)"""
)
# A value on the line below its label, when that line is one unbroken word. What it could be instead: another
# variable, such as DB_HOST=localhost, or a name with an indented block below it. In doubt it is taken for the secret.
_BELOW = r"(?:[ \t]*\r?\n){1,2}[ \t]*(?!(?-i:[A-Z][A-Z0-9]*_[A-Z0-9_]*)=|[\w.-]{1,60}:[ \t]*\r?\n[ \t]+\S)"
_ALONE = r"(?=[ \t]*(?:\r?\n|\Z))"
# One value in a header that holds several, such as sid=abc or realm="staff only".
_PART = (
    r"""(?:\\{0,3}"\\{0,3}"(?=[\s;,]|\Z)|"(?=[^\s",;}\])])(?:[^"\\\n]|\\[^\n])*"|\\{1,3}"(?=[^\s",;}\])])[^"\n]*\""""
    r"""|[^\s"',%s]*)"""
)
_COOKIE = r"""[^\s"',;=]+=""" + _PART % ";"
_PARAMETER = r"[\w-]{1,40}=(?![=\s]|\Z)" + _PART % ""
# Each keeps its first group, such as the name of the variable, and replaces the rest.
SECRETS: list[re.Pattern[str]] = [
    re.compile(r"()-----BEGIN [A-Z ]{0,40}PRIVATE KEY.*?(?:-----END [A-Z ]{0,40}PRIVATE KEY(?: BLOCK)?-----|\Z)", re.S),
    re.compile(r"""\b([a-z][a-z0-9+.-]{0,20}://)[^\s"'<>/@]{1,300}(?=@)""", re.I),
    re.compile(
        r"()\b(?:sk-[\w-]{16,}|[srp]k_(?:live|test)_\w{10,}|gh[pousr]_\w{20,}|github_pat_\w{20,}|glpat-[\w-]{16,}|npm_\w{30,}"
        r"|hf_\w{20,}|xox[abeprs]-[\w-]{10,}|(?:AKIA|ASIA)[0-9A-Z]{16}|AIza[\w-]{30,}|eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,})"
    ),
    # A cookie header can hold several: a=1; b=2.
    re.compile(rf"(\b(?:set-)?cookie{_QUOTE}{_HEADER})(?![$<\[{{(]){_COOKIE}(?:;[ \t]*{_COOKIE})*", re.I),
    # Digest and signed requests list their parts: Digest username="sam", response="abc".
    re.compile(rf"(\bauthorization{_QUOTE}{_HEADER}(?:[\w-]{{1,40}}[ \t]+)?){_PARAMETER}(?:[ \t]*,[ \t]*{_PARAMETER})*", re.I),
    re.compile(rf"(\b(?:authorization|(?:set-)?cookie){_QUOTE}{_HEADER}(?:{_SCHEME}\s+)?)(?![$<\[{{(]|\*{{1,2}}\s|{_SCHEME}\s|[\w-]{{1,40}}[ \t]+\[SECRET\])[^\s\"',;]+", re.I),
    re.compile(rf"((?<![\w-]){_LABEL}{_QUOTE}[ \t]*(?:=>|[:=]){_BOLD}[ \t]*){_LABELLED_VALUE}", re.I),
    re.compile(rf"((?<![\w-]){_LABEL}{_QUOTE}[ \t]*[:=]{_BOLD}{_BELOW}){_REAL_VALUE}\S+{_ALONE}", re.I),
    re.compile(rf"(\s--?{_LABEL}\s+)(?!-){_LABELLED_VALUE}", re.I),
    re.compile(r"(\b(?:password|passphrase|passcode|secret|token|api key) (?:is|was) )(?=\S*\d)[^\s\"',;]+", re.I),
    # Long and mixing upper case, lower case and digits: generated, not typed.
    re.compile(r"()(?<![\w-])(?=[a-zA-Z_-]*\d)(?=[a-z0-9_-]*[A-Z])(?=[A-Z0-9_-]*[a-z])[\w-]{32,}"),
]

# Order matters: card before phone, so a card number is not half-eaten as a phone.
PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("EMAIL", re.compile(r"(?:\b[\w.+-]{1,64}|\[SECRET\])@[\w-]+(?:\.[\w-]+)+\b")),
    ("EMAIL", re.compile(r"\b[a-z0-9_-]{1,64}(?:\s+dot\s+[a-z0-9_-]{1,64}){0,9}\s+at\s+[a-z0-9_-]{1,64}(?:\s+dot\s+[a-z]{2,64})+\b", re.I)),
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
    for secret in SECRETS:  # first, so no other pattern can break one into pieces
        text, n = secret.subn(r"\1[SECRET]", text)
        if n:
            counts["SECRET"] = counts.get("SECRET", 0) + n
    for kind, pattern in PATTERNS:
        text, n = pattern.subn(f"[{kind}]", text)
        if n:
            counts[kind] = counts.get(kind, 0) + n
    return text, counts


# A home folder in any style, also inside escaped JSON, and the folder names made from one.
# Without a drive the first letter must be a capital: /users/42 is a web address, not a home folder.
_HOME = r"(?:\b[A-Za-z]:[\\/]{1,4}(?i:users)|(?<![\w.~])(?:(?:/mnt)?/[a-z]/(?i:users)|[\\/]{1,4}(?:U[s]ers|home)))[\\/]{1,4}"
_HOME_SLUG = r"(?<![\w-])(?:[A-Za-z]-)?-(?:U[s]ers|home)-"
_SHARED_ACCOUNTS = STOPWORDS | {"admin", "administrator", "app", "default", "dev", "node", "public", "root", "runner", "shared", "ubuntu", "user", "users"}


def home_names(folder: object) -> set[str]:
    """The account name in a home folder path. It is usually a person's name."""
    found = re.match(rf"{_HOME}([^\\/]{{1,64}})", folder) if isinstance(folder, str) else None
    return {found[1]} if found else set()


def hide_home(text: str, names: set[str]) -> tuple[str, dict[str, int]]:
    """Shorten home folders to ~, and replace the given account names wherever else they appear."""
    known = "|".join(re.escape(name) for name in sorted(names)) or "(?!)"  # (?!) matches nothing
    text, homes = re.subn(rf"{_HOME}(?:(?i:{known})(?![\w-])|[^\\/\s:*?\"'<>|,;&)\]}}]{{1,64}})", "~", text)
    text, slugs = re.subn(rf"{_HOME_SLUG}(?:(?i:{known})(?![A-Za-z0-9])|[A-Za-z0-9]{{1,64}})", "~", text)
    counts = {"HOME": homes + slugs}
    for name in sorted(names):
        if len(name) >= 3 and name.lower() not in _SHARED_ACCOUNTS:
            text, n = re.subn(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", "[NAME]", text, flags=re.I)
            counts["NAME"] = counts.get("NAME", 0) + n
    return text, {kind: n for kind, n in counts.items() if n}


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
