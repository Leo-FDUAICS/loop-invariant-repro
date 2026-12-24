#!/usr/bin/env python3
"""Summarize stored proof traces. No solver or model is run. Reads one completed replay or full run."""
from pathlib import Path
from collections import Counter
import json, sys
base=Path(__file__).resolve().parents[1]
if len(sys.argv)>2:raise SystemExit("usage: python3 analysis/check_counts.py [reproductions/RUN_ID]")
if len(sys.argv)==2:
    p=(base/sys.argv[1]).resolve()
else:
    reports=sorted((base/'reproductions').glob('*/followup.json'), key=lambda f:f.stat().st_mtime)
    if not reports:raise SystemExit('Run ./run.sh first.')
    p=reports[-1].parent.resolve()
if base not in p.parents:raise SystemExit("use a run directory under this experiment")
if not (p/'followup.json').is_file():raise SystemExit("choose a completed full/replay run")
source=p
def read(f):return json.loads(f.read_text())
calls=Counter()
modes=['first','first_pruned','any','within','cached','separate','pool']
solved={n:set() for n in modes}
stage={k:[0,0,0,0] for k in ['syntax','entry','step','exit']}
extra={n:set() for n in ['main','review','feedback']}
d=read(p/'followup.json')
nontrivial=set(d['unique_nontrivial_ids'])
skipped=0
for i in range(1,134):
    f='%03d.json'%i
    raw=read(source/'main/raw'/f)['samples']
    e=read(p/'eval-main/proofs'/f)
    assert len(raw)==len(e['per_answer'])==5 and e['id']==i
    for name in modes:
        if name=='cached':continue
        r=e['per_answer'][0] if name=='first_pruned' else e['methods'][name]
        calls[name]+=r['calls']
        if r['ok']:solved[name].add(i)
    cache={}
    for a,b in zip(raw,e['per_answer']):
        text=a['text']
        if text in cache:
            assert cache[text]==b['ok']
            skipped+=1
            continue
        cache[text]=b['ok']
        calls['cached']+=b['calls']
        if b['ok']:
            solved['cached'].add(i)
            break
    if not e['per_answer'][0]['ok']:
        k=e['raw'][0]['fail']
        stage[k][0]+=1
        for col,arm in enumerate(extra,1):
            ok=read(p/('eval-'+arm)/'proofs'/f)['methods']['pool']['ok']
            if ok:
                extra[arm].add(i)
                stage[k][col]+=1
assert solved['cached']==solved['within']
assert solved['within']<=solved['pool']
assert solved['first_pruned']==set(d['accepted_at_one'])
for k,v in stage.items(): assert v==[d["stage"][k][x] for x in ['n',*extra]]
for arm,ids in extra.items(): assert ids==set(d['by_arm'][arm]['won'])
report=dict(procedures={name:dict(proved=len(solved[name]),deduplicated_nontrivial=len(solved[name]&nontrivial),queries=calls[name]) for name in modes},skipped_identical_texts_before_stop=skipped,only_after_pool=sorted(solved['pool']-solved['within']),failure_groups=dict(columns=['n',*extra],rows=stage),feedback_only=sorted(extra['feedback']-extra['review']),review_only=sorted(extra['review']-extra['feedback']),both=sorted(extra['review']&extra['feedback']),unique_subset_added={k:len(v&nontrivial) for k,v in extra.items()},prefix=read(p/'eval-main/summary.json')['full']['prefix'])
print(json.dumps(report,indent=2,ensure_ascii=False))
