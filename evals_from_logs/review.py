"""Record local rubric decisions with a digest guard and before/after receipts.

Reviewer names are unauthenticated labels. Atomic replacement is not a lock:
simultaneous writers can still race after the final digest check.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import tempfile
from pathlib import Path

from .errors import InputError
from .suite import validate_suite


def replace_suite(path: Path, suite: dict, expected: str) -> str:
    """Validate before writing, recheck the digest, and clean up failed writes."""
    validate_suite(suite)
    payload = (json.dumps(suite, indent=2) + "\n").encode("utf-8")
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=path.parent, prefix=path.name + ".", suffix=".tmp", delete=False,
        ) as stream:
            temp_path = Path(stream.name)
            stream.write(payload)
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise InputError("suite changed during review")
        os.replace(temp_path, path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    return hashlib.sha256(payload).hexdigest()


def review(args: argparse.Namespace) -> dict:
    """Apply one accept/edit/reject decision to the inspected suite revision."""
    path = Path(args.suite)
    try:
        raw = path.read_bytes()
        suite = validate_suite(json.loads(raw.decode("utf-8-sig")))
        digest = hashlib.sha256(raw).hexdigest()
        if args.expected != digest:
            raise InputError("stale suite: inspect it and supply its current SHA256")
        matches = [test for test in suite["tests"] if test["id"] == args.id]
        if len(matches) != 1:
            raise InputError("test id must identify exactly one test")
        test = matches[0]
        before = copy.deepcopy(test)
        if args.decision == "edit":
            if not args.rubric:
                raise InputError("edit requires --rubric JSON file")
            test["rubric"] = json.loads(Path(args.rubric).read_text(encoding="utf-8"))
        elif args.rubric:
            raise InputError("--rubric requires edit")
        test["review_status"] = args.decision
        suite.setdefault("review_history", []).append({
            "test_id": args.id,
            "decision": args.decision,
            "reviewer": args.reviewer,
            "note": args.note,
            "before": before,
            "after": copy.deepcopy(test),
            "revision": digest,
        })
        revision = replace_suite(path, suite, digest)
    except (OSError, ValueError) as exc:
        raise InputError(f"cannot review {path}: {exc}") from None
    return {"id": args.id, "decision": args.decision, "revision": revision}
