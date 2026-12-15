"""Reference equivalence and predeclared approximation sweep for AE."""
from ae_core import *
from bounded import meter
from itertools import combinations

REF=['synthetic-sequence','synthetic-long-dist-dep','helpdesk-v1']
BUDGETS=(1,4,16,64)
SEEDS=(6101,6102,6103)


def validate(d,device):
    b=read_sealed(OUT/'initial'/(d+'.json'))
    folder=graph_dir(d)
    truth=original_graph(folder/'AE.json')
    groups,sources,total,h=cohort(d,b,folder)
    require(sources==truth['sources'] and b['class_order']==truth['targets'],d)
    engine=Engine(b,sources,device)
    dest=OUT/'AE'/d/'validation'/device
    ident=dict(dataset=b['dataset_sha256'],checkpoint=b['checkpoint'],be=h,reference=file_hash(folder/'AE.json'),
               engine=file_hash(Path(__file__).with_name('ae_core.py')),device=device,version=torch.__version__)
    checks=[]
    for budget in (0,*BUDGETS):
        graphs=[]
        for seed in SEEDS if budget else [0]:
            path=dest/f'{budget}-{seed}.json'
            if not path.exists():
                engine.calls=engine.fallback=0
                chosen=0
                votes=np.zeros((2,*engine.shape))
                engine.original.clear()
                with meter() as cost:
                    for key,ids in groups:
                        engine.setup(key)
                        if budget:
                            v,n=engine.sample(budget,f'{seed}:{ids[0]}')
                        else:
                            n=1<<engine.k
                            v=engine.interval(0,n)
                        chosen+=len(ids)*2*n
                        votes+=len(ids)*v
                res=finish(votes,sources,engine.targets)
                diff=compare(res,truth)
                save(path,dict(identity=ident,budget=budget,seed=seed,schedule=total,contexts=chosen,
                    forwards=engine.calls,fallback=engine.fallback,graph=res,cost=cost,comparison=diff))
            row=read_sealed(path)
            require(row['identity']==ident,path)
            diff=row['comparison']
            print(d,device,budget,seed,row['contexts'],diff,flush=True)
            if not budget:
                require(row['contexts']==total and diff['jaccard']==1 and diff['relative_L1']<1e-5
                        and diff['normalized_max']<1e-4 and not diff['sign_gate_changes'],'exact parity')
            graphs.append(row['graph'])
            checks.append(dict(budget=budget,seed=seed,bytes=path.stat().st_size,**diff))
        checks[-1]['pair_jaccard']=[compare(a,c)['jaccard'] for a,c in combinations(graphs,2)]
    save(dest/'sweep.json',dict(identity=ident,checks=checks))
    progress(f'Kiểm định AE {device} · {d} · {total} ngữ cảnh, trùng toàn bộ cạnh. Đã đo 4 mức lấy mẫu × 3 seed.')


if __name__=='__main__':
    for d in REF: validate(d,sys.argv[1])
