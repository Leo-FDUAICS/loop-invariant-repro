"""Replay or compare the separate first-round seed; no follow-up prompts."""
import json
import sys
from pathlib import Path
from frozen import trim


def read(p):
    return json.loads(p.read_text())


def samples(folder):
    return [trim(read(p)) for p in sorted((folder / 'main/raw').glob('*.json'))]


def main():
    action, out = sys.argv[1:]
    root = Path(out)
    rows = [json.loads(line) for line in Path('reference/second_seed.jsonl').read_text().splitlines()]
    assert [d['id'] for d in rows] == list(range(1, 134))
    assert all(d['seed'] == 20271217 + d['id'] and len(d['samples']) == 5 for d in rows)
    if action == 'unpack':
        dest = root / 'main/raw'
        dest.mkdir(parents=True)
        for row in rows:
            with (dest / f"{row['id']:03d}.json").open('x') as f:
                json.dump(row, f)
        return
    assert action in ('seed', 'seed-full')
    first = read(Path('reference/cases.json'))['eval-main']
    second = read(Path('reference/second_cases.json'))
    actual = {}
    for path in sorted((root / 'eval-main/proofs').glob('*.json')):
        r = read(path)
        actual[str(r['id'])] = [k for k,v in r['methods'].items() if v['ok']]
    assert set(actual) == set(first) == set(second)
    summary = read(root / 'eval-main/summary.json')
    result = dict(mode=action, seed=20271217,
                  full=summary['full']['solved'], unique_nontrivial=summary['unique_nontrivial']['solved'],
                  changed_from_second_seed=[i for i in actual if actual[i] != second[i]])
    if action == 'seed-full':
        result['all_samples_identical'] = samples(root) == rows
    for method in ('any', 'within', 'pool'):
        a, b = [{int(i) for i, methods in group.items() if method in methods} for group in (first, actual)]
        result[method] = dict(first_only=sorted(a - b), both=len(a & b), second_only=sorted(b - a))
    with (root / 'sensitivity.json').open('x') as f:
        json.dump(result, f, indent=2)
    print(json.dumps(result, indent=2))
    if actual != second or not result.get('all_samples_identical', True):
        raise SystemExit('Second-seed run differs from its own reference.')


if __name__ == '__main__':
    main()
