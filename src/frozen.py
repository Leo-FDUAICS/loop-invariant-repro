"""Load the 1,297 model-generated answers from a checkout, without storing the input programs."""
import hashlib, json, sys
from pathlib import Path

def read(p):
    return Path(p).read_text(encoding='utf-8')

def user_digest(d):
    if 'prompt' not in d:
        return d['first_user_sha256']
    user=d['prompt'].split('<|im_start|>user\n',2)[1]
    return hashlib.sha256(user.encode()).hexdigest()

def trim(d):
    return dict(id=d['id'], seed=d['seed'], input_tokens=d['input_tokens'],
                prompt_sha256=hashlib.sha256(d['prompt'].encode()).hexdigest(),
                first_user_sha256=user_digest(d),code_sha256=d['code_sha256'],
                samples=[{k:q[k] for k in ('text','ids','tokens','end')} for q in d['samples']])

def each(folder):
    for group in ('main','retry/review','retry/feedback'):
        for p in sorted((folder/group/'raw').glob('*.json')):
            ob=trim(json.loads(read(p)))
            if group!='main':
                ob['samples']=ob['samples'][1:]
            yield dict(group=group,**ob)

def unpack(target):
    ids={k:[] for k in ['main','retry/review','retry/feedback']}
    first={}
    for line in read('reference/answers.jsonl').splitlines():
        d=json.loads(line)
        arm=d.pop('group')
        assert arm in ids
        i=d['id']
        assert type(i)==int and 1<=i<=133
        ids[arm].append(i)
        if arm=='main':
            first[i]=d['samples'][0]
        else:
            d['samples'].insert(0,first[i])
        assert len(d['samples'])==5
        assert d['seed']==20261217+i+(0 if arm=='main' else 1000)
        path=target/arm/'raw'/f'{i:03d}.json'
        path.parent.mkdir(exist_ok=True,parents=True)
        with path.open('x') as w:
            json.dump(d,w)
    assert ids['main']==list(range(1,134))
    assert ids['retry/review']==ids['retry/feedback'] and len(ids['retry/review'])==79
    (target/'retry/generation.json').write_text(json.dumps({'ids':ids['retry/review']}))

if __name__=='__main__':
    unpack(Path(sys.argv[1]))
