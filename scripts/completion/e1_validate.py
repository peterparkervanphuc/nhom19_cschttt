"""Exact E1 regression via memoized original Predictor and deterministic DFG unranking."""
from common import *
from paths import Paths
from contextlib import closing
from functools import lru_cache
from nhom19_process_xai.experiments.perturbations import training_dfg,variants
from nhom19_process_xai.experiments.e1_streaming import decode
from nhom19_process_xai.experiments.studies import e1_records,e1_state,e1_accumulate,e1_summary
from nhom19_process_xai.model.predictor import Predictor
from nhom19_process_xai.evaluate.metrics import summary


def validate(d):
    out=OUT/'E1'/d/'regression.json'
    if out.exists():return read_sealed(out)
    b=read_sealed(OUT/'initial'/(d+'.json'))
    p=read_sealed(DATA/(d+'.json'))
    ref=read_sealed(ART/d/'E1-stream.json')
    schedule=read_sealed(OUT/'E1'/d/'schedule.json')
    require(b['E1']['ledger_sha256']==ref['records_sha256']==file_hash(Path(b['E1']['ledger'])),d)
    g,st=training_dfg(p)
    paths=Paths(g)
    model=Predictor(Path(b['reference']['path']),p)
    memo=lru_cache(maxsize=12000)(model.predict)
    class Shared:
        def predict(self,x):return memo(tuple(x))
    test={r['prefix_id']:r for r in p['prefixes']['test']}
    t=time.perf_counter()
    checked=0
    by_sequence={}
    aggregate=[]
    with closing(dbread(Path(b['E1']['ledger']))) as db:
        for entry in ref['records']:
            pid=entry['prefix_id']
            row=test[pid]
            labels=tuple(row['activities'])
            current=e1_state(sorted(set(labels)))
            stored=db.execute('select ordinal,payload from variants where prefix_id=? order by ordinal',(pid,))
            if labels not in by_sequence:
                fresh=list(e1_records(Shared(),row,variants(labels,pid,g,st)))
                by_sequence[labels]=[{k:r[k] for k in ('probabilities','attention_mass','eligible_near','cosine_distance')} for r in fresh]
                for i in range(1,len(labels)-1):
                    a,x,z=labels[i-1:i+2]
                    n=paths.total(a,z)
                    rank=paths.direct_rank(a,z,x)
                    matches=[paths.path(a,z,j) for j in range(n) if j!=rank]
                    require(matches==[v['replacement'] for v in fresh if v['position']==i and v['operation']=='replace'],(pid,i))
            for (ordinal,raw),v,target in zip(stored,variants(labels,pid,g,st),by_sequence[labels],strict=True):
                orig=decode(raw)
                require(ordinal==current['completed_variants'] and orig['variant_id']==v.variant_id and
                    orig['activities']==list(v.activities) and all(orig[k]==x for k,x in target.items()),(pid,ordinal))
                e1_accumulate(current,{'original_activity':v.original_activity,**target})
                checked+=1
            value=e1_summary(pid,current)
            require(entry==value,pid)
            aggregate.append(value['tau_b'])
            if len(aggregate)%250==0:guard()
    require(summary(aggregate)==ref['tau_b'] and checked==schedule['total'],d)
    result=dict(dataset=b['dataset_sha256'],checkpoint=model.checkpoint_id,ledger=ref['records_sha256'],
                variants=checked,prefixes=len(aggregate),tau=summary(aggregate),cache=memo.cache_info()._asdict(),
                unique_prefixes=len(by_sequence),wall_seconds=time.perf_counter()-t,resource=guard(),
                comparisons='full ID, ordinal, prediction vector, cosine distance, attention mass, eligibility, rank, importance and summary equality',
                source=file_hash(Path(__file__)))
    save(out,result)
    progress(f"E1 chính xác {d} · {checked:,} ID biến thể, {len(aggregate)} prefix. Mọi phép so sánh hồi quy trùng khớp.")
    return result


if __name__=='__main__':
    for d in ['synthetic-long-dist-dep','synthetic-sequence','helpdesk-v1']:
        validate(d)
