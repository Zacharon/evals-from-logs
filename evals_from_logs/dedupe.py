"""Stage 1: group exact and near-duplicate prompts. Stdlib only.

The artifact holds record ids and never text, because this stage runs before the
PII scrub and its output is written to disk.
"""

from __future__ import annotations

from collections import defaultdict

from .logs import LogRecord
from .text import normalize

NEAR_THRESHOLD = 0.72
SHINGLE = 3


def _shingles(text: str) -> frozenset[str]:
    if len(text) < SHINGLE:
        return frozenset({text})
    return frozenset(text[i : i + SHINGLE] for i in range(len(text) - SHINGLE + 1))


def jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b)


def dedupe(records: list[LogRecord], near_threshold: float = NEAR_THRESHOLD) -> dict:
    """Return groups of duplicates. Each group is compared to its first member only,
    so a chain of small edits cannot merge two unrelated prompts."""
    groups: list[dict] = []
    by_norm: dict[str, dict] = {}
    canonical_shingles: list[frozenset[str]] = []
    by_shingle: dict[str, list[int]] = defaultdict(list)
    for record in records:
        norm = normalize(record.prompt)
        if norm in by_norm:
            group = by_norm[norm]
            group["member_ids"].append(record.id)
            group["exact_ids"].append(record.id)
            continue
        shingles = _shingles(norm)
        # Disjoint canonical sets score zero and could never win. Visit the
        # remaining candidates in creation order to preserve tie-breaking.
        candidates = {index for shingle in shingles for index in by_shingle.get(shingle, ())}
        best, best_score = None, 0.0
        for index in sorted(candidates):
            score = jaccard(shingles, canonical_shingles[index])
            if score > best_score:
                best, best_score = groups[index], score
        if best is not None and best_score >= near_threshold:
            best["member_ids"].append(record.id)
            best["near_ids"].append(record.id)
            by_norm[norm] = best
            continue
        group = {
            "canonical_id": record.id,
            "member_ids": [record.id],
            "exact_ids": [],
            "near_ids": [],
        }
        index = len(groups)
        for shingle in shingles:
            by_shingle[shingle].append(index)
        canonical_shingles.append(shingles)
        groups.append(group)
        by_norm[norm] = group
    return {
        "stage": "dedupe",
        "params": {"near_threshold": near_threshold, "shingle_chars": SHINGLE},
        "input_records": len(records),
        "groups": groups,
        "stats": {
            "groups": len(groups),
            "exact_duplicates": sum(len(g["exact_ids"]) for g in groups),
            "near_duplicates": sum(len(g["near_ids"]) for g in groups),
        },
    }
