import urllib.request,json,gzip,pathlib
p=pathlib.Path('data/public');p.mkdir(exist_ok=True)
meta=json.load(urllib.request.urlopen('https://huggingface.co/api/datasets/OpenAssistant/oasst1'))
rev='fdf72ae0827c1cda404aff25b6603abec9e3399b'; base=f'https://huggingface.co/datasets/OpenAssistant/oasst1/resolve/{rev}/'
card=urllib.request.urlopen(base+'README.md').read();(p/'SOURCE_README.md').write_bytes(card)
names=[x['rfilename'] for x in meta['siblings']];print(rev,names)
rev='fdf72ae0827c1cda404aff25b6603abec9e3399b'
base=f'https://huggingface.co/datasets/OpenAssistant/oasst1/resolve/{rev}/'
(p/'LICENSE').write_bytes(urllib.request.urlopen(base+'LICENSE').read())
rows=[json.loads(l) for l in gzip.decompress(urllib.request.urlopen(base+'2023-04-12_oasst_ready.messages.jsonl.gz').read()).splitlines()]
parents={r['message_id']:r for r in rows}; sample=[]
for r in rows:
 q=parents.get(r.get('parent_id'))
 if q and q['role']=='prompter' and q.get('parent_id') is None and r['role']=='assistant' and q['lang']==r['lang']=='en' and not q.get('synthetic') and not r.get('synthetic'):
  sample.append(dict(id=r['message_id'],prompt=q['text'],response=r['text'],source='OpenAssistant/oasst1'))
 if len(sample)==40:break
(p/'oasst1.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in sample),encoding='utf8')
(p/'provenance.json').write_text(json.dumps(dict(source=base,revision=rev,license='Apache-2.0',checked='2026-11-11',selection='first 40 English non-synthetic root prompt/assistant pairs in ready export; not random; human crowdsourced conversations, not production logs'),indent=2))

