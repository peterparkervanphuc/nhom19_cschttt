"""Extended BE and AE-Sampled evaluation. Exact and stratified E1 cohorts stay separate."""
from xai_replay import *
from bounded import forward,load_net,meter
from nhom19_process_xai.evaluate.metrics import cosine_similarity
from nhom19_process_xai.model.training import run_lock
from e1_sampled import inputs_for,schedules,old_sepsis
from sampling import design
from contextlib import nullcontext


def exact(db,pid):
    record=decode(db.execute("select payload from prefixes where prefix_id=? and complete=1",(pid,)).fetchone()[0])
    v=[]
    for raw, in db.execute('select payload from variants where prefix_id=? order by ordinal',(pid,)):
        row=decode(raw)
        v.append((row['original_activity'],tuple(row['activities']),row['cosine_similarity'],1))
    require(record['prefix_id']==pid and len(v)==record['completed_variants']==record['expected_variants'],pid)
    return record['common'],v


def sampled_batches(d,b,rows,chosen,db,base):
    seed=5101
    e1=OUT/'E1'/d
    data=e1/'sampled'/str(seed)
    obj=read_sealed(data/'summary.json')
    config=obj['identity']
    require(config['checkpoint']==b['checkpoint'] and config['prefixes']==b['prefix_ids_sha256'] and
            config['plan']==file_hash(e1/'plan.json') and config['seed']==seed,config)
    s=read_sealed(e1/'schedule.json')
    budget=config['budget']
    groups=defaultdict(list)
    done,_=old_sepsis(d,b)
    first=[]
    for pid,row in rows.items():
        if pid not in done:groups[row].append(pid)
        elif pid in chosen:first.append((row,[pid],lambda pid=pid:exact(db,pid),False))
    if first:yield first
    plan=design(d,s,groups)
    parts=sorted(groups.items(),key=lambda e:(len(e[0]),e[0]))
    at=0
    j=0
    while at<len(parts):
        size=max(1,min(128,8192//((budget+1)*len(parts[at][0])+60)))
        part=parts[at:at+size]
        path=data/'chunks'/f'{j:06d}.npz'
        def details(part=part,path=path):
            with np.load(path) as z:
                meta=decode(z['info'].item())
                sim=z['similarity']
                require(meta['key']==fingerprint([config,part]) and meta['sha']==hashlib.sha256(sim.tobytes()).hexdigest(),path)
                start=0
                for (x,ids),record in zip(part,meta['output'],strict=True):
                    n=record['sampled']
                    values=sim[start:start+n]
                    start+=n
                    keep=[i for i in ids if i in chosen]
                    if keep:
                        def get(x=x,record=record,values=values):
                            return record['common'],[(x[i],a,float(c),w) for (i,w,a),c in zip(schedules(x,plan,s,seed,budget),values,strict=True)]
                        yield x,keep,get,True
                require(start==len(sim),path)
        if any(pid in chosen for x,ids in part for pid in ids):yield list(details())
        j+=1
        at+=size
    require(j==obj['blocks'],j)


def exact_batches(rows,chosen,db):
    groups=defaultdict(list)
    for pid in sorted(chosen):groups[rows[pid]].append(pid)
    parts=list(groups.items())
    for j in range(0,len(parts),64):
        yield [(x,ids,lambda pid=ids[0]:exact(db,pid),False) for x,ids in parts[j:j+64]]


def co03(net,inputs,labels,baseline,common,obs,scalar=False):
    key=inputs_for(labels,inputs)
    cand=forward(net,[key],1)[key][0]
    sim=cosine_similarity(baseline,cand)
    if sim<.8 or common is None:return sim,False,None
    keys=[inputs_for(a,inputs) for _,a,_,_ in obs]
    predictions=forward(net,dict.fromkeys(keys),1 if scalar else 128)
    state={k:[0.,0.] for k in sorted(set(labels))}
    for (orig,_,_,w),t in zip(obs,keys,strict=True):
        state[orig][0]+=w*(1-cosine_similarity(cand,predictions[t][0]))
        state[orig][1]+=w
    raw=np.array([a/w for a,w in state.values()])
    importance=normalize_importance(raw)
    fs=cosine_similarity(common,importance) if importance is not None else None
    if not scalar and (raw.sum()<1e-5 or (fs is not None and abs(fs-.8)<1e-4)):
        return co03(net,inputs,labels,baseline,common,obs,True)
    return sim,fs is not None and fs>=.8,fs


def be_pair(d,b,ref,check):
    path=Path(b['XAI']['file']).parent/'candidate-graphs' if check else OUT/'XAI'/d/'candidate-graphs'
    graphs=[]
    for folder,cp in [(graph_dir(d),b['checkpoint']),(path,ref['sha256'])]:
        obj,h=big_read(folder/'BE.json',[('prefix_records',4)],lambda k,r:None)
        require(obj['identity']['checkpoint']==cp and obj['identity']['class_order']==b['class_order'],d)
        if cp==b['checkpoint']:require(h==b['BE']['payload_sha256'],d)
        else:require(h==read_sealed(OUT/'XAI'/d/'candidate-graphs/verification.json')['sha'],d)
        graphs.append(edge(obj))
    return tuple(graphs)


def run(d,check=False):
    b=inventory(d)
    root=OUT/'XAI'/d
    choice=read_sealed(root/'selection.json')
    ref=choice['selected']
    require(choice['baseline']==b['checkpoint'] and choice['cohort']==b['XAI']['cohort'],d)
    approx=d in [CM,BP,'sepsis-v1']
    methods={'BE':be_pair(d,b,ref,check)}
    if not check:
        budget=read_sealed(OUT/'AE/choice.json')['budget']
        graphs=[read_sealed(OUT/'AE'/d/'sampled'/role/str(budget)/'summary.json') for role in ('baseline','candidate')]
        require([g['identity']['checkpoint'] for g in graphs]==[b['checkpoint'],ref['sha256']],d)
        for i in range(3):methods[f'AE-Sampled-{6101+i}']=tuple(edge(g['graphs'][i]) for g in graphs)
    p,h=prepared(d)
    require(h==b['dataset_sha256'],d)
    ids=[x['prefix_id'] for x in sample_prefixes(p['prefixes']['test'])]
    require(fingerprint(ids)==b['XAI']['cohort'],d)
    rows={r['prefix_id']:tuple(r['activities']) for r in p['prefixes']['test']}
    del p
    info=read_sealed(ART/d/'predictions.json')
    require(info['checkpoint_sha256']==b['checkpoint'] and info['class_order']==b['class_order'],d)
    probs={r['prefix_id']:r['probabilities'] for r in info['records']}
    del info
    identity=dict(dataset=b['dataset_sha256'],checkpoint=b['checkpoint'],cohort=b['XAI']['cohort'],
        split=b['split_sha256'],candidate=ref['sha256'],classes=b['class_order'],metrics=list(METRICS),
        graph_pairs={k:[fingerprint(sorted(g)) for g in pair] for k,pair in methods.items()},
        feature_source=file_hash(OUT/'E1'/d/'sampled/5101/summary.json') if approx else b['E1']['ledger_sha256'],
        design='E1-Sampled 5101' if approx else 'E1-Exact',sample_seed=404,
        script=file_hash(Path(__file__)),replay=file_hash(Path(__file__).with_name('xai_replay.py')))
    if b['E1'].get('ledger'):require(file_hash(Path(b['E1']['ledger']))==b['E1']['ledger_sha256'],d)
    net=load_net({**b,'checkpoint':ref['sha256'],'reference':ref},'cpu')
    dest=root/('check' if check else 'extended')
    result={}
    gates={}
    with meter() as cost, (closing(dbread(Path(b['E1']['ledger']))) if b['E1'].get('ledger') else nullcontext()) as db:
        selected=set(ids)
        batches=sampled_batches(d,b,rows,selected,db,root) if approx else exact_batches(rows,selected,db)
        for j,part in enumerate(batches):
            guard()
            path=dest/'parts'/f'{j:06}.z'
            tag=fingerprint([identity,[(x,pids,w) for x,pids,get,w in part]])
            if not path.exists():
                data=[]
                for labels,pids,get,weighted in part:
                    p=probs[pids[0]]
                    require(all(probs[pid]==p for pid in pids),d)
                    common,obs=get()
                    targets=[a for a,v in zip(b['class_order'],p) if v>.1]
                    sim,eligible,fs=co03(net,b['vocabulary']['inputs'],labels,p,common,obs)
                    features=(common,[(k,frozenset(a for a in x if a is not None),v,w) for k,x,v,w in obs])
                    vals=[evaluate(labels,targets,features,(sim,eligible),*pair,weighted) for pair in methods.values()]
                    data.append((sim,eligible,fs,vals))
                atomic_write(path,lambda tmp:tmp.write_bytes(zlib.compress(encoded(seal(dict(key=tag,records=data))))))
            rec=decode(zlib.decompress(path.read_bytes()))
            require(rec['key']==tag,path)
            for (_,pids,_,_),row in zip(part,rec['records'],strict=True):
                for pid in pids:
                    require(pid not in result,pid)
                    result[pid]=row[-1]
                    gates[pid]=row[:3]
            if j%50==0:save(dest/'progress.json',dict(identity=identity,completed=len(result),next_batch=j+1,resources=guard()))
    require(sorted(result)==ids,d)
    arr=array([result[pid] for pid in ids])
    if check:
        truth=history(b)['BE']
        original=array([[truth[i][0][k] for k in METRICS] for i in ids])
        require(np.allclose(arr[:,0],original,atol=1e-10,rtol=0,equal_nan=True),d)
        require(all(gates[i][1]==truth[i][1][1] for i in ids),'gates')
    final={}
    for i,name in enumerate(methods):
        matrix=arr[:,i]
        receipt=write_values(dest/name,ids,matrix,dict(identity,method=name))
        final[name]=dict(values=receipt,metrics=describe_rows(matrix),paired_minus_BE=paired(ids,matrix,arr[:,0]))
    save(dest/'summary.json',dict(identity=identity,methods=final,resources=cost,verified_reference=check))
    progress(f'XAI · {d} · {len(ids)} tiền tố, {len(methods)} phương án, {sum(g[1] for g in gates.values())} cặp đủ điều kiện consistency.')


if __name__=='__main__':
    for d in sys.argv[1:]:
        require(d in LOGS,d)
        with run_lock(OUT/'XAI'/d/'extended'):run(d,'file' in inventory(d)['XAI'])
