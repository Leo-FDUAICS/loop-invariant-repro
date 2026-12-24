"""Run on the experiment host; validate the SMT adapter, negative controls and matched variants."""
from proof import *
from collections import defaultdict
import difflib
import sys

g=defaultdict(list)
null=[]
total=0
for i in range(1,134):
    p=VC(i)
    g[p.hash].append(i)
    if p.direct([])['ok']:null.append(i)
    for prop in (z.BoolVal(True),z.BoolVal(False),p.v[0]>=0,p.v[0]<p.v[-1]+1):
        a=[('sat' if p.check(k,[prop]) is not None else 'unsat') for k in range(3)]
        b=p.original(prop.sexpr())
        assert a==b,(i,a,b)
        total+=len(a)
print("VC checks:",total,"unique",len(g),"empty proof",null)
groups=[]
for k,ids in sorted(g.items(),key=lambda kv:min(kv[1])):
    assert len(ids) in [1,2]
    if len(ids)==1: continue
    left,right=map(lambda i: Path(f"data/c/{i}.c").read_text(),ids)
    change=list(difflib.unified_diff(left.splitlines(),right.splitlines(),n=0))[2:]
    change=[x for x in change if x[:1] in ['+','-'] and x[1:].strip()]
    def words(s):return re.findall(r"\w+|[^\s\w]",s)
    def dead(s):
        decl=r"\bint\s+([a-zA-Z_][a-zA-Z_0-9]*(?:\s*,\s*[a-zA-Z_][a-zA-Z_0-9]*)*)\s*;"
        lines=[];names=[]
        for match in re.finditer(decl,s):
            var=re.findall(r"\w+",match.group(1))
            if all(words(s).count(x)==1 for x in var):
                lines.append(match.group(0))
                names+=var
        for x in lines:s=s.replace(x,"")
        return words(s),names
    a,unused1=dead(left);b,unused2=dead(right)
    groups.append(dict(ids=ids,unused=[unused1,unused2],change=change,equal_after_stripping=(a==b)))
print("pairs:",len(groups),"match after removing unused declarations:",sum(x['equal_after_stripping'] for x in groups))
print("examples",groups[:2])
print("exceptions",[v for v in groups if not v['equal_after_stripping']])
q=VC(101)
for bad in ['["n == __import__(0)"]','["n*n > 2"]','["p == 0"]','["x <= n", "x <="]','["x / n == 0"]','[]','garbage','["x; true"]']:
    assert parse_answer(bad,q.env)[1] is not None
a,err=parse_answer('["x <= n or n < 0","x >= 0"]',q.env)
assert not err and q.direct(a)['ok']
assert q.direct([q.env['x']<=q.env['n']])['fail']=='entry'
assert q.direct([q.env['x']==0])['fail']=='step'
assert q.direct([q.env['x']>=0])['fail']=='exit'
assert q.prune(a+[q.env['x']==0])['ok']
print("negative and positive controls OK")
if len(sys.argv)>1:
    with open(sys.argv[1],"x") as f:
        json.dump(dict(checks=total,groups=list(g.values()),pairs=groups,empty=null),f,indent=2)
