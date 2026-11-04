"""Small text helpers shared by the pipeline stages."""

from __future__ import annotations

import re

STOPWORDS = frozenset(
    """a about above after again all also am an and any are as at be because been before
    being below between both but by can can't cannot could did do does doing don don't
    done down during each few for from further get got had has have having he her here
    hers him his how i i'd i'll i'm i've if in into is it it's its itself just let like
    me more most my myself need no nor not now of off on once only or other our ours out
    over own please same she should so some such than that that's the their theirs them
    then there these they this those through to too under until up us very want was we
    were what when where which while who whom why will with would you you'll you're your
    yours yourself sorry thanks thank hi hello hey ok okay""".split()
)

_WORD = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
PLACEHOLDER = re.compile(r"\[[A-Z_]+\]")


def normalize(text: str) -> str:
    """Lowercase, drop punctuation, collapse spaces. Used for exact-duplicate checks."""
    return " ".join(_WORD.findall(text.lower()))


def tokens(text: str) -> list[str]:
    return _WORD.findall(PLACEHOLDER.sub(" ", text).lower())


def stem(token: str) -> str:
    """A very light suffix stripper, so refund, refunds and refunded compare equal."""
    if token.isdigit() or len(token) <= 3:
        return token
    for suffix in ("ing", "ed", "es", "s"):
        if token.endswith(suffix) and len(token) - len(suffix) >= 3:
            token = token[: -len(suffix)]
            break
    if token.endswith("e") and len(token) > 3:
        token = token[:-1]
    return token


def stems(text: str) -> set[str]:
    return {stem(t) for t in tokens(text)}


def content_terms(text: str) -> list[str]:
    """Tokens worth considering for a rubric: no stopwords, no one-letter noise."""
    out = []
    for token in tokens(text):
        if token in STOPWORDS:
            continue
        if len(token) == 1 and not token.isdigit():
            continue
        out.append(token)
    return out
