"""Audit the matched inference records and produce compact machine-readable results."""
import argparse, json, csv, statistics
from collections import Counter
from frozen import user_digest
from pathlib import Path

def read(p):
    return json.loads(p.read_text())

def make(root,source):
    ids=list(range(1,134))
    names=['main','review','feedback']
    def proof(m,i):return read(root/f'eval-{m}/proofs/{i:03}.json')
    def raw(m,i):return read((source/('main' if m=='main' else 'retry/'+m)/'raw'/f'{i:03}.json'))
    base={i:proof('main',i) for i in ids}
    accepted=[i for i in ids if base[i]['prefix'][0]['pool']]
    retry=[i for i in ids if i not in accepted]
    assert retry==read(source/'retry/generation.json')['ids']
    duplicate_map={}
    for i in ids:duplicate_map.setdefault(base[i]['sha'],[]).append(i)
    keep=[x[0] for x in duplicate_map.values()]
    bare=[i for i in ids if base[i]['methods']['true']['ok']]
    results={}
    for name in names:
        rr={}
        inputs=outputs=0
        global_raw=Counter()
        for i in retry:
            row=proof(name,i);initial=raw('main',i);rec=raw(name,i)
            assert row["sha"]==base[i]["sha"] and rec["samples"][0]==initial["samples"][0]
            if name!='main':
                # Apart from the diagnostic, both prompts are the same.
                other=raw('feedback' if name=='review' else 'review',i)
                assert other['seed']==rec['seed']
                assert user_digest(other)==user_digest(rec)
            assert len(row['raw'])==len(rec['samples'])==5
            inputs+=rec['input_tokens']*4
            outputs+=sum(s['tokens'] for s in rec['samples'][1:])
            global_raw.update([a.get("fail","ok") for a in row['raw'][1:]])
            rr[i]=row
        won=[i for i in retry if rr[i]["methods"]["pool"]["ok"]]
        comp=[i for i in retry if rr[i]["methods"]["within"]["ok"]]
        raw_pass=[i for i in retry if rr[i]["methods"]["any"]["ok"]]
        results[name]=dict(won=won,n=len(won),full=len(won)+len(accepted),within=comp,cross_only=[i for i in won if i not in comp],
                           raw_pass=raw_pass,additional_answers=4*len(retry),tokens_input_per_sequence_total=inputs,
                           tokens_output_total=outputs,answer_status=dict(global_raw),
                           n_unique_nontrivial_won=sum(i in keep and i not in bare for i in won),
                           mean_bank=round(statistics.mean(r['methods']['pool']['n'] for r in rr.values()),3))
    assert results['main']['full']==sum(base[i]['methods']['pool']['ok'] for i in ids)
    tab=[]
    for i in retry:
        f=base[i]['raw'][0]['fail']
        tab.append(dict(id=i,failure=f,unique_nontrivial=int(i in keep and i not in bare),
                        **{name:int(i in results[name]['won']) for name in names}))
    added=[x['id'] for x in tab if x['feedback'] and not x['review']]
    lost=[x['id'] for x in tab if x['review'] and not x['feedback']]
    same=[x['id'] for x in tab if x['review'] and x['feedback']]
    stages={}
    for k in ['syntax','entry','step','exit']:
        subset=[x for x in tab if x["failure"]==k]
        stages[k]=dict(n=len(subset),**{name:sum(x[name] for x in subset) for name in names})
    assert sum(b["n"] for b in stages.values())==len(tab)
    assert len(same)+len(added)==results["feedback"]["n"] and len(same)+len(lost)==results["review"]["n"]
    raw_identity=Counter(len({a['text'] for a in raw("main",i)['samples']}) for i in ids)
    n_all_same_valid=sum(len({a.get('invariant') for a in base[i]['raw']})==1 and
                         'invariant' in base[i]['raw'][0] for i in ids)
    def costs(name):
        vals=[r["methods"][name] for r in base.values()]
        return dict(calls=sum(a['calls'] for a in vals),solved=sum(a['ok'] for a in vals),
                    n=sum(a.get('n',0) for a in vals),left=sum(a.get('left',0) for a in vals))
    result=dict(accepted_at_one=accepted,remaining=retry,unique_nontrivial_ids=[i for i in keep if i not in bare],
        unique_nontrivial_retry=sum(x['unique_nontrivial'] for x in tab),raw_text_diversity=dict(raw_identity),
        n_same_parsed_valid=n_all_same_valid,totals={m:costs(m) for m in ['any','within','separate','pool','interval','oct','mix']},
        n_empty_after_prune=sum(a["methods"]["pool"]["left"]==0 for a in base.values()),
        by_arm=results,stage=stages,only_feedback=added,only_review=lost,both=same,
        original_samples=len(ids)*5,new_samples=8*len(retry))
    return result,tab

if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--eval-root",type=Path,required=True)
    ap.add_argument("--source",type=Path,required=True)
    ap.add_argument("--compare",type=Path)
    args=ap.parse_args()
    res,rows=make(args.eval_root,args.source)
    out=args.eval_root
    with (out/"followup.json").open("x") as f:json.dump(res,f,indent=2)
    with (out/"followup.csv").open("x",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader();w.writerows(rows)
    print('First filtered:',len(res['accepted_at_one']),'Retry:',len(rows),'New outputs:',res['new_samples'])
    print('Main bank and templates:',res['totals'])
    print('Raw response diversity:',res['raw_text_diversity'],'identical valid:',res['n_same_parsed_valid'])
    print('By initial failure:',res['stage'])
    for k,r in res['by_arm'].items():print(k,r)
    print("feedback only",res["only_feedback"],"review only",res["only_review"],"both",res["both"])
    if args.compare:
        for rel in ['eval-main/summary.json','eval-review/summary.json','eval-feedback/summary.json','followup.json']:
            assert read(args.compare/rel)==read(out/rel), f"metric mismatch: {rel}"
        for group in ('main','review','feedback'):
            for f in sorted((out/f"eval-{group}/proofs").glob("*.json")):
                a=read(f);b=read(args.compare/f"eval-{group}/proofs"/f.name)
                assert all(a['methods'][k]['ok']==v['ok'] for k,v in b["methods"].items()),(group,f.name)
        print("Replay matched every reported aggregate and per-instance outcome.")
