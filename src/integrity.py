"""Verify immutable public inputs before opening the first solver."""
import hashlib, json
from pathlib import Path
if not __debug__:
    raise SystemExit('Python optimization would disable proof assertions.')
for row in Path('reference/SHA256SUMS').read_text().splitlines():
    expected,p=row.split()
    if hashlib.sha256(Path(p).read_bytes()).hexdigest()!=expected:
        raise SystemExit('Modified reference file: '+p)
answers=[json.loads(line) for line in Path('reference/answers.jsonl').read_text().splitlines()]
assert len(answers)==291 and sum(len(row['samples']) for row in answers)==1297
other=[json.loads(line) for line in Path('reference/second_seed.jsonl').read_text().splitlines()]
assert len(other)==133 and all(len(r['samples'])==5 for r in other)
print('Reference: 1,297 main and follow-up answers, 665 second-seed answers. Input integrity OK.')
