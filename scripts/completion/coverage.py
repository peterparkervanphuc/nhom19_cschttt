"""Merge sealed results only. Main, approximate and external sources remain separate."""
from matrix import *
from pathlib import Path
import statistics

SE='sepsis-v1'
SAMPLED=(SE,CM,BP)
REF=('synthetic-long-dist-dep','synthetic-sequence','helpdesk-v1')


def table(path):
    with path.open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))


def optional(path):
    return read_sealed(path) if path.exists() else None


def numeric(x):
    try:
        a=float(x)
        if abs(a)<float('inf'):return a
    except (TypeError,ValueError):pass
    return None


def delta(a,b):
    return numeric(a)-numeric(b) if None not in (numeric(a),numeric(b)) else None


def update():
    build()
    papers=table(MATRIX)
    lines={r['dataset']:r for r in table(OUT/'results.csv')}
    xai=table(OUT/'XAI_matrix.csv')
    full=[]
    paired=[]
    seeds=[]
    links=[]
    details=[]
    state={}
    for d,n in NAMES.items():
        b=inventory(d)
        x=OUT/'XAI'/d
        ae=OUT/'AE'/d
        line=lines[n]
        ck=b['checkpoint']
        entry=dict(checkpoint=ck,cohort=b['XAI']['cohort'],cohort_n=b['XAI']['expected_prefixes'],
            prefix_ids=b['prefix_ids_sha256'],dataset=b['dataset_sha256'],initial=file_hash(OUT/'initial'/(d+'.json')))
        state[d]=entry
        s=optional(OUT/'E1'/d/'schedule.json')
        if s:
            require(s['dataset']==b['dataset_sha256'],d)
            line.update(E1_expected=s['total'],E1_lower_bound=False)
        sample=optional(OUT/'E1'/d/'sampled/5101/summary.json')
        line.update(sample_tau=None,sample_median=None,sample_sd=None,sample_finite=None,sample_n=None,sample_variants=None)
        if sample:
            require(sample['identity']['checkpoint']==ck and sample['target']==s['total'],d)
            stat=sample['weighted_tau']
            line.update(sample_tau=stat['mean'],sample_median=sample['median'],sample_sd=stat['sd'],
                sample_finite=stat['n_valid'],sample_n=stat['n_total'],sample_variants=sample['logical_sampled'])
        stats=optional(OUT/'E3'/d/'statistics.json')
        line.update(E3_prefix_median=None,E3_prefix_sd=None)
        if stats:
            for k,stem in [('prefix','prefix'),('occurrence','occ')]:
                for stat in ('mean','sd','median'):
                    key=f'E3_{stem}_{stat}'
                    if line[key]:require(abs(float(line[key])-stats[k][stat])<1e-7,(d,key,line[key],stats[k][stat]))
                    line[key]=stats[k][stat]
        a=optional(ae/'exact/baseline/summary.json')
        if a:
            require(a['completed']==b['AE']['expected'] and a['identity']['checkpoint']==ck,d)
            line.update(AE_contexts=a['completed'],AE_edges=len(a['graph']['edges']))
        budget=read_sealed(OUT/'AE/choice.json')['budget']
        method=optional(ae/'sampled/baseline'/str(budget)/'summary.json')
        line.update(AE_sample_contexts=None,AE_sample_edges=None,AE_min_jaccard=None,AE_sign_changes=None)
        if method:
            require(method['identity']['checkpoint']==ck and method['identity']['schedule']==b['AE']['expected'],d)
            line.update(AE_sample_contexts=method['sampled_per_seed'],AE_sample_edges=len(method['graphs'][0]['edges']),
                AE_min_jaccard=min(r['jaccard'] for r in method['comparisons']),AE_sign_changes=len(method['sign_changes']))
        line.update(xai_n=entry['cohort_n'],BE_evaluation='historical' if 'file' in b['XAI'] else 'derived subset',
                    AE_evaluation='historical' if d in REF else 'pending')
        src=x/('validation.json' if d in REF else ('replay.json' if 'file' in b['XAI'] else 'extended/summary.json'))
        results=optional(src)
        variants={}
        if results:
            entry['evaluation']=str(src.relative_to(OUT))
            entry['evaluation_sha256']=file_hash(src)
            if d in REF:variants={'AE-Exact':results['0-0']}
            else:variants=results.get('methods',results)
            if 'BE' in variants:line['BE_evaluation']='mixed E1-Sampled' if d in SAMPLED else 'exact'
            line['AE_evaluation']='exact' if 'AE-Exact' in variants else 'sampled'
        entry['coverage']=line
        original=[r for r in xai if r['dataset']==n]
        for row in original:
            key=row['method']
            metric=row['metric']
            row.update(feature_design='E1-Exact',pair_graph=None,values_sha256=None)
            if key in variants:
                r=variants[key]
                obj=r.get('identity',results.get('identity'))
                require(obj['checkpoint']==ck and obj['cohort']==entry['cohort'],d)
                graph=obj['graph_pair'] if 'graph_pair' in obj else obj['graph_pairs'][key]
                info=r['metrics'][metric]
                approx=d in SAMPLED and metric in ('consistency','continuity','contrastivity','correctness')
                if row['mean'] and row['status'] in ('recovered','measured') and not approx:
                    require(abs(float(row['mean'])-info['mean'])<1e-7,(d,key,metric))
                row.update(evidence='C' if approx else ('A' if d in REF or metric=='consistency' else 'B'),
                     status='undefined' if not info['finite'] else ('estimated' if approx else 'measured'),
                     mean=info['mean'],median=info['median'],sd=info['sd'],finite=info['finite'],scheduled=info['n'],
                     graph=graph[0],pair_graph=graph[1],source=entry['evaluation'],values_sha256=r['values'],
                     feature_design='E1-Sampled' if approx else 'E1-Exact')
            full.append(row)
            if key=='AE-Exact' and method:
                for seed in range(6101,6104):
                    name=f'AE-Sampled-{seed}'
                    if name not in variants:continue
                    r=variants[name]
                    info=r['metrics'][metric]
                    obj=r.get('identity',results.get('identity'))
                    require(obj['checkpoint']==ck and obj['cohort']==entry['cohort'],d)
                    graph=obj['graph_pair'] if 'graph_pair' in obj else obj['graph_pairs'][name]
                    new=dict(row,method=name,mean=info['mean'],sd=info['sd'],median=info['median'],finite=info['finite'],
                         scheduled=info['n'],evidence='C',status='estimated' if info['finite'] else 'undefined',
                         source=entry['evaluation'],graph=graph[0],pair_graph=graph[1],values_sha256=r['values'],
                         feature_design='E1-Sampled' if d in SAMPLED else 'E1-Exact')
                    seeds.append(new)
                    if seed==6101:full.append(new.copy())
        for name,r in variants.items():
            if name=='BE':continue
            for metric,v in r['paired_minus_BE'].items():
                paired.append(dict(dataset=n,method=name,metric=metric,AE=v['left']['mean'],BE=v['right']['mean'],
                    AE_minus_BE=v['mean'],median=v['median'],sd=v['sd'],paired_n=v['finite'],scheduled=v['n'],
                    intersection_sha256=v['intersection'],cohort=b['XAI']['cohort'],checkpoint=ck,
                    source=entry['evaluation'],evidence='C' if 'Sampled' in name else 'B'))
        for r in papers:
            if r['dataset']!=n:continue
            kind,metric,arm=r['experiment'],r['metric'],r['arm']
            key=None
            if kind=='Prediction':key=metric
            if kind=='E1':key={'tau_b_mean':'E1_tau','tau_b_sd':'E1_sd','tau_b_median':'E1_median'}.get(metric)
            if kind=='E2' and 'across_models' in metric:
                key={'seed':'BASE','uniform':'E2-FC'}.get(arm,'')+'_'+metric[:3].lower()
            if kind=='E3':key='E3_'+('occ' if metric.startswith('occurrence') else 'prefix')+'_'+metric.split('_')[-1]
            if not key or key not in line:continue
            approximation=d in SAMPLED and kind=='E1'
            if approximation:key='sample_'+key[3:]
            observed=line.get(key)
            details.append(dict(dataset=n,experiment=kind,metric=metric,arm=arm,independent_field=key,independent=observed,
                evidence=('C' if approximation else 'B') if numeric(observed)!=None else 'F',paper_D=r['paper_result'],
                supplement_E=r['author_supplement_result'],delta_D=delta(observed,r['paper_result']),
                delta_E=delta(observed,r['author_supplement_result']),reference=r['reference_source'],protocol=r['comparability']))
        for path in [OUT/'initial'/(d+'.json'),OUT/'E1'/d/'sampled/5101/summary.json',OUT/'E2'/d/'complete.json',
                OUT/'E3'/d/'statistics.json',ae/'exact/baseline/summary.json',ae/'exact/candidate/summary.json',
                ae/'sampled/baseline'/str(budget)/'summary.json',ae/'sampled/candidate'/str(budget)/'summary.json',
                x/'selection.json',src]:
            if path.exists():links.append(dict(dataset=n,checkpoint=ck,path=str(path.relative_to(OUT)),sha256=file_hash(path)))
    for row in full:
        row.update(finite_fraction=numeric(row['finite'])/int(row['scheduled']) if numeric(row['finite'])!=None else None,
                   delta_D=delta(row['mean'],row['paper_D']),delta_E=delta(row['mean'],row['supplement_E']))
    require(len({(r['dataset'],r['method'],r['metric']) for r in full})==len(full),'duplicate')
    files={'full_results.csv':list(lines.values()),'XAI_full.csv':full,'XAI_paired.csv':paired,'reference_comparison.csv':details,
           'provenance.csv':links}
    if seeds:files['XAI_seeds.csv']=seeds
    for key,values in files.items():emit(key,values)
    save('coverage_after.json',dict(as_of=time.strftime('%Y-%m-%d %H:%M:%S %z'),logs=state,
            files={name:file_hash(OUT/name) for name in files},author_matrix=file_hash(MATRIX)))
    print(len(lines),len(full),len(paired),len(links))


if __name__=='__main__':update()
