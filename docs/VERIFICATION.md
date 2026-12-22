# Local verification - 2026-11-11

This is a dated record. The suite it describes was replaced on 2026-12-21 and is kept in [reports/public/before](../reports/public/before/06_suite.json). Linked files outside that folder now hold the newer run. See [WEAK_TESTS.md](WEAK_TESTS.md).

The current public run is crowdsourced human text, not owner production usage. All rubrics remain drafts. No actual human grading has happened. Historical synthetic checks remain in DIRECTION.md; their results are separate.

## Current evidence

Commands run from the repository root on Windows with the existing Python 3.11 venv:

| Check | Result and artifact |
|---|---|
| `.venv/Scripts/python.exe -m scripts.fetch_public` | First seeded download succeeded at the pinned revision. A later re-fetch failed with network unreachable; the downloaded selected rows were redacted locally by the same helper. Provenance stores export/sample SHA256, selection seed, root ids and the transformation. |
| `.venv/Scripts/python.exe -m scripts.build_public_demo` | Mines committed input, runs echo, checks any stored model evidence against the suite digest, and regenerates the page, transcript, summary and public-number paragraphs. No network or live model request. Counts are in [mine.json](../reports/public/mine.json) and [summary.json](../reports/public/summary.json). |
| Public input and pipeline | 300 distinct English human root prompts, one reply each; selected from 3,634 distinct eligible texts (3,670 root ids). 300 groups, zero exact/near duplicates; 156 clusters, 72 singletons; 169 tests, 89 thin non-refusal tests; 28 responses excluded. |
| Echo negative control | 84/169 passed (49.7%), zero model errors. This exposes weak draft checks, not model quality. See [echo.json](../reports/public/echo.json). |
| Gate on echo versus itself | Exit 0 with equal rates, in the [captured rebuild transcript](TRANSCRIPT.txt). Lower, equal and improved rates, mismatched suite/test identities and malformed/empty/missing files are covered by focused CLI tests in both output modes where applicable. |
| Review/gate core | `.venv/Scripts/python.exe -m pytest tests/test_review.py tests/test_gate.py -q -p no:cacheprovider --basetemp=runs/test-review-gate-02`: 50 passed before later added shape checks. Includes unknown id, stale digest, missing/extra edit file, invalid rubric refused without mutation, rejected/all-rejected run paths, and temp cleanup after conflict/partial write/replace failure. |
| Full tests before core commit `fd5ead5` | `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --basetemp=runs/test-core-02`: 203 passed in 136.71 seconds. |
| Final full suite | `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --basetemp=runs/test-final-01`: 232 passed in 56.64 seconds. New artifacts were tracked before the hygiene checks. |
| Public/refusal/adapter focused checks | `.venv/Scripts/python.exe -m pytest tests/test_public_model.py tests/test_public_demo.py tests/test_public_sample.py tests/test_gate.py tests/test_review.py tests/test_models.py -q -p no:cacheprovider --basetemp=runs/test-public-01`: 96 passed in 9.06 seconds. These use fixtures, not live inference. |

The selection rule is seeded SHA256 ordering of eligible root ids, collapse identical casefolded whitespace-normalized prompts, take 300, then choose exactly one direct human reply per root by a separate seeded hash. Both messages must be English, non-synthetic, non-deleted and nonempty. No source-order or answer-rating selection. Two upstream absolute Windows paths are replaced after selection; this does not change membership. Seed, pinned revision and Apache-2.0 attribution are in [provenance.json](../data/public/provenance.json).

## Local model: attempted, no complete score

Ollama 0.34.2 listed resident `gemma2:2b`, 2.6B Q4_0, digest `8ccf136fdd5298f3ffe2d69862750ea7fb56555fa4d5b18c04e3fa4d82ee09d7`.

- The unbounded-output attempt was cancelled after slow progress. It produced no run file or score. [Original attempt log](../reports/public/before/model_attempt_1.txt).
- A separate attempt used a 256-output-token cap with the existing adapter and deterministic grader; it also stalled and was cancelled. Progress lines do not establish successful responses. [Capped attempt log](../reports/public/before/model_attempt_2.txt).
- Chat-completions and native Ollama diagnostics each timed out at 15 seconds. The final runner preflight also timed out: exit 1, [structured unavailable record](../reports/public/before/model_attempt.json). This is unavailable inference, not a zero pass rate.
- Only this task's Python clients were cancelled. No model was pulled, stopped or unloaded, and the Ollama server was not restarted.
- The explicit retry command is `.venv/Scripts/python.exe -m scripts.run_public_model`. It requires a locally installed model, excludes cloud models, sends no API key, runs an 8-token/15-second preflight and records failures separately. Suite requests use temperature 0, a 256-token cap and 120-second timeout; three consecutive model errors abort. Truncation can affect grades. Tests cover unavailable, successful, cloud-refusal and repeated-error fixture paths.

## Visual verification

PASS: generated HTML rendered at 390 CSS pixels in dark mode; readable stacked stages, wrapped prompt/rubric text and visible limitations; no console messages. This is a rendered HTML preview, not physical-device or human acceptance.

Native browser inspection could not complete. The shared preview rejected the local URL: `Invalid preview URL (unsupported-protocol: file:)`. The fallback reported `The browser access host is unavailable`, and native inspection then stopped because it could not determine the current browser URL confidently enough to enforce policy. No safeguard was bypassed. No ordinary-browser acceptance is claimed.

The static page has inline CSS, local links and no JavaScript, remote fonts or dependencies. Model success links appear only with a matching completed run; failed attempts link to their own record. Public prompt text is HTML-escaped. The page shows first-in-suite content, thin and refusal drafts rather than choosing examples by their model outcomes.

## Failure record

- The baseline `.venv/Scripts/python.exe -m pytest -q` failed here: 128 passed and 27 setup errors from Windows temp permissions, plus cache warnings. The first focused basetemp run also failed because `runs/` did not yet exist. Creating that ignored parent and using a fresh basetemp fixed setup.
- A later full run had 202 passed and one hygiene failure on an upstream public Windows path. Path redaction fixed the fixture; the hygiene rule was not weakened. Redacting those paths changed the excluded-response count by one, so reports were regenerated afterwards.
- A direct html_preview path call was refused for this permission profile. Passing the same generated HTML inline worked.
- The first new sampler/renderer scripts introduced no external dependencies. The sampler no longer calls an unused metadata endpoint or reassigns the pinned revision. No UTF-8 BOM remains in the four reviewed Python files.
- History note: commit `0189202` wires the gate module before `27ba9c8` adds it; history is preserved, so those intermediate commits are not independently usable.

## Capability evidence and remaining gates

The documented local capabilities are `review` (suite path, test id, decision, expected SHA256, reviewer label, note, optional full rubric -> saved decision/revision), `gate` (two stored runs -> comparison verdict), and the public sample/rebuild/model scripts. Human CLI text and agent JSON invoke the same commands, validation, files and grader. Review is a local write; gate reads evidence. Fetch/build write local public artifacts; model retry calls only local Ollama.

| Feature-standard gate | Status and local evidence |
|---|---|
| 1 Shared capabilities | PASS for the local CLI: paired text/JSON tests and the same core handlers. |
| 2 Shared state | PASS for local suite files: CLI receipt/saved bytes and rejected-test run tests; reload uses the same files. |
| 3 Scoped authority | PARTIAL: trusted single-user filesystem only; reviewer labels are unauthenticated. No cross-user service or human-approval attestation. |
| 4 Human usability | PASS for AI-disabled CLI workflows and readable errors, by automated invocation; human acceptance NOT RUN. Static page rendering checked separately. |
| 5 Visible supervision | PARTIAL for review: inspect file and expected digest, decision note and before/after receipt; no running-job cancellation UI or authenticated human takeover. Gate has no writes, so NOT APPLICABLE there. |
| 6 Safe recovery | PARTIAL: stale digests and injected write/replace/conflict failures preserve the right file and remove unique temp files. No lock, retry key or guarded Undo; a final-check/replace race remains. Gate is read-only: NOT APPLICABLE. |
| 7 Receipts | PASS for local review file/state snapshots in one replacement; unauthenticated actor limitation remains. Model attempt failures are separate from completed runs. Gate is read-only: NOT APPLICABLE. |

This is a bounded local candidate, not feature-standard certification or release closure. The supplied Claude review of GPT-written work is recorded as reviewer findings in DIRECTION.md; no additional independent agent review was run.

NOT VERIFIED: a complete real-model score on the public suite; rubric correctness; labelled coverage/clustering accuracy; private production logs; human grading/acceptance; ordinary-browser and physical-phone behaviour; current hosted CI/Pages; a fresh-clone or Linux run of this changed tree. No push, visibility change or publishing occurred.

Open owner decisions remain unchanged: accepting the changed-measure framing, supplying private production logs, and personally reviewing rubrics. DIRECTION section 3 was not edited.

Additional artifact checks: a second public rebuild was byte-identical across 16 artifacts/records; 17 local HTML links/anchors resolved; no script tags; the four reviewed Python files have no BOM; DIRECTION section 3 matches main exactly. A search for the old public figures found only historical synthetic figures, regex bounds, walkthrough timestamps and explicitly recorded failures, not a current claim about the replaced sample.
