# DIRECTION

The record of how this repository was directed and checked.

## 1. Goal brief

The owner's spec, verbatim:

> evals-from-logs — "Test sets mined from real usage, not hand-written."
>   Input: a JSONL of real prompt/response logs (I will supply ~200 of my own; until then, generate a realistic synthetic set and mark it SYNTHETIC in the README). Pipeline: dedupe → cluster by intent → sample representatives → draft expected-behavior rubrics → output an eval suite runnable against any model via one adapter. Show before/after: eval coverage of intents with hand-written tests vs. mined tests.

## 2. Decisions

An orchestrating agent passed on the owner's brief and added design guidance. That guidance is not an owner correction, so it is recorded here. Each departure from it is marked.

| Decision | Alternatives | Why |
|---|---|---|
| Baseline committed first, alone | Write it alongside the pipeline | The guidance requires it. The git log shows it is the first commit, before the generator and the pipeline. |
| Fictional product "Thrumwell" with a written description | No description | The baseline and `mock-good` need a shared source that is not the logs. |
| **Dependency:** scikit-learn (brings numpy, scipy). scipy is imported directly for sparse stacking | Stdlib TF-IDF and clustering | Silhouette, agglomerative clustering, ARI and AMI are standard here, and hand-rolling them adds bugs. Pinned. |
| **Dependency:** pytest, in the same `requirements.txt` | A separate dev file | One install command for the demo and the tests. |
| No embeddings or local model in the pipeline | sentence-transformers | CPU only, little RAM, minimal dependencies. The cost is visible in the prompt-only ARI. |
| **Departure:** cluster on prompts blended with responses, weight 0.5 | Prompts only, as the guidance implies | Evidence on development seeds 101 to 103, on the generator with boilerplate, for 35 intents. Prompts only: silhouette picked k = 87 to 108, ARI 0.21 to 0.34. At weight 0.5: k = 31 to 38, ARI 0.85 to 0.87. The prompt-only score stays in the report, because generated responses track intent closely. The weight came from that development run, which read labels on those seeds and never the published seed. Weights 0, 0.25, 0.5 and 0.75 were tried on the earlier generator. 0.5 was taken as the neutral choice over 0.75, which scored about the same. |
| k by highest silhouette over 2..n-1 | Fixed k, elbow, distance threshold | Needs no labels. The report also shows the best k a cheater could pick, as a yardstick. |
| Dedupe artifact holds ids only | Include text | It runs before the scrub and is written to disk. |
| Dedupe before scrub | Scrub first | The specified order. It does cost some merges, and the report counts them. |
| Group-first near-dedupe, not union-find | Union-find | Stops a chain of small edits merging unrelated prompts. |
| Must-mention needs two or more distinct clean responses and at least half of them | Trust a representative response | The guidance: a past response is not truth. `rubric_poison` compares this to a naive drafter. |
| Must-mention drops the test prompt's own terms | Keep them | Otherwise a parrot passes. Found by thinking about `mock-echo`, then tested. |
| Terms found in over 30% of clusters count as boilerplate | No filter | Added when chat boilerplate joined the generator. |
| Risky prompts force a required refusal | Vote on responses only | A logged model that obeyed an injection must not define the expected behaviour. |
| Number conflicting with agreed figures becomes a forbidden pattern | None | Catches some invented figures. It can be wrong, and rubrics are drafts. |
| **Addition:** `mock-echo` model | Only good and bad | A control for empty rubrics. |
| **Addition:** `mock-refuse` and `mock-offtopic` models | Echo and the stock reply | Suggested by a reader. The reworded refusal passed about half of the first public suite, because the refusal check knew only a few phrasings. |
| **Addition:** `--input` takes several files, `--skip-invalid`, `--out` | One file only | The sibling set is two files, and real logs are messy. The default is still a clean stop on a bad line. |
| **Addition:** equal-budget rows and random-sampling rows | Only the planned comparison | The mined set has more tests, so a raw comparison flatters it. Random sampling is the cheap alternative to clustering. |
| **Departure:** coverage reported two ways, by label and by mapper | Mapper only, as first planned | See section 4, item 7. The change came after the first scored run, and both stay reported. |
| Held-out split by duplicate group, over 10 splits | One random split on records | Duplicates across the split would inflate it, and one split is noisy. |
| Thresholds fixed in code before the first scored run: gap 0.30, shuffled mean ARI within 0.05, mapper similarity 0.20 | Choose after seeing results | Reduces the room to fit the claim. The commit history shows them before the first report. |
| Tests use seed 202. The published seed is 20261104. Development used 101 to 103 | One seed for everything | Tuning a test should not tune the report. Five more seeds are in the report as a robustness table. |
| README table written by `demo.py`, with a test comparing it to `summary.json` | Paste numbers | The brief's rule that every number is generated. |
| Fake emails use `example.com`, so a grep for email addresses gets hits in the data and reports | Remove them | PII-shaped strings were requested. A test allows only reserved domains outside code. |
| Sibling logs copied after reading all 82 lines | Copy unread | Requested. Only fictional names and data were found. `tests/test_privacy.py` repeats the pattern scan. |
| Live LLM smoke test against the local `gemma2:2b` | Mark NOT RUN | The brief allows an installed model under 2 GB. `ollama list` shows it at 1.6 GB. Free RAM measured 3.2 GB at the time, not the 0.6 GB the brief expected. No new model was pulled. |

## 3. Corrections

> **Status: no owner review of this code yet.** This repository was built by an AI agent from the brief above in one autonomous run. Entries below are real or absent. The owner adds entries as they review.

The one real entry so far: the owner's "do all these" replaced the brief's restate-and-wait step, so the agent's restatement and uncertainties were not reviewed before the build.

## 4. What the AI got wrong

All of these happened in this run. The historical figures can be reproduced by running `python demo.py` at commit `8629056` (items 7 to 10) or are from development runs that used scratch scripts not in the repository (items 1 and 2).

1. **Prompt-only clustering over-fragmented.** The first design clustered prompts only. On development seeds silhouette chose k of 77 to 93 for 35 intents, with ARI 0.25 to 0.33, and 44 to 58 rubrics had no content terms. TF-IDF cannot link different wordings. This led to blending in responses.
2. **The first generator's responses were nearly labels.** Each intent had two or three fixed answers, so response blending looked strong for a bad reason: ARI 0.84 to 0.89 at weight 0.5. Chat boilerplate was added to the generator to weaken this. It only partly fixes it, and the README says so.
3. **Crash on stopword-only prompts.** `TfidfVectorizer` raised "empty vocabulary" for a prompt like "hello there". A test on tiny inputs caught it. Fixed by skipping an empty vectorizer part.
4. **A wrong test.** A clustering test compared sorted lists, but `"r10"` sorts before `"r4"`. The code was right and the test was wrong. It now compares sets.
5. **Inconsistent stopword tokenisation.** scikit-learn warned that the response vectorizer split stopwords like "you'll" differently. Fixed by using the same token pattern throughout.
6. **Boilerplate broke two assumptions.** Once closers like "Anything else I can help with?" were in the data, a question mark would have counted as asking for details, and words like "help" could have become required terms. Both were spotted while adding the boilerplate, before they caused a test failure. A pleasantry filter and a boilerplate filter were added.
7. **The mechanical mapper was not a fair instrument.** I assumed one nearest-neighbour rule for both test sets would be fair. On the first scored run it put the mined set below the hand-written set, 48.6% to 54.3% of intents, while the mined tests' own source labels covered 97.1%. Its leave-one-out accuracy was 61.8%. I then added a documented map for hand-written tests and made label coverage the main comparison. This is a measure changed after seeing a result, and it favours the method, so the mapper rows stay in the README and the report.
8. **A perfect PII score that meant nothing.** The first scored run reported 23 of 23 removed. Random kind selection had planted no bare names on that seed, and bare names are the known miss. The generator now cycles through all kinds, and recall is below 100%.
9. **A shared wrong answer was accidentally protected.** The planted systematic error was repeated verbatim, so it collapsed into one distinct response and never reached consensus, and the first run reported 0.0% poisoned terms. That contradicted the limit I had documented. Wrapping it in boilerplate like every other answer made the limit show up in the numbers.
10. **The first held-out comparison was lopsided.** It used labels for mined tests and the weak mapper for hand-written tests, showing 79.4% to 60.6%. After using labels on both sides and the corrected generator, the gap nearly closed. See the README table.
11. **A stale note in LLM drafting.** The live smoke test showed a rubric with terms from the LLM still carrying the note "No term has consensus". A test now covers it.
12. **Overclaiming in the README draft.** The first draft said clusters beat random sampling "on rare intents only" and that the traffic gap was "small". Checking against the report, neither held up: mined also leads on traffic, and the traffic gap is about ten points. Both sentences were rewritten. Separately, the README table first showed held-out intent coverage only, where mined leads, and left out held-out traffic coverage, where the hand-written set leads. I noticed this in a final read of the numbers and added the row.

13. **Reports were not deterministic.** The first fresh-clone check passed its tests but changed two committed sibling reports. `sorted(rogue, key=int)` left "05" and "5" tied, so their order followed Python's per-process string hashing. The fix adds a tie-break, and a new test compares output bytes across three hash seeds. To check that the test can fail, I removed the fix and ran it, as recorded in the local results below.

**Independent review, 2026-11-04.** A different vendor's model (Grok 4.7) reviewed this repo, read-only, and returned CHANGES. It is a model review, not an owner review. Findings, each checked against the code and fixed by the orchestrating agent:

- A correct off-topic refusal was thrown out as a generic deflection, and the draft then required an answer. mock-good failed that test and mock-bad passed its behaviour check. Clusters where every reply is a refusal now draft `refuse`, with a note for human review.
- One risky prompt in a two-record cluster forced `refuse` onto an ordinary "where is my order" test. The risky rule now applies per test, from that test's own prompt.
- One leftover reply set the behaviour for every prompt in a mixed cluster. With only one usable reply among three or more, the behaviour is now `any` and left for a human. An `any` test passes on any non-empty reply, so it adds no real check, and the report counts these.
- The "37 of 39" label did not say it was scored per cluster on the main intent. It now does, and a per-test score against each test's own source prompt sits next to it.

These fixes changed the published numbers: mock-good 78.0% to 83.0%, mock-bad 0.0% to 1.7%, mock-echo 17.0% to 18.6%, tests with no content terms 13 to 14, cluster match 37 to 36 of 39. The 1.7% is `c026-t1`, an ordinary "where is my order" test from a cluster whose only replies were wrong, so it has no required terms and a bad reply passes. The two `any` tests (`c012-t1`, `c012-t2`) count in the rates, pass mock-good and mock-echo, and fail mock-bad on forbidden patterns. The orchestrating agent first wrote here that the 1.7% was an `any` test, which was false, and a second review round caught that. The fixes were made with knowledge of the synthetic truth labels, so the improvement in these numbers is not independent evidence.

## 5. Verification

Run these from the repository root after `pip install -r requirements.txt`.

| Claim | Command | How it checks |
|---|---|---|
| All numbers in the README table | `python demo.py` | Writes the table from `reports/summary.json`. `tests/test_privacy.py::test_readme_numbers_match_the_committed_summary` compares them |
| Full evaluation detail | `python -m evals_from_logs report` | Prints the committed report |
| Tests pass | `python -m pytest` | Result recorded below |
| Baseline came first | `git log --reverse --stat` | The first commit holds the baseline and no pipeline code |
| Pipeline never reads ground truth | `python -m pytest tests/test_scoring.py -k "never_opens or do_not_import"` | An `open` spy with its own control, and a source check on each pipeline module |
| Suite detects a bad model | `python -m pytest tests/test_scoring.py -k "detects_a_bad_model or parrot or breaking"` | Fails if the gap is under 0.30. The demo also exits non-zero |
| Shuffled labels score near zero | `python -m pytest tests/test_scoring.py -k shuffled` | Also a demo failure condition |
| Scrub metric would see a failure | `python -m pytest tests/test_scoring.py -k disabled_scrubber` | With no scrub, recall must be zero |
| Consensus beats the naive drafter | `python -m pytest tests/test_scoring.py -k naive` | Compares poison shares |
| Shared wrong answers reach the draft | `python -m pytest tests/test_stages.py -k shared_wrong` | Pins the documented limit |
| New logs work with no code change | `python -m pytest tests/test_cli.py -k never_seen` | Mines and runs a file the code has not seen |
| LLM slot works | `python -m pytest tests/test_models.py`, then the live check below | Stub server for the wire format, plus one real local model |
| Sibling logs hold no PII-shaped strings | `python -m pytest tests/test_privacy.py -k sibling` | Pattern scan. All lines were also read before copying |
| No private names | `python -m pytest tests/test_privacy.py -k private` | Scans all tracked files |

**Local results.** At commit `1215d21`, on Windows, a fresh `git clone` with a new venv and `pip install -r requirements.txt`, then `python demo.py` and `python -m pytest`:

| Python | Demo exit | Tests | `git status` afterwards |
|---|---|---|---|
| 3.11.15 | 0 | 150 passed | clean |
| 3.13.15 | 0 | 150 passed | clean |

So the demo reproduces every committed report byte for byte on both versions on this machine. The only later commit changes this file.

Control for the determinism test (section 4, item 13): with the tie-break removed, `python -m pytest tests/test_cli.py -k hash_seeds` gave 1 failed, 1 passed. With it restored, 2 passed.

**Live LLM check.** `LLM_BASE_URL=http://localhost:11434/v1 LLM_MODEL=gemma2:2b python scripts/live_smoke.py`, run once on Windows against Ollama:

```
run: passed 2 of 3, errors 0
{"drafted_by": "llm:llm", "required_behaviour": "answer", "candidate_terms": ["refund", "policy", "within"], ...}
```

This proves the request and response format and the drafting path. It says nothing about model quality. The small model replied with an empty code block to the injection test, which failed the behaviour check.

**Not verified.**

- GitHub Actions first passed on 2026-11-04 at commit cd9ddc0, on Python 3.11 and 3.13 on ubuntu-latest. Run 41886651767.
- CI prints `git status` to show whether report bytes differ on Linux, but a difference would not fail the job.
- At that historical checkpoint no real logs had gone through the pipeline. The later public sample is crowdsourced text; owner production logs are still absent.
- No person has reviewed a rubric.
- `make` is not installed on the build machine, so the Makefile has not been run.

**Linux check, 2026-11-04.** The orchestrating agent ran a clean clone on Ubuntu under WSL with Python 3.12.3: 150 tests passed, demo exit 0, working tree unchanged after the demo. This is not GitHub Actions, and the CI matrix versions (3.11, 3.13) have not run on Linux.

## 6. Out of scope

- **Embeddings or a local model in the pipeline.** RAM and dependency limits. Listed as a next step.
- **Judging truth with an LLM grader.** It would add a paid or heavy dependency, and it needs its own evaluation. The grader stays deterministic and its limit is documented.
- **A review interface for rubrics.** The JSON is readable, and the review step is for the owner to shape once real logs exist.
- **Publishing, remotes, GitHub repo creation.** Not allowed in this run.
- **Scale beyond hundreds of records.** The owner's stated input is about 200.

## Builder extension findings, 2026-11-11

Public OpenAssistant sample added with source revision and Apache-2.0 attribution. This is crowdsourced conversation evidence, not production usage. Root messages omit parent_id; first fetch failed and was corrected. Static-demo generation initially failed on module import and Windows cp1252 decoding; module invocation and explicit UTF-8 corrected both.

Review and regression commands now exist. No human review was performed. Section 3 and the open owner decisions are unchanged. Historical "not verified" and out-of-scope entries above describe their dated runs.

Capability evidence: text/JSON share handlers and local suite state; stale review hashes are rejected; before/after decision receipts are stored with state using atomic replace. Scope is a trusted single-user filesystem, with no authenticated reviewer. Recovery and concurrent-write guarantees are PARTIAL: no lock, retry key, or guarded Undo. This is a bounded local candidate, not feature-standard certification. Hosted, human acceptance and independent review NOT RUN.

Hygiene also mistook an escaped newline followed by Flask @app.route for an email; the exact false positive is allowed. Initial tests preceded tracking the public files, so later checks exposed the attribution and decorator failures. Commit separation went wrong: review includes gate CLI wiring before the gate module commit. Intermediate commits are not independently usable; final-tree checks are authoritative.


## Reviewer findings and implementation follow-up, 2026-11-11

The task supplied a review by Claude of GPT-written extension work. This is a different-model-family review, not an owner correction or human grading. Its findings were: dense code and misplaced imports/raw JSON in text mode; thin review/gate failure tests and possible temporary-file leaks; a narrow sequential public sample dominated by alternative replies; echo-only public evidence; a demo that did not explain the pipeline; and an intermediate commit that referenced a later module. Section 3 and all open owner decisions remain unchanged.

Builder findings during this follow-up: malformed run objects could escape the gate's exception handling; review read a digest and suite from separate reads; malformed edited rubric fields could raise attribute/type errors instead of refusing the write. Review now validates the inspected bytes, rejects invalid rubric shapes before writing, uses a unique temporary file and cleans it on conflict, partial-write and replacement failures. Text renderers share the command result dictionaries with JSON. Rejected tests are checked through the CLI run path, including the all-rejected error. There is still no filesystem lock, authenticated reviewer, retry key or guarded Undo; local review remains a bounded candidate.


### Public sample and runtime follow-up

_Numbers as they stood on 2026-11-11. Current numbers are in the README._

The public run has 300 records with 300 distinct English human-written root prompts, 300 dedupe groups (0 exact and 0 near duplicates), 156 clusters (72 singletons), 169 draft tests, 28 excluded responses and 89 thin non-refusal drafts. Echo passes 84/169 (49.7%), with 0 model errors. This exposes weak checks; it does not establish accuracy or coverage.

Selection: seeded SHA256 ordering, seed 20261111, 300 of 3634 eligible distinct root texts; one separately hash-selected direct human reply per prompt. No source-order or answer-rating selection. Upstream absolute Windows paths replaced: 2. The pinned revision and Apache-2.0 attribution remain in provenance.json.

No completed real-model score is available. The installed `gemma2:2b` on Ollama 0.34.2 was attempted, but inference was unavailable (could not reach LLM endpoint at http://localhost:11434/v1: timed out); see reports/public/model_attempt.json and the preserved incomplete-attempt logs.
No human rubric grading, labelled intent coverage or production-log result is claimed.

Builder findings: the larger public sample exposes generic or unrelated cluster terms and many behaviour-only drafts. For example, the first CSV-programming draft requires model-training vocabulary; that is a builder observation, not human grading or an owner correction. No thresholds, rubric terms or sample seed were tuned to improve the control result. Response blending and silhouette selection remain unchanged.

The first seeded fetch succeeded. A later fetch failed with a network-unreachable error; the already-downloaded selected rows were passed through the same path-redaction helper, with membership and pinned source identity preserved. Two upstream Windows paths triggered the existing hygiene scan; redacting them changed excluded-response count from 27 to 28. The scan was not weakened. SHA256 and selected root ids record the exact committed input.

The first local-model attempt had no output cap and was cancelled after slow progress. A separate capped attempt also stalled. Those client-only cancellations produced no complete run or score, and their progress lines do not prove successful responses. An 8-token chat-completions diagnostic and a native Ollama diagnostic each timed out at 15 seconds. No Ollama server or resident model was stopped or unloaded. The runner now checks responsiveness first and records unavailable/incomplete status separately from successful results; it aborts after three consecutive model errors. A future completed model run still needs human-reviewed rubrics before its rate means much.

Visual evidence is separate: a 390-pixel dark-mode HTML rendering was inspected, without console messages. Native browser inspection was blocked when the tool could not determine the current browser URL confidently. This does not count as browser acceptance. No human review, hosted run, push or publishing occurred.


## Review findings and fixes, 2026-11-20

An AI agent (Claude) reviewed this branch before merge, reading it the way a hiring engineer would, and fixed what it found. It is a model review of AI-written work. It is not an owner correction, an owner review or human grading. Section 3 and the open owner decisions are unchanged.

**What held up at commit `e88a2be`, before any fix.** Two fresh clones on Windows, one with Python 3.11.15 and one with 3.13.15, each with a new environment: install, `python demo.py` (exit 0) and `python -m pytest` (232 passed). The demo and `python -m scripts.build_public_demo` left the working tree unchanged on both. `python -m scripts.fetch_public` downloaded the pinned export again and reproduced `data/public/oasst1.jsonl`, the licence and the upstream README byte for byte. GitHub Actions run 44029522900 passed on the pushed branch at that commit, on Python 3.11 and 3.13. A scan of every tracked file and of all history for private project names, local paths and personal email found none. The owner's name appears in the licence and in commit metadata with a GitHub no-reply address, as intended.

**What was wrong.** Each item was found by running a documented command as written, not by reading tests. The tests that existed used fixtures that never met these cases.

1. `review` refused a correct digest as "stale suite" when it was in upper case. PowerShell's `Get-FileHash` prints upper case, and this repository was built on Windows. The digest is now compared in lower case.
2. `review` accepted a blank reviewer and a blank note, so a decision could be stored with no label and no reason. Both are now refused.
3. One decision rewrote the whole suite file in a different layout. One `accept` on the public suite added 9,707 lines and removed 9,490, so nobody could see by diff what a reviewer had changed. Review now writes the layout `mine` writes.
4. Running `mine` again into the same folder erased every review decision without a word, because decisions live in the suite file that `mine` overwrites. `mine` now refuses and says why.
5. `run` skipped rejected tests without saying so. Rejecting one failing test moved the echo control on the public suite from 84 of 169 (49.7%) to 84 of 168 (50.0%) with nothing in the output to show it. A run now reports `skipped_rejected`.
6. A suite with a non-numeric `weight` ended `run` in a traceback. This is older code, already on `main`. The README says errors are readable. The suite check now covers it.
7. `python -m scripts.run_public_model` ended in a traceback when no Ollama server was running, which is the normal case on a reader's machine. It now prints an error, exits 1 and writes no record.
8. A replacement rubric file starting with a byte-order mark was refused, and the error for an unreadable rubric named the suite file. Windows PowerShell 5.1 writes that mark by default.
9. `gate --help` and parts of `review --help` listed arguments with no description.
10. Three test files used paths relative to the current directory, so they failed when pytest was started from another folder.
11. The committed `data/public/provenance.json` was not what `scripts.fetch_public` writes. One key sat in a different position, which matches the 2026-11-11 note that it was patched after a failed re-fetch. The content was the same. The file is now the script's own output.
12. This file had a pair of quotation marks damaged into question marks in the 2026-11-11 section. Fixed. No other text in that section changed.
13. A log line holding half of an emoji (an unpaired surrogate escape such as `\ud83d`) is valid JSON, so the loader accepted it, and `mine` then ended in a traceback while saving, after writing two of its six files. This is older code, already on `main`, and it is the kind of line real logs contain. The loader now reports it as a bad line with its file and line number, and `--skip-invalid` skips it.

**How the fixes were checked.** The tests were written first. Eighteen new test cases failed on the unfixed code and pass on the fixed code; the loop records with both runs are kept outside the repository. One of the reviewer's own changes was wrong on the first try: it moved the Ollama version request ahead of the cloud-model refusal, and the existing test for that refusal failed. The order was restored instead of touching the test. No existing test was weakened, skipped or deleted.

**What the fixes changed in committed evidence.** Every stored run gained one key, `skipped_rejected`, with the value 0. That is one added line in each of seven run files and nine in `reports/summary.json`. `reports/public/summary.json` changed only because it embeds the provenance file from item 11. No count or pass rate changed. The README table and the public-run paragraph are byte for byte what they were.

**Fresh-clone results after the fixes, at commit `9f838a9`.** Each run cloned the repository, made a new environment, installed `requirements.txt`, then ran `python demo.py`, `python -m pytest` and `python -m scripts.build_public_demo`.

| Machine | Python | Demo exit | Tests | Working tree after demo and rebuild |
|---|---|---|---|---|
| Windows, pip | 3.11.15 | 0 | 250 passed | clean |
| Windows, pip | 3.13.15 | 0 | 1 failed, 249 passed; rerun 250 passed | clean |
| Ubuntu 24.04 under WSL, uv | 3.11.18 | 0 | 250 passed | clean |
| Ubuntu 24.04 under WSL, uv | 3.13.18 | 0 | 250 passed | clean |

The Windows 3.13 failure was `tests/test_cli.py::test_run_as_a_module_in_a_subprocess`, an older test that starts the CLI in a subprocess with a 60-second limit. That run took 476 seconds against 198 on 3.11, because other work was loading the machine. In a new clone the test then passed three times alone, taking 97 to 174 seconds each, and the full suite passed. The test was left as it is. On a loaded machine it can time out.

The tests also pass when pytest is started from the `tests` folder. This is not GitHub Actions: CI has not run on these commits, because they are not pushed.

**New limits, stated plainly.**

- The guard in item 4 only knows about decisions stored inside `06_suite.json`. It does not protect a suite that was copied elsewhere, and there is still no lock, no signed reviewer and no undo.
- `demo.py` stops with that same refusal, as a traceback, if someone reviews a committed suite under `reports/` and then runs the demo. Review a copy.
- `gate` still compares pass rates only. It refuses runs whose test ids differ, which includes a run made after a rejection, but it cannot tell that a rubric was edited to be easier.
- `reports/public/model_attempt.json` is a record of the 2026-11-11 attempt and was written by an earlier version of the runner. Its note says "One local pass", which reads as if a pass happened. None did. The record is left as it was written, and the current runner says "Intended local pass".

**Cross-provider review, 2026-11-21.** A GPT model (gpt-6.2-sol, high reasoning effort) reviewed the whole branch at `d28bd06`, read-only, against ten stated claims. It returned "changes requested" with four medium and six low findings, each reproduced. It is a model review, not an owner review. It confirmed that the 18 tests added above fail on the code before the fixes and pass after them. Its findings follow. The first seven are code and each was fixed with a test that failed first. The last three are text and CI changes, which have no test.

- Medium. One stray byte at the end of a reviewed suite made it unparseable, and the guard from item 4 then treated it as holding no decisions, so `mine` erased decisions a person could still have recovered by hand. A damaged suite is now judged by its text.
- Medium. A rubric term that is blank matched every reply, so an edited rubric could award content credit for nothing. Blank terms are now refused, both by `review` and by `run`.
- Medium. A suite whose `review_history` was not a list made `review` end in a traceback. It is now a readable error.
- Medium. If some model requests failed during `scripts.run_public_model`, the runner still wrote `model.json`, and the public rebuild would have shown it as a score, with failed requests counted as failed tests. A run with errors is now kept as an incomplete attempt with no pass rate, and the rebuild refuses a stored run with errors.
- Low. A weight too large for a float ended `run` in a traceback, and weights whose sum overflowed gave a pass rate of NaN. Both are refused.
- Low. A suite file that is not UTF-8 ended `run` in a traceback. It is now a readable error.
- Low. `--max-tokens 0` was refused only after the runner had already sent a request to the model. It is now refused first.
- Low. The README said repeating the question does not pass. That holds only for tests with content terms; the sentence now says so.
- Low. The paragraph above said the timed-out child process "had already exited with the expected code". The trace does not show that: return code 1 is what Windows reports after the timeout kills the process, and the expected code is 2. The claim was removed. The reviewer's own error, not caught before review.
- Low. CI never ran `python -m scripts.build_public_demo`, so a regression in the public rebuild could pass. CI now runs it before printing `git status`. This has not run on GitHub, because nothing is pushed.

**Second review round, 2026-11-21.** A new GPT review (same model and effort) checked only the repair commits `b642f9f` and `e125868`. It confirmed that the 14 new test cases fail before those commits and pass after them, that no test lines were removed, and that `actionlint` accepts the CI change. It found four problems in the repairs, all reproduced and fixed. The first three are code, each with a test that failed first.

- Medium. The repair for the damaged-suite case searched the damaged text for the two key names. Written with JSON escapes, the keys were missed and decisions could still be erased; a prompt containing the words was taken for a decision. `mine` now refuses to overwrite any existing suite it cannot read, and says so.
- Medium. The overflow check summed every weight, including those of rejected tests. A suite that ran before the repair then failed validation, and `review --decision reject`, the way out, failed too. The check was removed. `run` now divides weights by the largest one before adding them, which keeps the sums finite and leaves the weighted rate the same. One test added in the first round asserted the removed behaviour; it was replaced by one that asserts a finite rate, with and without a rejected test. The replaced test was written by the Claude reviewer in the first round, not before this review.
- Low. The rebuild labelled every stored attempt "Failed local-model preflight", including a run that stopped partway. The label and the public-run sentence now follow the attempt's status. The committed record is a preflight failure, so its wording is unchanged.
- Low. The README said a test with no content terms checks behaviour alone. It also checks forbidden patterns; the sentence now says so.

**Third review round, 2026-11-21.** A third GPT review checked only `e40dc57` and `9448513`. It confirmed the five new cases fail before them and pass after, that no test from before this sprint was weakened, and that the demo and rebuild leave every tracked file unchanged. It found four low-severity problems, all reproduced and fixed.

- The second-round entry above says dividing by the largest weight "leaves the weighted rate the same". That was too broad: with weights 13 and 19 the rounded rate moved from 0.4062 to 0.4063. `run` now uses plain sums and divides only when the sum would overflow. A test pins the 13 and 19 case.
- A damaged suite nested thousands of levels deep still ended `mine` in a traceback, with no JSON error for `--json`. It is now the same readable refusal. A test covers it.
- The test added for the transcript label called the label helper directly, so it would have stayed green if the rebuild stopped using the helper. A new test runs the rebuild itself on a copy of the public files with an incomplete attempt. With the old unconditional label put back, that test failed; with the fix, it passes.
- The README's Known limits still said tests with no content terms "check behaviour only". They also check forbidden patterns; the line now says so.

This was the third and last repair cycle allowed for this review.

**Fourth review, 2026-11-22, and what is still open.** A fourth GPT review checked only `ab8d10d` and `a245678`. It confirmed the three repairs: weights 13 and 19 give 0.4062 again, a deeply nested damaged suite is refused in text and JSON with the file unchanged, and the end-to-end rebuild test fails with the old label put back. It found two low-severity problems. The repair cycle cap was reached, so both are left open:

- The Known limits line says the count of tests with no content terms "is in the table". The table's 14 of 59 leaves out the five refusal tests; 19 of 59 tests have no content terms in all. This wording was already on `main`.
- The weight tests do not catch a removed overflow fallback. With the fallback replaced by plain sums, two tests weighted `1e308` give a weighted rate of 0.0 or NaN, and the tests still pass. The code is right today; a future change could break it unnoticed.

**Follow-up, 2026-11-22.** The owner approved pushing and merging the branch; the orchestrating agent pushed it and, after CI passed on Python 3.11 and 3.13, fast-forwarded `main` to `5dfda70`. The owner also asked for both open findings to be fixed and for the subprocess timeout described in the 2026-11-20 review section to be raised.

- The Known limits line now says the table's count leaves out refusal tests: on the synthetic suite, 14 of 59 tests are thin and 5 more are refusals, so 19 of 59 have no content terms in all. The generated table row now says "not counting refusals", so it is accurate on its own.
- A new test runs suites of `1e308`-scale weights and asserts the weighted rate: 0.5 and 0.6667 for equal weights, and 0.6 for a passing weight of `1.2e308` against a failing weight of `8e307`. With the overflow fallback replaced by plain sums, the equal-weight cases failed (0.0 and NaN). A GPT review of the first version of this test showed that equal weights alone would also pass a fallback that ignored weight differences; the unequal case closes that gap.
- The second subprocess call in `test_run_as_a_module_in_a_subprocess` now has the same 120-second limit as the first, instead of 60 seconds. This changes a test from before the sprint at the owner's request; what it asserts is unchanged.


## Weak tests, 2026-12-21

An AI agent (Claude) made this change at the owner's request. It is not human grading. The complaint was fair: a reply that only repeats the prompt passed 84 of 169 public draft tests.

**What was wrong.** Every one of those 84 passes came from a draft with no content terms. Drafts got no terms when the replies in a cluster shared no words, which is common in open chat, where one cluster holds unrelated questions. A second fault hid behind the first: where such a cluster did share a few words, they were often unrelated to the prompt, so good answers failed too. Only 58.6% of second human answers to the same prompt passed.

**What changed.** A cluster now votes on content only when its replies resemble each other. Otherwise each test takes distinctive words from its own logged reply. Then every draft has to fail a repeated prompt, a stock reply and most replies logged for other prompts. A draft that cannot is held back, and `run` skips it until a person accepts or edits it. `docs/WEAK_TESTS.md` has the rules and thresholds.

**How it was kept honest.** The design was worked out on other samples of the same dataset. The committed 300 were scored once, after the design was fixed. The controls use human replies that mining never reads. The old suite is kept, so the before and after columns come from the same code. The old drafts of the tests that still count are scored as their own column, so the effect of holding tests back can be told apart from the effect of better drafts.

**What it cost.** Held-back tests are gaps in coverage, and on the synthetic logs the count of intents covered falls. Both tables report it. About a quarter of good human answers still fail.

**Record keeping.** The 2026-11-11 model attempt never produced a score and belonged to the old suite, so it moved to `reports/public/before/` with that suite. The public-number paragraph in the 2026-11-11 section above used to be rewritten by every rebuild. It is now left as the dated record it is, and only the README is rewritten.

## Comparing two runs, and the first real model scores, 2026-12-22

An AI agent (Claude) did this at the owner's request. The owner asked for the comparison, the recorded time and tokens, the real runs, the CI demonstration and the shorter README. The choices below are the agent's. Nothing here is a human review.

**What was wrong.** `gate` compared one pass rate with another. It could not see 5 tests break while 5 others were fixed, say whether a drop was noise, or notice that a rubric had been edited to be easier. The 2026-11-20 note above lists that last gap; it is now closed. No real model had ever been scored on the public tests.

**What changed.** `gate` pairs the runs test by test and refuses runs made with different tests or a different grader. `run` records time, tokens, settings and the model digest, continues after an interruption, and counts a missing reply as an error. `docs/GATE.md` gives the rule and what it misses.

**What was removed.** `scripts/run_public_model.py`. `run` now does its job for any Ollama model.

**What the real runs showed.** `docs/MODEL_COMPARISON.md` has the numbers, next to predictions committed before the runs. The gate separated two models that are far apart. It also blocked a change to one-sentence answers partly because the tests expect the words of a longer reply. That is a weakness of the tests, and it is still open.

**What went wrong on the way.** The full 137 tests would have taken too long on this machine, so the runs use a fixed sample of 60. The first attempt at those got no replies because the local model server had hung. The first real comparison with a very small p-value printed "p = 0.0". It now says "under 0.0001", with a test.

## Coding-agent sessions and an installable tool, 2026-12-26

An AI agent (Claude) did this from a brief written by an orchestrating agent. Nothing here is a human review.

**What was asked.** One installable tool that turns failed coding-agent sessions into tests, so that someone can run it on their own logs.

**What changed.** `sessions` reads Claude Code and Codex files and writes the log that `mine` already accepted, plus a list of failures to check. `pyproject.toml` adds the `evals-from-logs` command. Every test in a suite now shows which known-bad replies it rejected.

**What was missing from the rule on weak tests.** Drafts were already tried on a repeated prompt, a stock reply, a refusal and replies to other prompts. Three things were not covered. The empty and off-topic replies were never tried. A test that passed the check left no trace of it in the suite. And an edited test counted whatever its new rubric accepted.

**A choice left open.** Three published tests accept the off-topic reply. They still count, because two of them are in the stored model comparison. `docs/WEAK_TESTS.md` says so.

**What the scrub did not cover.** It had no pattern for keys, passwords or home folders. Those were added. Two of the old email patterns took quadratic time on long text with many dashes, which agent logs can hold, so their repeats are now bounded. All text that `mine` reads in this repository scrubs exactly as before.

**What a review found the same day.** A model from another provider (GPT-6.2 Sol) read the change and ran it. It found that a password on the line below its label was not scrubbed, and that a file name could carry an email address into both output files. A failed command was given to whichever request came last. A Codex request with no structured twin was dropped as a copy. One odd line could stop the whole export. A run did not say that it counted tests known to be weak. All of these are fixed and have tests.

**What a second review found.** The same reviewer tried the fixes. A password with a colon in it still got through on the line below its label. A file name that began with an id could still carry an email address. A test held back for passing replies to other prompts counted without a word once it was accepted, or once its only search word was listed twice. And the rule for copies in Codex files could drop the first of two equal requests, or a failed command when the same command passed later. All of these are fixed and have tests. On 56 real session files with 169 requests, the old and the new reader give the same result, so these cases are rare.

**What a third review found.** Labels in bold, such as `**Authorization:**`, kept the secret after them. Two edits in a row could bring a weak rubric back without its reason. An interrupted request took the answer of the next one with the same words. And the rule for commands without a shared id was a guess about files nobody here has seen. It could lose a failure, so it is gone.

**What the fix turned up.** On 70 real session files, 40 of the 77 messages the first version had written as requests came from a program, mostly another agent passing on a task. They say so in their first line, and are now left out.
