"""Read-only recovery of original evidence. Output isolated on the completion volume."""
import gc
from contextlib import closing
import traceback
import torch
import numpy as np
from common import *
from nhom19_process_xai.evaluate.metrics import predictive_metrics,summary
from nhom19_process_xai.evaluate.xai import sample_prefixes
from nhom19_process_xai.model.transformer import ProcessTransformer, ModelConfig
from nhom19_process_xai.model.training import source_hash,TrainingConfig
from dataclasses import asdict


def stats(values):
    v=[x for x in values if x is not None]
    return {**summary(values),"median":float(np.median(v)) if v else None}


def model(path,expected,arm,seed):
    ck=torch.load(path,map_location="cpu",weights_only=True)
    identity=ck['identity']
    digest=file_hash(path)
    run=json.loads(path.with_name('run.json').read_bytes())
    require(run['checkpoint_sha256']==digest and run['identity']==identity and run['status']=='completed'
            and ck['epoch']==10 and len(ck['history'])==10 and run['history']==ck['history'],path)
    require(identity['training']==asdict(TrainingConfig(seed=seed,profile=arm)),path)
    for key in ['dataset_sha256','processed_sha256','split_sha256','vocabulary_sha256','vocabulary','device','dtype','torch_version']:
        require(identity[key]==expected[key],(path,key))
    require(identity['model']=={**expected['model'],'profile':arm},path)
    net=ProcessTransformer(ModelConfig(**identity['model']))
    net.load_state_dict(ck['model_state'])
    for name,param in net.named_parameters():
        require(torch.isfinite(param).all(),name)
        if name.startswith("attention."):
            require(param.requires_grad==(arm=="BASE"),name)
            if arm=='E2-FC': require(torch.all(param==(0 if name.endswith("bias") else .01)),name)
    return dict(path=str(path),sha256=digest,source=identity['source_sha256'],seconds=run['elapsed_seconds'],
                training=identity['training'],identity_sha256=fingerprint(identity))


def units(n,done,action,**kw):
    require(0<=done<=n,(n,done))
    return dict(expected=n,verified=done,remaining=n-done,next_action=action if n>done else "preserve",
                resume=done<n,**kw)


def study(d,name,base,ids,test):
    f=historical(d,name)
    run=f.parent/(f.stem+'-run')
    path=run/'records.sqlite'
    completed=f.exists()
    manifest=f if completed else run/'progress.json'
    obj=read_sealed(manifest)
    i=obj["identity"]
    require(i['dataset']==base['dataset_sha256'] and i['checkpoint']==base['checkpoint']
            and i['prefix_ids']==ids and i['study']==name[:2],f)
    digest=file_hash(path)
    if completed: require(digest==obj['records_sha256'],path)
    data=dict(source=i['source'],manifest=str(manifest),manifest_sha256=file_hash(manifest),
              ledger=str(path),ledger_sha256=digest,ledger_bytes=path.stat().st_size,
              lock=(run/'writer.lock').read_text() if (run/'writer.lock').exists() else None,
              manifest_count=obj['completed_units'],profile=i['profile'])
    with closing(dbread(path)) as db:
        keys=list(db.execute("select arm,seed,count(*) from records group by arm,seed"))
        require(db.execute('pragma quick_check').fetchone()==('ok',),path)
        data['unique_units']=sum(n for a,s,n in keys)
        if completed: require(obj['completed_units']==obj['expected_units']==data['unique_units'],path)
        if name=="E3":
            require(keys==[('E3-PAPER','None',data['unique_units'])],keys)
            valid={k for k, in db.execute("select prefix_id from records")}
            require(len(valid)==data['unique_units'] and valid<=test.keys(),path)
            data.update(units(len(ids),len(valid),"resume_missing_positions",occurrences=units(
                sum(len(p['activities']) for p in test.values()),sum(len(test[k]['activities']) for k in valid),
                "validate_vectors_then_resume"),first_missing=next((k for k in ids if k not in valid),None)))
        else:
            arms={}
            for seed in range(2001,2011):
                arm='BASE' if seed<=2005 else i['profile']
                valid={k for k, in db.execute("select prefix_id from records where arm=? and seed=?",(arm,str(seed)))}
                require(valid<=test.keys(),path)
                cp=run/'models'/f'{arm}-{seed}'/'checkpoint.pt'
                info=model(cp,base,arm,seed) if cp.exists() else None
                require(not valid or info,cp)
                arms[str(seed)]=units(len(ids),len(valid),"resume_pairs" if info else "train_then_predict",
                        checkpoint=info,arm=arm,first_missing=next((k for k in ids if k not in valid),None),
                        ids_sha256=fingerprint(sorted(valid)))
            require(sum(a['verified'] for a in arms.values())==data['unique_units'],keys)
            data.update(units(10*len(ids),data['unique_units'],"resume_by_seed",seeds=arms))
    return data


def e1(d,base,ids):
    a=ART/d
    w=a/('E1-workload-lower-bound-v2.json' if d==BP else 'E1-workload-counter.json')
    info=read_sealed(w)
    require(info.get('prepared_sha256',base['prepared_file'])==base['prepared_file'] and info['prefix_count']==len(ids),w)
    if d==BP: require(info['raw_sha256']==base['raw_sha256'],w)
    n=info.get('variant_count',info.get('variant_count_lower_bound'))
    f=a/'E1-stream.json'
    dbpath=a/'E1-stream-e1-run/records.sqlite'
    extra=dict(schedule=str(w),lower_bound=d==BP)
    total=0
    if dbpath.exists():
        r=read_sealed(f if f.exists() else dbpath.with_name('progress.json'))
        identity=r['identity']
        require(identity['dataset']==base['dataset_sha256'] and identity['checkpoint']==base['checkpoint']
                and sorted(identity['prefix_ids'])==ids,f)
        with closing(dbread(dbpath)) as db:
            require(db.execute("pragma quick_check").fetchone()==("ok",),dbpath)
            counts={k:c for k,c,m,M in db.execute("select prefix_id,count(*),min(ordinal),max(ordinal) from variants group by prefix_id") if m==0 and M==c-1}
            total=sum(counts.values())
            require(counts.keys()<=set(ids) and total==r['completed_variants']==db.execute("select count(*) from variants").fetchone()[0],dbpath)
            extra.update(ledger=str(dbpath),ledger_sha256=file_hash(dbpath),complete_prefixes=r['completed_prefixes'])
            if f.exists():
                require(extra['ledger_sha256']==r['records_sha256'] and n==total and
                        counts=={row['prefix_id']:row['completed_variants'] for row in r['records']} and len(counts)==len(ids),f)
                extra['tau_b']=stats([row['tau_b'] for row in r['records']])
    return units(n,total,"bounded_path_pilot",**extra)


def graphs(d,base,ids):
    path=graph_dir(d)
    be,h=big_read(path/'BE.json',[('prefix_records',4)],lambda k,r:r['prefix_id'])
    cv=read_sealed(path/'coverage.json')
    for obj in [be,cv]:
        i=obj['identity']
        require(i['checkpoint']==base['checkpoint'] and i['dataset']==base['dataset_sha256'] and
                sorted(i['prefix_ids'])==ids and i['class_order']==base['class_order'],path)
    require(sorted(be['prefix_records'])==ids and be['status']=='completed',path)
    n=sum(2**(v['k']+1) for v in cv['per_prefix'].values())
    require(n==cv['expected'] and sorted(cv['per_prefix'])==ids,path)
    with closing(dbread(path/'ledger.sqlite')) as db:
        done=db.execute("select count(*) from contexts").fetchone()[0]
    ae=units(n,done,"pilot_then_exact_or_sampled",reported=cv['completed'],folder=str(path),
             max_k=max(v['k'] for v in cv['per_prefix'].values()))
    if done==n:
        result=read_sealed(path/'AE.json')
        ae.update(file_sha256=file_hash(path/'AE.json'),edges=len(result['edges']))
    return units(len(ids),len(ids),'preserve',folder=str(path),payload_sha256=h,edges=len(be['edges'])),ae


def audit(d):
    guard()
    print('checking',d,flush=True)
    p,h=prepared(d)
    a=ART/d
    config=ROOT/'configs/datasets'/(d.removesuffix('-v1')+'.json')
    cfg=json.loads(config.read_bytes())
    raw=(config.parent/cfg['path']).resolve()
    require(file_hash(raw)==p['raw_sha256']==cfg['expected_sha256'] and fingerprint(cfg)==p['config_sha256'],config)
    require(fingerprint(p['split'])==p['split_sha256'] and not set(p['split']['train']).intersection(p['split']['test']),d)
    test={r['prefix_id']:r for r in p['prefixes']['test']}
    ids=sorted(test)
    require(len(ids)==len(p['prefixes']['test']) and all(k==fingerprint([p['processed_sha256'],p['split_sha256'],r['case_id'],len(r['activities'])]) for k,r in test.items()),d)
    pred=read_sealed(a/'predictions.json')
    b=pred['identity'].copy()
    require(h==b['dataset_sha256'] and b['split_sha256']==p['split_sha256'] and b['vocabulary']==p['vocabulary']
            and b['vocabulary_sha256']==fingerprint(p['vocabulary']) and b['processed_sha256']==p['processed_sha256'],d)
    b.update(checkpoint=pred['checkpoint_sha256'],prepared_file=file_hash(DATA/(d+'.json')),raw_sha256=p['raw_sha256'],
             class_order=pred['class_order'],prefix_ids_sha256=fingerprint(ids),raw=str(raw),config_sha256=p['config_sha256'])
    b['reference']=model(a/'base/checkpoint.pt',b,'BASE',1729)
    require(b['reference']['sha256']==b['checkpoint'] and sorted(r['prefix_id'] for r in pred['records'])==ids,d)
    out=p['vocabulary']['outputs']
    require(pred['class_order']==sorted(out,key=out.get),d)
    for r in pred['records']:
        probs=r['probabilities']
        require(test[r['prefix_id']]['target']==r['target'] and abs(sum(probs)-1)<1e-6 and min(probs)>=0 and len(probs)==len(out)
                and pred['class_order'][np.argmax(probs)]==r['predicted'],d)
    scores=predictive_metrics([r['target'] for r in pred['records']],[r['predicted'] for r in pred['records']])
    require(scores==pred['metrics'],d)
    b['prediction']=units(len(ids),len(ids),"preserve",metrics=scores,sha256=file_hash(a/'predictions.json'))
    del pred
    for key in (['E2','E3','E2-AC'] if d=='helpdesk-v1' else ['E2','E3']):
        print(d,key,flush=True)
        b[key]=study(d,key,b,ids,test)
    print(d,'E1 and graphs',flush=True)
    b['E1']=e1(d,b,ids)
    b['BE'],b['AE']=graphs(d,b,ids)
    cohort=[r['prefix_id'] for r in sample_prefixes(list(test.values()))]
    ev=next(a.glob('evaluation-*/evaluation.json'),None)
    b['XAI']=dict(expected_prefixes=len(cohort),cohort=fingerprint(cohort),seed=404,methods={})
    if ev:
        r=read_sealed(ev)
        require(r['sample_ids']==cohort and r['sample_seed']==404 and r['baseline_checkpoint']==b['checkpoint'],ev)
        for method,item in r['methods'].items():
            rows=item['records']
            require(sorted(v['prefix_id'] for v in rows)==cohort,ev)
            b['XAI']['methods'][method]={k:stats([v['values'][k] for v in rows]) for k in rows[0]['values']}
        b['XAI'].update(file=str(ev),sha256=file_hash(ev))
    b['resources']={'device':'cpu','baseline_seconds':b['reference']['seconds'],'wall_budget_seconds':86400}
    save('initial/'+d+'.json',b)
    progress(f"Đã đối chiếu {d} · {len(ids)} prefix, E2 {b['E2']['unique_units']}, E3 {b['E3']['verified']}, AE {b['AE']['verified']}/{b['AE']['expected']}.")
    return b


if __name__=='__main__':
    torch.set_num_threads(1)
    results={}
    for d in sys.argv[1:] or LOGS:
        try:
            dest=OUT/'initial'/(d+'.json')
            results[d]=read_sealed(dest) if dest.exists() else audit(d)
        except Exception:
            traceback.print_exc()
        gc.collect()
    if set(results)==set(LOGS):
        save('experiment_state_manifest.json',dict(logs=results,source=source_hash(),stage='recovery-inventory'))
    require(len(results)==len(sys.argv[1:] or LOGS),'incomplete inventory')
