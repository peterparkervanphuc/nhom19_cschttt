"""Build candidate BE with historical prefix-dependent masks. Check all decisions on held references."""
from common import *
from bounded import forward,load_net,meter
from ledger import inventory
from nhom19_process_xai.explain.algorithms import be_masks
from nhom19_process_xai.graphs.relations import merge_prune
from nhom19_process_xai.evaluate.metrics import cosine_similarity
from nhom19_process_xai.model.training import run_lock
import numpy as np
import zlib
from nhom19_process_xai.experiments.e1_streaming import decode


def batch_rows(net,rows,inputs):
    pending={}
    schedules=[]
    for pid,labels in rows:
        tokens=tuple(inputs.get(a,1) for a in labels)
        keys=[tokens]+[tuple(0 if m&(1<<i) else a for i,a in enumerate(tokens)) for m in be_masks(len(labels),pid)]
        pending.update(dict.fromkeys(keys))
        schedules.append(keys)
    vals=forward(net,pending,128)
    def single(key):
        return forward(net,[key],1)[key]
    out=[]
    for (pid,labels),keys in zip(rows,schedules,strict=True):
        universe=sorted(set(labels))
        idx=[universe.index(a) for a in labels]
        def classify(scalar):
            p=(single(keys[0]) if scalar else vals[keys[0]])[0]
            scores=[]
            borderline=bool((abs(p-.1)<1e-5).any())
            elig=[]
            for key in keys[1:]:
                q,m=single(key) if scalar else vals[key]
                sim=cosine_similarity(p,q)
                borderline|=abs(sim-.8)<1e-5
                elig.append(sim>=.8)
                if sim>=.8:scores.append(np.bincount(idx,weights=m,minlength=len(universe)))
            a=np.mean(scores,axis=0) if scores else np.zeros(len(universe))
            if a.sum()>0:a=a/a.sum()
            borderline|=bool((abs(a-.1)<1e-5).any())
            return borderline,[x for x,v in zip(universe,a) if v>.1],np.flatnonzero(p>.1).tolist(),elig
        result=classify(False)
        if result[0]:result=classify(True)
        out.append((pid,*result[1:]))
    return out


def run(d):
    b=inventory(d)
    root=OUT/'XAI'/d
    selection=read_sealed(root/'selection.json')
    require(selection['baseline']==b['checkpoint'] and selection['cohort']==b['XAI']['cohort'],d)
    chosen=selection['selected']
    folder=root/'candidate-graphs'
    check=selection['historical']
    ident=dict(checkpoint=chosen['sha256'],class_order=b['class_order'],dataset=b['dataset_sha256'],
               prefix_hash=b['prefix_ids_sha256'],code=file_hash(Path(__file__)),masks='505,20',cosine=.8,threshold=.1)
    if (folder/'verification.json').exists():
        r=read_sealed(folder/'verification.json')
        require(r['identity']==ident,d)
        return
    net=load_net({**b,'checkpoint':chosen['sha256'],'reference':chosen},'cpu')
    p,h=prepared(d)
    require(h==b['dataset_sha256'],d)
    rows=sorted((r['prefix_id'],tuple(r['activities'])) for r in p['prefixes']['test'])
    del p
    require(fingerprint([x[0] for x in rows])==b['prefix_ids_sha256'],d)
    records=[]
    edges=set()
    hashlist=[]
    with meter() as cost:
        for j in range(0,len(rows),128):
            guard()
            sub=rows[j:j+128]
            key=fingerprint([ident,sub])
            path=folder/'blocks'/f'{j:06}.z'
            if not path.exists():
                result=batch_rows(net,sub,b['vocabulary']['inputs'])
                atomic_write(path,lambda tmp:tmp.write_bytes(zlib.compress(encoded(seal(dict(key=key,rows=result))))))
            r=decode(zlib.decompress(path.read_bytes()))
            require(r['key']==key and [t[0] for t in r['rows']]==[x[0] for x in sub],path)
            hashlist.append(file_hash(path))
            for pid,rel,idx,elig in r['rows']:
                targets=[b['class_order'][i] for i in idx]
                records.append(dict(prefix_id=pid,relevant=rel,predictions=targets,eligible=elig))
                edges,_=merge_prune(edges,{(x,y) for x in rel for y in targets})
    if check:
        orig=Path(b['XAI']['file']).parent/'candidate-graphs/BE.json'
        prev,sha=big_read(orig,[('prefix_records',4)],lambda k,r:dict(prefix_id=r['prefix_id'],relevant=r['relevant'],
            predictions=r['predictions'],eligible=[v['eligible'] for v in r['records']]))
        require(prev['identity']['checkpoint']==chosen['sha256'] and prev['prefix_records']==records and
                sorted(edges)==sorted(map(tuple,prev['edges'])),d)
    else:
        for row in records:row.pop('eligible')
        graph=dict(identity=ident,prefix_records=records,edges=sorted(edges),completed_prefixes=len(rows),method='BE')
        save(folder/'BE.json',graph)
        sha=fingerprint(graph)
    save(folder/'verification.json',dict(identity=ident,comparison=check,hashes=hashlist,sha=sha,resources=cost,
        n=len(rows),edges=len(edges)))
    progress(f"BE · {d} ứng viên seed {chosen['seed']}, {len(rows)} tiền tố, {len(edges)} cạnh. "+('Khớp đồ thị và mọi quyết định lọc đã lưu.' if check else 'Đã dựng mới.'))


if __name__=='__main__':
    for d in sys.argv[1:]:
        require(d in LOGS,d)
        with run_lock(OUT/'XAI'/d/'candidate-graphs'):run(d)
