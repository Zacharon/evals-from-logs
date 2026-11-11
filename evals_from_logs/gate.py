import json, math
from pathlib import Path
from .errors import InputError

def gate(args):
    try:
        base=json.loads(Path(args.baseline).read_text(encoding='utf8'))
        current=json.loads(Path(args.current).read_text(encoding='utf8'))
        for r in (base,current):
            if not isinstance(r.get('pass_rate'),(int,float)) or not math.isfinite(r['pass_rate']) or not 0<=r['pass_rate']<=1 or not r.get('tests'): raise ValueError('invalid rate or empty run')
        if base['suite']!=current['suite'] or [r['id'] for r in base['results']]!=[r['id'] for r in current['results']]: raise ValueError('suite/test identities differ')
    except (OSError,ValueError,KeyError,TypeError) as e: raise InputError(str(e)) from None
    return dict(ok=current['pass_rate']>=base['pass_rate'],baseline=base['pass_rate'],current=current['pass_rate'])
