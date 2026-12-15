"""Full prefix cohort, stratified sampled replacement paths. Store similarities for graph evaluation."""
from common import *
from sampling import design,selected,reduce_scores
from bounded import meter,forward,load_net
from collections import defaultdict
from contextlib import closing
from nhom19_process_xai.experiments.e1_streaming import decode
from nhom19_process_xai.model.training import run_lock,source_hash
from nhom19_process_xai.evaluate.metrics import summary
import numpy as np
import torch


def old_sepsis(d,b):
    stored={}
    done={}
    if d=='sepsis-v1':
        with closing(dbread(Path(b['E1']['ledger']))) as db:
            for pid,complete,raw in db.execute('select prefix_id,complete,payload from prefixes'):
                if complete:
                    r=decode(raw)
                    done[pid]=dict(common=r['common'],attention=r['attention'],tau=r['tau_b'],
                                    sampled=r['completed_variants'],target=r['expected_variants'],estimated_near=r['near_count'])
                else:
                    for raw, in db.execute('select payload from variants where prefix_id=?',(pid,)):
                        r=decode(raw)
                        stored[tuple(r['activities'])]=r['probabilities'],r['attention_mass'],tuple(r['original_activity'] for _ in range(1))
                    stored['prefix']=pid
    return done,stored


def build_net_inputs(d,b):
    p,h=prepared(d)
    require(h==b['dataset_sha256'],d)
    rows=p['prefixes']['test']
    pred=read_sealed(ART/d/'predictions.json')
    require(pred['checkpoint_sha256']==b['checkpoint'] and pred['class_order']==b['class_order'],'predictions')
    probs={r['prefix_id']:r['probabilities'] for r in pred['records']}
    groups=defaultdict(list)
    done,stored=old_sepsis(d,b)
    for row in rows:
        if row['prefix_id'] not in done:groups[tuple(row['activities'])].append(row['prefix_id'])
    require(all(all(probs[k]==probs[ids[0]] for k in ids) for ids in groups.values()),'reused input probabilities')
    return groups,probs,done,stored


def schedules(labels,plan,s,seed,budget):
    for i,repl,w,_,_,_ in selected(labels,s,plan,seed,budget):
        yield i,w,labels[:i]+((None,) if repl is None else repl)+labels[i+1:]


def inputs_for(x,inputs):
    return tuple(0 if label is None else inputs.get(label,1) for label in x)


def block(net,device,inputs,parts,plan,s,seed,budget,probs,stored,check):
    seqs={}
    all_work=[]
    for labels,ids in parts:
        work=[]
        for i,w,x in schedules(labels,plan,s,seed,budget):
            if stored.get('prefix') in ids and x in stored:
                work.append((i,w,x,None))
            else:
                k=inputs_for(x,inputs)
                seqs[k]=None
                work.append((i,w,x,k))
        all_work.append(work)
    pred=forward(net,seqs)
    if check:
        cpu=check
        subset=list(seqs)[::max(1,len(seqs)//64)][:64]
        baseline=forward(cpu,subset,batch=1)
        for k in subset:
            u,v=baseline[k]
            a,t=pred[k]
            require(np.max(abs(a-u))<=1e-5 and a.argmax()==u.argmax() and np.max(abs(t-v))/max(1,4*len(k))<=1e-5,'device tolerance')
    output=[]
    arr=[]
    for (labels,ids),work in zip(parts,all_work,strict=True):
        universe=sorted(set(labels))
        idx={a:i for i,a in enumerate(universe)}
        base=np.array(probs[ids[0]])
        y=np.stack([pred[k][0] if k is not None else stored[x][0] for i,w,x,k in work])
        sim=(y*base).sum(1)/(np.linalg.norm(y,axis=1)*np.linalg.norm(base))
        require(np.isfinite(sim).all() and sim.max()<=1+1e-12,'cosine')
        sim=sim.clip(-1,1)
        arr.append(sim)
        def obs():
            for (i,w,x,k),cs in zip(work,sim,strict=True):
                mass=None
                if cs>=.8:
                    if k is None: mass=stored[x][1]
                    else:
                        mass=[0.]*len(idx)
                        for label,t in zip(x,pred[k][1],strict=True):
                            if label in idx: mass[idx[label]]+=float(t)
                yield i,w,1-float(cs),mass
        output.append(reduce_scores(labels,obs()))
    return output,np.concatenate(arr),len(seqs)


def run(d,seed,device):
    base=OUT/'E1'/d/'sampled'/str(seed)
    if (base/'summary.json').exists():
        return read_sealed(base/'summary.json')
    b=read_sealed(OUT/'initial'/(d+'.json'))
    decision=read_sealed(OUT/'E1/selection.json')
    require(decision['design']==file_hash(Path(__file__).with_name('sampling.py')),'design')
    budget=decision['budget']
    s=read_sealed(OUT/'E1'/d/'schedule.json')
    require(s['dataset']==b['dataset_sha256'] and min(v['expected_hours_unique_prefix_schedule'] for v in
            read_sealed(OUT/'E1'/d/'pilot.json')['runs'].values())>24,'pilot')
    groups,probs,done,stored=build_net_inputs(d,b)
    plan=design(d,s,groups)
    parts=sorted(groups.items(),key=lambda e:(len(e[0]),e[0]))
    identity=dict(method='E1-Sampled',class_='C',dataset=s['dataset'],checkpoint=b['checkpoint'],prefixes=b['prefix_ids_sha256'],
                  split=b['split_sha256'],order=b['vocabulary_sha256'],plan=file_hash(OUT/'E1'/d/'plan.json'),seed=seed,
                  budget=budget,device=device,torch=str(torch.__version__),training_source=source_hash(),
                  kernel=file_hash(Path(__file__).with_name('bounded.py')),design=decision['design'],schema=1)
    # Pack by upper-bound variant count, then seal each block independently.
    batches=[]
    at=0
    while at<len(parts):
        size=max(1,min(128,8192//((budget+1)*len(parts[at][0])+60)))
        batches.append(parts[at:at+size])
        at+=size
    cpu=load_net(b,'cpu')
    net=load_net(b,device)
    progress(f"E1-Sampled {d} · {len(parts)} chuỗi, {len(batches)} lô. Tiếp tục python3.11 -B -X utf8 scripts/completion/e1_sampled.py {d} {seed} {device}")
    checked=False
    storage=executions=0
    with meter() as resources:
        for j,part in enumerate(batches):
            guard()
            path=base/'chunks'/f'{j:06d}.npz'
            key=fingerprint([identity,part])
            if not path.exists():
                result,sim,n=block(net,device,b['vocabulary']['inputs'],part,plan,s,seed,budget,probs,stored,
                                   cpu if not checked or j%250==0 else None)
                checked=True
                meta=dict(key=key,output=result,unique=n,sha=hashlib.sha256(sim.tobytes()).hexdigest())
                def write(f):
                    with f.open('wb') as stream: np.savez_compressed(stream,info=encoded(seal(meta)),similarity=sim)
                atomic_write(path,write)
            with np.load(path) as obj:
                info=decode(obj['info'].item())
                require(info['key']==key and info['sha']==hashlib.sha256(obj['similarity'].tobytes()).hexdigest()
                        and sum(r['sampled'] for r in info['output'])==len(obj['similarity']),path)
            storage+=path.stat().st_size
            executions+=info['unique']
            for (_,ids),result in zip(part,info['output'],strict=True):
                for pid in ids:
                    require(pid not in done,'duplicate ID')
                    done[pid]=result
            if j%10==0 or j==len(batches)-1:
                save(base/'progress.json',dict(identity=identity,blocks=len(batches),completed=j+1,prefixes=len(done),
                    bytes=storage,resources=guard(),gpu_peak=torch.cuda.max_memory_allocated(),code=file_hash(Path(__file__))))
    require(fingerprint(sorted(done))==b['prefix_ids_sha256'] and sum(x['target'] for x in done.values())==s['total'],'E1 schedule mismatch')
    vals=[v['tau'] for v in done.values()]
    result=dict(identity=identity,logical_sampled=sum(v['sampled'] for v in done.values()),target=s['total'],
        calculated_inputs=executions,schedule='all test prefixes, within-position SRSWOR. Shared draws per DFG triple',
        weighted_tau=summary(vals),median=float(np.median([v for v in vals if v is not None])),resources=resources,
        storage=storage,code=file_hash(Path(__file__)),blocks=len(batches))
    save(base/'summary.json',result)
    progress(f"E1-Sampled {d} · seed {seed}, τ trung bình {result['weighted_tau']['mean']:.8f}, {result['weighted_tau']['n_valid']}/{len(done)} hữu hạn, {result['logical_sampled']} quan sát.")
    return result


if __name__=='__main__':
    d,seed,device=sys.argv[1:]
    require(d in (CM,BP,'sepsis-v1') and device in ('cpu','cuda'),'arguments')
    with run_lock(OUT/'E1'/d/'sampled'/seed):run(d,int(seed),device)
