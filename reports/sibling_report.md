# Sibling log demonstration

These logs came from scripted demos of two sibling portfolio repositories. They are not real usage.
**Too small to conclude anything, no ground truth, and the mock models know nothing about these products, so their scores are meaningless here.**

- Records: 82. PII-shaped strings found before the scrub: none.
- Duplicate groups: 81 (0 exact, 1 near).
- Clusters: 38 (21 with one record). Tests: 43, of which 18 are held back as too weak.
- Rubric behaviours: {'answer': 25, 'refuse': 13}. Rubrics with no content terms: 14.

This shows that the pipeline accepts logs from other systems unchanged. Mock scores sit in `summary.json` only to show the run path executes, and they mean nothing.
