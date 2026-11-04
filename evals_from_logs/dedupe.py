"""Stage 1: group exact and near-duplicate prompts. Stdlib only.

The artifact holds record ids and never text, because this stage runs before the
PII scrub and its output is written to disk.
"""

from __future__ import annotations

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
    for record in records:
        norm = normalize(record.prompt)
        if norm in by_norm:
            group = by_norm[norm]
            group["member_ids"].append(record.id)
            group["exact_ids"].append(record.id)
            continue
        shingles = _shingles(norm)
        best, best_score = None, 0.0
        for group in groups:
            score = jaccard(shingles, group["_shingles"])
            if score > best_score:
                best, best_score = group, score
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
            "_shingles": shingles,
        }
        groups.append(group)
        by_norm[norm] = group
    public = [{k: v for k, v in g.items() if not k.startswith("_")} for g in groups]
    return {
        "stage": "dedupe",
        "params": {"near_threshold": near_threshold, "shingle_chars": SHINGLE},
        "input_records": len(records),
        "groups": public,
        "stats": {
            "groups": len(public),
            "exact_duplicates": sum(len(g["exact_ids"]) for g in public),
            "near_duplicates": sum(len(g["near_ids"]) for g in public),
        },
    }
