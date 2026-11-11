"""Fetch a small reproducible human-written sample from pinned OpenAssistant data.

Run from the repository root with python -m scripts.fetch_public. Selection uses
seeded SHA256 ordering, not export order or answer ratings. No API key is used.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import urllib.request
from collections import defaultdict
from pathlib import Path

REVISION = "fdf72ae0827c1cda404aff25b6603abec9e3399b"
BASE_URL = f"https://huggingface.co/datasets/OpenAssistant/oasst1/resolve/{REVISION}/"
EXPORT = "2023-04-12_oasst_ready.messages.jsonl.gz"
SEED = 20261111
SAMPLE_SIZE = 300
WINDOWS_PATH = re.compile(r"\b[A-Za-z]:\\[^\s'\"`]+")
SELECTION = (
    "English, non-synthetic, non-deleted prompter roots with a nonempty English, "
    "non-synthetic, non-deleted direct assistant reply. Order roots by "
    "SHA256(seed:root:message_id), collapse identical casefolded whitespace-normalized "
    "prompt text in that order, and take the lowest 300 hashes. Select one direct "
    "reply per root by lowest SHA256(seed:reply:message_id). Sort selected records "
    "by root hash. No answer-rank or content-quality filter; one reply prevents "
    "alternative answers inflating traffic. Human crowdsourced text, not production logs."
)


def download(name: str) -> bytes:
    """Read only files at the pinned revision, with a bounded network timeout."""
    with urllib.request.urlopen(BASE_URL + name, timeout=120) as response:
        return response.read()


def seeded_key(message_id: str, kind: str, seed: int) -> str:
    """Use a stable order across Python versions and input permutations."""
    return hashlib.sha256(f"{seed}:{kind}:{message_id}".encode("utf-8")).hexdigest()


def is_human_english(row: dict) -> bool:
    return (
        row.get("lang") == "en"
        and not row.get("synthetic")
        and not row.get("deleted")
        and isinstance(row.get("text"), str)
        and bool(row["text"].strip())
    )


def redact_public_paths(sample: list[dict]) -> int:
    """Replace upstream absolute Windows paths without changing sample membership."""
    count = 0
    for row in sample:
        for field in ("prompt", "response"):
            row[field], redacted = WINDOWS_PATH.subn("[PUBLIC_WINDOWS_PATH]", row[field])
            count += redacted
    return count


def select_sample(rows: list[dict], count: int = SAMPLE_SIZE, seed: int = SEED) -> tuple[list[dict], dict]:
    """Choose distinct root texts, retaining exactly one direct human reply each."""
    roots = {
        row["message_id"]: row for row in rows
        if row.get("role") == "prompter" and row.get("parent_id") is None and is_human_english(row)
    }
    replies = defaultdict(list)
    for row in rows:
        if row.get("role") == "assistant" and row.get("parent_id") in roots and is_human_english(row):
            replies[row["parent_id"]].append(row)
    eligible = sorted(replies, key=lambda mid: (seeded_key(mid, "root", seed), mid))
    distinct = []
    seen = set()
    for mid in eligible:
        text_key = " ".join(roots[mid]["text"].casefold().split())
        if text_key not in seen:
            seen.add(text_key)
            distinct.append(mid)
    if count <= 0 or len(distinct) < count:
        raise ValueError(f"need {count} distinct roots; found {len(distinct)}")
    sample = []
    for mid in distinct[:count]:
        reply = min(replies[mid], key=lambda row: (seeded_key(row["message_id"], "reply", seed), row["message_id"]))
        sample.append({
            "id": reply["message_id"],
            "root_id": mid,
            "prompt": roots[mid]["text"],
            "response": reply["text"],
            "source": "OpenAssistant/oasst1",
        })
    return sample, {
        "eligible_root_ids": len(eligible),
        "eligible_distinct_prompts": len(distinct),
        "sample_records": len(sample),
        "distinct_prompts": len(sample),
        "replies_per_prompt": 1,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("data/public"))
    args = parser.parse_args(argv)
    compressed = download(EXPORT)
    rows = [json.loads(line) for line in gzip.decompress(compressed).splitlines()]
    sample, stats = select_sample(rows)
    path_redactions = redact_public_paths(sample)
    args.out.mkdir(parents=True, exist_ok=True)
    for remote, local in (("README.md", "SOURCE_README.md"), ("LICENSE", "LICENSE")):
        (args.out / local).write_bytes(download(remote))
    payload = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in sample).encode("utf-8")
    (args.out / "oasst1.jsonl").write_bytes(payload)
    provenance = {
        "source": BASE_URL,
        "revision": REVISION,
        "export": EXPORT,
        "license": "Apache-2.0",
        "checked": "2026-11-11",
        "seed": SEED,
        "selection": SELECTION,
        "stats": stats,
        "public_windows_path_redactions": path_redactions,
        "export_sha256": hashlib.sha256(compressed).hexdigest(),
        "sample_sha256": hashlib.sha256(payload).hexdigest(),
        "selected_root_ids": [row["root_id"] for row in sample],
        "note": "Only upstream absolute Windows paths are replaced with [PUBLIC_WINDOWS_PATH]; selection happens before redaction. Extra root_id is ignored by the pipeline. No human rubric grading has happened.",
    }
    (args.out / "provenance.json").write_text(json.dumps(provenance, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"revision": REVISION, "seed": SEED, **stats, "sample_bytes": len(payload)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
