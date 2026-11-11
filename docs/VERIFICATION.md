# Local verification ? 2026-11-11

Commands from repository root, Windows, existing Python 3.11 venv:

- `.venv/Scripts/python.exe scripts/fetch_public.py`: exit 0 after fixing missing root parent_id. Public source revision pinned in script and provenance. Network download was run before the final pin-only edit; bytes at that revision were used.
- `.venv/Scripts/python.exe -m evals_from_logs mine --input data/public/oasst1.jsonl --out reports/public --json`: exit 0; 40 records, 13 groups, 27 exact duplicates, 0 near duplicates, 2 clusters, 0 singletons, 5 tests, 0 thin tests, 13 excluded responses.
- `.venv/Scripts/python.exe -m scripts.build_public_demo`: exit 0 after module/UTF-8 fixes; run via runpy for UTF-8 transcript capture. Echo control: 0/5, zero model errors.
- `.venv/Scripts/python.exe -m evals_from_logs gate --baseline reports/public/echo.json --current reports/public/echo.json --json`: exit 0, equal rates 0.0.
- `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --basetemp=<fresh writable Workspace directory>`: 155 passed, 71.73 seconds. (Local path shown only in this command record.)
- Focused review/gate rerun: 2 passed. Gate test explicitly asserts exit 1 for 1.0 ? 0.0 in both text and JSON, and exit 0 for equal rates.
- Tracked-file hygiene after docs commits: 8 passed.

Initial default-temp tests failed on Windows permissions. An earlier full run failed hygiene: upstream public contact and Flask decorator false positive. Exact scoped exceptions fixed those without allowing arbitrary addresses.

NOT RUN: browser rendering, GitHub Pages, hosted CI, real model on public sample, human rubric grading, labelled coverage, independent review. No recording tool was configured; TRANSCRIPT.txt captures actual output instead of a GIF. No push or publishing occurred.

Owner decisions remain open: accept the changed-measure framing; supply private production logs; personally review rubrics. Public crowdsourced examples do not settle those decisions.


## Review/gate follow-up, 2026-11-11

- History note: commit `0189202` wires the gate module before `27ba9c8` adds it; history is preserved, so those intermediate commits are not independently usable.
- The unmodified baseline command `.venv/Scripts/python.exe -m pytest -q` failed here: 128 passed, 27 setup errors, with Windows temp/cache permission errors. A first focused attempt also failed setup because its `runs/` parent did not exist. Creating that ignored parent and choosing a fresh basetemp fixed setup; no product code change was needed for either environment failure.
- `.venv/Scripts/python.exe -m pytest tests/test_review.py tests/test_gate.py -q -p no:cacheprovider --basetemp=runs/test-review-gate-02`: 50 passed. Covers text/JSON outcomes, unknown ids, stale digests, edit arguments, malformed rubrics/files, rejected runs, comparison identities/rates and temp cleanup on injected conflict, partial write and replacement failure.
- The supplied Claude review of GPT-written work is recorded under reviewer findings in DIRECTION.md. No new independent agent or human review was run.

- Core follow-up full suite: `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --basetemp=runs/test-core-02`: 203 passed in 136.71 seconds. A preceding run had 202 passed and one hygiene failure on an upstream public Windows path; the public fetcher now documents narrow path redaction instead of weakening the test.
