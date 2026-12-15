"""Complete only missing BPIC12 E3-PAPER positions. No original database updates."""
from common import *
from ledger import inventory,read_archive,describe
from nhom19_process_xai.model.transformer import ProcessTransformer,ModelConfig
from nhom19_process_xai.model.training import source_hash,run_lock
from nhom19_process_xai.experiments.e1_streaming import decode
from collections import defaultdict,Counter
from contextlib import closing
import torch
import numpy as np

BASE=OUT/'E3'/BP
TOL=1e-5


def network(b):
    path=Path(b['reference']['path'])
    require(file_hash(path)==b['checkpoint'],path)
    ck=torch.load(path,map_location='cpu',weights_only=True)
    require(ck['identity']['dataset_sha256']==b['dataset_sha256'] and ck['identity']['vocabulary']==b['vocabulary']
            and ck['epoch']==10 and ck['identity']['model']==b['model'],path)
    net=ProcessTransformer(ModelConfig(**b['model']))
    net.load_state_dict(ck['model_state'])
    return net.eval()


@torch.inference_mode()
def evaluate(net,device,tokens,positions,chunk):
    result=[]
    for j in range(0,len(tokens),chunk):
        x=torch.as_tensor(tokens[j:j+chunk],device=device,dtype=torch.long)
        mask=torch.zeros_like(x,dtype=torch.bool)
        mask[torch.arange(len(x),device=device),torch.as_tensor(positions[j:j+chunk],device=device)]=True
        changed=x.masked_fill(mask,0)
        p=net(changed,changed!=0).probabilities
        q=net(x,x!=0,intervention=mask,mode='E3-PAPER').probabilities
        result.append(torch.stack((p,q),1).cpu().numpy())
    return np.concatenate(result)


def tvds(a):
    require(a.ndim==3 and a.shape[1]==2 and np.isfinite(a).all() and a.min()>=0 and
            abs(a.sum(-1,dtype=float)-1).max()<1e-6,'invalid predictions')
    return np.abs(a[:,0].astype(float)-a[:,1].astype(float)).sum(-1)*.5


def benchmark(b,rows,old):
    require(all(x['passed'] for x in read_sealed(OUT/'device/cuda.json')['logs'].values()),'device gate')
    cpu=network(b)
    cuda=network(b).to('cuda')
    ids=sorted(old,key=lambda i:len(rows[i]['token_ids']))
    probes=set(int(i) for i in np.linspace(0,len(ids)-1,36))
    results=[]
    with closing(dbread(Path(b['E3']['ledger']))) as db:
        for i in sorted(probes):
            r=rows[ids[i]]
            raw=db.execute("select payload from records where prefix_id=?",(r['prefix_id'],)).fetchone()[0]
            stored=decode(raw)['records']
            expected=np.array([[v['input_probabilities'],v['score_probabilities']] for v in stored])
            length=len(stored)
            tokens=np.tile(r['token_ids'],(length,1))
            pos=np.arange(length)
            t=time.perf_counter()
            single=evaluate(cpu,'cpu',tokens,pos,1)
            elapsed=time.perf_counter()-t
            require(np.array_equal(single,expected),'CPU replay differs')
            item={'prefix_id':r['prefix_id'],'length':length,'cpu_single':elapsed}
            for device,net in [('cpu',cpu),('cuda',cuda)]:
                t=time.perf_counter()
                actual=evaluate(net,device,tokens,pos,128)
                item[device]=dict(seconds=time.perf_counter()-t,prob_error=float(abs(actual-expected).max()),
                                  tvd_error=float(abs(tvds(actual)-tvds(expected)).max()),
                                  top1_changes=int((actual.argmax(-1)!=expected.argmax(-1)).sum()))
            results.append(item)
    totals={k:sum(z[k]['seconds'] for z in results) for k in ('cpu','cuda')}
    eligible=[k for k in totals if all(z[k]['prob_error']<=TOL and z[k]['tvd_error']<=TOL and not z[k]['top1_changes'] for z in results)]
    selected=min(eligible,key=totals.get) if eligible else 'single'
    data=dict(identity=b['checkpoint'],threshold=TOL,rows=results,totals=totals,selected=selected,
              single=sum(z['cpu_single'] for z in results),vram=torch.cuda.max_memory_allocated())
    save(BASE/'benchmark.json',data)
    print({k:v for k,v in data.items() if k!='rows'},flush=True)
    return selected


def plot(old,means,values):
    sys.path.append(str(ROOT/'.venv/Lib/site-packages'))
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig,axes=plt.subplots(1,2,figsize=(10,4),constrained_layout=True)
    for ax,x,title in zip(axes,[means,values],['Mỗi tiền tố một trọng số','Mỗi vị trí một trọng số']):
        ax.hist(x,bins=np.linspace(0,1,21),weights=np.ones(len(x))/len(x),color='#146961',edgecolor='white')
        ax.set(title=f'{title} (n = {len(x):,})',xlabel='TVD',ylabel='Tỷ lệ',xlim=(0,1))
        ax.axvline(np.mean(x),color='#b45226',label=f'TB {np.mean(x):.6f}')
        ax.legend()
    fig.suptitle('BPIC12 · E3 · Che đầu vào và che attention sau softmax')
    atomic_write(BASE/'distribution.png',lambda f:fig.savefig(f,format='png',dpi=165))
    plt.close(fig)


def run():
    torch.set_num_threads(1)
    torch.backends.cuda.matmul.allow_tf32=False
    torch.backends.cudnn.allow_tf32=False
    torch.set_float32_matmul_precision('highest')
    b=inventory(BP)
    z,meta=read_archive(BP,'E3')
    p,h=prepared(BP)
    require(h==b['dataset_sha256'] and file_hash(Path(b['E3']['ledger']))==b['E3']['ledger_sha256'],BP)
    rows=sorted(p['prefixes']['test'],key=lambda r:r['prefix_id'])
    old={int(i):z['values'][a:c] for i,a,c in zip(z['indices'],z['offsets'][:-1],z['offsets'][1:],strict=True)}
    require(fingerprint([rows[i]['prefix_id'] for i in old])==meta['ids'],'old IDs')
    previous={}
    pending=defaultdict(lambda:defaultdict(list))
    for i,v in old.items():
        ids=tuple(rows[i]['token_ids'])
        require(len(ids)==len(v),'partial record')
        if ids in previous: require(np.array_equal(old[previous[ids]],v),'duplicate inputs differ')
        previous[ids]=i
    reused={}
    for i,r in enumerate(rows):
        if i in old: continue
        ids=tuple(r['token_ids'])
        if ids in previous: reused[i]=previous[ids]
        else: pending[len(ids)][ids].append(i)
    bench=BASE/'benchmark.json'
    if not bench.exists(): benchmark(b,rows,old)
    result=read_sealed(bench)
    require(result['identity']==b['checkpoint'],'benchmark')
    device=result['selected']
    net=network(b).to('cpu' if device=='single' else device)
    identity=dict(dataset=h,checkpoint=b['checkpoint'],split=b['split_sha256'],classes=b['class_order'],
                  historical=meta['ledger'],operator='E3-PAPER',source=source_hash(),device=device,torch=str(torch.__version__),
                  contract='prefix-position-v1',benchmark=file_hash(bench))
    all_v=dict(old)
    for i,j in reused.items(): all_v[i]=old[j]
    save(BASE/'reuse.json',dict(identity=identity,by_sorted_prefix_index={str(k):v for k,v in reused.items()}))
    progress(f"E3 BPIC12 · {len(old)} prefix cũ, {len(reused)} đầu vào trùng được đối chiếu, {sum(len(g) for g in pending.values())} chuỗi mới. Thiết bị {device}. Tiếp tục bằng python3.11 -B -X utf8 scripts/completion/e3.py")
    start=time.perf_counter()
    disk=0
    for n in sorted(pending):
        items=list(pending[n].items())
        size=max(1,4096//n)
        for at in range(0,len(items),size):
            guard()
            if device=='cuda': require(torch.cuda.mem_get_info()[0]>512*1024**2,'GPU reserve')
            block=items[at:at+size]
            path=BASE/'chunks'/f'{n}-{at}.npz'
            key=fingerprint([identity,block])
            if not path.exists():
                t=np.repeat(np.array([k for k,_ in block]),n,axis=0)
                pos=np.tile(np.arange(n),len(block))
                y=evaluate(net,'cpu' if device=='single' else device,t,pos,1 if device=='single' else 128)
                tv=tvds(y)
                def write(f):
                    with f.open('wb') as stream:
                        np.savez_compressed(stream,key=key,probs=y,tvd=tv,sha=hashlib.sha256(y.tobytes()).hexdigest())
                atomic_write(path,write)
            with np.load(path) as obj:
                y=obj['probs']
                require(str(obj['key'])==key and y.shape==(len(block)*n,2,len(b['class_order'])) and
                        hashlib.sha256(y.tobytes()).hexdigest()==str(obj['sha']) and
                        np.array_equal(obj['tvd'],tvds(y)),path)
                values=obj['tvd'].reshape(-1,n)
            disk+=path.stat().st_size
            for (_,indices),v in zip(block,values,strict=True):
                for i in indices:
                    require(i not in all_v and len(rows[i]['occurrence_ids'])==len(v),i)
                    all_v[i]=v
            save(BASE/'progress.json',dict(identity=identity,checked_prefixes=len(all_v),length=n,offset=at,bytes=disk,
                 vram_peak=torch.cuda.max_memory_allocated(),resource=guard(),last_chunk=str(path)))
    require(len(all_v)==len(rows)==b['E3']['expected'],'prefix schedule')
    values=np.concatenate([all_v[i] for i in range(len(rows))])
    means=[float(all_v[i].mean()) for i in range(len(rows))]
    require(len(values)==b['E3']['occurrences']['expected'],'position schedule')
    final=dict(identity=identity,occurrence=describe(values),prefix=describe(means),reused_prefixes=len(reused),
               old_prefixes=len(old),unique_new_inputs=sum(len(x) for x in pending.values()),file_bytes=disk,
               elapsed=time.perf_counter()-start,resource=guard(),peak_gpu=torch.cuda.max_memory_allocated(),
               values_sha256=hashlib.sha256(values.tobytes()).hexdigest(),historical=meta['metrics'],code=file_hash(Path(__file__)))
    plot(old,means,values)
    save(BASE/'complete.json',final)
    progress(f"E3 BPIC12 · đủ {len(means)} prefix, {len(values)} vị trí. TB prefix {np.mean(means):.10f}, TB vị trí {values.mean():.10f}.")


if __name__=='__main__':
    with run_lock(BASE): run()
