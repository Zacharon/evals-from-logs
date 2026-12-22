# Results on SYNTHETIC logs

These logs are generated, so the true intent of every record is known and coverage can be scored. The public sample has no such labels.

The table is written by `demo.py`. Detail is in [the report](../reports/synthetic_report.md).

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
| Mined by label, without held-back tests | 43, 68.6%, 90.7% |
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
| mock-good / mock-bad / mock-echo pass rate, mined suite | 81.4% / 0.0% / 0.0% |
| Tests held back as too weak, and their share of traffic | 16 of 59, 14.2% |
| Tests with no content terms, not counting refusals | 16 of 59 |
| Fake PII removed | 15 of 17 |
| Cluster behaviour matches the expected behaviour of its main intent | 36 of 39 |
| Test behaviour matches its own source prompt | 49 of 51, with 8 left for a human |
| Bad responses flagged: precision / recall | 90.6% / 76.3% |
| Rubric terms found only in bad responses: consensus / naive control | 4.7% / 13.0% |
<!-- numbers:end -->

## How to read this

**Coverage** is the share of true intents with at least one test. **Traffic coverage** is the share of log records whose true intent has at least one test. Hand-written tests were committed before the logs or the pipeline existed.

**The comparison is an illustration, not a measurement.** The hand-written set was authored by the same AI to play the role of a typical hand-written set, and that AI then wrote the generator. A real team may do better or worse. Every intent the hand-written set misses is in the generator's rare tier, which is partly built into how the data was written. The gap is smaller by traffic than by intent count. On the held-out check the two are close, and by traffic the hand-written set is slightly ahead, because a suite mined from less data misses some mid-tier intents that the hand-written set has. That is the least flattering result here, and it is the closest to how a mined suite would meet future traffic.

**The planned mapping failed.** The plan was to map every test to an intent with one mechanical rule, nearest labelled log prompt. On that measure the mined set scored *below* the hand-written set. The mapper turned out to be unreliable, above all on mined tests, as the agreement row shows. So the label rows use each mined test's source record and a documented map for hand-written tests, written after that first result. Both views stay in the report. You should weigh the fact that the rule changed after the first result.

**Clustering leans on responses.** With prompts only, TF-IDF cannot link different wordings of the same question, and ARI is low. Blending in response text raises it a lot, but generated responses track intents more closely than real ones may. Treat the prompt-only row as the pessimistic reading. Nothing here predicts a real-log result.

**Clusters do better than random sampling here.** Compare the mined rows with the random rows of the same size. Random logs are the cheap alternative, so this is the comparison that says whether clustering earns its place.

**Holding tests back costs coverage.** The rows with and without held-back tests show how much. Until a person fixes those drafts, their intents are not tested.

**Mock pass rates are not model quality.** The mock models were written by the same AI, from the same product facts as the generated answers. The gap shows that the suite can tell a bad model from a good one. It says nothing about a real model.
