"""Extend validated E2 ledgers without opening historical artifacts for writing."""
from common import *
from ledger import inventory,describe,read_archive
from recover import model
from nhom19_process_xai.model.predictor import Predictor
from nhom19_process_xai.model.training import train,TrainingConfig,source_hash,run_lock
from nhom19_process_xai.evaluate.metrics import jsd,tvd
from nhom19_process_xai.experiments.studies import e2_pair
from collections import defaultdict
import numpy as np
import torch
import platform


def checkpoint(d,b,p,seed,arm,existing):
    if existing:
        path=Path(existing['path'])
        require(model(path,b,arm,seed)['sha256']==existing['sha256'],path)
        return path
    folder=OUT/'models'/d/f'{arm}-{seed}'
    path=folder/'checkpoint.pt'
    if (folder/'writer.lock').exists():
        sys.path.insert(0,str(ROOT/'scripts'))
        from recover_run_lock import recover_run_lock
        require(recover_run_lock(folder,remove=True) in ('removed','missing'),'another training process')
    if path.exists():
        obj=torch.load(path,map_location='cpu',weights_only=True)
        if obj['epoch']==10 and (folder/'run.json').exists() and json.loads((folder/'run.json').read_bytes())['status']=='completed':
            model(path,b,arm,seed)
            return path
    guard()
    progress(f"Huấn luyện {d} {arm} seed {seed} · CPU FP32, 10 epoch, batch 12. Thư mục {folder}.")
    run=train(p,folder,TrainingConfig(seed=seed,profile=arm),resume=path.exists())
    require(run['status']=='completed',folder)
    model(path,b,arm,seed)
    progress(f"Đã xác minh {d} {arm} {seed} · 10 epoch, {run['elapsed_seconds']:.2f} giây.")
    return path


def measure(a,b,labels,validate=False):
    x=a.predict(labels)
    y=b.predict(labels)
    require(x.class_order==y.class_order and np.array_equal(x.valid,y.valid) and x.valid.all(),'E2 supports')
    # Same [H,T,T] layout and sum order used by studies.e2_pair.
    l=x.attention[:,x.valid,:][:,:,x.valid]
    r=y.attention[:,y.valid,:][:,:,y.valid]
    row=[jsd(l.ravel()/l.sum(),r.ravel()/r.sum()),tvd(x.probabilities,y.probabilities),float(r.max()),float((r.ravel()/r.sum()).max())]
    if validate:
        check=e2_pair(x,y)
        require(row==[check[k] for k in ['jsd','prediction_tvd','max_raw','max_l1']],'compact E2 vs reference')
    return row


def add_pairs(folder,identity,groups,fn,batch=256,limit=None):
    """One sealed chunk per deterministic group of distinct activity sequences."""
    folder.mkdir(exist_ok=True,parents=True)
    result={}
    for offset in range(0,len(groups),batch):
        section=groups[offset:offset+batch]
        index=[indices for _,indices in section]
        path=folder/f'{offset:08d}.json'
        if not path.exists():
            if limit is not None and offset>=limit: return result
            guard()
            rows=[fn(labels,i==0) for i,(labels,_) in enumerate(section)]
            write_json(path,seal(dict(identity=identity,indices=index,values=rows)))
        obj=read_sealed(path)
        require(obj['identity']==identity and obj['indices']==index,path)
        for indices,row in zip(index,obj['values'],strict=True):
            require(len(row)==4 and all(np.isfinite(row)) and 0<=row[0]<=np.log(2)+1e-6 and 0<=row[1]<=1,path)
            for i in indices:
                require(i not in result,path)
                result[i]=row[:2]
    return result


def seed_job(d,b,p,ids,rows,a,seed):
    s=b['E2']['seeds'][str(seed)]
    arm=s['arm']
    folder=OUT/'E2'/d/str(seed)
    old={}
    if s['verified']:
        z,meta=read_archive(d,'E2',seed)
        old={int(i):v.tolist() for i,v in zip(z['indices'],z['values'].reshape(-1,2),strict=True)}
        require(fingerprint([ids[i] for i in old])==s['ids_sha256'],seed)
    cp=checkpoint(d,b,p,seed,arm,s['checkpoint'])
    identity=dict(dataset=b['dataset_sha256'],checkpoint=b['checkpoint'],modified=file_hash(cp),seed=seed,arm=arm,
        historical=b['E2']['ledger_sha256'],prefix_ids=b['prefix_ids_sha256'],split=b['split_sha256'],
        vocabulary=b['vocabulary_sha256'],source=source_hash(),protocol='CPU-FP32-E2-primary-v1')
    added={}
    groups=defaultdict(list)
    if s['remaining']:
        for i,k in enumerate(ids):
            if i not in old: groups[tuple(rows[k]['activities'])].append(i)
        predictor=Predictor(cp,p)
        fn=lambda labels,check:measure(a,predictor,labels,check)
        if old:
            for i in list(old)[:5]:
                require(fn(rows[ids[i]]['activities'],True)[:2]==old[i],'original pairing differs')
        added=add_pairs(folder/'chunks',identity,list(groups.items()),fn)
    require(not old.keys() & added.keys() and len(added)==s['remaining'] and len(old)==s['verified'],seed)
    joined=old|added
    require(set(joined)==set(range(len(ids))),seed)
    v=np.array([joined[i] for i in range(len(ids))])
    result=dict(identity=identity,modified_path=str(cp),historical_pairs=len(old),new_pairs=len(added),unique_new_inputs=len(groups),
        jsd=describe(v[:,0]),tvd=describe(v[:,1]),values_sha256=hashlib.sha256(v.tobytes()).hexdigest(),
        implementation=file_hash(Path(__file__)),resource=guard())
    if not (folder/'summary.json').exists():
        save(folder/'summary.json',result)
        progress(f"E2 {d} {arm} {seed} · {len(old)} cũ + {len(added)} mới = {len(ids)} ID duy nhất. JSD {v[:,0].mean():.9f}, TVD {v[:,1].mean():.9f}.")
    else:
        prev=read_sealed(folder/'summary.json')
        require(prev['identity']==identity and prev['values_sha256']==result['values_sha256'],folder)
    return result


def run(d,seeds):
    b=inventory(d)
    require((OUT/'coverage_before.csv').is_file() and (OUT/'HARDWARE_ENVIRONMENT_AUDIT.md').exists(),'run preflight')
    require(torch.__version__==b['torch_version'] and platform.python_version()==b['python_version'],'historical environment')
    require(guard()['system_available_ram_bytes'] > (DATA/(d+'.json')).stat().st_size*4 + 850*1024**2,'insufficient RAM to load dataset')
    require(file_hash(Path(b['E2']['ledger']))==b['E2']['ledger_sha256'],'historical file changed')
    p=read_sealed(DATA/(d+'.json'))
    a=Predictor(Path(b['reference']['path']),p)
    require(a.checkpoint_id==b['checkpoint'],d)
    rows={r['prefix_id']:r for r in p['prefixes']['test']}
    ids=sorted(rows)
    require(fingerprint(ids)==b['prefix_ids_sha256'],d)
    command=f".venv/Scripts/python.exe -B -X utf8 -u scripts/completion/e2.py {d} "+' '.join(map(str,seeds))
    progress(f"Tiếp tục E2 · {command} · PID {os.getpid()}.")
    for seed in seeds or range(2001,2011):
        guard()
        seed_job(d,b,p,ids,rows,a,seed)
    folder=OUT/'E2'/d
    if all((folder/str(s)/'summary.json').exists() for s in range(2001,2011)):
        results={}
        for arm,start in [('BASE',2001),('E2-FC',2006)]:
            data=[read_sealed(folder/str(s)/'summary.json') for s in range(start,start+5)]
            require(all(r['jsd']['finite']==r['tvd']['finite']==len(ids) and r['identity']['arm']==arm
                        and r['identity']['seed']==start+i and r['identity']['checkpoint']==b['checkpoint'] for i,r in enumerate(data)),arm)
            results[arm]={k:describe([r[k]['mean'] for r in data]) for k in ('jsd','tvd')}
            results[arm].update(pairs=len(ids)*5,seeds=data)
        save(folder/'complete.json',results)
        progress(f"E2 {d} · đã xác minh đủ {len(ids)*10} cặp BASE và FC, báo cáo độ lệch chuẩn giữa 5 seed riêng cho mỗi nhánh.")


if __name__=='__main__':
    d=sys.argv[1]
    require(d in (CM,W,BP),'only interrupted schedules')
    with run_lock(OUT/'E2'/d/'jobs'/('-'.join(sys.argv[2:]) or 'all')):
        run(d,[int(s) for s in sys.argv[2:]])
