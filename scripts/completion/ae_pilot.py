"""Bounded AE throughput pilot and FP32 device check."""
from ae_validate import *


def pilot(d,device):
    b=read_sealed(OUT/'initial'/(d+'.json'))
    folder=graph_dir(d)
    groups,sources,total,h=cohort(d,b,folder)
    eng=Engine(b,sources,device)
    ident=dict(dataset=b['dataset_sha256'],checkpoint=b['checkpoint'],be=h,engine=file_hash(Path(__file__).with_name('ae_core.py')),
               device=device,version=str(torch.__version__),pilot=file_hash(Path(__file__)))
    path=OUT/'AE'/d/f'pilot-{device}.json'
    if path.exists():
        require(read_sealed(path)['identity']==ident,path)
        return
    if d in REF:
        truth=original_graph(folder/'AE.json')
        votes=np.zeros((2,*eng.shape))
        with meter() as cost:
            for key,ids in groups:
                eng.setup(key)
                votes+=len(ids)*eng.interval(0,1<<eng.k,2048)
        diff=compare(finish(votes,sources,eng.targets),truth)
        require(diff['jaccard']==1 and diff['relative_L1']<1e-5 and diff['normalized_max']<1e-4
                and not diff['sign_gate_changes'],'exact parity')
        save(path,dict(identity=ident,comparison=diff,cost=cost,logical=total))
        print(d,diff)
        return
    def k(key):return sum(a in key[1] for a in key[0])
    n=sum((1<<k(x))*(1 if k(x)==len(x[0]) else 2) for x,_ in groups if x[2])
    key,ids=max((g for g in groups if g[0][2]),key=lambda g:k(g[0]))
    eng.setup(key)
    eng.interval(0,256)
    rates=[]
    for batch in (256,2048):
        eng.calls=eng.fallback=0
        with meter() as cost:
            votes=eng.interval(0,32768,batch)
        count=eng.calls
        require(count>=32768,'coverage')
        rates.append(dict(batch=batch,cost=cost,calls=count,seconds_upper=1.5*(n*cost['seconds']/count+len(groups)*.05),
            fallback=eng.fallback,sha=fingerprint(votes.tolist()),bytes=len(encoded(votes.tolist()))))
    best=min(rates,key=lambda r:r['seconds_upper'])
    save(path,dict(identity=ident,logical=total,physical=n,groups=len(groups),pilot_id=ids[0],k=eng.k,
             length=len(key[0]),runs=rates,best=best))
    progress(f"AE · {d} · {device} · {n} đầu vào sau gộp, dự toán thời gian {best['seconds_upper']/3600:.2f} h, lô {best['batch']}.")


if __name__=='__main__':
    dev=sys.argv[1]
    for d in (REF if dev=='cuda' else [])+['bpic12-o-v1','bpic13-cp-v1']:pilot(d,dev)
