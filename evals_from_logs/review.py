from pathlib import Path
import json, hashlib, os
from .errors import InputError
from .suite import load_suite, validate_suite

def review(args):
    path=Path(args.suite)
    raw=path.read_bytes()
    suite=load_suite(path)
    digest=hashlib.sha256(raw).hexdigest()
    if args.expected != digest: raise InputError('stale suite: inspect it and supply its current SHA256')
    matches=[t for t in suite['tests'] if t['id']==args.id]
    if len(matches)!=1: raise InputError('test id must identify exactly one test')
    test=matches[0]
    before=json.loads(json.dumps(test))
    if args.decision=='edit':
        if not args.rubric: raise InputError('edit requires --rubric JSON file')
        test['rubric']=json.loads(Path(args.rubric).read_text(encoding='utf8'))
    elif args.rubric: raise InputError('--rubric requires edit')
    test['review_status']=args.decision
    suite.setdefault('review_history',[]).append(dict(test_id=args.id,decision=args.decision,reviewer=args.reviewer,note=args.note,before=before,after=json.loads(json.dumps(test)),revision=digest))
    validate_suite(suite)
    temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps(suite,indent=2)+'\n',encoding='utf8')
    if hashlib.sha256(path.read_bytes()).hexdigest()!=digest: raise InputError('suite changed during review')
    os.replace(temp,path)
    return dict(id=args.id,decision=args.decision,revision=hashlib.sha256(path.read_bytes()).hexdigest())
