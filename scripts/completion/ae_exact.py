"""Exact AE in sealed deterministic intervals. Mask-Few is complement indexed for k=n."""
from ae_core import *
from bounded import meter
from ledger import inventory
from nhom19_process_xai.model.training import run_lock
import zlib


def plan(d,role,device):
    b=inventory(d)
    f=graph_dir(d)
    if role=='candidate':
        model=read_sealed(OUT/'XAI'/d/'selection.json')['selected']
        b={**b,'checkpoint':model['sha256'],'reference':model}
        f=Path(b['XAI']['file']).parent/'candidate-graphs'
    groups,sources,total,h=cohort(d,b,f,role=='baseline')
    rates=read_sealed(OUT/'AE'/d/f'pilot-{device}.json')
    require(rates['identity']['engine']==file_hash(Path(__file__).with_name('ae_core.py')) and
            rates['identity']['version']==str(torch.__version__),d)
    def k(x):return sum(a in x[1] for a in x[0])
    n=sum((1<<k(x))*(1 if k(x)==len(x[0]) else 2) for x,_ in groups if x[2])
    seconds=rates['best']['seconds_upper']*max(n/rates['physical'],len(groups)/rates['groups'])
    require(seconds<86400 and max(k(x) for x,_ in groups)<=30,(d,seconds))
    ident=dict(dataset=b['dataset_sha256'],checkpoint=b['checkpoint'],prefixes=b['prefix_ids_sha256'],
        be=h,engine=rates['identity']['engine'],torch=str(torch.__version__),device=device,role=role,
        script=file_hash(Path(__file__)),batch=rates['best']['batch'],logical=total,physical=n,
        method='AE-Exact',group_sha=fingerprint(groups),pilot_seconds=seconds)
    old={}
    if role=='baseline' and b['AE']['verified']:
        path=f/'ledger.sqlite'
        with closing(dbread(path)) as db:
            for pid,scenario,subset,raw in db.execute('select * from contexts'):
                row=decode(raw)
                require(scenario=='most' and subset=='0' and row['prefix_id']==pid and row['k']==0
                        and row['scenario']==scenario and row['subset']==subset and pid not in old,pid)
                old[pid]=row
        require(len(old)==b['AE']['verified']==1,d)
        ident['prior']=file_hash(path)
    jobs=[]
    pending=[]
    weight=0
    for i,(key,ids) in enumerate(groups):
        end=1<<k(key)
        for lo in range(0,end,65536):
            hi=min(end,lo+65536)
            if weight+hi-lo>262144 or len(pending)>=128:
                jobs.append(pending)
                pending=[]
                weight=0
            pending.append((i,lo,hi))
            weight+=hi-lo
    if pending:jobs.append(pending)
    return b,groups,sources,ident,old,jobs


def compute(d,role,device,folder):
    b,groups,sources,ident,old,jobs=plan(d,role,device)
    engine=Engine(b,sources,device)
    require(shutil.disk_usage(OUT).free-.2*shutil.disk_usage(OUT).total>128*1024**2+len(jobs)*32768,'AE reserve')
    progress(f"AE-Exact {d} {role}, {ident['logical']} ngữ cảnh, {len(jobs)} lô. Lệnh tiếp tục python3.11 -B -X utf8 scripts/completion/ae_exact.py {d} {role} {device}")
    votes=np.zeros((2,*engine.shape))
    count=reused=calls=storage=fallback=0
    cumulative=0.
    shards=[]
    with meter() as r:
        for j,work in enumerate(jobs):
            guard()
            p=folder/'blocks'/f'{j:06}.z'
            key_hash=fingerprint([ident,work])
            if not p.exists():
                t=time.monotonic()
                engine.calls=engine.fallback=0
                a=np.zeros_like(votes)
                used=c=0
                for i,lo,hi in work:
                    if device=='cuda':require(torch.cuda.mem_get_info()[0]>512*1024**2,'VRAM floor')
                    key,ids=groups[i]
                    engine.setup(key)
                    c+=len(ids)*2*(hi-lo)
                    prev=[old[pid] for pid in ids if pid in old]
                    if prev:
                        require(lo==0 and hi==1 and engine.k==0,'prior mapping')
                        used+=len(prev)
                        for row in prev:
                            for vote in row['votes']:
                                x=vote['score']
                                a[0,int(x<0),engine.targets.index(vote['target']),sources.index(vote['source'])]+=x
                        a[1]+=len(ids)*engine.scores(np.ones((1,len(key[0])),bool),np.ones(1))
                        if len(ids)>len(prev):
                            a[0]+=(len(ids)-len(prev))*engine.scores(np.zeros((1,len(key[0])),bool),np.ones(1))
                    else:
                        a+=len(ids)*engine.interval(lo,hi,ident['batch'])
                record=dict(key=key_hash,votes=a.tolist(),logical=c,prior=used,calls=engine.calls,
                            fallback=engine.fallback,seconds=time.monotonic()-t)
                atomic_write(p,lambda tmp:tmp.write_bytes(zlib.compress(encoded(seal(record)),3)))
            rec=decode(zlib.decompress(p.read_bytes()))
            require(rec['key']==key_hash and rec['logical']==sum(2*(hi-lo)*len(groups[i][1]) for i,lo,hi in work),p)
            votes+=np.array(rec['votes'])
            count+=rec['logical']
            reused+=rec['prior']
            calls+=rec['calls']
            fallback+=rec['fallback']
            storage+=p.stat().st_size
            cumulative+=rec['seconds']
            shards.append(file_hash(p))
            if j%8==0 or j==len(jobs)-1:
                save(folder/'progress.json',dict(identity=ident,completed=count,blocks=len(jobs),next_block=j+1,
                     seconds=cumulative,storage=storage,resources=guard(),vram=torch.cuda.max_memory_allocated()))
    require(count==ident['logical'] and reused==len(old) and calls+reused>=ident['physical'],'schedule')
    graph=finish(votes,sources,engine.targets)
    save(folder/'summary.json',dict(identity=ident,graph=graph,completed=count,prior=reused,calls=calls,
        seconds=cumulative,fallback=fallback,shards=shards,storage=storage,session=r))
    progress(f"AE-Exact {d} {role} · {count} ngữ cảnh gồm {reused} cũ, {len(graph['edges'])} cạnh, {cumulative:.1f} giây xử lý lô.")


if __name__=='__main__':
    d,role,dev=sys.argv[1:]
    require(d in ('bpic12-o-v1','bpic13-cp-v1') and role in ('baseline','candidate') and dev in ('cpu','cuda'),'args')
    folder=OUT/'AE'/d/'exact'/role
    with run_lock(folder): compute(d,role,dev,folder)
