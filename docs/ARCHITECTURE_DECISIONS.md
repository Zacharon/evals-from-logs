# Architecture decisions

Scope is local synthetic processing and reporting. Owner decisions and historical evidence remain in [DIRECTION.md](../DIRECTION.md).

## 1. Fix diagnostics at the JSONL reader

**Adopted in `8cc8fe3`.** `load_logs` owns record framing and duplicate provenance for `mine` and the demo callers. Keeping the old splitter would discard valid JSON strings containing Unicode separators. Fixing this in the CLI would leave other callers with the same failure. Replacing the reader with a streaming parser changes file-level error ordering and does more work than needed for these failures.

Use physical JSONL line boundaries after newline normalization. Report both duplicate locations and omit the offending ID from the diagnostic. Route parser depth errors through the existing invalid-line policy. Preserve UTF-8/BOM handling, record order, IDs in valid records, and the skipped-line JSON shape. Filenames and valid IDs remain part of the provenance contract.

## 2. Narrow canonical comparisons without changing groups

**Adopted in `19bb339`.** `dedupe` is shared by pipeline mining and the evaluation split path, so its output controls suite provenance and held-out comparisons. Deleting near dedupe would change traffic weights and allow near duplicates into both sides of a split. Approximate retrieval could miss matches. A shingle index can eliminate canonicals that mathematically score zero, without estimating similarity.

Index canonical shingles and score overlapping candidates using the existing Jaccard implementation in creation order. Retain threshold behavior, first-canonical ties, exact aliases to near matches, and non-chaining. Keep candidate state in memory and omit it from artifacts. Dense overlap can still require quadratic scoring. The index trades memory for fewer comparisons.

## 3. Give the synthetic demo an explicit destination

**Adopted in `661fbc7`.** Removing the combined demo would change the documented `make demo` and CI path. A second demo script would duplicate scoring and file naming. An option on the existing entry point reuses its generator, parsers, suite, mock adapter, and report.

`demo.py --synthetic-out DIR` is a local write capability. A person or an agent supplies the directory to the same command under their filesystem permissions. It produces `DIR/data` and `DIR/reports`, with the same stage and run names. `report --dir DIR/reports` opens the result in text or JSON. The report root contains only `synthetic`, with a `SYNTHETIC` evidence label. The baseline and label map are the committed fictional fixtures. The command has the existing reviewed-suite guard. It writes generated evidence and uses mock models. It can be repeated at an unreviewed destination. There is no new principal, endpoint, or user-data write.

## 4. Keep the metric and describe its population

**Adopted in `f24d7ee`.** The CLI and synthetic evaluation counted the same non-refusal subset independently. Changing the count to include refusals would alter stored evidence and public builder inputs, and dilute the weak-draft signal with deliberately content-free refusals. Deleting the metric would hide a limit of the grading method. The suite module now owns the single count used by both callers. The legacy JSON key `tests_without_content_terms` and its value remain stable. CLI text, the README and the synthetic report specify the exclusion.

## Decisions that would change public or data contracts

- **Artifact metadata policy.** Decide whether to require opaque source IDs and source labels, add a validation mode, or introduce a versioned pseudonym mapping. Opaque output currently depends on input conventions. Altering IDs affects stage joins, review evidence and scoring. Bring a compatibility and review plan before changing persisted values.
- **Evidence publication and human judgement.** Accepting the revised coverage framing, obtaining any production logs, grading rubrics, running public evidence, and publishing stay with the owner and require a new scope. Public human-written conversation provenance says nothing about who graded the rubrics.
- **Shared state and compatibility.** A schema/content fingerprint for gate or batch replacement of output files requires an explicit old-file/read contract. Existing public suites and run files are historical evidence.
