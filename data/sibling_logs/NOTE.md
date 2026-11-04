# Sibling logs

These two files are copies of `logs/queries.jsonl` from two sibling portfolio
repositories, `ask-your-docs` and `sql-guardrail`. Scripted demos wrote them. They
are not real usage. The people, products and companies in them are fictional.

They serve as a second small demonstration that the pipeline accepts logs from a
different system with no code change. They are too small to draw conclusions from.

Privacy check before copying: all 82 lines were read by hand, and the scrubber's
patterns found no PII-shaped strings. `tests/test_privacy.py` repeats the pattern
scan. The file holds fictional customer names such as the one in a SQL result row,
which patterns would not catch, and they are synthetic.
