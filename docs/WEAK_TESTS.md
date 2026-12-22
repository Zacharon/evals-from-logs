# Weak tests: how they are found, fixed or held back

A draft test is weak when it passes a reply that answers nothing. This page covers why the first version made so many, what changed, and what the change does not fix.

Reproduce the main table with `python -m scripts.public_controls`.

## What was wrong

1. **Tests with no content.** Terms came only from words shared by the replies in a cluster. In open chat a cluster often holds unrelated questions, so its replies shared nothing and the test checked behaviour alone. Every one of the 84 tests that passed a repeated prompt was of this kind.
2. **Tests with the wrong content.** Where such a cluster did share words, they were often unrelated to the prompt. Good answers failed these tests. Counting empty tests would not have shown this. Trying real human answers did.

## The rule now

1. **A cluster votes only if its replies resemble each other** (mean TF-IDF similarity of at least 0.2). Then a term still needs two distinct clean replies and at least half of them.
2. **Otherwise each test uses its own logged reply.** Up to 20 of its distinctive words are kept, and an answer has to use at least two. This checks the subject, not the truth. A reply with fewer than 8 such words says too little about its subject, so it gives no terms.
3. **Every draft is then tried on replies that should fail:** its own prompt repeated, a stock reply, and one logged reply from every other cluster. It is held back if it passes either of the first two, or more than a quarter of the third. Refusal drafts skip the third check, because one refusal can rightly look like another.
4. **A held-back draft does not count until a person accepts or edits it.** Its reasons are stored in the suite as `held_back`. A run reports how many it skipped.

## How it was measured

The table uses four replies per test. Two are nonsense, one is a human answer to a different prompt, and one is another human's answer to the same prompt. The human answers come from the same public dataset (`data/public/oasst1_other_replies.jsonl`), and mining never reads them.

The rules and thresholds were chosen on two other samples of 300 from the dataset. The committed sample was scored once, after they were fixed.

| Sample | Tests that count | Traffic held back | Repeats the prompt | Human, different prompt | Human, same prompt |
|---|---|---|---|---|---|
| Development 1, old rules | 164 of 164 | 0% | 47.0% | 40.9% | 54.0% |
| Development 1, new rules | 142 of 164 | 12.2% | 0% | 4.0% | 76.6% |
| Development 2, old rules | 148 of 148 | 0% | 36.5% | 36.7% | 50.0% |
| Development 2, new rules | 125 of 148 | 14.3% | 0% | 5.1% | 67.2% |
| **Committed, old rules** | 169 of 169 | 0% | 49.7% | 48.9% | 58.6% |
| **Committed, new rules** | 137 of 169 | 17.9% | 0% | 3.6% | 73.7% |

The development rows are a written record. Those two samples are not in the repository, so only the committed rows can be reproduced from it.

For the least number of distinctive words, 4, 6, 8, 10, 12 and 15 were tried. 15 held back about a quarter of the traffic. 8 was kept as the point where a reply says enough to describe a subject.

## How to read it

- **The zero for repeated prompts is partly by construction.** A draft that passes one is held back. Read it next to the number held back.
- **Holding tests back is not the whole gain.** The middle column of the main table scores the old drafts of the same tests that count now. They passed almost as many bad replies as the full old suite.
- **The human rows are the fair check.** No draft was kept or dropped because of them.

## What is still wrong

- On this sample, 136 of the 137 tests that count take their words from one logged reply. Only one comes from agreement between replies. Open chat rarely repeats a question, so there is little to agree on. Support logs, where people ask the same thing often, should do better, and the synthetic run does.
- About a quarter of human answers to the right prompt fail. Two people can answer well in different words.
- The controls test whether an answer is on topic. A wrong answer on the right topic can pass.
- If a test's own logged reply is long, on topic and wrong, the draft asks for the wrong words.
- Held-back tests are gaps. On the synthetic logs, where the true intents are known, leaving them out lowers intent coverage from 94.3% to 68.6%.
- No person has reviewed these drafts.
