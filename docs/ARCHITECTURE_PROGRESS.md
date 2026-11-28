# Architecture implementation progress

## Checkout and evidence boundary

- Assigned worktree `_worktrees/arch-20261127/evals-from-logs`, branch `arch/normalize-20261127`, base `5dfda70b0358b00463f1359fba03bff2ac2b3023`. The Git common directory belongs to the canonical `Portfolio_20261104/evals-from-logs` checkout. Both worktrees started clean and both tracked upstream refs resolved locally to the same base.
- Read Workspace instructions, the project README and direction/evidence records, and the portfolio routing records. No nearer `AGENTS.md` was present. The portfolio overview predates the project's public-evidence work. The project records and current tree governed this round.
- The default demo was preflighted from source. It opens the in-repo sibling exports, writes tracked data and reports, and modifies the README. Default pytest discovery includes that sibling fixture, public conversation bodies, repository-wide content scans and network stub tests. The successful commands below use inventoried synthetic paths and an explicit collection selection.
- Project evidence is labelled `SYNTHETIC`. Fictional logs, mock models, and the fictional baseline were used. The separate public human example track was inspected at the producer and routing level. Human grading, private or public log processing, external APIs, and release were outside the run.

## Local commits and before/after evidence

| Commit | Changed callers and contract | Falsification and result |
| --- | --- | --- |
| `8cc8fe3` | `load_logs` for `mine` and demo. Same record/skip shape and ordering. Safer duplicate diagnostics and predictable Unicode and invalid-line handling. | Three failing CLI regressions to three passing. The initial nested-array check used 2,500 levels, which CPython 3.14 decoded. Measuring the parser limit and using 30,000 levels exercised the real failure. |
| `19bb339` | `dedupe` for mining and scoring/holdout. Same normalized groups, thresholds, canonical IDs, and statistics. | The disjoint fixture scored 8,128 canonical pairs before and zero after. The 204-record generated fixture scored 10,544 before and 7,528 after. All artifact fields matched the base on 600 seeded cases and the generated fixture. |
| `661fbc7` | Adds `demo.py --synthetic-out DIR`. Reuses `mine`, mock runs, evaluation and report. The existing combined rebuild remains the no-argument command. | The new invocation failed at base and passed after the option was added. An audited run blocked forbidden fixture reads, connection activity, and writes outside its output directory. The report reopened through the documented CLI. |
| `f24d7ee` | `cli.cmd_mine` and `evaluation.evaluate_synthetic` share the suite's non-refusal count. Text, README and synthetic Markdown state the subset. JSON shape and number remain stable. | Mined the fictional corpus, derived the count from suite rows, and checked JSON and the text label. The label check failed before the change and passed after it. |

The retry tool recorded red/green results under ignored `runs/architecture` for all four batches. One initial audit guard flagged a local hostname lookup from a dependency. The successful rerun guarded connection, send, bind, and name resolution events and allowed the local hostname lookup.

## Reproduction and verification

Run from the assigned repository root with pytest and the project's numerical dependencies available. The actual offline Windows run used CPython 3.14.5, pytest 9.2.0, NumPy 2.5.0, SciPy 1.18.0 and scikit-learn 1.9.0. The exact project pin for scikit-learn 1.9.1 was unavailable from the offline cache.

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:OMP_NUM_THREADS = '1'
$files = @(
  'tests/test_demo.py', 'tests/test_reporting.py', 'tests/test_stages.py',
  'tests/test_scoring.py', 'tests/test_cli.py', 'tests/test_models.py',
  'tests/test_review.py', 'tests/test_gate.py',
  'tests/test_privacy.py::test_real_log_locations_are_git_ignored',
  'tests/test_privacy.py::test_readme_first_screen_says_synthetic_in_bold',
  'tests/test_privacy.py::test_baseline_suite_is_valid_and_unmined'
)
$selection = 'not guardrail and not unreachable and not speaks_chat_completions and not auth_header and not output_cap_is_sent and not llm_http_error and not llm_malformed_reply'
python -B -m pytest --collect-only -q @files -k $selection -p no:cacheprovider
New-Item -ItemType Directory -Force runs/architecture | Out-Null
python -B -m pytest -q @files -k $selection -p no:cacheprovider --basetemp=runs/architecture/pytest-final
```

- Baseline at `5dfda70` used the same collection without the two new files. **231 passed, 8 deselected**. Final implementation **238 passed, 8 deselected**. Public tests and broad hygiene scans were outside the selected files or node IDs. The eight deselections covered a sibling fixture parameter and deliberate network model tests.
- Baseline used `python -B -m scripts.generate_synthetic --out-dir runs/architecture/baseline-input`, then `python -B -m evals_from_logs mine --input runs/architecture/baseline-input/synthetic_logs.jsonl --out runs/architecture/baseline-mine --json` and `run --suite runs/architecture/baseline-mine/06_suite.json --model mock-echo --out runs/architecture/baseline-mine/07_run_mock-echo.json --json`.
- Final used `python -B demo.py --synthetic-out runs/architecture/final-demo`, then `python -B -m evals_from_logs report --dir runs/architecture/final-demo/reports --json`. Both controls passed. All six stage files and the echo run were byte-identical to baseline. The synthetic summary decoded identically through report and the audited run. The regenerated synthetic Markdown and README table matched their candidate copies.
- The reproduced fixture has 204 generated records, 128 dedupe groups, 39 clusters, and 59 draft tests. Fourteen non-refusal tests have no content terms. These are synthetic measures. [VERIFICATION.md](VERIFICATION.md) records earlier public evidence and its limits.

## Review and acceptance

- **Independent review NOT RUN.** This release of the assigned work prohibited new workers. Historical reviews apply to their earlier commits. The loader privacy batch still needs independent review before closure. All checks in this record were run by the implementation author.
- Local shared commands and state **PASS** for automated invocation. The demo and report reopen the same files, and text/JSON use the same handlers. Scoped authority **PARTIAL** because the application trusts filesystem permissions and has no authenticated actor boundary. CLI usability **PASS** by automated invocation with AI disabled. Human acceptance **NOT RUN**. The synthetic demo writes generated evidence with no user-data or external effects, so supervision, user-data recovery, and external receipts are **NOT APPLICABLE** for the new capability.
- **NOT RUN** on this candidate: exact pinned and hosted CI matrix, default combined demo, sibling and public rebuilds, live model endpoints, public example views, and human rubric grading. The previous weight-overflow regression gap is still open. Remaining options, risks, and owner decisions are in the [optimization pool](OPTIMIZATION_POOL.md) and [decision record](ARCHITECTURE_DECISIONS.md).
