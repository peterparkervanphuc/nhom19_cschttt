"""E1-Sampled: census of prefixes, masks and boundaries; SRSWOR by replacement slot."""
import random
from collections import defaultdict,Counter
from contextlib import closing
from common import *
from paths import Paths
import networkx as nx
import numpy as np
from nhom19_process_xai.experiments.e1_streaming import decode
from nhom19_process_xai.experiments.studies import e1_state,e1_summary
from nhom19_process_xai.evaluate.metrics import summary

SEEDS=(5101,5102,5103)
BUDGETS=(4,16,64)
REFS=('synthetic-long-dist-dep','synthetic-sequence','helpdesk-v1')


def choices(s,triples,d):
    graph=nx.DiGraph()
    graph.add_nodes_from(s['nodes'])
    graph.add_edges_from(s['edges'])
    paths=Paths(graph)
    counts={(a,b):n for a,b,n,*_ in s['pairs']}
    result={}
    last=None
    for a,x,b in sorted(triples,key=lambda key:key[::-1]):
        if b!=last:
            paths.count.cache_clear()
            last=b
        n=counts.get((a,b),0)
        if n==0:
            result[a,x,b]=(0,{})
            continue
        require(paths.total(a,b)==n,'path count')
        skip=paths.direct_rank(a,b,x)
        size=n-(skip is not None)
        selections={}
        for seed in SEEDS:
            rng=random.Random(fingerprint([d,seed,a,x,b]))
            ranks=rng.sample(range(size),min(size,max(BUDGETS)))
            selections[seed]=[(r,paths.path(a,b,r+int(skip is not None and r>=skip))) for r in ranks]
        result[a,x,b]=(size,selections)
    return result


def design(d,s,rows):
    triples={triple for row in rows for triple in zip(row,row[1:],row[2:])}
    file=OUT/'E1'/d/'plan.json'
    identity=fingerprint([d,s['dataset'],s['edges'],sorted(triples),SEEDS,BUDGETS])
    if not file.exists():
        opts=choices(s,triples,d)
        save(file,dict(identity=identity,triples=[(t,n,[[seed,v] for seed,v in sels.items()]) for t,(n,sels) in opts.items()]))
    plan=read_sealed(file)
    require(plan['identity']==identity,file)
    return {tuple(t):(n,{seed:v for seed,v in pairs}) for t,n,pairs in plan['triples']}


def selected(labels,s,plan,seed,budget):
    for i,original in enumerate(labels):
        yield i,None,1,1,1,0
        if i==0:
            alternatives=[x for x in s['starts'] if x!=original]
        elif i==len(labels)-1:
            alternatives=[b for a,b in s['edges'] if a==labels[i-1] and b!=original]
        else:
            n,sels=plan[labels[i-1:i+2]]
            if n:
                m=min(n,budget)
                for rank,path in sorted(sels[seed][:m]):
                    yield i,tuple(path),n/m,n,m,rank+1
            continue
        for j,x in enumerate(alternatives):yield i,(x,),1,len(alternatives),len(alternatives),j+1


def reduce_scores(labels,obs):
    state=e1_state(sorted(set(labels)))
    n=0
    for i,w,dist,mass in obs:
        k=labels[i]
        state['impact_sum'][k]+=w*dist
        state['impact_count'][k]+=w
        state['completed_variants']+=1
        if mass is not None:
            state['mass_sum']=[x+w*v for x,v in zip(state['mass_sum'],mass,strict=True)]
            state['near_count']+=w
        n+=w
    s=e1_summary('',state)
    return dict(common=s['common'],attention=s['attention'],tau=s['tau_b'],sampled=state['completed_variants'],
                target=round(n),estimated_near=state['near_count'])


def validate(d):
    folder=OUT/'E1'/d
    done=folder/'validation.json'
    if done.exists():return read_sealed(done)
    s=read_sealed(folder/'schedule.json')
    base=read_sealed(OUT/'initial'/(d+'.json'))
    require(read_sealed(folder/'regression.json')['variants']==s['total'],d)
    p=read_sealed(DATA/(d+'.json'))
    labels_by_id={r['prefix_id']:tuple(r['activities']) for r in p['prefixes']['test']}
    groups=defaultdict(list)
    for k,x in labels_by_id.items():groups[x].append(k)
    plan=design(d,s,groups)
    ref=read_sealed(ART/d/'E1-stream.json')
    truth={r['prefix_id']:r['tau_b'] for r in ref['records']}
    output=defaultdict(dict)
    totals=Counter()
    start=time.perf_counter()
    with closing(dbread(Path(base['E1']['ledger']))) as db:
        for x,pids in groups.items():
            records=defaultdict(list)
            for raw, in db.execute("select payload from variants where prefix_id=? order by ordinal",(pids[0],)):
                r=decode(raw)
                records[r['position']].append(r)
            for seed in SEEDS:
                for budget in BUDGETS:
                    def obs():
                        for i,repl,w,n,m,ordinal in selected(x,s,plan,seed,budget):
                            r=records[i][ordinal]
                            require((repl is None and r['operation']=='mask') or
                                    (repl is not None and r['operation']=='replace' and tuple(r['replacement'])==repl and n==len(records[i])-1),'unranking')
                            yield i,w,r['cosine_distance'],r['attention_mass'] if r['eligible_near'] else None
                    estimate=reduce_scores(x,obs())
                    require(estimate['target']==sum(map(len,records.values())),pids[0])
                    totals[seed,budget]+=estimate['sampled']*len(pids)
                    for pid in pids:output[seed,budget][pid]=estimate['tau']
    runs=[]
    for (seed,budget),vals in sorted(output.items()):
        exact=ref['tau_b']['mean']
        approx=summary(vals.values())
        errors=[abs(v-truth[k]) for k,v in vals.items() if v is not None and truth[k] is not None]
        changed=sum((truth[k] is None)!=(v is None) for k,v in vals.items())
        runs.append(dict(seed=seed,budget=budget,logical_samples=totals[seed,budget],fraction=totals[seed,budget]/s['total'],
                    stats=approx,paired=len(errors),mae=float(np.mean(errors)),changed_finite=changed,mean_error=approx['mean']-exact))
    criteria={}
    for k in BUDGETS:
        rows=[x for x in runs if x['budget']==k]
        criteria[str(k)]=dict(max_mean_error=max(abs(x['mean_error']) for x in rows),mae=float(np.mean([x['mae'] for x in rows])),
             between=summary([x['stats']['mean'] for x in rows]),fraction=float(np.mean([x['fraction'] for x in rows])))
    record=dict(ledger=base['E1']['ledger_sha256'],reference=ref['tau_b'],runs=runs,compare=criteria,
                seconds=time.perf_counter()-start,resource=guard(),code=file_hash(Path(__file__)))
    save(done,record)
    progress(f"Đã đối chiếu E1-Sampled trên {d}, 3 seed × 3 ngân sách. Sai số TB lớn nhất theo ngân sách "+str([round(v['max_mean_error'],7) for v in criteria.values()]))
    return record


if __name__=='__main__':
    validation=[validate(d) for d in REFS]
    # Acceptance is defined before running. Do not tune it against external paper results.
    viable=[k for k in BUDGETS if all(v['compare'][str(k)]['max_mean_error']<=.02 and
             v['compare'][str(k)]['mae']<=.08 for v in validation)]
    print([v['compare'] for v in validation])
    require(viable,'no budget passed empirical calibration')
    save('E1/selection.json',dict(budget=min(viable),seeds=SEEDS,threshold_mean=.02,threshold_paired_mae=.08,
        reference_files=[file_hash(OUT/'E1'/d/'validation.json') for d in REFS],design=file_hash(Path(__file__))))
