"""Load and validate the input log. This is the only code that reads --input.

Expected format: JSONL, UTF-8, one object per line.
Required string fields: id (unique), prompt (non-empty), response.
Optional string fields: ts, source. Other fields are ignored.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .errors import InputError


@dataclass(frozen=True)
class LogRecord:
    id: str
    prompt: str
    response: str
    ts: str = ""
    source: str = ""


def _parse_line(line: str) -> LogRecord:
    try:
        obj = json.loads(line)
    except json.JSONDecodeError as exc:
        raise ValueError(f"not valid JSON ({exc.msg})") from exc
    except RecursionError:
        raise ValueError("JSON nesting is too deep") from None
    if not isinstance(obj, dict):
        raise ValueError("expected a JSON object")
    for field in ("id", "prompt", "response"):
        if field not in obj:
            raise ValueError(f"missing required field '{field}'")
        if not isinstance(obj[field], str):
            raise ValueError(f"field '{field}' must be a string")
    if not obj["id"].strip():
        raise ValueError("field 'id' is empty")
    if not obj["prompt"].strip():
        raise ValueError("field 'prompt' is empty")
    for field in ("ts", "source"):
        if field in obj and not isinstance(obj[field], str):
            raise ValueError(f"field '{field}' must be a string when present")
    for field in ("id", "prompt", "response", "ts", "source"):
        # An emoji cut in half arrives as a lone surrogate escape. It is valid JSON, but it
        # cannot be written as UTF-8, so the artifacts could not be saved later.
        try:
            obj.get(field, "").encode("utf-8")
        except UnicodeEncodeError:
            raise ValueError(f"field '{field}' has an unpaired surrogate (often a cut-off emoji)") from None
    return LogRecord(obj["id"], obj["prompt"], obj["response"], obj.get("ts", ""), obj.get("source", ""))


def load_logs(paths: list[Path] | list[str], skip_invalid: bool = False) -> tuple[list[LogRecord], dict]:
    """Read one or more JSONL files. Return (records, stats).

    A bad line stops the run with its file and line number, unless skip_invalid is
    set, in which case it is counted in the stats.
    """
    records: list[LogRecord] = []
    seen: dict[str, tuple[str, int]] = {}
    skipped: list[dict] = []
    for raw_path in paths:
        path = Path(raw_path)
        try:
            text = path.read_text(encoding="utf-8-sig")
        except FileNotFoundError:
            raise InputError(f"input file not found: {path}") from None
        except IsADirectoryError:
            raise InputError(f"input path is a directory, expected a JSONL file: {path}") from None
        except PermissionError:
            raise InputError(f"cannot read input file: {path}") from None
        except UnicodeDecodeError as exc:
            raise InputError(f"input file is not UTF-8: {path} ({exc})") from None
        # read_text normalizes CRLF and CR. Unicode separators can occur inside
        # JSON strings and are not physical JSONL line boundaries.
        for number, line in enumerate(text.split("\n"), 1):
            if not line.strip():
                continue
            try:
                record = _parse_line(line)
                if record.id in seen:
                    first_file, first_line = seen[record.id]
                    raise ValueError(f"duplicate id (first seen in {first_file} line {first_line})")
            except ValueError as exc:
                if not skip_invalid:
                    raise InputError(
                        f"{path.name} line {number}: {exc}. See 'Input schema' in the README, "
                        "or pass --skip-invalid to skip bad lines."
                    ) from None
                skipped.append({"file": path.name, "line": number, "reason": str(exc)})
                continue
            seen[record.id] = (path.name, number)
            records.append(record)
    if not records:
        raise InputError("the input has no valid records")
    return records, {"records": len(records), "skipped": skipped}
