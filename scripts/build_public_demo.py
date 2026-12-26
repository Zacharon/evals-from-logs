"""Rebuild the public evidence, its tables in the docs and the static page from committed files.

Run python -m scripts.build_public_demo from the repository root. It downloads nothing and
asks no model. The stored model replies in reports/public/models/ are graded again.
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
from scripts import compare_models, public_controls

PUBLIC = Path("reports/public")
DOCS = Path("docs")


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def invoke_cli(args: list[str], transcript: list[str], expect: int = 0) -> str:
    """Capture actual CLI output and stop if an evidence command ends any other way than expected."""
    command = [sys.executable, "-m", "evals_from_logs", *args]
    done = subprocess.run(command, capture_output=True, encoding="utf-8", check=False)
    transcript.extend(["$ python -m evals_from_logs " + " ".join(args), done.stdout.rstrip()])
    if done.stderr:
        transcript.append(done.stderr.rstrip())
    transcript.append(f"[exit {done.returncode}]\n")
    if done.returncode != expect:
        raise RuntimeError(f"evidence command {args[0]} exited {done.returncode}, expected {expect}: {done.stderr}")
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


def controls_block(controls: dict) -> str:
    """The before and after table in docs/WEAK_TESTS.md."""
    return "\n".join([
        "<!-- controls:start (written by scripts.build_public_demo) -->",
        public_controls.table(controls),
        "<!-- controls:end -->",
    ])


def models_block(comparisons: list[dict]) -> str:
    """The table that opens the README: real model runs through the gate."""
    return "\n".join([
        "<!-- models:start (written by scripts.build_public_demo) -->",
        compare_models.table(comparisons),
        "<!-- models:end -->",
    ])


def compact(comparison: dict) -> dict:
    """What summary.json keeps: counts, not the full list of test ids the gate prints."""
    return {
        **comparison, "newly_failing": len(comparison["newly_failing"]), "newly_passing": len(comparison["newly_passing"]),
    }


def public_numbers(summary: dict) -> str:
    """The public-run paragraph in docs/WEAK_TESTS.md."""
    stats = summary["stats"]
    provenance = summary["provenance"]
    echo = summary["runs"][0]
    lines = [
        "<!-- public-numbers:start (written by scripts.build_public_demo) -->",
        f"The public run has {stats['records']} records with {provenance['stats']['distinct_prompts']} distinct English human-written root prompts, "
        f"{stats['groups']} dedupe groups ({stats['exact_duplicates']} exact and {stats['near_duplicates']} near duplicates), "
        f"{stats['clusters']} clusters ({stats['singletons']} singletons), {stats['tests']} draft tests, "
        f"{stats['responses_excluded']} excluded responses and {stats['tests_held_back']} drafts held back as too weak "
        f"({pct(stats['traffic_held_back'])} of the traffic). "
        f"Echo passes {echo['passed']}/{echo['tests']} ({pct(echo['pass_rate'])}); the other controls are in the main table. "
        "None of this establishes accuracy or coverage.",
        "",
        f"Selection: seeded SHA256 ordering, seed {provenance['seed']}, "
        f"{stats['records']} of {provenance['stats']['eligible_distinct_prompts']} eligible distinct root texts; "
        "one separately hash-selected direct human reply per prompt. No source-order or answer-rating selection. "
        f"Upstream absolute Windows paths replaced: {provenance['public_windows_path_redactions']}. "
        "The pinned revision and Apache-2.0 attribution remain in provenance.json.",
        "",
    ]
    lines.extend([
        "The rubrics have had no human grading. No labelled intent coverage or production-log result is claimed.",
        "<!-- public-numbers:end -->",
    ])
    return "\n".join(lines)


def replace_block(path: Path, block: str) -> None:
    """Swap the text between a block's own first and last line, the two markers."""
    text = path.read_text(encoding="utf-8")
    start, end = block.splitlines()[0], block.splitlines()[-1]
    if start not in text or end not in text:
        raise ValueError(f"{path} needs the markers {start} and {end}")
    before, remainder = text.split(start, 1)
    _, after = remainder.split(end, 1)
    path.write_text(before + block + after, encoding="utf-8", newline="\n")


def selected_examples(tests: list[dict]) -> list[tuple[str, dict]]:
    """Show the first counted, held-back and refusal draft in suite order, if present.

    Selection never reads model outcomes, so it cannot select only flattering
    passes or failures. The full suite remains linked.
    """
    categories = [
        ("Counts in a run", lambda test: not test.get("held_back") and bool(test["rubric"]["must_mention"]["terms"])),
        ("Held back, too weak to count", lambda test: bool(test.get("held_back"))),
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
        if test.get("held_back"):
            verdicts.append("Not run: " + html.escape("; ".join(test["held_back"])))
        for run, results in zip(runs, by_run, strict=True):
            row = results.get(test["id"])
            if row is None:
                continue
            outcome = "ERROR" if row.get("error") else "PASS" if row["passed"] else "FAIL"
            verdicts.append(html.escape(run["model"]) + ": " + outcome)
        examples.append(f"""<article class="draft">
<h3>{html.escape(label)}</h3><p class="prompt">{html.escape(test['prompt'])}</p>
<dl><dt>Required behaviour</dt><dd>{html.escape(rubric['required_behaviour'])}</dd>
<dt>Must mention</dt><dd>{html.escape(required)} (at least {terms['min_match']})</dd>
<dt>Result</dt><dd>{'<br>'.join(verdicts)}</dd></dl>
<details><summary>Read the full draft rubric</summary><pre>{html.escape(json.dumps(rubric, indent=2, ensure_ascii=False))}</pre></details>
</article>""")
    return "\n".join(examples)


def render_controls(controls: dict) -> str:
    """Before and after bars for each control, with visible values and denominators."""
    rows = []
    for key, (label, want) in public_controls.LABELS.items():
        bars = []
        for name, css in (("before", "bar old"), ("after", "bar")):
            cell = controls[name][key]
            bars.append(
                f'<div class="bar-line"><span>{name.capitalize()}</span>'
                f'<div class="bar-track" aria-hidden="true"><div class="{css}" style="width:{cell["rate"] * 100:.2f}%"></div></div>'
                f'<span class="value"><strong>{pct(cell["rate"])}</strong> {cell["passed"]} of {cell["tried"]}</span></div>'
            )
        rows.append(
            f'<div class="result-row"><div class="result-heading"><strong>{html.escape(label)}</strong>'
            f"<span>should {want}</span></div>{''.join(bars)}</div>"
        )
    return "\n".join(rows)


def render_models(comparisons: list[dict]) -> str:
    """One row per comparison: a mark for every test that broke or was fixed, then the decision."""
    rows = []
    for result in comparisons:
        old, new = result["baseline"], result["current"]
        broke, fixed = len(result["newly_failing"]), len(result["newly_passing"])
        marks = '<i class="broke"></i>' * broke + '<i class="fixed"></i>' * fixed
        rows.append(
            f'<li class="{"ok" if result["ok"] else "blocked"}"><div class="change"><strong>{html.escape(result["change"])}</strong>'
            f'<span>{pct(old["pass_rate"])} to {pct(new["pass_rate"])} of tests passed</span></div>'
            f'<div class="changed"><div class="marks" aria-hidden="true">{marks}</div><span>{broke} broke, {fixed} fixed</span></div>'
            f'<div class="decision"><strong>{"Passes" if result["ok"] else "Blocked"}</strong><span>{html.escape(result["verdict"])}</span></div></li>'
        )
    return "\n".join(rows)


def render_page(summary: dict, suite: dict, runs: list[dict], scrub: dict, comparisons: list[dict]) -> str:
    """Fill a static, dependency-free template with actual evidence counts."""
    stats = summary["stats"]
    provenance = summary["provenance"]
    stages = [
        ("Input", f"{stats['records']} records", f"{provenance['stats']['distinct_prompts']} distinct root prompts; one human reply each."),
        ("Dedupe", f"{stats['groups']} groups", f"{stats['exact_duplicates']} exact and {stats['near_duplicates']} near duplicates removed."),
        ("Scrub", f"Records changed: {scrub['stats']['records_changed']}", "Pattern filter only; it cannot guarantee privacy."),
        ("Cluster", f"{stats['clusters']} clusters", f"{stats['singletons']} singletons. Count selected by silhouette, without intent labels."),
        ("Sample", f"{stats['tests']} representatives", "Central and edge examples become candidate test prompts."),
        ("Draft", f"{stats['clusters']} cluster rubrics", f"{stats['responses_excluded']} responses excluded from drafting evidence."),
        ("Write suite", f"{stats['tests'] - stats['tests_held_back']} tests that count", f"{stats['tests_held_back']} more are held back as too weak."),
    ]
    stage_html = "\n".join(
        f"<tr><th scope='row'>{name}</th><td>{count}</td><td>{note}</td></tr>"
        for name, count, note in stages
    )
    after = summary["controls"]["after"]
    same = summary["controls"]["before_same_tests"]
    template = Template(Path("scripts/public_demo.html").read_text(encoding="utf-8"))
    return template.substitute(
        records=stats["records"], tests=stats["tests"], held=stats["tests_held_back"], counted=after["counted"],
        held_traffic=pct(stats["traffic_held_back"]), controls=render_controls(summary["controls"]),
        same_echo=pct(same["repeats_prompt"]["rate"]), same_right=pct(same["same_prompt"]["rate"]),
        after_right=pct(after["same_prompt"]["rate"]), wrong_fail=pct(1 - after["same_prompt"]["rate"]),
        eligible=provenance["stats"]["eligible_distinct_prompts"], seed=provenance["seed"],
        redactions=provenance["public_windows_path_redactions"],
        revision=provenance["revision"], stages=stage_html,
        models=render_models(comparisons), examples=render_examples(suite["tests"], runs),
        sample_hash=provenance["sample_sha256"],
        suite_hash=summary["suite_sha256"],
    )


def build() -> dict:
    """Mine the sample again, run the control, put the stored model runs through the gate, render."""
    transcript = ["Public evidence rebuild. Public crowdsourced conversations; no human grading.\n"]
    mined = json.loads(invoke_cli([
        # The stored model runs answered tests that this check, added later, would hold back.
        "mine", "--input", "data/public/oasst1.jsonl", "--out", PUBLIC.as_posix(), "--count-off-topic", "--json",
    ], transcript))
    dump_json(PUBLIC / "mine.json", mined)
    invoke_cli([
        "run", "--suite", (PUBLIC / "06_suite.json").as_posix(), "--model", "mock-echo",
        "--out", (PUBLIC / "echo.json").as_posix(),
    ], transcript)
    suite = read_json(PUBLIC / "06_suite.json")
    suite_hash = hashlib.sha256((PUBLIC / "06_suite.json").read_bytes()).hexdigest()
    runs = [read_json(PUBLIC / "echo.json")]
    # Two of these must exit 1. If a gate decision ever changes, the rebuild stops here.
    comparisons = compare_models.compare_models()
    for result in comparisons:
        invoke_cli([
            "gate", "--baseline", (compare_models.RUNS / result["baseline_run"]).as_posix(),
            "--current", (compare_models.RUNS / result["current_run"]).as_posix(),
        ], transcript, expect=0 if result["ok"] else 1)
    provenance = read_json(Path("data/public/provenance.json"))
    if hashlib.sha256(Path("data/public/oasst1.jsonl").read_bytes()).hexdigest() != provenance["sample_sha256"]:
        raise ValueError("sample digest differs from provenance")
    summary = {
        "stats": mined["stats"],
        "provenance": provenance,
        "suite_sha256": suite_hash,
        "controls": public_controls.run(),
        "runs": [run_summary(runs[0], "echo.json")],
        "model_comparisons": [compact(result) for result in comparisons],
        "note": "Draft keyword/behaviour checks, not correctness or labelled coverage. No human rubric grading.",
    }
    dump_json(PUBLIC / "summary.json", summary)
    for path in (Path("README.md"), DOCS / "MODEL_COMPARISON.md"):
        replace_block(path, models_block(comparisons))
    replace_block(DOCS / "WEAK_TESTS.md", controls_block(summary["controls"]))
    replace_block(DOCS / "WEAK_TESTS.md", public_numbers(summary))
    transcript.append("Suite controls, before and after the weak-test fix (python -m scripts.public_controls):")
    transcript.append(public_controls.table(summary["controls"]))
    (DOCS / "index.html").write_text(render_page(summary, suite, runs, read_json(PUBLIC / "02_pii_scrub.json"), comparisons), encoding="utf-8", newline="\n")
    (DOCS / "TRANSCRIPT.txt").write_text("\n".join(transcript) + "\n", encoding="utf-8", newline="\n")
    print(compare_models.table(comparisons))
    return summary


if __name__ == "__main__":
    build()
