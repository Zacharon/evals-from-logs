# evals-from-logs

Test sets mined from real usage, not hand-written. That is the goal of the method.

**SYNTHETIC comparisons remain illustrative. A separate public human-conversation run is now available: [open the static demo](docs/index.html).** The owner has not supplied production logs. The pipeline is the deliverable. `--input` takes a real file later with no code change.

The code was written by an AI agent under the owner's direction. See [DIRECTION.md](DIRECTION.md) for the record. The public sample is attributed in [data/public/provenance.json](data/public/provenance.json); other demo data is synthetic.

## What it does

It takes a JSONL file of prompt and response logs and writes a draft eval suite:

| Stage | Function | Artifact |
|---|---|---|
| Dedupe (exact and near) | `dedupe.dedupe` | `01_dedupe.json`, ids only, no text |
| PII scrub | `pii.scrub` | `02_pii_scrub.json` |
| Cluster by intent | `cluster.cluster` | `03_clusters.json` |
| Sample representatives | `sample.sample` | `04_representatives.json` |
| Draft rubrics | `rubrics.draft_rubrics` | `05_rubrics.json` |
| Write suite | `suite.write_suite` | `06_suite.json` |
| Run suite through one adapter | `suite.run_suite` | `07_run_<model>.json` |

Every rubric is a **DRAFT that needs human review**. A rubric holds a required behaviour (answer, refuse, ask for details, escalate), terms a correct answer should mention, and forbidden patterns.

Logged responses are evidence, not truth. A response that looks broken is excluded, with the reason recorded. A term needs agreement across at least two distinct clean responses. Terms that appear in the test's own prompt are dropped, so repeating the question does not pass. That holds only for tests with content terms. A test with none checks only behaviour and forbidden patterns, and repeating the question can pass it: the echo control does so on the public run, and the counts are below.

## Run it

Python 3.11 or newer. CPU only. No API key needed.

```
pip install -r requirements.txt
python demo.py        # or: make demo
python -m pytest      # or: make test
```

`demo.py` regenerates the synthetic data, runs everything, writes `reports/`, and updates the table below. It exits non-zero if a negative control fails. Committed output is in [reports/synthetic_report.md](reports/synthetic_report.md) and [reports/sibling_report.md](reports/sibling_report.md).

To reproduce only the synthetic evidence in a scratch directory, run:

```
python demo.py --synthetic-out runs/synthetic-demo
python -m evals_from_logs report --dir runs/synthetic-demo/reports --json
```

This uses the generated fictional logs, the fictional hand-written baseline, and mock models. The generated data and reports go under the directory you supply. The summary includes the `SYNTHETIC` evidence label and the two negative controls.

```
python -m evals_from_logs mine --input <file> [--out DIR] [--drafter deterministic|llm] [--skip-invalid] [--json]
python -m evals_from_logs run --suite <file> --model mock-good|mock-bad|mock-echo|llm [--out FILE] [--json]
python -m evals_from_logs report [--dir reports] [--json]
python -m evals_from_logs review --suite <file> --id ID --decision accept|edit|reject --expected SHA256 --reviewer NAME --note TEXT [--rubric FILE] [--json]
python -m evals_from_logs gate --baseline <file> --current <file> [--json]
```

Each command prints text, or JSON with `--json`, from the same result. Errors are readable and exit non-zero.

## Input schema

JSONL in UTF-8, one object per line. This is the exact format `--input` accepts:

```json
{"id": "abc-1", "ts": "2026-01-31T09:00:00Z", "source": "my-app", "prompt": "user text", "response": "model text"}
```

| Field | Type | Required | Notes |
|---|---|---|---|
| `id` | string | yes | Unique across all input files |
| `prompt` | string | yes | Must not be blank |
| `response` | string | yes | May be empty. It is then treated as a bad response |
| `ts` | string | no | Kept out of the analysis |
| `source` | string | no | Copied into the scrub artifact |

Other fields are ignored. A bad line stops the run and names the file and line, unless you pass `--skip-invalid`. Text that cannot be stored as UTF-8, such as half of an emoji, counts as a bad line. `--input` takes several files.

Use opaque IDs and non-sensitive source labels. These values are carried into artifacts as provenance, and the pattern scrub covers prompt and response text.

### Using real logs

```
python -m evals_from_logs mine --input data/private/my_logs.jsonl
```

Output goes to `runs/<name>/`. Both `runs/` and `data/private/` are git-ignored. Then:

- Read the rubrics and fix them. This is the point of the tool, not an optional step.
- Run with `--model llm`. The mock models know only the fictional product, so their scores on your logs mean nothing.
- Expect no coverage or clustering scores. Those need ground truth, which real logs do not have. To get a before and after on real logs, a person has to label the intents.
- Check the scrub yourself before sharing any artifact. The patterns miss things (see below).

## Model adapter

There is one interface, `Model.complete(prompt) -> str`, in `evals_from_logs/models.py`.

| Name | What it is |
|---|---|
| `mock-good` | Keyword rules over [baseline/product_description.md](baseline/product_description.md). It never sees a rubric or a log |
| `mock-bad` | Confident, wrong, leaks fake data, obeys injections |
| `mock-echo` | Repeats the prompt. A control for rubrics that a parrot could pass |
| `llm` | OpenAI-compatible chat completions over the standard library |

Set `LLM_BASE_URL` (for example `http://localhost:11434/v1`), `LLM_MODEL`, and `LLM_API_KEY` if the endpoint needs one. There is no default provider. `--drafter llm` uses the same slot to revise drafts. Its output stays a draft.

The first successful LLM smoke check was run on a small subset against a small local Ollama model, to check the wire format with `scripts/live_smoke.py`. No score is claimed from it. See DIRECTION.md. The demo and tests never call a real model.

## Results on SYNTHETIC data

The table is written by `demo.py`. Detail is in [the report](reports/synthetic_report.md).

<!-- numbers:start (written by demo.py, do not edit by hand) -->
| Measure (SYNTHETIC data) | Result |
|---|---|
| SYNTHETIC records / true intents | 204 / 35 |
| Clusters chosen with no labels (k) | 39 |
| Clustering ARI, prompts + responses | 0.9186 |
| Clustering ARI, prompts only | 0.2607 |
| Shuffled-label control, mean ARI | -0.0013 |
| Hand-written by label: tests, intent coverage, traffic coverage | 25, 57.1%, 88.7% |
| Mined by label: tests, intent coverage, traffic coverage | 59, 94.3%, 98.5% |
| Mined by label, same test count as hand-written | 25, 65.7%, 90.7% |
| Hand-written by mechanical mapper | 25, 54.3%, 86.8% |
| Mined by mechanical mapper | 59, 42.9%, 72.1% |
| Mapper agrees with labels: mined tests / hand-written tests | 44.1% / 88.0% |
| Random logs, same count as mined: intent coverage | 67.1% |
| Random logs, same count as hand-written: intent coverage | 43.6% |
| Held-out intent coverage, mined (mean of splits) | 74.8% |
| Held-out intent coverage, hand-written (mean of splits) | 72.0% |
| Held-out traffic coverage, mined (mean of splits) | 85.7% |
| Held-out traffic coverage, hand-written (mean of splits) | 89.0% |
| mock-good / mock-bad / mock-echo pass rate, mined suite | 83.0% / 1.7% / 18.6% |
| Non-refusal tests with no content terms | 14 of 59 |
| Fake PII removed | 15 of 17 |
| Cluster behaviour matches the expected behaviour of its main intent | 36 of 39 |
| Test behaviour matches its own source prompt | 54 of 57, with 2 left for a human and counted in pass rates |
| Bad responses flagged: precision / recall | 90.6% / 76.3% |
| Rubric terms found only in bad responses: consensus / naive control | 4.7% / 13.0% |
<!-- numbers:end -->

### How to read this

**Coverage** is the share of true intents with at least one test. **Traffic coverage** is the share of log records whose true intent has at least one test. Hand-written tests were committed before the logs or the pipeline existed.

**The comparison is an illustration, not a measurement.** The hand-written set was authored by the same AI to play the role of a typical hand-written set, and that AI then wrote the generator. A real team may do better or worse. Every intent the hand-written set misses is in the generator's rare tier, which is partly built into how the data was written. The gap is smaller by traffic than by intent count. On the held-out check the two are close, and by traffic the hand-written set is slightly ahead, because a suite mined from less data misses some mid-tier intents that the hand-written set has. That is the least flattering result here, and it is the closest to how a mined suite would meet future traffic.

**The planned mapping failed.** The plan was to map every test to an intent with one mechanical rule, nearest labelled log prompt. On that measure the mined set scored *below* the hand-written set. The mapper turned out to be unreliable, above all on mined tests, as the agreement row shows. So the label rows use each mined test's source record and a documented map for hand-written tests, written after that first result. Both views stay in the report. You should weigh the fact that the rule changed after the first result.

**Clustering leans on responses.** With prompts only, TF-IDF cannot link different wordings of the same question, and ARI is low. Blending in response text raises it a lot, but generated responses track intents more closely than real ones may. Treat the prompt-only row as the pessimistic reading. Nothing here predicts a real-log result.

**Clusters do better than random sampling here.** Compare the mined rows with the random rows of the same size. Random logs are the cheap alternative, so this is the comparison that says whether clustering earns its place.

**Mock pass rates are not model quality.** The mock models were written by the same AI, from the same product facts as the generated answers. The gap shows that the suite can tell a bad model from a good one. It says nothing about a real model.

## What it does NOT do

- It has processed public crowdsourced human conversations, not owner production usage.
- It does not judge truth. The grader checks keywords, behaviour patterns and forbidden regexes. A wrong sentence that uses the right words passes.
- It does not produce trustworthy rubrics without review. They are drafts.
- It does not guarantee privacy. The scrub is a pattern filter.
- It does not measure coverage on real logs. That needs labels.

## Known limits

- **A shared wrong answer reaches the draft.** If most logged responses repeat the same wrong fact, consensus accepts it. The generator plants this case on `double_charge`, and the report shows the terms that got through.
- **Weak tests exist.** Tests with no content terms check only behaviour and forbidden patterns. Some pass when `mock-echo` repeats the prompt. The count in the table excludes refusal tests, which deliberately have no content terms.
- **Bad-response detection is partial.** Invented facts that read normally are mostly not flagged. The consensus rule, not the flag, is what keeps them out.
- **The scrub misses bare names** such as "this is for" followed by a name, and it leaves order numbers in place.
- **Rare intents can be missed.** A rare prompt can merge into a nearby cluster and lose its own test.
- **English only.** The stopwords and the behaviour patterns assume English.
- **Scale.** Clustering tries every k and holds a full distance matrix. It suits hundreds of records, not millions.
- **Dedupe runs before the scrub**, so a retry with an added email or phone number may not merge. Most missed duplicates in the report are this case. Dedupe scores only the first member of each group with overlapping shingles. Heavy overlap can still lead to quadratic work.

## What I'd do next

1. Run it on the owner's real logs, and replace this section with what broke.
2. Have a person review a sample of rubrics, and measure how many survive.
3. Try small local embeddings for prompt clustering, to reduce the reliance on responses.
4. Hand-label intents on the real logs, to get a coverage comparison that is not self-authored.

## Public-conversation run

<!-- public-numbers:start (written by scripts.build_public_demo) -->
The public run has 300 records with 300 distinct English human-written root prompts, 300 dedupe groups (0 exact and 0 near duplicates), 156 clusters (72 singletons), 169 draft tests, 28 excluded responses and 89 thin non-refusal drafts. Echo passes 84/169 (49.7%), with 0 model errors. This exposes weak checks; it does not establish accuracy or coverage.

Selection: seeded SHA256 ordering, seed 20261111, 300 of 3634 eligible distinct root texts; one separately hash-selected direct human reply per prompt. No source-order or answer-rating selection. Upstream absolute Windows paths replaced: 2. The pinned revision and Apache-2.0 attribution remain in provenance.json.

No completed real-model score is available. The installed `gemma2:2b` on Ollama 0.34.2 was attempted, but inference was unavailable (could not reach LLM endpoint at http://localhost:11434/v1: timed out); see reports/public/model_attempt.json and the preserved incomplete-attempt logs. No resident model was stopped or unloaded.
No human rubric grading, labelled intent coverage or owner production-log result is claimed.
<!-- public-numbers:end -->

[docs/index.html](docs/index.html) shows this run as a static page. It is a local file: clone the repository and open it in a browser. GitHub shows its source instead, and no hosted copy exists.

Fetch the pinned public sample with `python -m scripts.fetch_public`; rebuild its pipeline, echo control, transcript, summary and page with `python -m scripts.build_public_demo`. The rebuild makes no network or model request and checks any stored model evidence against the suite SHA256. Run `python -m scripts.run_public_model` explicitly to retry the installed local model (256 output tokens, 120-second request timeout, a separate 15-second preflight). The cap can truncate answers and affect grades. This runner uses the same model adapter and grader and never pulls, stops or unloads a model. See [60-second script](docs/DEMO_SCRIPT.md) and [captured transcript](docs/TRANSCRIPT.txt).

`scripts.run_public_model` needs a local Ollama server. Without one it prints an error, exits 1 and writes no record.

## Review and regression gate

Review locally with `python -m evals_from_logs review --suite FILE --id ID --decision accept|edit|reject --expected SHA256 --reviewer NAME --note TEXT [--rubric FILE] [--json]`. Inspect the suite first; edit supplies a full replacement rubric. Rejected tests are skipped by run. Decisions and before/after snapshots persist atomically in the suite. Reviewer names are unauthenticated local labels; agents must not impersonate a human reviewer. Back up suites before editing; simultaneous writers are not locked.

- `--expected` is the SHA256 of the suite file as you inspected it. `sha256sum FILE`, `certutil -hashfile FILE SHA256` or PowerShell's `Get-FileHash FILE` gives it, and either letter case is accepted. Each recorded decision prints the next value.
- A blank `--reviewer` or `--note` is refused.
- A decision rewrites the suite in the layout `mine` wrote, so a diff shows the reviewed test and the new history entry, not the whole file.
- `mine` refuses to write into a folder whose suite holds review decisions, because that would erase them. Choose another `--out`, or move the reviewed suite. The same check stops `demo.py` and `scripts.build_public_demo` if a committed suite under `reports/` has been reviewed, so review a copy of those.
- `run` reports how many rejected tests it left out, as `skipped_rejected` in JSON and a line in the text view. Rejecting a failing test raises the pass rate, so read the two numbers together.

Store a run with `run --out baseline.json`; compare with `python -m evals_from_logs gate --baseline baseline.json --current current.json [--json]`. A lower pass rate exits 1; equal rates exit 0. Test IDs must match; this does not fingerprint prompt/rubric contents, so keep the suite fixed.

## What broke and how it was caught

[DIRECTION.md](DIRECTION.md) preserves the record: prompt-only clustering fragmented intents; the mechanical mapper scored mined coverage below hand-written coverage; adding label-based measurement after seeing that result favours the method. Both measures remain visible. That owner decision remains open.

During this extension, the public export omitted root parent IDs (fetcher failed with KeyError); Windows default decoding failed on human text (explicit UTF-8 fixed it); pytest temp permissions required a fresh Workspace temp directory. These are builder findings, not owner corrections.

A review on 2026-11-20 ran the documented commands as written and found failure paths the tests had missed: a correct SHA256 in upper case was refused as stale, mining again silently erased review decisions, a run did not say it had skipped rejected tests, and three commands ended in a traceback, one of them on a log line holding half of an emoji. The list, the fixes and what is still open are in DIRECTION.md under "Review findings and fixes, 2026-11-20". That was a model review, not an owner review.

## Layout

```
baseline/           product description and hand-written suite (first commit)
data/               synthetic logs, sibling logs, ground truth (scoring only), public/ sample with provenance
docs/               static page for the public run, its transcript, verification notes
evals_from_logs/    pipeline, adapter, review, gate, CLI. scoring.py and evaluation.py use truth
scripts/            deterministic generator, optional live LLM check, public sample fetch, rebuild and model run
reports/            committed output of demo.py, and of scripts.build_public_demo under public/
tests/              stages, negative controls, CLI, review, gate, public sample, repository hygiene
```

MIT License. See [LICENSE](LICENSE).
