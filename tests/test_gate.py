import json
from evals_from_logs.cli import main

def test_gate_must_fail(tmp_path):
    a=tmp_path/'a.json';b=tmp_path/'b.json'
    run=dict(suite='test',tests=1,results=[dict(id='one')],pass_rate=1)
    a.write_text(json.dumps(run));run['pass_rate']=0;b.write_text(json.dumps(run))
    args=['gate','--baseline',str(a),'--current',str(b)]
    assert main(args)==1
    assert main(args+['--json'])==1
    assert main(['gate','--baseline',str(a),'--current',str(a)])==0
