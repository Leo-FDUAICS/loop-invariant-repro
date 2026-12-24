"""Check the exact formula recorded as each proof, retaining a CSV audit."""
from pathlib import Path
from proof import VC, STAGES
import csv, json, sys
run=Path(sys.argv[1])
with Path(sys.argv[2]).open("x",newline="") as f:
    writer=csv.writer(f)
    writer.writerow(["set","case","method","entry","step","exit"])
    counts={}
    for folder in sorted(run.glob("eval-*/proofs")):
        a=b=0
        for p in sorted(folder.glob("*.json")):
            obj=json.loads(p.read_text())
            vc=VC(obj["id"])
            assert vc.hash==obj["sha"]
            a+=1
            for method,v in obj["methods"].items():
                if v['ok']:
                    check=vc.original(v['invariant'])
                    assert check==['unsat']*3,(p,method,check)
                    writer.writerow([folder.parent.name,vc.id,method,*check])
                    b+=1
        counts[folder.parent.name]=(a,b)
    assert set(counts)=={"eval-main","eval-review","eval-feedback"}
    assert counts["eval-main"][0]==133
    print("Verified stored certificates by input group (#programs, #successful methods):",counts)
