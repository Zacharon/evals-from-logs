import hashlib,json
from pathlib import Path
from evals_from_logs.cli import main

def test_review_accept_edit_reject_and_stale(tmp_path):
    suite=json.loads(Path('baseline/handwritten_suite.json').read_text())
    p=tmp_path/'suite.json';p.write_text(json.dumps(suite))
    for decision in ['accept','edit','reject']:
        digest=hashlib.sha256(p.read_bytes()).hexdigest()
        args=['review','--suite',str(p),'--id',suite['tests'][0]['id'],'--decision',decision,'--expected',digest,'--reviewer','test operator','--note','fixture','--json']
        if decision=='edit':
            r=tmp_path/'rubric.json';r.write_text(json.dumps(suite['tests'][0]['rubric']));args+=['--rubric',str(r)]
        assert main(args)==0
        assert main(args)==1
    saved=json.loads(p.read_text());assert len(saved['review_history'])==3
    assert saved['tests'][0]['review_status']=='reject'
