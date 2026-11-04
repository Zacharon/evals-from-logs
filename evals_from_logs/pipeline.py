"""Run the mining stages in order. Reads only the records it is given."""

from __future__ import annotations

import json
from pathlib import Path

from .cluster import cluster
from .dedupe import dedupe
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
    suite = write_suite(cluster_artifact, sample_artifact, rubric_artifact, name)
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


def write_artifacts(artifacts: dict, out_dir: Path) -> dict[str, str]:
    paths = {}
    for stage, filename in STAGE_FILES.items():
        path = out_dir / filename
        dump_json(path, artifacts[stage])
        paths[stage] = path.as_posix()
    return paths
