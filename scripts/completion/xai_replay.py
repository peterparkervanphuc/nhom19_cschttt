"""Project graph pairs on identical seed-404 cohorts. Reuse sealed E1 outputs and Co03 gates."""
from ledger import inventory,describe
from common import *
from nhom19_process_xai.evaluate.metrics import completeness,compactness,tau_b,agreement,jaccard
from nhom19_process_xai.evaluate.xai import METRICS,sample_prefixes
from nhom19_process_xai.experiments.studies import normalize_importance
from nhom19_process_xai.experiments.e1_streaming import decode
from nhom19_process_xai.graphs.relations import project
from contextlib import closing
from collections import defaultdict
import numpy as np
import zlib


def history(b):
    p=Path(b['XAI']['file'])
    require(file_hash(p)==b['XAI']['sha256'],p)
    result={}
    with p.open('rb') as f,mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ) as buf:
        for method in b['XAI']['methods']:
            section=buf.find(b'\n    "methods": {')
            require(section>0,p)
            start=buf.find(b'\n      "'+method.encode()+b'": {',section)
            require(start>section,method)
            start=buf.find(b'\n        "records": [',start)
            at=buf.find(b'[',start)+1
            end=buf.find(b'\n        ]',at)
            require(0<start<at<end,p)
            rows={}
            while at+12<end:
                i=buf.find(b'\n          }',at)+12
                require(at<i<=end,p)
                row=json.loads(buf[at:i])
                pid=row['prefix_id']
                require(pid not in rows,pid)
                gate=row['consistency_gate']
                rows[pid]=(row['values'],(gate['prediction_similarity'],gate['eligible']))
                at=i+1
            require(fingerprint(sorted(rows))==b['XAI']['cohort'],p)
            result[method]=rows
    return result


def exact_features(db,pid):
    raw=db.execute('select payload from prefixes where complete=1 and prefix_id=?',(pid,)).fetchone()
    rec=decode(raw[0])
    vals=[]
    for raw, in db.execute('select payload from variants where prefix_id=? order by ordinal',(pid,)):
        row=decode(raw)
        vals.append((row['original_activity'],frozenset(x for x in row['activities'] if x is not None),row['cosine_similarity'],1))
    require(len(vals)==rec['expected_variants'] and rec['prefix_id']==pid,pid)
    return rec['common'],vals


def evaluate(labels,targets,features,gate,edges,other,weighted=False):
    common,variants=features
    projected=project(edges,labels)
    complete=completeness(set(targets),{t for _,t in projected})
    compact=compactness(projected)
    effects=defaultdict(list)
    near,far=[],[]
    cache={}
    for original,activities,sim,w in variants:
        if activities not in cache:cache[activities]=jaccard(projected,project(edges,activities))
        overlap=cache[activities]
        effects[original].append((1-overlap,w))
        (near if sim>=.8 else far).append((agreement(sim,overlap),w))
    def mean(pairs):
        if not pairs:return None
        if weighted:return sum(v*w for v,w in pairs)/sum(w for _,w in pairs)
        return float(np.mean([v for v,_ in pairs]))
    require(set(effects)==set(labels),'universe')
    exp=normalize_importance(np.array([mean(effects[k]) for k in sorted(effects)]))
    cor=tau_b(common,exp) if common is not None and exp is not None else None
    sim,eligible=gate
    consistency=agreement(sim,jaccard(projected,project(other,labels))) if eligible else None
    return [cor,complete['precision'],complete['recall'],complete['f1'],consistency,mean(near),mean(far),
            compact['rule_count'],compact['mean_rhs']]


def array(rows):
    return np.asarray(rows,dtype=float)


def describe_rows(arr):
    return {k:describe(arr[:,i]) for i,k in enumerate(METRICS)}


def validate_stats(result,stored):
    for name,v in result.items():
        ref=stored[name]
        require(v['finite']==ref['n_valid'] and v['n']==ref['n_total'],name)
        for key in ('mean','sd','median'):
            require(v[key]==ref[key] or abs(v[key]-ref[key])<1e-10,(name,key,v,ref))


def edge(x):
    return set(map(tuple,x['edges']))


def paired(ids,a,b):
    require(a.shape==b.shape==(len(ids),9),'shape')
    result=describe_rows(a-b)
    for j,k in enumerate(METRICS):
        mask=np.isfinite(a[:,j])&np.isfinite(b[:,j])
        result[k].update(intersection=fingerprint([pid for pid,m in zip(ids,mask) if m]),
                         left=describe(a[mask,j]),right=describe(b[mask,j]))
    return result


def write_values(folder,ids,values,identity):
    path=folder/'values.npz'
    require(values.shape==(len(ids),len(METRICS)) and not np.isinf(values).any(),'matrix')
    key=fingerprint([identity,ids,list(METRICS)])
    def store(p):
        with p.open('wb') as f:np.savez_compressed(f,values=values,key=key,ids=np.asarray(ids,dtype='S64'))
    guard()
    if not path.exists():atomic_write(path,store)
    with np.load(path) as v:
        require(v['key'].item()==key and v['ids'].astype(str).tolist()==ids
                and np.array_equal(v['values'],values,equal_nan=True),path)
    return file_hash(path)


def replay(d,validation):
    b=inventory(d)
    records=history(b)
    ids=sorted(records['BE'])
    original={m:array([[rows[i][0][k] for k in METRICS] for i in ids]) for m,rows in records.items()}
    for m,x in original.items():validate_stats(describe_rows(x),b['XAI']['methods'][m])
    aedir=OUT/'AE'/d
    root=OUT/'XAI'/d
    data,digest=prepared(d)
    require(digest==b['dataset_sha256'],d)
    labels={p['prefix_id']:tuple(p['activities']) for p in sample_prefixes(data['prefixes']['test'])}
    require(ids==sorted(labels),d)
    del data
    info=read_sealed(ART/d/'predictions.json')
    require(info['checkpoint_sha256']==b['checkpoint'] and info['class_order']==b['class_order'],d)
    targets={p['prefix_id']:[a for a,v in zip(b['class_order'],p['probabilities']) if v>.1] for p in info['records']}
    del info
    sel=read_sealed(root/'selection.json')['selected']
    variants={}
    if validation:
        for budget in [0,1,4,16,64]:
            for seed in ([6101,6102,6103] if budget else [0]):
                base=read_sealed(aedir/f'validation/cpu/{budget}-{seed}.json')['graph']
                candidate=(read_sealed(aedir/f'sampled/candidate/{budget}/summary.json')['graphs'][seed-6101] if budget else
                    read_sealed(Path(b['XAI']['file']).parent/'candidate-graphs/AE.json'))
                variants[f'{budget}-{seed}']=edge(base),edge(candidate)
    elif d in ['bpic12-o-v1','bpic13-cp-v1']:
        graphs=[read_sealed(aedir/'exact'/role/'summary.json') for role in ('baseline','candidate')]
        require([g['identity']['checkpoint'] for g in graphs]==[b['checkpoint'],sel['sha256']],d)
        variants['AE-Exact']=tuple(edge(g['graph']) for g in graphs)
    else:
        budget=read_sealed(OUT/'AE/choice.json')['budget']
        graphs=[read_sealed(aedir/'sampled'/role/str(budget)/'summary.json') for role in ('baseline','candidate')]
        require([g['identity']['checkpoint'] for g in graphs]==[b['checkpoint'],sel['sha256']],d)
        for i in range(3):variants[f'AE-Sampled-{6101+i}']=tuple(edge(g['graphs'][i]) for g in graphs)
    groups=defaultdict(list)
    for i,pid in enumerate(ids):groups[labels[pid]].append(i)
    out={key:np.full((len(ids),9),np.nan) for key in variants}
    require(file_hash(Path(b['E1']['ledger']))==b['E1']['ledger_sha256'],d)
    with closing(dbread(Path(b['E1']['ledger']))) as db:
        for idx,(x,indices) in enumerate(groups.items()):
            if idx%100==0:guard()
            pid=ids[indices[0]]
            gate=records['BE'][pid][1]
            require(all(gate==records['BE'][ids[i]][1] and targets[ids[i]]==targets[pid] for i in indices),pid)
            features=exact_features(db,pid)
            memo={}
            for key,(base,other) in variants.items():
                pair=frozenset(base),frozenset(other)
                if pair not in memo:memo[pair]=evaluate(x,targets[pid],features,gate,base,other)
                out[key][indices]=memo[pair]
    result={}
    for key,a in out.items():
        if key=='0-0':
            require(np.allclose(a,original['AE'],atol=1e-10,rtol=0,equal_nan=True),'replay parity')
        identity=dict(dataset=d,cohort=b['XAI']['cohort'],checkpoint=b['checkpoint'],candidate=sel['sha256'],
            graph_pair=[fingerprint(sorted(x)) for x in variants[key]],ledger=b['E1']['ledger_sha256'],
            historical=b['XAI']['sha256'],method=key,metrics=list(METRICS))
        digest=write_values(root/'replay'/key,ids,a,identity)
        r=dict(identity=identity,values=digest,metrics=describe_rows(a),paired_minus_BE=paired(ids,a,original['BE']))
        if validation:r['minus_exact']=paired(ids,a,original['AE'])
        result[key]=r
    save(root/('validation.json' if validation else 'replay.json'),result)
    progress(f"XAI · {d} · {len(variants)} cặp đồ thị, {len(ids)} tiền tố, 9 chỉ số, seed 404.")


if __name__=='__main__':
    for d in sys.argv[1:]:
        require(d in LOGS,d)
        replay(d,d in ['synthetic-sequence','synthetic-long-dist-dep','helpdesk-v1'])
