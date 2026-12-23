"""What a run records beyond pass and fail, and how it survives an interruption.

A run that writes to a file also keeps a journal next to it: one line per finished
reply. If the run stops half way, `run --resume` reads the journal and asks only the
tests that have no reply yet.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from .errors import EvalsError, InputError, ModelError, TransientModelError
from .models import Model, Reply

ATTEMPTS = 3
BACKOFF_SECONDS = 2.0
# A server that is down fails every test. Stop early and keep what is finished.
MAX_FAILURES_IN_A_ROW = 3


def suite_fingerprint(tests: list[dict]) -> str:
    """SHA256 of what decides a verdict: each test's prompt and the rubric fields the
    grader reads. Notes, weights and review labels do not change a verdict, so they are
    left out, and so is the order of the tests."""
    content = []
    for test in sorted(tests, key=lambda t: t["id"]):
        rubric = test["rubric"]
        must = rubric.get("must_mention") or {"terms": [], "min_match": 0}
        content.append([
            test["id"], test["prompt"], rubric["required_behaviour"], must["terms"], must["min_match"],
            [item["pattern"] for item in rubric.get("forbidden_patterns", [])],
        ])
    return hashlib.sha256(json.dumps(content, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def pick_sample(tests: list[dict], size: int, seed: int) -> list[dict]:
    """A fixed random subset, in suite order: the tests with the lowest SHA256(seed:id)."""
    if not 0 < size <= len(tests):
        raise InputError(f"--sample must be between 1 and {len(tests)}, the number of tests that count")
    chosen = sorted(tests, key=lambda t: hashlib.sha256(f"{seed}:{t['id']}".encode()).hexdigest())[:size]
    ids = {test["id"] for test in chosen}
    return [test for test in tests if test["id"] in ids]


def ask(model: Model, prompt: str, sleep: Callable[[float], None] = time.sleep) -> tuple[Reply, int]:
    """Ask once, and again only when the failure may pass: a timeout, a dropped
    connection, HTTP 408, 429 or 5xx. Returns the reply and the number of attempts."""
    asker = getattr(model, "ask", None)
    for attempt in range(1, ATTEMPTS + 1):
        try:
            return (asker(prompt) if asker else Reply(model.complete(prompt))), attempt
        except ModelError as exc:
            exc.attempts = attempt
            if attempt == ATTEMPTS or not isinstance(exc, TransientModelError):
                raise
            sleep(BACKOFF_SECONDS * 2 ** (attempt - 1))
    raise AssertionError("unreachable")


def write_whole(path: Path, text: str) -> None:
    """Replace a file in one step. A crash or a full disk leaves the old file as it was,
    never half of the new one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path = Path(os.path.realpath(path))  # write through a link instead of replacing it
    if path.exists() and not path.is_file():  # a device such as /dev/stdout cannot be replaced
        path.write_text(text, encoding="utf-8", newline="\n")
        return
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with open(handle, "w", encoding="utf-8", newline="\n") as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def dump_run(path: Path, run: dict) -> None:
    """Write a run with one result per line, so a run of 60 tests is about 100 lines to
    review and one changed reply is a one-line diff. Still one ordinary JSON document."""
    header = {key: value for key, value in run.items() if key != "results"}
    opening = json.dumps({**header, "results": []}, indent=1, ensure_ascii=False).removesuffix("[]\n}")
    rows = ",\n".join("  " + json.dumps(row, ensure_ascii=False) for row in run["results"])
    write_whole(path, f"{opening}[\n{rows}\n ]\n}}\n")


def endpoint_id(model: Model) -> str | None:
    """Tells one server from another without storing its address, which can be private."""
    url = getattr(model, "base_url", None)
    return hashlib.sha256(url.rstrip("/").encode("utf-8")).hexdigest()[:16] if url else None


def same_file(first: Path, second: Path) -> bool:
    """True when both names lead to one file, also through a link."""
    if os.path.normcase(os.path.realpath(first)) == os.path.normcase(os.path.realpath(second)):
        return True
    return first.exists() and second.exists() and first.samefile(second)


def refuse_input_as_output(option: str, output: str | None, inputs: list[str | None]) -> None:
    """Writing over a file this command reads would destroy it for the next run."""
    for source in inputs:
        if output and source and same_file(Path(output), Path(source)):
            raise InputError(f"{option} {output} is also an input ({source}), and writing there would damage it. Choose another file.")


def journal_path(out: Path) -> Path:
    """Where the finished replies for `out` are kept. Refuses a link that makes the two one
    file, because removing the journal at the end would then remove the result."""
    path = out.with_name(out.name + ".partial")
    if same_file(out, path):
        raise InputError(f"{out.as_posix()} and {path.as_posix()} are the same file through a link. Choose another --out.")
    return path


class Journal:
    """Finished replies on disk, one JSON object per line, under a header that says
    which suite, model and settings they belong to."""

    def __init__(self, path: Path, header: dict, resume: bool) -> None:
        self.path = path
        self.replies: dict[str, dict] = {}
        if path.exists():
            if not resume:
                raise InputError(
                    f"{path.as_posix()} holds an unfinished run. Add --resume to finish it, or delete that file to start again."
                )
            self.replies = self._read(header)
        # Write afresh: a line cut short by a crash must not swallow the next one.
        try:
            write_whole(path, "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in [header, *self.replies.values()]))
        except OSError as exc:
            raise EvalsError(f"cannot write {path.as_posix()}: {exc}. No test was asked, and any earlier replies there are kept.") from None

    def _read(self, header: dict) -> dict[str, dict]:
        text = self.path.read_text(encoding="utf-8", errors="replace")
        rows = []
        # Not splitlines(): it also splits at characters a reply may hold, such as U+2028.
        for line in text.split("\n"):
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                break  # the line being written when the run stopped
        if not text.strip():
            return {}
        replies = rows[1:]
        if not rows or not isinstance(rows[0], dict) or any(
            not isinstance(row, dict) or not isinstance(row.get("id"), str) or not isinstance(row.get("response"), str)
            for row in replies
        ):
            raise InputError(
                f"cannot resume: {self.path.as_posix()} is damaged, or is not the unfinished run of this program. "
                "It was left as it is. Move or delete that file to start again."
            )
        if rows[0] != header:
            changed = sorted(key for key in {*rows[0], *header} if rows[0].get(key) != header.get(key))
            raise InputError(
                f"cannot resume {self.path.as_posix()}: it was started with a different {', '.join(changed)}. "
                "Mixing the two would give a score for neither. Delete that file to start again."
            )
        return {row["id"]: row for row in replies}

    def add(self, row: dict) -> None:
        try:
            with self.path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError as exc:
            raise EvalsError(
                f"could not keep the reply to {row['id']} in {self.path.as_posix()}: {exc}. The {len(self.replies)} replies "
                "before it are safe there: fix the problem, then add --resume."
            ) from None
        self.replies[row["id"]] = row

    def close(self) -> None:
        """Called after the result is saved, so a leftover file must not look like a failed run."""
        try:
            self.path.unlink(missing_ok=True)
        except OSError as exc:
            print(
                f"note: the result is saved, but {self.path.as_posix()} could not be removed ({exc}). It is safe to delete.",
                file=sys.stderr,
            )


def collect(
    tests: list[dict],
    model: Model,
    journal: Journal | None = None,
    sleep: Callable[[float], None] = time.sleep,
    progress: Callable[[int, int], None] | None = None,
) -> list[dict]:
    """One row per test: a reply with what it cost, or an error."""
    rows = []
    failed_in_a_row = 0
    for number, test in enumerate(tests, 1):
        row = journal.replies.get(test["id"]) if journal else None
        if row is None:
            try:
                reply, attempts = ask(model, test["prompt"], sleep)
            except ModelError as exc:
                row = {"id": test["id"], "error": str(exc), "attempts": exc.attempts}
                failed_in_a_row += 1
            else:
                row = {"id": test["id"], "response": reply.text, **reply.usage()}
                if attempts > 1:
                    row["attempts"] = attempts
                failed_in_a_row = 0
                if journal:
                    journal.add(row)
            if progress:
                progress(number, len(tests))
        rows.append(row)
        if failed_in_a_row == MAX_FAILURES_IN_A_ROW and number < len(tests):
            kept = f" Finished replies are kept in {journal.path.as_posix()}; fix the model, then add --resume." if journal else ""
            raise ModelError(
                f"stopped after {failed_in_a_row} tests in a row failed, at test {number} of {len(tests)}: {row['error']}.{kept}"
            )
    return rows


def percentile(values: list[float], share: float) -> float:
    """Nearest rank: always a value that was measured."""
    return sorted(values)[max(math.ceil(share * len(values)), 1) - 1]


def usage_totals(rows: list[dict]) -> dict:
    """Latency and token totals over the replies that report them. Empty for the mocks,
    which are not timed, so their stored runs stay the same byte for byte."""
    totals = {}
    for key in ("latency_ms", "prompt_tokens", "output_tokens"):
        values = [row[key] for row in rows if row.get(key) is not None]
        if values:
            totals[key] = {
                "p50": percentile(values, 0.5), "p95": percentile(values, 0.95),
                "total": round(sum(values), 1), "tests": len(values),
            }
    if totals:
        totals["cut_off_at_token_limit"] = sum(1 for row in rows if row.get("stopped") == "length")
        totals["retried"] = sum(1 for row in rows if row.get("attempts", 1) > 1)
    return totals
