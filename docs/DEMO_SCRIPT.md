# 60-second walkthrough

0-10s: Open docs/index.html locally. Say: "I direct AI implementation; the proof is the decisions, failures and checks."
10-25s: Follow the real stage counts. Explain the seeded distinct-root sample, one human reply per prompt and the pinned Apache-2.0 source.
25-40s: Read the first content draft and the first thin draft. Point out the echo passes and the behaviour-only tests. A larger sample exposed weaknesses; it did not validate the rubrics.
40-50s: Show the local-model timeout record, with model name, digest and Ollama version. No complete real-model score exists. Nothing was stopped or unloaded on the model server.
50-60s: Open DIRECTION section 4 and the supplied Claude review findings. End with the open owner decisions: changed-measure framing, production logs and human rubric review.

TRANSCRIPT.txt captures actual CLI output from rebuilding the pipeline and echo control, followed by stored failed-preflight metadata. It does not claim to rerun the model. No terminal GIF was captured. No human grading has happened.
