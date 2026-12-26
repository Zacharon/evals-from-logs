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
from .suite import counted_although, recheck_edited, try_known_bad, validate_suite, words_never_found


def replace_suite(path: Path, suite: dict, expected: str) -> str:
    """Validate before writing, recheck the digest, and clean up failed writes."""
    validate_suite(suite)
    # Same layout as pipeline.dump_json, so one decision is a small diff of a mined suite.
    payload = (json.dumps(suite, indent=1, ensure_ascii=False) + "\n").encode("utf-8")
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


def read_rubric(path: Path) -> object:
    """Read a replacement rubric. A leading byte-order mark is accepted, as for suites."""
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise InputError(f"cannot read rubric {path}: {exc}") from None


def earlier_versions(suite: dict, test_id: str) -> list[dict]:
    """The test as it was before each recorded decision, newest first. An edit can bring an old weakness back."""
    history = suite.get("review_history")
    entries = [entry for entry in history if isinstance(entry, dict) and entry.get("test_id") == test_id] if isinstance(history, list) else []
    versions = [entry.get("before") for entry in reversed(entries)]
    try:
        return [validate_suite({"schema_version": 1, "tests": [version]})["tests"][0] for version in versions]
    except InputError as exc:
        raise InputError(f"review_history of {test_id} cannot be read: {exc}") from None


def review(args: argparse.Namespace) -> dict:
    """Apply one accept/edit/reject decision to the inspected suite revision."""
    path = Path(args.suite)
    if not args.reviewer.strip() or not args.note.strip():
        raise InputError("--reviewer and --note must not be blank: a decision needs a label and a reason")
    # Hash tools differ in letter case (PowerShell prints upper case), so compare in lower case.
    expected = args.expected.strip().lower()
    try:
        raw = path.read_bytes()
        suite = validate_suite(json.loads(raw.decode("utf-8-sig")))
        digest = hashlib.sha256(raw).hexdigest()
        if expected != digest:
            raise InputError("stale suite: inspect it and supply its current SHA256")
        matches = [test for test in suite["tests"] if test["id"] == args.id]
        if len(matches) != 1:
            raise InputError("test id must identify exactly one test")
        test = matches[0]
        before = copy.deepcopy(test)
        if args.decision == "edit":
            if not args.rubric:
                raise InputError("edit requires --rubric JSON file")
            test["rubric"] = read_rubric(Path(args.rubric))
            validate_suite(suite)
            if lost := words_never_found(test):
                raise InputError(f"must_mention terms {lost} would never be found: write them as lower-case words without punctuation, such as 'node js'")
            untried = recheck_edited(test, [before, *earlier_versions(suite, args.id)])
        elif args.rubric:
            raise InputError("--rubric requires edit")
        elif args.decision == "accept":
            test.setdefault("known_bad", try_known_bad(test))
        test["review_status"] = args.decision
        history = suite.setdefault("review_history", [])
        if not isinstance(history, list):
            raise InputError("suite field 'review_history' must be a list of decisions")
        history.append({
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
    result = {"id": args.id, "decision": args.decision, "revision": revision}
    if args.decision == "edit" and test.get("held_back"):
        result["held_back"] = test["held_back"]
    if args.decision == "edit" and untried:
        result["not_tried_on_other_prompts"] = True
    if args.decision == "accept" and (weak := counted_although(test)):
        result["accepted_although"] = weak
    return result
