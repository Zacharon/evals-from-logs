# Evals from logs architecture

This map covers the 97 tracked paths at `5dfda70` by first-party module and artifact family, plus the changes in the architecture worktree. [DIRECTION.md](../DIRECTION.md) owns the original brief, owner decisions, and review history. [VERIFICATION.md](VERIFICATION.md) owns the earlier evidence. Public and sibling artifacts are mapped from filenames, producer code, test source, and existing documentation.

## Requirements and data flow

- Accept one or more UTF-8 JSONL files with unique IDs and a prompt and response. Reject bad lines by default. `--skip-invalid` records their locations. An empty input or a file-level failure stops mining.
- Group retries, scrub known PII patterns, infer clusters without labels, and sample examples. Logged replies inform draft rubrics. Corpus origin, draft status, and any later local review are separate facts.
- Compare hand-written and mined coverage with hidden labels on fictional data. Keep the mechanical mapper result, the subsequent label-based comparison, equal-budget and random controls, and held-out results. Public human-authored examples lack labelled coverage or human rubric grading.
- One model interface supports offline mock controls and optional provider access. Mine, run, report, review, and gate share core logic across CLI text and JSON. Files are the persistent state.

```
JSONL -> logs -> pipeline -> dedupe -> pii -> cluster -> sample / rubrics -> suite
                                 ^ raw      | scrubbed prompt and response onwards
synthetic generator -> logs + truth         |
truth + baseline + mined artifacts -> evaluation / scoring -> reporting
suite + Model.complete -> run result -> gate
suite bytes + revision + decision -> review -> same suite file
```

The pipeline imports stages and has no path to ground-truth loaders or scoring. Evaluation can call mining, clustering, and dedupe for independent scoring and split construction. A static import check covered 27 runtime modules and 66 edges across the package, scripts and demo, with no cycles. The package initializer has no registration side effects.

## Module and ownership map

| Modules | Responsibility, contract, callers, and state |
| --- | --- |
| `__init__.py`, `__main__.py`, `cli.py` | Package and module entry point. argparse selects shared handlers and renderers. `mine` requires explicit inputs and defaults to deterministic drafting and ignored `runs/<name>`. `run` requires a suite and model. `report` defaults to the combined summary. Text/JSON errors share the `EvalsError` boundary. |
| `logs.py`, `errors.py` | `LogRecord` owns raw in-memory rows. `load_logs` owns JSONL framing, schema, UTF-8 and duplicate-ID validation, file/line provenance, and skip diagnostics. The pipeline and demos share this contract. `errors` supplies typed input and model failures. |
| `text.py`, `dedupe.py`, `pii.py` | Shared English normalization, stem and token helpers. Dedupe owns exact aliases and order-dependent canonical Jaccard groups. It stores IDs and counts. Scrub owns regex ordering, redaction counts, and the scrubbed artifact. It filters prompt and response. IDs and source labels pass through and need opaque, non-sensitive values. |
| `cluster.py`, `sample.py` | TF-IDF prompt and optional response distances feed agglomeration, silhouette selection, and traffic weights. Sampling uses prompt distances and chooses a medoid before diversity examples. Each holds transient matrix state. A clustering distance and a representative-ranking distance serve distinct goals. |
| `rubrics.py`, `llm_drafter.py` | Deterministic behavior inference, response filtering, corpus term consensus, and keyword/regex grading. Optional model drafting validates a replacement and falls back to the deterministic draft. Source responses are evidence. Shared wrong responses can still influence a rubric. |
| `suite.py`, `models.py` | Schema v1 suite construction, validation, load and grading. Source IDs connect representatives to drafts. `run_suite` owns result rows, error and rejection counts, and weighted/unweighted pass rates. `Model.complete(prompt) -> str` is the adapter contract. Mocks encode fictional product rules. The opt-in chat adapter reads `LLM_BASE_URL`, `LLM_MODEL`, and optionally `LLM_API_KEY`. |
| `pipeline.py`, `review.py`, `gate.py` | `mine` orchestrates six artifact dictionaries. Stage filenames and JSON serialization live here. Review validates replacement/revision and atomically replaces the suite with its receipt. Re-mine refuses reviewed or unreadable suites. Gate reads two completed run files and compares pass rates with the same suite name and ordered test IDs. |
| `scoring.py`, `evaluation.py`, `reporting.py` | Scoring owns labelled metrics and the mechanical mapper. Evaluation composes controls, synthetic holdout/seed summaries, and an unlabelled sibling summary. Reporting renders shared results as terminal output, Markdown, and the README table. The thin-test count now has one implementation used by CLI mining and synthetic evaluation. |
| `scripts/generate_synthetic.py`, `scripts/__init__.py`, `demo.py` | Seeded fictional generator owns logs and separate truth rows. The scripts package is an import/module boundary. Demo reuses the generator, mine/run path, scoring, and renderers. Explicit synthetic output keeps generated data and reports under a supplied directory. The historical combined path uses committed local sibling exports. |
| `scripts/fetch_public.py`, `scripts/build_public_demo.py`, `scripts/run_public_model.py`, `scripts/live_smoke.py` | Separate public-human track and optional live checks. Fetch owns seeded selection and sample provenance. Builder calls CLI and combines statistics, evidence digests, transcript and escaped HTML. Public model runner owns local-model attempt and completion receipts, with suite fingerprint. Smoke is an opt-in adapter check. Static mapping only for this work. |
| `scripts/public_demo.html`, `docs/index.html`, `docs/DEMO_SCRIPT.md`, `docs/TRANSCRIPT.txt` | Static public demo template, generated page, walkthrough and recorded invocation. Design provides responsive/dark styles and typed evidence labels. HTML rendering escapes samples. Browser/layout and generated public page are historical evidence. |
| `baseline/`, `data/`, `reports/` | Baseline product description and suite, synthetic prompts and hidden truth/map, sibling fixture exports and note, public sample/license/source attribution/provenance. Reports contain staged suites and runs, evidence summaries and attempts. Generated synthetic comparison and public human-conversation evidence have separate producers and claims. |
| `tests/test_stages.py`, `test_scoring.py`, `test_cli.py`, `test_demo.py`, `test_reporting.py` | Stage contracts, truth isolation, synthetic negative controls, real CLI subprocesses, output isolation and report metric scope. The CLI determinism test has both synthetic and sibling-export parameters. |
| `tests/test_gate.py`, `test_review.py`, `test_models.py`, `test_privacy.py`, `test_public_*.py` | Gate and suite-write contracts, optional-provider stub and mock tests, repo hygiene and evidence assertions. Public tests mix invented fixtures and committed human-data fixtures. Two privacy checks scan every tracked file, including generated examples. |
| `pytest.ini`, `conftest.py`, `requirements.txt`, `Makefile`, `.github/workflows/ci.yml`, `.gitignore`, `.gitattributes`, `LICENSE`, `README.md`, `DIRECTION.md`, `docs/VERIFICATION.md` | Default test discovery, imports, dependency pins, demo/test shortcuts, hosted matrix, ignored and text-handling paths, licensing, usage and decision/evidence records. CI runs the combined demo, broad tests, and public rebuild on Python 3.11 and 3.13. |

## State, boundaries, and alternatives

- Filesystem permissions are the authority. No server, database, cache, service API, login or authenticated reviewer exists. An expected SHA256 detects stale evidence at review time. Atomic replacement leaves a final read/replace race. Gate compares identities and rates without a content digest. The public model-run verifier has a content digest for its suite; extending that to gate needs old-run compatibility.
- Raw prompts reach only ingestion and dedupe in normal mining. Scrubbed records, IDs and source labels feed derived artifacts. Reports and adapters can expose fields that survive the pattern filter. The duplicate-ID error now prints the two locations without the value. Scrub patterns cannot guarantee de-identification. Dedupe-before-scrub misses some retries with appended PII. Scrub-first risks merging distinct prompts and changes split membership.
- Stage files are individually written. There is no multi-file commit protocol, transient job state or automatic retry. CLI uses readable structured errors for expected failures. Models surface transport errors as result rows. Optional public model attempts distinguish failed preflight, incomplete inference and completed results.
- `pipeline.dump_json` and `review.replace_suite` encode the same layout for different write guarantees. The latter owns temp-file cleanup and revision-sensitive replacement. `demo.write_text` and the public renderer also write UTF-8, to separate data products. Consolidating those incidental file writes would widen this synthetic change.
- A database or service would add durable coordination, authentication, and a new migration contract. The CLI and file artifacts suffice for the present single-user synthetic workload. Approximate dedupe or local embeddings would change outputs and require a held-out comparison across the existing mapper, random, and mock controls. Scope and prerequisites are in the [optimization pool](OPTIMIZATION_POOL.md).
