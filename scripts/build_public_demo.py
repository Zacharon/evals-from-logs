"""Rebuild the public mining evidence and static demo from committed input.

Run python -m scripts.build_public_demo from the repository root. This performs
no download and no live-model request. Run scripts.run_public_model separately
when explicitly collecting new local-model evidence.
"""

from __future__ import annotations

import hashlib
import html
import json
import subprocess
import sys
from pathlib import Path
from string import Template

from evals_from_logs.pipeline import dump_json
from evals_from_logs.reporting import pct

PUBLIC = Path("reports/public")
DOCS = Path("docs")


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def invoke_cli(args: list[str], transcript: list[str]) -> str:
    """Capture actual CLI output and stop if an evidence command fails."""
    command = [sys.executable, "-m", "evals_from_logs", *args]
    done = subprocess.run(command, capture_output=True, encoding="utf-8", check=False)
    transcript.extend(["$ python -m evals_from_logs " + " ".join(args), done.stdout.rstrip()])
    if done.stderr:
        transcript.append(done.stderr.rstrip())
    transcript.append(f"[exit {done.returncode}]\n")
    if done.returncode:
        raise RuntimeError(f"evidence command failed: {args[0]}: {done.stderr}")
    return done.stdout


def run_summary(run: dict, filename: str) -> dict:
    return {
        "model": run["model"],
        "passed": run["passed"],
        "tests": run["tests"],
        "pass_rate": run["pass_rate"],
        "errors": run["errors"],
        "artifact": filename,
    }


def public_numbers(summary: dict) -> str:
    """One public-run paragraph for the README and the direction record."""
    stats = summary["stats"]
    provenance = summary["provenance"]
    echo = summary["runs"][0]
    lines = [
        "<!-- public-numbers:start (written by scripts.build_public_demo) -->",
        f"The public run has {stats['records']} records with {provenance['stats']['distinct_prompts']} distinct English human-written root prompts, "
        f"{stats['groups']} dedupe groups ({stats['exact_duplicates']} exact and {stats['near_duplicates']} near duplicates), "
        f"{stats['clusters']} clusters ({stats['singletons']} singletons), {stats['tests']} draft tests, "
        f"{stats['responses_excluded']} excluded responses and {stats['tests_without_content_terms']} thin non-refusal drafts. "
        f"Echo passes {echo['passed']}/{echo['tests']} ({pct(echo['pass_rate'])}), with {echo['errors']} model errors. "
        "This exposes weak checks; it does not establish accuracy or coverage.",
        "",
        f"Selection: seeded SHA256 ordering, seed {provenance['seed']}, "
        f"{stats['records']} of {provenance['stats']['eligible_distinct_prompts']} eligible distinct root texts; "
        "one separately hash-selected direct human reply per prompt. No source-order or answer-rating selection. "
        f"Upstream absolute Windows paths replaced: {provenance['public_windows_path_redactions']}. "
        "The pinned revision and Apache-2.0 attribution remain in provenance.json.",
        "",
    ]
    model = next((run for run in summary["runs"] if run["model"] != "mock-echo"), None)
    if model:
        lines.append(f"Local model {model['model']}: {model['passed']}/{model['tests']} ({pct(model['pass_rate'])}); {model['errors']} errors. Draft checks only.")
    else:
        attempt = summary.get("model_attempt")
        if attempt:
            execution = attempt["execution"]
            outcome = (
                "the run did not complete" if attempt.get("status") == "incomplete"
                else "inference was unavailable"
            )
            lines.append(
                f"No completed real-model score is available. The installed `{execution['model']}` "
                f"on Ollama {execution['ollama_version']} was attempted, but {outcome} "
                f"({attempt['error']}); see reports/public/model_attempt.json and the preserved incomplete-attempt logs. "
                "No resident model was stopped or unloaded."
            )
        else:
            lines.append("Real-model evidence NOT RUN for this suite.")
    lines.extend(["No human rubric grading, labelled intent coverage or owner production-log result is claimed.", "<!-- public-numbers:end -->"])
    return "\n".join(lines)


def update_public_numbers(path: Path, summary: dict) -> None:
    text = path.read_text(encoding="utf-8")
    start = "<!-- public-numbers:start (written by scripts.build_public_demo) -->"
    end = "<!-- public-numbers:end -->"
    if start not in text or end not in text:
        raise ValueError(f"{path} needs public-numbers markers")
    before, remainder = text.split(start, 1)
    _, after = remainder.split(end, 1)
    path.write_text(before + public_numbers(summary) + after, encoding="utf-8", newline="\n")


def attempt_heading(attempt: dict) -> str:
    """Name a stored attempt by how far it got: a failed preflight or a partial run."""
    if attempt.get("status") == "incomplete":
        return "Incomplete local-model run, no score (not re-executed by this rebuild):"
    return "Failed local-model preflight (not re-executed by this rebuild):"


def load_model_run(path: Path, suite: dict, suite_hash: str) -> dict:
    """Refuse stale model evidence instead of putting it beside a new suite."""
    model = read_json(path)
    if model["execution"]["suite_sha256"] != suite_hash:
        raise ValueError("stored model run is stale; run the local model explicitly on the new suite")
    if [row["id"] for row in model["results"]] != [test["id"] for test in suite["tests"]]:
        raise ValueError("stored model run does not match test identities")
    if model.get("errors") or any(row.get("error") for row in model["results"]):
        raise ValueError("stored model run has inference errors; it is an incomplete attempt, not a score")
    return model


def selected_examples(tests: list[dict]) -> list[tuple[str, dict]]:
    """Show the first content, thin and refusal draft in suite order, if present.

    Selection never reads model outcomes, so it cannot select only flattering
    passes or failures. The full suite remains linked.
    """
    categories = [
        ("With content terms", lambda test: bool(test["rubric"]["must_mention"]["terms"])),
        ("No content terms", lambda test: not test["rubric"]["must_mention"]["terms"] and test["rubric"]["required_behaviour"] != "refuse"),
        ("Refusal draft", lambda test: test["rubric"]["required_behaviour"] == "refuse"),
    ]
    examples = []
    seen = set()
    for label, matches in categories:
        match = next((test for test in tests if test["id"] not in seen and matches(test)), None)
        if match is not None:
            examples.append((label, match))
            seen.add(match["id"])
    return examples


def render_examples(tests: list[dict], runs: list[dict]) -> str:
    examples = []
    by_run = [{row["id"]: row for row in run["results"]} for run in runs]
    for label, test in selected_examples(tests):
        rubric = test["rubric"]
        terms = rubric["must_mention"]
        required = ", ".join(terms["terms"]) or "None; behaviour check only"
        verdicts = []
        for run, results in zip(runs, by_run):
            row = results[test["id"]]
            outcome = "ERROR" if row.get("error") else "PASS" if row["passed"] else "FAIL"
            verdicts.append(html.escape(run["model"]) + ": " + outcome)
        examples.append(f"""<article class="draft">
<div class="draft-label">{html.escape(label)} / {html.escape(test['id'])}</div>
<h3>Source prompt</h3><p class="prompt">{html.escape(test['prompt'])}</p>
<dl><dt>Required behaviour</dt><dd>{html.escape(rubric['required_behaviour'])}</dd>
<dt>Must mention</dt><dd>{html.escape(required)} (minimum matches: {terms['min_match']})</dd></dl>
<p class="verdict">{' | '.join(verdicts)}</p>
<details><summary>Read the full draft rubric</summary><pre>{html.escape(json.dumps(rubric, indent=2, ensure_ascii=False))}</pre></details>
</article>""")
    return "\n".join(examples)


def render_results(runs: list[dict]) -> str:
    """A labelled horizontal bar chart with visible values and denominators."""
    rows = []
    for run in runs:
        label = "Echo negative control" if run["model"] == "mock-echo" else run["model"]
        rows.append(f"""<div class="result-row">
<div class="result-heading"><strong>{html.escape(label)}</strong><span>{run['passed']} / {run['tests']} / {pct(run['pass_rate'])}</span></div>
<div class="bar-track" aria-hidden="true"><div class="bar" style="width:{run['pass_rate'] * 100:.2f}%"></div></div>
<p>{run['errors']} model errors / draft checks passed</p></div>""")
    return "\n".join(rows)


def render_page(summary: dict, suite: dict, runs: list[dict], scrub: dict) -> str:
    """Fill a static, dependency-free template with actual evidence counts."""
    stats = summary["stats"]
    provenance = summary["provenance"]
    stages = [
        ("Input", f"{stats['records']} records", f"{provenance['stats']['distinct_prompts']} distinct root prompts; one human reply each."),
        ("Dedupe", f"{stats['groups']} groups", f"{stats['exact_duplicates']} exact and {stats['near_duplicates']} near duplicates removed."),
        ("Scrub", f"{scrub['stats']['records_changed']} records changed", "Pattern filter only; it cannot guarantee privacy."),
        ("Cluster", f"{stats['clusters']} clusters", f"{stats['singletons']} singletons. Count selected by silhouette, without intent labels."),
        ("Sample", f"{stats['tests']} representatives", "Central and edge examples become candidate test prompts."),
        ("Draft", f"{stats['clusters']} cluster rubrics", f"{stats['responses_excluded']} responses excluded from drafting evidence."),
        ("Write suite", f"{stats['tests']} draft tests", f"{stats['tests_without_content_terms']} non-refusal tests have no content terms."),
    ]
    stage_html = "\n".join(
        f'<li><span class="stage-name">{name}</span><strong>{count}</strong><p>{note}</p></li>'
        for name, count, note in stages
    )
    model = next((run for run in runs if run["model"] != "mock-echo"), None)
    if model is None:
        model_note = "No completed local-model score for this suite."
        attempt = summary.get("model_attempt")
        if attempt:
            execution = attempt["execution"]
            model_note += (
                f" Attempted {execution['model']} on Ollama {execution['ollama_version']}; "
                f"status {attempt['status']}: {attempt['error']} "
                f"Model digest {execution['model_digest']}. Resident model left running."
            )
    else:
        execution = model["execution"]
        model_note = (
            f"{model['model']} / Ollama {execution['ollama_version']} / temperature {execution['temperature']}. "
            f"Model digest {execution['model_digest']}. One local run; no human rubric grading."
        )
    template = Template(Path("scripts/public_demo.html").read_text(encoding="utf-8"))
    return template.substitute(
        records=stats["records"], tests=stats["tests"], thin=stats["tests_without_content_terms"],
        eligible=provenance["stats"]["eligible_distinct_prompts"], seed=provenance["seed"],
        redactions=provenance["public_windows_path_redactions"],
        model_intro="an installed local model" if model else "an attempted local-model run that did not complete",
        model_link=(
            '<a href="https://github.com/Zacharon/evals-from-logs/blob/main/reports/public/model.json">Local-model responses and metadata</a>' if model else
            '<a href="https://github.com/Zacharon/evals-from-logs/blob/main/reports/public/model_attempt.json">Failed local-model attempt and metadata</a>'
        ),
        revision=provenance["revision"], stages=stage_html,
        results=render_results(runs), examples=render_examples(suite["tests"], runs),
        model_note=html.escape(model_note), sample_hash=provenance["sample_sha256"],
        suite_hash=summary["suite_sha256"],
    )


def build() -> dict:
    """Re-mine the sample, run the control, verify stored model identity, render."""
    transcript = ["Public evidence rebuild. Public crowdsourced conversations; no human grading.\n"]
    mined = json.loads(invoke_cli([
        "mine", "--input", "data/public/oasst1.jsonl", "--out", PUBLIC.as_posix(), "--json",
    ], transcript))
    dump_json(PUBLIC / "mine.json", mined)
    invoke_cli([
        "run", "--suite", (PUBLIC / "06_suite.json").as_posix(), "--model", "mock-echo",
        "--out", (PUBLIC / "echo.json").as_posix(),
    ], transcript)
    invoke_cli([
        "gate", "--baseline", (PUBLIC / "echo.json").as_posix(),
        "--current", (PUBLIC / "echo.json").as_posix(),
    ], transcript)
    suite = read_json(PUBLIC / "06_suite.json")
    suite_hash = hashlib.sha256((PUBLIC / "06_suite.json").read_bytes()).hexdigest()
    runs = [read_json(PUBLIC / "echo.json")]
    if (PUBLIC / "model.json").exists():
        model = load_model_run(PUBLIC / "model.json", suite, suite_hash)
        runs.append(model)
        transcript.append("Stored local-model run (not re-executed by this rebuild):")
        transcript.append(json.dumps({key: value for key, value in model.items() if key != "results"}, indent=2))
    provenance = read_json(Path("data/public/provenance.json"))
    if hashlib.sha256(Path("data/public/oasst1.jsonl").read_bytes()).hexdigest() != provenance["sample_sha256"]:
        raise ValueError("sample digest differs from provenance")
    summary = {
        "stats": mined["stats"],
        "provenance": provenance,
        "suite_sha256": suite_hash,
        "runs": [run_summary(run, "echo.json" if run["model"] == "mock-echo" else "model.json") for run in runs],
        "note": "Draft keyword/behaviour checks, not correctness or labelled coverage. No human rubric grading.",
    }
    attempt_path = PUBLIC / "model_attempt.json"
    if attempt_path.exists():
        attempt = read_json(attempt_path)
        if attempt["execution"]["suite_sha256"] != suite_hash:
            raise ValueError("stored model attempt belongs to a different suite")
        summary["model_attempt"] = attempt
        transcript.append(attempt_heading(attempt))
        transcript.append(json.dumps(attempt, indent=2))
    dump_json(PUBLIC / "summary.json", summary)
    update_public_numbers(Path("README.md"), summary)
    update_public_numbers(Path("DIRECTION.md"), summary)
    DOCS.mkdir(exist_ok=True)
    (DOCS / "index.html").write_text(render_page(summary, suite, runs, read_json(PUBLIC / "02_pii_scrub.json")), encoding="utf-8", newline="\n")
    (DOCS / "TRANSCRIPT.txt").write_text("\n".join(transcript) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"stats": summary["stats"], "runs": summary["runs"]}, indent=2))
    return summary


if __name__ == "__main__":
    build()
