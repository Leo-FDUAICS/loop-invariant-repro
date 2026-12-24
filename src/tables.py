"""Compact evidence for the tables, disjoint counts and saved examples."""
from pathlib import Path
from proof import VC
import csv, json, sys, collections
root=Path(sys.argv[1])
out=Path(sys.argv[2])
def read(name):return json.loads((root/name).read_text())
s=read("eval-main/summary.json"); et=read("extended/summary.json")
r=read("followup.json")
ids=set(range(1,134))
with (root/"extended/by_case.csv").open() as f:
    ext={int(a['id']):a for a in csv.DictReader(f)}
assert set(ext)==ids
scaled={i for i in ids if int(ext[i]['scaled'])}
markers=[]
tally=collections.Counter()
for i in sorted(ids):
    record=read("extended/proofs/%03d.json"%i)
    solver=VC(i)
    assert record['vc_sha256']==solver.hash==ext[i]['vc_sha256']
    assert record['id']==i
    for name in ("tri","scaled"):
        current=record["methods"][name]
        assert current["ok"]==bool(int(ext[i][name]))
        assert int(ext[i][name+"_n"])==current["n"]
        if current["ok"]:
            values=solver.original(current["invariant"])
            assert values==["unsat"]*3,(i,name)
            markers.append([name,i]+values)
            tally[name]+=1
with (out/'checked_extended.csv').open("x",newline="") as f:
    w=csv.writer(f);w.writerow(["method","id","entry","step","exit"]);w.writerows(markers)
for name in ("tri","scaled"):assert tally[name]==et["full"]["counts"][name]
rows=[]
for section in ["full","unique_nontrivial"]:
    a=s[section];b=et[section]
    assert a["n"]==b["n"]
    assert a["solved"]["oct"]==b["counts"]["oct"]
    assert a["solved"]["pool"]==b["counts"]["pool"]
    rows.append(dict(subset=section,n=a["n"],**a["solved"],tri=b["counts"]["tri"],scaled=b["counts"]["scaled"]))
    print("Results:",rows[-1])
with (out/"paper_results.csv").open("x",newline="") as f:
    w=csv.DictWriter(f,fieldnames=rows[0].keys())
    w.writeheader();w.writerows(rows)
rest={}
for mode,vals in r['by_arm'].items():
    res=set(r["accepted_at_one"])|set(vals["won"])
    assert len(res)==vals["full"]
    rest[mode]=dict(accepted=len(res),only_vs_scaled=sorted(res-scaled),either=len(res|scaled))
assert sum(et['first_rescued_failure'].values())==len(s["within_minus_any"])
with (out/"paper_details.json").open("x") as f:
    json.dump(dict(comparison_with_scaled=rest,filter_source=et["first_rescued_failure"],
        extra_certificates=len(markers),general_only=r["only_review"],witness_only=r["only_feedback"],
        shared=r["both"],prefix=s["full"]["prefix"]),f,indent=2)
print("Additional certificates:",dict(tally),"vs larger banks:",rest)
