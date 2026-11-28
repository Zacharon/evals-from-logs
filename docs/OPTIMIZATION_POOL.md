# Architecture optimization pool

Status applies to this local synthetic round. The [architecture map](ARCHITECTURE.md) identifies owners and callers.

| Opportunity | Status and next falsifiable check |
| --- | --- |
| JSONL framing and safe duplicate diagnostics | Implemented. Test literal Unicode separators, strict/skip policies, and first and repeated locations. |
| Canonical near-dedupe work | Implemented. Test disjoint shingles, tie order, and exact aliases. Compare complete seeded outputs against the base, not only group counts. |
| Synthetic demo isolation | Implemented. Exercise documented entry point against generated inputs, read its summary back, and fail on public/sibling/private fixture reads, writes outside scratch, or network activity. |
| Thin-draft reporting | Implemented. Derive the non-refusal count from mined suite rows. Preserve the stored JSON contract and check the human labels. |
| Metadata PII and cross-artifact IDs | Design hold. With invented contact-like IDs and sources, show where values persist, then prove a versioned mapping preserves all stage joins, suite source references, and review receipts. Requires a provenance decision and independent privacy review. |
| Scrub-first dedupe or broader patterns | Evidence hold. Compare missed retry groups and false merges on planted synthetic truth. Keep the current comparison as a control. A wider regex can erase realistic support context. |
| Stage-write recovery | Design hold. Simulate a failed stage write and a retry with an existing reviewed suite. Define which complete generation a normal reader should consume before changing filenames, publication order, or concurrent-write guarantees. |
| Validated summaries and gate identity | Follow-up. Test malformed summaries in both CLI modes and define a producer-owned validation contract. For gate, separately test identical test IDs with changed rubric text and specify old-run migration before adding a digest requirement. |
| Memory and similarity scaling | Follow-up when input scale warrants it. Benchmark sparse and common-shingle corpora separately. Measure matrix memory, runtime, held-out coverage and same-budget random sampling before adopting approximation. |
| Existing overflow regression gap | Held at the previous review-cycle boundary. [DIRECTION.md](../DIRECTION.md) records that the implementation is right today and that the tests allow removal of the fallback. A follow-up should falsify the mutation on two `1e308` weights. |
| Public, live and human evidence | Outside this worktree's data and execution scope. Require separate authorization and corpus provenance, then record public rebuild and human grading independently. |
