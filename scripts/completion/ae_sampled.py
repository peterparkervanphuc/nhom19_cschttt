"""AE-Sampled: stratify by cardinality, retain both scenarios and common random numbers."""
from ae_validate import *
from ledger import inventory
from nhom19_process_xai.model.training import run_lock
import zlib


def case(d,role):
    b=inventory(d)
    folder=graph_dir(d)
    if role=='candidate':
        obj=read_sealed(OUT/'XAI'/d/'selection.json')
        require(obj['baseline']==b['checkpoint'] and obj['cohort']==b['XAI']['cohort'],d)
        s=obj['selected']
        b={**b,'reference':s,'checkpoint':s['sha256']}
        if 'file' in b['XAI']:folder=Path(b['XAI']['file']).parent/'candidate-graphs'
        else:folder=OUT/'XAI'/d/'candidate-graphs'
    return b,folder


def run(d,role,device,budget):
    b,folder=case(d,role)
    groups,sources,total,h=cohort(d,b,folder,role=='baseline')
    engine=Engine(b,sources,device)
    base=OUT/'AE'/d/'sampled'/role/str(budget)
    identity=dict(method='AE-Sampled',category='C',role=role,dataset=b['dataset_sha256'],prefixes=b['prefix_ids_sha256'],
        checkpoint=b['checkpoint'],be=h,groups=fingerprint(groups),schedule=total,device=device,version=str(torch.__version__),
        engine=file_hash(Path(__file__).with_name('ae_core.py')),program=file_hash(Path(__file__)),
        seed_rule='seed:first prefix_id of identical labels, relevance and predictions',seeds=list(SEEDS),budget=budget,
        design='SRSWOR in each cardinality j, inclusion min(1,budget/binom(k,j)). Shared codes for Most and Few.')
    votes=np.zeros((len(SEEDS),2,*engine.shape))
    coverage=sampled=calls=storage=0
    shards=[]
    secs=0.
    size=64
    if d not in REF:
        choice=read_sealed(OUT/'AE/choice.json')
        require(choice['budget']==budget and choice['engine']==identity['engine'],'validation needed')
    progress(f'AE-Sampled · {d} {role}, {len(groups)} nhóm, tối đa {budget} tập con mỗi tầng, {device}.')
    with meter() as cost:
        for j in range(0,len(groups),size):
            guard()
            if device=='cuda':require(torch.cuda.mem_get_info()[0]>512*1024**2,'VRAM')
            rows=groups[j:j+size]
            path=base/'blocks'/f'{j:07d}.z'
            key=fingerprint([identity,j,rows])
            if not path.exists():
                start=time.monotonic()
                engine.calls=engine.fallback=0
                chunk=np.zeros_like(votes)
                done=n=0
                for group,ids in rows:
                    engine.setup(group)
                    full=math.comb(engine.k,engine.k//2)<=budget
                    for i,seed in enumerate(SEEDS):
                        if not i or not full:
                            v,m=engine.sample(budget,f'{seed}:{ids[0]}')
                        chunk[i]+=len(ids)*v
                    done+=len(ids)*(2<<engine.k)
                    n+=len(ids)*2*m
                rec=dict(identity=key,votes=chunk.tolist(),contexts=done,sampled=n,calls=engine.calls,
                         fallback=engine.fallback,seconds=time.monotonic()-start)
                atomic_write(path,lambda tmp:tmp.write_bytes(zlib.compress(encoded(seal(rec)),3)))
            rec=decode(zlib.decompress(path.read_bytes()))
            require(rec['identity']==key,path)
            votes+=np.array(rec['votes'])
            coverage+=rec['contexts']
            sampled+=rec['sampled']
            calls+=rec['calls']
            secs+=rec['seconds']
            shards.append(file_hash(path))
            storage+=path.stat().st_size
            if j%(size*10)==0 or j+size>=len(groups):
                save(base/'progress.json',dict(identity=identity,groups=len(groups),completed=min(len(groups),j+size),
                    sample=sampled,seconds=secs,bytes=storage,current=guard()))
    require(coverage==total and sampled<=total,'logical coverage')
    graphs=[finish(v,sources,engine.targets) for v in votes]
    tests=[compare(x,y) for x,y in combinations(graphs,2)]
    edge_sets=[set(map(tuple,x['edges'])) for x in graphs]
    freq=[(list(e),sum(e in s for s in edge_sets)) for e in sorted(set.union(*edge_sets))]
    raw=votes.sum(2)
    norm=np.stack([x['normalized'] for x in graphs])
    gate=raw.sum(-1)>1e-12
    change=np.argwhere(gate.any(0)!=gate.all(0))
    result=dict(identity=identity,primary_seed=SEEDS[0],graphs=graphs,comparisons=tests,frequency=freq,
        sign_changes=change.tolist(),raw_sd=np.std(raw,axis=0,ddof=1).tolist(),
        normalized_sd=np.std(norm,axis=0,ddof=1).tolist(),sampled_per_seed=sampled,storage=storage,seconds=secs,
        session=cost,shards=shards,physical=calls)
    if d in REF:
        ref=original_graph(folder/'AE.json')
        result['reference']=[compare(x,ref) for x in graphs]
    save(base/'summary.json',result)
    progress(f"AE-Sampled · {d} {role} · {sampled} ngữ cảnh/seed, {len(graphs[0]['edges'])} cạnh seed 6101, Jaccard tối thiểu giữa seed {min(x['jaccard'] for x in tests):.5f}.")


if __name__=='__main__':
    device=sys.argv[1]
    if sys.argv[2]=='validation':
        for d in REF:
            for budget in BUDGETS:
                with run_lock(OUT/'AE'/d/'sampled/candidate'):run(d,'candidate',device,budget)
    else:
        for d in sys.argv[2:]:
            require(d in LOGS and d not in REF+['bpic12-o-v1','bpic13-cp-v1'],d)
            for role in ('baseline','candidate'):
                if role=='candidate' and not (OUT/'XAI'/d/'selection.json').exists():continue
                budget=read_sealed(OUT/'AE/choice.json')['budget']
                if not (OUT/'AE'/d/'sampled'/role/str(budget)/'summary.json').exists():
                    with run_lock(OUT/'AE'/d/'sampled'/role):run(d,role,device,budget)
