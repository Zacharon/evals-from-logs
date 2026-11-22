"""Run an already-installed local Ollama model on the public draft suite.

Explicit invocation only. Uses the existing adapter and grader, never pulls or
unloads models, and never reads an API key from the environment.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from evals_from_logs.models import LLMModel
from evals_from_logs.errors import ModelError
from evals_from_logs.pipeline import dump_json
from evals_from_logs.reporting import render_run
from evals_from_logs.suite import load_suite, run_suite

OLLAMA_URL = "http://localhost:11434"


class RunUnavailable(Exception):
    """Stop a live run after repeated endpoint failures, without claiming a score."""


def read_ollama(resource: str) -> dict:
    with urllib.request.urlopen(OLLAMA_URL + "/api/" + resource, timeout=10) as response:
        return json.load(response)


class ProgressModel(LLMModel):
    """Log progress without changing model requests or grading."""

    def __init__(self, model: str, count: int, max_tokens: int) -> None:
        super().__init__(base_url=OLLAMA_URL + "/v1", model=model, api_key="", timeout=120, max_tokens=max_tokens)
        self.name = "ollama/" + model
        self.count = count
        self.completed = 0
        self.consecutive_errors = 0
        self.events: list[dict] = []

    def complete(self, prompt: str) -> str:
        try:
            response = super().complete(prompt)
            self.events.append({"request": self.completed + 1, "response": response})
            self.consecutive_errors = 0
            return response
        except ModelError as exc:
            self.consecutive_errors += 1
            self.events.append({"request": self.completed + 1, "error": str(exc)})
            if self.consecutive_errors >= 3:
                raise RunUnavailable("three consecutive model errors; no complete suite score") from exc
            raise
        finally:
            self.completed += 1
            print(f"Model request {self.completed}/{self.count} finished", flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="gemma2:2b")
    parser.add_argument("--max-tokens", type=int, default=256, help="output-token cap per reply; truncation can affect grades")
    parser.add_argument("--suite", type=Path, default=Path("reports/public/06_suite.json"))
    parser.add_argument("--out", type=Path, default=Path("reports/public/model.json"))
    args = parser.parse_args(argv)
    if args.max_tokens <= 0:
        parser.error("--max-tokens must be a positive integer")  # before any request
    try:
        installed = read_ollama("tags")["models"]
        matches = [model for model in installed if model["name"] == args.model and not model.get("remote_host")]
        if len(matches) != 1:
            parser.error("model must already be installed locally; cloud models are excluded")
        ollama_version = read_ollama("version")["version"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        # URLError and timeouts are OSError. Nothing was asked of a model, so no record is written.
        print(
            f"error: could not reach Ollama at {OLLAMA_URL} or read its reply ({type(exc).__name__}: {exc}). "
            "Nothing was run and no record was written. "
            "Start a local Ollama server with the model installed, then retry.",
            file=sys.stderr,
        )
        return 1
    selected = matches[0]
    suite = load_suite(args.suite)
    metadata = {
        "model": args.model,
        "model_digest": selected["digest"],
        "model_details": selected["details"],
        "ollama_version": ollama_version,
        "suite_sha256": hashlib.sha256(args.suite.read_bytes()).hexdigest(),
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "temperature": 0,
        "request_timeout_seconds": 120,
        "max_tokens": args.max_tokens,
        "note": "Intended local pass through unreviewed deterministic draft rubrics; not model accuracy. No model was pulled, stopped or unloaded.",
    }
    diagnostic = LLMModel(
        base_url=OLLAMA_URL + "/v1", model=args.model, api_key="", timeout=15, max_tokens=8,
    )
    try:
        diagnostic.complete("Reply with OK only.")
    except ModelError as exc:
        attempt = {
            "status": "unavailable",
            "execution": metadata,
            "intended_tests": len(suite["tests"]),
            "error": str(exc),
            "diagnostic": {"timeout_seconds": 15, "max_tokens": 8},
            "note": "Preflight failed; no complete suite score. Earlier client attempts are recorded separately. A listed resident model is not proof of responsive inference.",
        }
        dump_json(args.out.with_name("model_attempt.json"), attempt)
        print(json.dumps(attempt, indent=2))
        return 1
    model = ProgressModel(args.model, len(suite["tests"]), args.max_tokens)
    try:
        result = run_suite(suite, model)
    except RunUnavailable as exc:
        dump_json(args.out.with_name("model_attempt.json"), {
            "status": "incomplete", "execution": metadata,
            "intended_tests": len(suite["tests"]), "error": str(exc), "events": model.events,
        })
        print(str(exc))
        return 1
    metadata["finished_utc"] = datetime.now(timezone.utc).isoformat()
    if result["errors"]:
        # Failed requests count as failed tests in a run, so a partial run would read as a
        # low score. Keep it as an incomplete attempt without a pass rate instead.
        dump_json(args.out.with_name("model_attempt.json"), {
            "status": "incomplete", "execution": metadata,
            "intended_tests": len(suite["tests"]), "errors": result["errors"],
            "error": f"{result['errors']} of {result['tests']} model requests failed; no score recorded",
            "events": model.events,
        })
        print(f"{result['errors']} of {result['tests']} model requests failed; no score recorded")
        return 1
    result["execution"] = metadata
    dump_json(args.out, result)
    print(render_run(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
