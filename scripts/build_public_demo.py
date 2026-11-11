from pathlib import Path
import json,html
from evals_from_logs.cli import main
p=Path('docs');p.mkdir(exist_ok=True)
main(['run','--suite','reports/public/06_suite.json','--model','mock-echo','--out','reports/public/echo.json','--json'])
s=json.loads(Path('reports/public/06_suite.json').read_text(encoding='utf8'));r=json.loads(Path('reports/public/echo.json').read_text(encoding='utf8'))
body='<h1>From human conversations to draft tests</h1><p>AI-written implementation under owner direction. No human rubric review yet.</p><p>OpenAssistant oasst1, Apache-2.0. 40 records, 13 distinct prompts, 2 clusters, 5 drafts; 13 responses excluded. Sequential sample, not representative production traffic.</p>'
body+=f'<p>Echo control passed {r["passed"]}/{r["tests"]}. This measures rubric weakness, not model quality. No labelled coverage or clustering accuracy available.</p>'
for t,v in zip(s['tests'],r['results']):
 body+='<details><summary>'+html.escape(t['id'])+' — echo '+str(v['passed'])+'</summary><h3>Prompt</h3><pre>'+html.escape(t['prompt'])+'</pre><h3>Draft rubric</h3><pre>'+html.escape(json.dumps(t['rubric'],indent=2))+'</pre></details>'
body+='<p><a href="../DIRECTION.md">What broke and how it was caught</a> · <a href="../reports/public/06_suite.json">Actual suite</a></p>'
(p/'index.html').write_text('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>evals-from-logs evidence</title><style>body{max-width:850px;margin:40px auto;padding:20px;font:18px system-ui;background:#fafafa;color:#18202a}pre{white-space:pre-wrap;overflow-wrap:anywhere}details{padding:16px;border:1px solid #aaa;margin:14px 0}summary{cursor:pointer}</style>'+body+'</html>',encoding='utf8')
(p/'DEMO_SCRIPT.md').write_text('''# 60-second walkthrough

0–10s: Open docs/index.html locally. Say: “I direct AI implementation; the proof is the failure record.”
10–25s: Show provenance and counts. Explain human crowdsourced conversations, sequential sample and duplicate replies.
25–40s: Expand a draft; compare its terms with its prompt. Show echo results; explain why keyword grading cannot establish truth.
40–50s: Show `review --help` and the durable review-history test. No actual human grading has happened.
50–60s: Show the failing regression test and DIRECTION section 4. End with the open owner decision about changed coverage measurement.

Text transcript: TRANSCRIPT.txt. No terminal GIF was captured; this run used command-output capture and did not configure a terminal recorder.
''',encoding='utf8')
