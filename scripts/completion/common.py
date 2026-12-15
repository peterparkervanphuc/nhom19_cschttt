"""Bounded I/O for independent continuation. Never write inside historical runs."""
import hashlib
import json
import mmap
import os
import shutil
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from nhom19_process_xai.artifacts import atomic_write, read_sealed, seal, write_json
from nhom19_process_xai.data.pipeline import file_hash, fingerprint
from nhom19_process_xai.resources import resource_snapshot

LOCAL = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "nhom19_cschttt"
OUT = Path(os.environ.get("PT_COMPLETION", LOCAL / "completion-v1")).resolve()
ART = ROOT / "artifacts"
DATA = ROOT / "data/processed"
CM, W, BP = "synthetic-complex-model", "bpic12-w-v1", "bpic12-v1"
LOGS = [CM, W, BP] + sorted(p.stem for p in DATA.glob("*.json") if p.stem not in {CM,W,BP})
START = time.monotonic()


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def guard(margin=128*1024**2):
    # Transient Windows pagefile growth can briefly exhaust the disk reserve.
    # Do no further work while the floor is breached. Fail closed if persistent.
    for attempt in range(7):
        r = resource_snapshot(OUT)
        if r["disk_free_bytes"] >= shutil.disk_usage(OUT.anchor).total * .20 + margin:
            break
        if attempt < 6:
            print('Paused at disk reserve',r['disk_free_bytes'],flush=True)
            time.sleep(5)
    require(r["disk_free_bytes"] >= shutil.disk_usage(OUT.anchor).total * .20 + margin, "20% disk reserve")
    require((r["system_available_ram_bytes"] or 2**32) > 768*1024**2, "RAM reserve")
    require(time.monotonic()-START < min(86400, int(os.getenv('PT_SECONDS','86400'))), "Time limit")
    return r


def dbread(path):
    wal = Path(str(path)+"-wal")
    require(not wal.exists() or not wal.stat().st_size, f"live WAL at {path}")
    db = sqlite3.connect(path.resolve().as_uri()+"?mode=ro&immutable=1", uri=True)
    db.execute("PRAGMA temp_store=MEMORY")
    return db


def historical(d, study):
    link = ART/d/(study+'-location.json')
    return Path(read_sealed(link)['manifest']) if link.exists() else ART/d/(study+'-stream.json')


def encoded(x):
    return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()


def big_read(path, keys, keep):
    """Stream canonical JSON hash for multiline object arrays, retaining only needed fields."""
    with path.open('rb') as fd, mmap.mmap(fd.fileno(),0,access=mmap.ACCESS_READ) as raw:
        at=0
        search=raw.find(b'"prefixes": {') if keys[0][0]=='prefixes.train' else 0
        spans={}
        parts=[]
        for name,indent in keys:
            key=name.split('.')[-1]
            marker=b'\n'+b' '*indent+b'"'+key.encode()+b'": ['
            idx=raw.find(marker,max(at,search))
            require(idx>=0,name)
            start=idx+len(marker)
            end=raw.find(b'\n'+b' '*indent+b']',start)
            require(end>start,name)
            parts.append(raw[at:start])
            spans[name]=(start,end,indent)
            at=end
        parts.append(raw[at:])
        env=json.loads(b''.join(parts))
        h=hashlib.sha256()
        def walk(x,name):
            if name in spans:
                start,end,indent=spans[name]
                stop=b'\n'+b' '*(indent+2)+b'}'
                h.update(b'[')
                n=0
                while start + len(stop) < end:
                    idx=raw.find(stop,start,end)
                    require(idx>=0,name)
                    pos=idx+len(stop)
                    row=json.loads(raw[start:pos])
                    if n: h.update(b',')
                    h.update(encoded(row))
                    value=keep(name,row)
                    if value is not None: x.append(value)
                    n+=1
                    start=pos+1
                    if n%10000==0: guard()
                h.update(b']')
            elif isinstance(x,dict) and any(k.startswith(name+'.') or not name for k in spans):
                h.update(b'{')
                for i,key in enumerate(sorted(x)):
                    if i: h.update(b',')
                    h.update(encoded(key)+b':')
                    walk(x[key],name+'.'+key if name else key)
                h.update(b'}')
            else:
                h.update(encoded(x))
        walk(env['payload'],'')
        require(h.hexdigest()==env['sha256'],f"Seal mismatch {path}")
        return env['payload'],env['sha256']


def prepared(d,train=False,events=False):
    def keep(name,r):
        if name=='events':
            return {k:r[k] for k in ('case_id','timestamp','source_ordinal','activity')} if events else None
        if name=='prefixes.train':
            return {k:r[k] for k in ('token_ids','target_id')} if train else None
        return r
    return big_read(DATA/(d+'.json'), [('prefixes.train',6),('prefixes.test',6),('events',4)],keep)


def graph_dir(d):
    for item in ('evaluation-paired/baseline-graphs','be-only-v1','explain-v1','explain'):
        path=ART/d/item
        if (path/'BE.json').exists(): return path
    raise FileNotFoundError(d)


def save(name, data):
    guard()
    write_json(OUT/name,seal(data))


def report(name, text):
    atomic_write(OUT/name,lambda p:p.write_text(text,encoding="utf8"))


def progress(message):
    path=OUT/'EXPERIMENT_PROGRESS.md'
    old=path.read_text(encoding='utf8') if path.exists() else '# Nhật ký thực nghiệm\n\n'
    report(path.name,old+f"- {time.strftime('%Y-%m-%d %H:%M:%S %z')} · {message}\n")
    print(message,flush=True)
