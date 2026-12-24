"""Post-hoc expressiveness check. Uses only Code2Inv source literals to specify
two successively larger template banks. Reuse the fixed proof engine.
"""
from proof import VC, templates, unique
import csv, json, argparse, hashlib
from itertools import combinations, product
from pathlib import Path
from collections import Counter

def extra(vs,K):
    # Keep every octagonal predicate, use distinct variables in each ternary form.
    # Unit and scaled banks both include every threshold in K.
    for v in combinations(vs,3):
        for signs in product((1,-1),repeat=3):
            for j,d in [(-1,1)]+[(j,d) for d in K if d>1 for j in range(3)]:
                a,b,c=[s*x*(d if j==i else 1) for i,(s,x) in enumerate(zip(signs,v))]
                expr=a+b+c
                for k in K: yield (j==-1,expr<=k)

def read(f):return json.loads(f.read_text())
def snapshot(f,obj):
    with f.open("x") as stream: json.dump(obj,stream,indent=2)
def study(root,output):
    output.mkdir(exist_ok=False)
    proofs=output/"proofs";proofs.mkdir()
    rows=[]
    added_first_failure=Counter(); originally_bad=Counter()
    for i in range(1,134):
        orig=read(root/"eval-main/proofs"/f"{i:03}.json")
        p=VC(i)
        assert orig["id"]==i and orig["sha"]==p.hash
        main=orig["methods"]
        K,_,oct0=templates(p.env,p.code)
        assert K==orig["thresholds"] and len(oct0)==main["oct"]["n"]
        unit=[]; enlarged=[]
        for is_unit,term in extra(p.v,K):
            (unit if is_unit else enlarged).append(term)
        tri=oct0+unit
        r=dict(id=i,vc_sha256=p.hash,thresholds=K,methods={})
        outcome={k:int(main[k]["ok"]) for k in ["true","any","within","pool","oct","mix"]}
        if outcome["within"] and not outcome["any"]:
            added_first_failure[orig["raw"][main["within"]["idx"]-1]["fail"]]+=1
            originally_bad.update(x.get("fail","success") for x in orig["raw"])
        line=dict(id=i,vc_sha256=p.hash,**outcome)
        for label,bank in [("tri",tri),("scaled",tri+enlarged)]:
            if label=="scaled" and not enlarged: ans=r["methods"]["tri"]
            else: ans=p.prune(bank,False)
            if ans['ok']:
                ans["recheck"]=p.original(ans["invariant"])
                assert ans["recheck"]==["unsat"]*3
            r["methods"][label]=ans
            line[label]=int(ans["ok"]);line[label+"_n"]=ans["n"];line[label+"_left"]=ans["left"]
        assert line['oct']<=line['tri']<=line['scaled']
        snapshot(proofs/f"{i:03}.json",r)
        rows.append(line)
        if i%20==0:print("case",i,flush=True)
    def stats(S):
        def diff(a,b):return [r['id'] for r in S if r[a] and not r[b]]
        return dict(n=len(S),counts={k:sum(r[k] for r in S) for k in ["pool","oct","tri","scaled","tri_n","scaled_n"]},
            pool_minus_oct=diff("pool","oct"),pool_minus_tri=diff("pool","tri"),pool_minus_scaled=diff("pool","scaled"),
            tri_minus_oct=diff("tri","oct"),scaled_minus_tri=diff("scaled","tri"))
    kept=set(read(root/'followup.json')['unique_nontrivial_ids'])
    summary=dict(full=stats(rows),unique_nontrivial=stats([r for r in rows if r["id"] in kept]),
                 first_rescued_failure=dict(added_first_failure),rescued_all_inputs=dict(originally_bad))
    snapshot(output/"summary.json",summary)
    with (output/"by_case.csv").open("x",newline="") as f:
        w=csv.DictWriter(f,fieldnames=rows[0].keys());w.writeheader();w.writerows(rows)
    return summary
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("run",type=Path)
    p.add_argument("--compare",type=Path)
    args=p.parse_args()
    out=args.run/"extended"
    result=study(args.run,out)
    print(result)
    if args.compare:
        assert result==read(args.compare/"extended/summary.json")
        assert (out/"by_case.csv").read_bytes()==(args.compare/"extended/by_case.csv").read_bytes()
        print("Extended template outcomes matched.")
