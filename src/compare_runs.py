"""Report decoded outputs, case decisions, solver traces and query counts separately."""
import hashlib
import json
import os
import sys
from pathlib import Path
from frozen import each


def read(path):
    return json.loads(path.read_text())


def without_query_counts(counts):
    stripped = dict(counts)
    stripped['procedures'] = {
        k: {name: value for name, value in vals.items() if name != 'queries'}
        for k, vals in counts['procedures'].items()
    }
    return stripped


def compute(root, mode):
    summaries, diff, proof_diff = {}, [], []
    reference = read(Path('reference/cases.json'))
    hashes = read(Path('reference/proof_hashes.json'))
    for group, answers in reference.items():
        paths = sorted((root / group / 'proofs').glob('*.json'))
        fresh = {}
        for path in paths:
            r = read(path)
            key = str(r['id'])
            assert key == str(int(path.stem)) and key not in fresh
            fresh[key] = [k for k, v in r['methods'].items() if v['ok']]
            if hashlib.sha256(path.read_bytes()).hexdigest() != hashes[group].get(key):
                proof_diff.append(str(path.relative_to(root)))
        diff.extend([group, i] for i in sorted(set(fresh) | set(answers)) if fresh.get(i) != answers.get(i))
        summaries[group] = len(paths)
    expected = read(Path('reference/counts.json'))
    actual = read(root / 'counts.json')
    result = dict(mode=mode, cases=summaries, changed_outcomes=diff, changed_proofs=proof_diff,
                  counts_match=expected == actual, proofs_checked=sum(summaries.values()))
    if mode == 'full':
        recorded = [json.loads(l) for l in Path('reference/answers.jsonl').read_text().splitlines()]
        generated = list(each(root))
        result.update(generated=sum(len(r['samples']) for r in generated),
                      all_samples_identical=recorded == generated)
    result['results_match'] = (not diff and without_query_counts(expected) == without_query_counts(actual))
    result['identical'] = (result['results_match'] and not proof_diff and expected == actual
                           and result.get('all_samples_identical', True))
    return result


if __name__ == '__main__':
    root = Path(sys.argv[1])
    mode = sys.argv[2]
    assert mode in ('replay', 'full')
    result = compute(root, mode)
    with (root / 'comparison.json').open('x') as f:
        json.dump(result, f, indent=2)
    print('Proof records:', result['proofs_checked'], 'Changed outcomes:', len(result['changed_outcomes']),
          'Counts match:', result['counts_match'], 'Exact match:', result['identical'])
    if not result['identical']:
        print('Differences from reference. See comparison.json.')
        if mode == 'full' or os.environ.get('STRICT') == '1' or not result['results_match']:
            sys.exit(1)
        print('The same methods proved the same programs. Solver traces or query counts differ.')
