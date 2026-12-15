"""Validate interrupted records against recovery inventory. Store no duplicate predictions."""
from common import *
from contextlib import closing
from math import fsum,log,isfinite
import numpy as np
from nhom19_process_xai.experiments.e1_streaming import decode


def inventory(d):
    return read_sealed(OUT/'initial'/(d+'.json'))


def describe(values):
    arr=np.asarray(values,dtype=float)
    v=arr[np.isfinite(arr)]
    require(not np.isinf(arr).any(),'infinite values')
    return dict(n=len(arr),finite=len(v),mean=float(v.mean()) if len(v) else None,
                median=float(np.median(v)) if len(v) else None,sd=float(v.std(ddof=1)) if len(v)>1 else None)


def ledger(info):
    path=Path(info['ledger'])
    require(file_hash(path)==info['ledger_sha256'],path)
    return closing(dbread(path))


def pairs(db,base,key,seed,test):
    s=base[key]['seeds'][str(seed)]
    data={}
    for pid,raw in db.execute('select prefix_id,payload from records where arm=? and seed=?',(s['arm'],str(seed))):
        r=decode(raw)
        require(pid==r['prefix_id'] and pid in test and pid not in data and r['baseline_checkpoint']==base['checkpoint']
                and r['modified_checkpoint']==s['checkpoint']['sha256'] and r['valid_rows']==len(r['row_records'])==4*len(test[pid]['activities'])
                and 0<=r['jsd']<=log(2)+1e-6 and 0<=r['prediction_tvd']<=1,pid)
        data[pid]=(r['jsd'],r['prediction_tvd'])
        if len(data)%5000==0: guard()
    require(fingerprint(sorted(data))==s['ids_sha256'],seed)
    return data


def occurrences(db,base,test):
    data={}
    classes=base['class_order']
    for pid,raw in db.execute("select prefix_id,payload from records where arm='E3-PAPER' and seed='None'"):
        r=decode(raw)
        require(pid==r['prefix_id'] and pid not in data and r['class_order']==classes and
                r['checkpoint']==base['checkpoint'] and r['profile']=='E3-PAPER',pid)
        values=[]
        for i,(occ,v) in enumerate(zip(test[pid]['occurrence_ids'],r['records'],strict=True)):
            require(v['occurrence_id']==occ and v['position']==i,(pid,i))
            a,b=v['input_probabilities'],v['score_probabilities']
            for q in (a,b):
                require(len(q)==len(classes) and min(q)>=0 and abs(fsum(q)-1)<1e-6,pid)
            delta=fsum(abs(l-r) for l,r in zip(a,b,strict=True))/2
            require(abs(delta-v['prediction_tvd_input_vs_score'])<1e-12,pid)
            values.append(v['prediction_tvd_input_vs_score'])
        require(abs(fsum(values)/len(values)-r['prediction_tvd']['mean'])<1e-12,pid)
        data[pid]=values
        if len(data)%500==0: guard()
    require(len(data)==base['E3']['verified'] and sum(map(len,data.values()))==base['E3']['occurrences']['verified'],'coverage')
    return data


def archive(d,key,seed=None):
    b=inventory(d)
    dest=Path('validated')/d/(key+('-'+str(seed) if seed else '')+'.npz')
    if (OUT/dest.with_suffix('.json')).exists():
        return read_archive(d,key,seed)[1]
    p,h=prepared(d)
    require(h==b['dataset_sha256'],d)
    test={r['prefix_id']:r for r in p['prefixes']['test']}
    ids=sorted(test)
    idx={pid:i for i,pid in enumerate(ids)}
    with ledger(b[key]) as db:
        data=pairs(db,b,key,seed,test) if seed else occurrences(db,b,test)
    order=sorted(data)
    values=np.array([v for k in order for v in data[k]],dtype=np.float64)
    starts=np.cumsum([0]+[len(data[k]) for k in order])
    path=OUT/dest
    def write(f):
        with f.open('wb') as stream:
            np.savez_compressed(stream,indices=np.array([idx[k] for k in order],dtype=np.int32),offsets=starts,values=values)
    atomic_write(path,write)
    if seed:
        metrics=dict(jsd=describe(values[::2]),tvd=describe(values[1::2]))
    else:
        metrics=dict(occurrence=describe(values),prefix=describe([np.mean(data[k]) for k in order]))
    meta=dict(ledger=b[key]['ledger_sha256'],file=file_hash(path),seed=seed,study=key,ids=fingerprint(order),metrics=metrics,
              resource=guard())
    save(dest.with_suffix('.json'),meta)
    progress(f"Đã kiểm tra {d} {key} {seed or ''} · {len(order)} prefix, {len(values)} giá trị. Lệnh tiếp tục python scripts/completion/ledger.py {d} {key} {seed or ''}")
    return meta


def read_archive(d,key,seed=None):
    path=OUT/'validated'/d/(key+('-'+str(seed) if seed else '')+'.npz')
    meta=read_sealed(path.with_suffix('.json'))
    require(file_hash(path)==meta['file'] and inventory(d)[key]['ledger_sha256']==meta['ledger'],path)
    with np.load(path) as z:
        return dict(z),meta


if __name__=='__main__':
    d,key,*seeds=sys.argv[1:]
    if key=='E3': archive(d,key)
    else:
        for s in seeds or [s for s,v in inventory(d)[key]['seeds'].items() if v['verified']]:
            archive(d,key,int(s))
