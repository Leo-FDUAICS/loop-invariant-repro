"""Matched ablation: validate complete answers, remove invalid conjuncts, pool and combine."""
import argparse, collections, csv, json, time, statistics
from pathlib import Path
from proof import *

def evaluate(i,raw):
    p=VC(i)
    assert i==raw['id'] and hashlib.sha256(p.code.encode()).hexdigest()==raw['code_sha256']
    n=len(raw["samples"])
    assert n==5
    row=dict(id=i,sha=p.hash,variables=p.names,raw=[],prefix=[],methods={})
    parsed=[]
    all_terms=[]
    for a in raw["samples"]:
        t,e=parse_answer(a["text"],p.env)
        parsed.append(t)
        all_terms.extend(t)
        if e is not None:
            row['raw'].append(dict(error=e,ok=False,fail="syntax",calls=0))
        else:
            d=p.direct(t)
            d.update(invariant=both(t).sexpr(),predicates=[v.sexpr() for v in t])
            row['raw'].append(d)
    # Each strategy uses the same answer-level parser and the same ordered samples.
    # For an empty bank the widest inductive approximation is true.
    out=row["methods"]
    out['true']=dict(p.direct([]),invariant="true")
    out['first']=row["raw"][0]
    def best(results):
        for j,r in enumerate(results):
            if r['ok']:
                return dict(ok=True,idx=j+1,invariant=r['invariant'],calls=sum(a['calls'] for a in results[:j+1]))
        return dict(ok=False,calls=sum(a['calls'] for a in results))
    per_answer=[p.prune(t) if t else dict(ok=False,calls=0,fail='syntax') for t in parsed]
    row["per_answer"]=per_answer
    out["any"]=best(row['raw'])
    out["within"]=best(per_answer)
    out["separate"]=p.independent(all_terms)
    pool=[]
    for k,ts in enumerate(parsed,1):
        pool=unique(pool+ts)
        joint=p.prune(pool)
        row["prefix"].append(dict(k=k,raw=best(row["raw"][:k])["ok"],within=best(per_answer[:k])["ok"],
                                   pool=joint["ok"],count=len(pool),remaining=joint["left"]))
    out["pool"]=joint
    K,j1,j2=templates(p.env,p.code)
    row["thresholds"]=K
    out['interval']=p.prune(j1,False)
    out['oct']=p.prune(j2,False)
    out['mix']=p.prune(j2+pool,False)
    # Successful subsets must remain provable when Houdini gets more predicates.
    for small,big in (("first","any"),("any","within"),("within","pool"),("separate","pool"),
                      ("true","interval"),("true","pool"),("interval","oct"),("oct","mix"),("pool","mix")):
        assert not out[small]["ok"] or out[big]["ok"],(i,small,big)
    # Independent audit of each method's final proof against untouched source queries.
    for name,v in out.items():
        if v["ok"]:
            v["recheck"]=p.original(v["invariant"])
            assert v["recheck"]==["unsat"]*3,(i,name,v)
    for rec in row['raw']:
        if rec.get("invariant"):
            status=p.original(rec["invariant"])
            rec["source_vc"]=status
            failed=next((STAGES[k] for k,val in enumerate(status) if val!='unsat'),None)
            assert failed==rec.get("fail"),(i,rec)
    return row

def summarize(rows):
    ids=[r["id"] for r in rows]
    buckets={}
    for r in rows: buckets.setdefault(r["sha"],[]).append(r)
    unique_rows=[g[0] for g in buckets.values()]
    def rates(rr):
        return {name:sum(r['methods'][name]['ok'] for r in rr) for name in rows[0]["methods"]}
    def count(rr):
        return dict(n=len(rr),solved=rates(rr),
                    exclusive=dict(only_llm=sum(r['methods']['pool']['ok'] and not r['methods']['oct']['ok'] for r in rr),
                         only_oct=sum(r['methods']['oct']['ok'] and not r['methods']['pool']['ok'] for r in rr),
                         both=sum(r['methods']['oct']['ok'] and r['methods']['pool']['ok'] for r in rr),
                         need_mix=sum(r['methods']['mix']['ok'] and not (r['methods']['pool']['ok'] or r['methods']['oct']['ok']) for r in rr)),
                    prefix={k:[sum(r["prefix"][i][k] for r in rr) for i in range(5)] for k in ["raw","within","pool"]})
    raw=[a for r in rows for a in r['raw']]
    result=dict(full=count(rows), unique_lowest=count(unique_rows),
                unique_highest=count([g[-1] for g in buckets.values()]),
                nontrivial=count([r for r in rows if not r["methods"]["true"]["ok"]]),
                unique_nontrivial=count([r for r in unique_rows if not r["methods"]["true"]["ok"]]),
                failures_first=dict(collections.Counter(a.get('fail','ok') for a in raw)),
                certificates=sum(m['ok'] for r in rows for m in r['methods'].values()),
                z3_calls={name:sum(r["methods"][name]['calls'] for r in rows) for name in rows[0]["methods"]},
                unique_answers=dict(collections.Counter(len({a.get("invariant") for a in r["raw"]}) for r in rows)),
                unique_predicates=sum(r['methods']['pool']['n'] for r in rows),
                kept=sum(r['methods']['pool']['left'] for r in rows),
                removed=[sum(r['methods']['pool']['deleted'][k] for r in rows) for k in (0,1)])
    for a,b in [("within","any"),("pool","within"),("pool","separate"),("pool","oct"),("oct","pool"),("oct","interval")]:
        result[f"{a}_minus_{b}"]=[r["id"] for r in rows if r['methods'][a]['ok'] and not r['methods'][b]['ok']]
    result['mix_minus_union']=[r['id'] for r in rows if r['methods']['mix']['ok'] and not (r['methods']['pool']['ok'] or r['methods']['oct']['ok'])]
    return result

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--input',type=Path,required=True)
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--cases',default="all")
    args=ap.parse_args()
    target=args.out
    assert not target.exists(), f"Refusing to overwrite {target}"
    target.mkdir(parents=True)
    (target/"proofs").mkdir()
    ids=list(range(1,134)) if args.cases=="all" else [int(x) for x in args.cases.split(',')]
    rows=[]
    start=time.monotonic()
    for i in ids:
        blob=json.loads((args.input/"raw"/f"{i:03}.json").read_text())
        r=evaluate(i,blob)
        rows.append(r)
        (target/"proofs"/f"{i:03}.json").write_text(json.dumps(r,indent=2)+"\n")
        if i%10==0:print("done",i,"seconds",round(time.monotonic()-start,2),flush=True)
    metrics=summarize(rows)
    with (target/"by_case.csv").open("w",newline="") as f:
        writer=csv.writer(f)
        writer.writerow(["id","vc_sha256",*rows[0]["methods"],"pool_size","kept","raw_outcomes"])
        for r in rows:
            writer.writerow([r["id"],r["sha"],*[int(m["ok"]) for m in r["methods"].values()],
                             r["methods"]["pool"]["n"],r["methods"]["pool"]["left"],
                             "|".join(x.get("fail","ok") for x in r['raw'])])
    (target/"summary.json").write_text(json.dumps(metrics,indent=2)+"\n")
    print("time",round(time.monotonic()-start,3),"z3",z.get_version_string())
    for key,val in metrics.items():print(key,val)
if __name__=="__main__":
    main()
