"""Run the mining stages in order. Reads only the records it is given."""

from __future__ import annotations

import json
from pathlib import Path

from .cluster import cluster
from .dedupe import dedupe
from .errors import InputError
from .logs import LogRecord
from .pii import scrub
from .rubrics import draft_rubrics
from .sample import sample
from .suite import write_suite

STAGE_FILES = {
    "dedupe": "01_dedupe.json",
    "scrub": "02_pii_scrub.json",
    "cluster": "03_clusters.json",
    "sample": "04_representatives.json",
    "rubrics": "05_rubrics.json",
    "suite": "06_suite.json",
}


def mine(records: list[LogRecord], name: str = "mined", drafter=None) -> dict:
    """Return one artifact per stage."""
    dedupe_artifact = dedupe(records)
    scrub_artifact = scrub(records)
    cluster_artifact = cluster(scrub_artifact, dedupe_artifact)
    sample_artifact = sample(scrub_artifact, cluster_artifact)
    rubric_artifact = draft_rubrics(scrub_artifact, cluster_artifact, drafter=drafter)
    suite = write_suite(scrub_artifact, cluster_artifact, sample_artifact, rubric_artifact, name)
    return {
        "dedupe": dedupe_artifact,
        "scrub": scrub_artifact,
        "cluster": cluster_artifact,
        "sample": sample_artifact,
        "rubrics": rubric_artifact,
        "suite": suite,
    }


def dump_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, indent=1, ensure_ascii=False)
        fh.write("\n")


def dump_run(path: Path, run: dict) -> None:
    """Write a run with one result per line, so a run of 60 tests is about 100 lines to
    review and one changed reply is a one-line diff. Still one ordinary JSON document."""
    header = json.dumps({**run, "results": []}, indent=1, ensure_ascii=False)
    before, after = header.rsplit('"results": []', 1)
    rows = ",\n".join("  " + json.dumps(row, ensure_ascii=False) for row in run["results"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'{before}"results": [\n{rows}\n ]{after}\n', encoding="utf-8", newline="\n")


def refuse_reviewed_suite(out_dir: Path) -> None:
    """Stop before overwriting a suite that holds review decisions.

    `review` stores its decisions inside 06_suite.json, so mining into the same
    folder again would silently erase them. A suite that cannot be read is never
    overwritten: guessing from damaged text can miss decisions a person could
    still recover by hand.
    """
    path = out_dir / STAGE_FILES["suite"]
    if not path.exists():
        return
    try:
        suite = json.loads(path.read_bytes().decode("utf-8-sig"))
    except (OSError, ValueError, RecursionError) as exc:  # RecursionError: very deeply nested damage
        raise InputError(
            f"{path.as_posix()} exists but cannot be read as a suite ({type(exc).__name__}: {exc}), so it may hold review decisions "
            "that writing a new suite would erase. Move or delete it, or choose another --out folder."
        ) from None
    tests = suite.get("tests") if isinstance(suite, dict) else None
    reviewed = isinstance(suite, dict) and (bool(suite.get("review_history")) or (
        isinstance(tests, list) and any(isinstance(t, dict) and "review_status" in t for t in tests)
    ))
    if reviewed:
        raise InputError(
            f"{path.as_posix()} holds review decisions, and writing a new suite there would erase them. "
            "Choose another --out folder, or move the reviewed suite first."
        )


def write_artifacts(artifacts: dict, out_dir: Path) -> dict[str, str]:
    refuse_reviewed_suite(out_dir)
    paths = {}
    for stage, filename in STAGE_FILES.items():
        path = out_dir / filename
        dump_json(path, artifacts[stage])
        paths[stage] = path.as_posix()
    return paths
