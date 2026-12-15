"""Stratified length pilot, truncated at 1024 variants per prefix. Not an E1 estimate."""
import itertools
from common import *
from bounded import load_net,meter,forward
import numpy as np
import torch
from nhom19_process_xai.experiments.perturbations import variants
from nhom19_process_xai.evaluate.metrics import cosine_similarity
import networkx as nx


def run(d):
    path=OUT/'E1'/d/'pilot.json'
    if path.exists():return read_sealed(path)
    b=read_sealed(OUT/'initial'/(d+'.json'))
    schedule=read_sealed(OUT/'E1'/d/'schedule.json')
    inputs=b['vocabulary']['inputs']
    graph=nx.DiGraph()
    graph.add_nodes_from(schedule['nodes'])
    graph.add_edges_from(schedule['edges'])
    starts=set(schedule['starts'])
    def tokens(seq):
        return tuple(0 if x is None else inputs.get(x,1) for x in seq)
    rows=read_sealed(ART/d/'predictions.json')['records']
    # Infer activities from training/test prefixes only after verifying the sealed dataset.
    p,h=prepared(d)
    require(h==b['dataset_sha256']==schedule['dataset'],d)
    population=sorted(p['prefixes']['test'][3:] if d=='sepsis-v1' else p['prefixes']['test'],
                      key=lambda r:(len(r['token_ids']),r['prefix_id']))
    subset=[population[i] for i in np.linspace(0,len(population)-1,32,dtype=int)]
    del p,population,rows
    runs={}
    for device in ('cpu','cuda'):
        guard()
        if device=='cuda':
            require(torch.cuda.is_available(),'CUDA required for pilot')
            torch.cuda.reset_peak_memory_stats()
        net=load_net(b,device)
        forward(net,[tokens(subset[0]['activities'])])
        digest=hashlib.sha256()
        logical=unique=finished=0
        times=[]
        values=[]
        with meter() as resource:
            for row in subset:
                guard()
                original=tokens(row['activities'])
                chunk=list(itertools.islice(variants(row['activities'],row['prefix_id'],graph,starts),1025))
                finished+=int(len(chunk)<1025)
                work=chunk[:1024]
                keys=[tokens(x.activities) for x in work]
                t=time.perf_counter()
                predictions=forward(net,dict.fromkeys([original]+keys))
                times.append(time.perf_counter()-t)
                logical+=len(keys)
                unique+=len(predictions)
                base=predictions[original][0]
                distances=[]
                for v,k in zip(work,keys,strict=True):
                    digest.update(v.variant_id.encode())
                    prob,mass=predictions[k]
                    similarity=cosine_similarity(prob,base)
                    distances.append(1-similarity)
                    require(abs(mass.sum()-4*sum(x!=0 for x in k))<1e-3,'raw attention mass')
                values.append([row['prefix_id'],len(original),len(work),sum(distances)])
        rate=logical/resource['seconds']
        runs[device]=dict(resource=resource,variants=logical,unique_per_prefix_with_base=unique,
            completed_prefixes=finished,completed_prefixes_per_second=finished/resource['seconds'],
            rate=rate,forward_seconds=sum(times),ids_sha256=digest.hexdigest(),sample=values,
            expected_hours_unique_prefix_schedule=schedule['unique_prefix_schedule']/rate/3600,
            expected_hours_logical=schedule['total']/rate/3600)
        del net
    require(runs['cpu']['ids_sha256']==runs['cuda']['ids_sha256'],'pilot order')
    record=dict(log=d,dataset=h,checkpoint=b['checkpoint'],runs=runs,exact_target=schedule['total'],
        same_prefix_dedup_target=schedule['unique_prefix_schedule'],id_bytes_uncompressed=schedule['total']*64,
        scope='cost pilot only, 32 length quantiles, at most 1024 first variants each, excluding first 3 Sepsis prefixes',
        code=file_hash(Path(__file__)),kernel=file_hash(Path(__file__).with_name('bounded.py')))
    save(path,record)
    progress(f"E1 pilot {d} · {logical} biến thể, CPU {runs['cpu']['rate']:.0f}/s, CUDA {runs['cuda']['rate']:.0f}/s. Ước tính sau gộp prefix {min(r['expected_hours_unique_prefix_schedule'] for r in runs.values()):.2f} giờ ở tốc độ tốt hơn.")
    return record


if __name__=='__main__':
    for d in sys.argv[1:] or [CM,'sepsis-v1',BP]:
        run(d)
