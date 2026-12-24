"""Finite-predicate invariant inference and replay over Code2Inv's three SMT-LIB VCs.
Predicate texts are data. Parse a restricted grammar, never execute model output.
"""
import ast
import hashlib
import itertools
import json
import re
from pathlib import Path
import z3 as z

SPLIT = "SPLIT_HERE_asdfghjklzxcvbnmqwertyuiop"
STAGES = ("entry", "step", "exit")
TIMEOUT_MS = 5000

def both(terms):
    return z.And(*terms) if terms else z.BoolVal(True)

def parse_pred(text, env):
    if type(text) is not str or len(text)>600 or '#' in text:
        raise ValueError("expected a short predicate string")
    root=ast.parse(text.strip(),mode='eval').body
    if len(list(ast.walk(root)))>140:
        raise ValueError("predicate too long")
    def num(t):
        if type(t) is ast.Constant and type(t.value) is int and abs(t.value)<=10**15:
            return z.IntVal(t.value)
        if type(t) is ast.Name and t.id in env: return env[t.id]
        if type(t) is ast.UnaryOp and type(t.op) in (ast.UAdd,ast.USub):
            a=num(t.operand)
            return -a if type(t.op) is ast.USub else a
        if type(t) is ast.BinOp:
            a,b=num(t.left),num(t.right)
            if type(t.op) is ast.Add: return a+b
            if type(t.op) is ast.Sub: return a-b
            if type(t.op) is ast.Mult and (z.is_int_value(z.simplify(a)) or z.is_int_value(z.simplify(b))):
                return a*b
        raise ValueError("unsupported arithmetic or variable")
    def boolean(t):
        if type(t) is ast.Constant and type(t.value) is bool: return z.BoolVal(t.value)
        if type(t) is ast.BoolOp:
            return (z.And if type(t.op) is ast.And else z.Or)(*[boolean(x) for x in t.values])
        if type(t) is ast.UnaryOp and type(t.op) is ast.Not:
            return z.Not(boolean(t.operand))
        if type(t) is ast.Compare:
            left = num(t.left)
            out=[]
            for op,other in zip(t.ops,t.comparators):
                right=num(other)
                if type(op) is ast.Eq: term=left==right
                elif type(op) is ast.NotEq: term=left!=right
                elif type(op) is ast.Lt: term=left<right
                elif type(op) is ast.Gt: term=left>right
                elif type(op) is ast.LtE: term=left<=right
                elif type(op) is ast.GtE: term=left>=right
                else: raise ValueError("unsupported comparison")
                out.append(term)
                left=right
            return both(out) if len(out)>1 else out[0]
        raise ValueError("unsupported Boolean expression")
    return boolean(root)

def conjuncts(p):
    if z.is_and(p):
        return [q for child in p.children() for q in conjuncts(child)]
    return [p]

def unique(terms):
    return list({x.sexpr():x for x in terms}.values())

def parse_answer(text,env):
    """A malformed answer is rejected as a whole for all model strategies."""
    try:
        items=json.loads(text.strip())
        if type(items) is not list or not 1<=len(items)<=8:
            raise ValueError("expected 1 to 8 strings")
        return unique([q for item in items for q in conjuncts(parse_pred(item,env))]),None
    except (ValueError, SyntaxError, RecursionError, z.Z3Exception) as err:
        return [],str(err)[:200]

def templates(env,code):
    # Fixed thresholds, determined before looking at the generated predicates.
    # No widening or abstract transfer is used: the octagonal forms are a predicate bank.
    code=re.sub(r'//[^\n]*|/\*.*?\*/',' ',code,flags=re.S)
    raw={int(c) for c in re.findall(r'(?<!\w)\d+(?!\w)',code)} | {0,1}
    K=sorted(raw | {-c for c in raw})
    vs=list(env.values())
    ints=[q for x in vs for k in K for q in (x<=k,x>=k)]
    pairs=[a*x+b*y<=k for x,y in itertools.combinations(vs,2)
           for a in (1,-1) for b in (1,-1) for k in K]
    return K,ints,ints+pairs

def fresh_solver():
    s=z.Solver()
    s.set(timeout=TIMEOUT_MS,random_seed=0)
    return s

def run(s):
    status=s.check()
    if status==z.unknown: raise RuntimeError(f"unknown: {s.reason_unknown()}")
    return status

class VC:
    def __init__(self,i):
        self.id=i
        self.code=Path(f"data/c/{i}.c").read_text()
        src=Path(f"data/c_smt2/{i}.c.smt").read_bytes()
        self.hash=hashlib.sha256(src).hexdigest()
        self.head, self.tail, *self.queries=src.decode().split(SPLIT)
        assert len(self.queries)==3, i
        self.names=re.findall(r'\(\s*(\w+)\s+Int\s*\)',self.head.split('inv-f',1)[1])
        self.env={n:z.Int(n) for n in self.names}
        self.v=list(self.env.values())
        self.w=[z.Int(n+"!") for n in self.names]
        self.replace=list(zip(self.v,self.w))
        assert self.v and len(self.v)==len(self.names)
        # Keep the official SSA definitions and argument order. Substitute a fresh
        # uninterpreted predicate to inspect and check the shape of each query.
        probe=z.Function("course_inv",*[z.IntSort() for _ in self.v],z.BoolSort())
        formula=self.head+"(course_inv "+" ".join(self.names)+")"+self.tail+"\n".join(self.queries)
        rules=z.parse_smt2_string(formula,decls={"course_inv":probe})
        assert len(rules)==3 and all(z.is_not(q) and z.is_implies(q.arg(0)) for q in rules),i
        p,q,r=[f.arg(0) for f in rules]
        assert z.eq(p.arg(1),probe(*self.v)) and z.eq(r.arg(0),probe(*self.v)),i
        assert z.is_and(q.arg(0)) and q.arg(0).num_args()==2 and z.eq(q.arg(0).arg(0),probe(*self.v)),i
        assert z.eq(q.arg(1),probe(*self.w)),i
        self.pre,self.trans,self.post=p.arg(0),q.arg(0).arg(1),r.arg(1)
        self.solvers=[fresh_solver() for _ in STAGES]
        for solver,base in zip(self.solvers,[self.pre,self.trans,z.Not(self.post)]):solver.add(base)
        self.calls=0
        self.cost={}
    def after(self,p):
        return z.substitute(p,*self.replace)
    def check(self,k,terms):
        """Return a violating assignment, or None if the implication is valid."""
        s=self.solvers[k]
        s.push()
        if k in [1,2]: s.add(both(terms))
        if k in [0,1]:
            goal=both(terms)
            s.add(z.Not(goal if k==0 else self.after(goal)))
        self.calls+=1
        m=s.model() if run(s)==z.sat else None
        s.pop()
        return m
    def state(self,m,k):
        def read(v):
            return {n:m.eval(x,model_completion=True).as_long() for n,x in zip(self.names,v)}
        return dict(before=read(self.v), **({"after":read(self.w)} if k==1 else {}))
    def direct(self,t):
        start=self.calls
        for k in range(3):
            m=self.check(k,t)
            if m is not None:
                return dict(ok=False,fail=STAGES[k],calls=self.calls-start,**self.state(m,k))
        return dict(ok=True,calls=self.calls-start)
    def prune(self,terms,record=True):
        """Counterexample-guided Houdini. Joint hypotheses are rechecked after every deletion."""
        terms=unique(terms)
        n=len(terms)
        start=self.calls
        trace=[]
        removed=[0,0]
        for k in [0,1]:
            while terms:
                m=self.check(k,terms)
                if m is None: break
                keep=[]; drop=[]
                for p in terms:
                    f=p if k==0 else self.after(p)
                    val=m.eval(f,model_completion=True)
                    assert z.is_true(val) or z.is_false(val)
                    (keep if z.is_true(val) else drop).append(p)
                assert drop
                if record:trace.append(dict(stage=STAGES[k],removed=[p.sexpr() for p in drop],**self.state(m,k)))
                removed[k]+=len(drop)
                terms=keep
        out=self.direct(terms)
        assert out.get('fail') in (None,'exit')
        out.update(n=n,deleted=removed,left=len(terms),calls=self.calls-start,
                   invariant=both(terms).sexpr())
        if record:out.update(trace=trace,kept=[p.sexpr() for p in terms])
        return out
    def independent(self,terms):
        start=self.calls
        kept=[t for t in unique(terms) if self.check(0,[t]) is None and self.check(1,[t]) is None]
        r=self.direct(kept)
        assert r.get("fail") in (None,"exit")
        r.update(kept=[t.sexpr() for t in kept],invariant=both(kept).sexpr(),calls=self.calls-start)
        return r
    def original(self,smt):
        """Independent replay, by insertion into the original unmodified SMT template."""
        f=self.head+smt+self.tail+"\n".join(self.queries)
        orig=z.parse_smt2_string(f)
        assert len(orig)==3
        results=[]
        for query in orig:
            solver=fresh_solver()
            solver.add(query)
            results.append(str(run(solver)))
        return results
