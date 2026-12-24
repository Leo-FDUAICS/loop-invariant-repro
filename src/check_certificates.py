"""Replay the recorded successful invariants against unaltered SMT-LIB queries."""
import csv,json,sys
from pathlib import Path
from proof import VC

expected=json.loads(Path('reference/cases.json').read_text())
want={(g,int(i),m) for g,keys in expected.items() for i,outcomes in keys.items() for m in outcomes}
assert len(want)==760
seen=set()
current=None
with (Path(sys.argv[1])/'checked.csv').open('x',newline='') as f:
    writer=csv.writer(f)
    writer.writerow(['group','id','method','entry','step','exit'])
    for row in Path('reference/certificates.jsonl').read_text().splitlines():
        group,i,method,formula=json.loads(row)
        if i!=current:
            current=i
            vc=VC(i)
        key=(group,i,method)
        assert key in want and key not in seen
        values=vc.original(formula)
        assert values==['unsat']*3,(key,values)
        writer.writerow([*key,*values])
        seen.add(key)
assert want==seen
print('Verified all',len(seen),'stored successes (three conditions each).')
