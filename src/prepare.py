"""Acquire the pinned public benchmark directly and verify every C/SMT input."""
import hashlib, os, sys, tarfile, time, urllib.request, tempfile, shutil
from pathlib import Path

REV='336a7063ae0d6313a6993dfb897766d01d5ba41a'
URL='https://codeload.github.com/PL-ML/code2inv/tar.gz/'+REV

def expected():
    indexed={}
    for line in Path('reference/sha256.txt').read_text().splitlines():
        digest,path=line.split()
        indexed[path]=digest
    assert set(indexed)=={f'data/{d}/{i}.{ext}' for d,ext in [('c','c'),('c_smt2','c.smt')] for i in range(1,134)}
    return indexed

def download(dest):
    open_url=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for trial in range(3):
        try:
            print('Fetching Code2Inv',REV,'directly from GitHub')
            with open_url.open(URL,timeout=90) as src, dest.open('wb') as out:
                shutil.copyfileobj(src,out)
            return
        except OSError:
            if trial==2: raise
            time.sleep(3)

def verify(values):
    for name,digest in values.items():
        if hashlib.sha256(Path(name).read_bytes()).hexdigest()!=digest:
            raise SystemExit('Unexpected input: '+name+' (move data/ aside and retry)')

def prepare():
    values=expected()
    if Path('data').exists():
        verify(values)
        return
    with tempfile.TemporaryDirectory(dir='.') as td:
        temp=Path(td)
        if os.getenv('CODE2INV_ARCHIVE'):
            file=Path(os.environ['CODE2INV_ARCHIVE'])
        else:
            file=temp/'download.tar.gz'
            download(file)
        prefix='code2inv-'+REV+'/benchmarks/C_instances/'
        with tarfile.open(file,'r:gz') as tar:
            for name,digest in values.items():
                entry=tar.getmember(prefix+name[5:])
                if not entry.isfile() or entry.size>2_000_000:
                    raise ValueError(name)
                content=tar.extractfile(entry).read()
                if hashlib.sha256(content).hexdigest()!=digest:
                    raise ValueError(name)
                out=temp/name
                out.parent.mkdir(exist_ok=True,parents=True)
                out.write_bytes(content)
        (temp/'data').rename('data')
    verify(values)

if __name__=='__main__':
    prepare()
    print('Code2Inv: verified 133 C files and 133 SMT templates.')
