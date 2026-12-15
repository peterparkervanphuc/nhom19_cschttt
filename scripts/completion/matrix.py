"""Merge verified historical summaries with only closed extensions. Keep D/E separate."""
import csv,io
from common import *
from ledger import describe,inventory

NAMES=dict(zip("bpic12-v1 bpic12-o-v1 bpic12-w-v1 bpic12-wc-v1 bpic13-cp-v1 bpic13-i-v1 helpdesk-v1 sepsis-v1 synthetic-complex-model synthetic-long-dist-dep synthetic-looped-and synthetic-sequence".split(),
               ['BPIC12','BPIC12_O','BPIC12_W','BPIC12_WC','BPIC13_CP','BPIC13-I','Helpdesk','Sepsis','Complex Model','LDD','Looped And','Sequence']))
MATRIX=ROOT/'reports/final-academic-v6.1-style/V6_EVIDENCE_COVERAGE_MATRIX.csv'


def emit(name,rows):
    buf=io.StringIO()
    w=csv.DictWriter(buf,fieldnames=list(rows[0]),lineterminator='\n')
    w.writeheader()
    w.writerows(rows)
    report(name,buf.getvalue())


def build():
    with MATRIX.open(encoding="utf-8-sig") as f:
        evidence=list(csv.DictReader(f))
    inv={d:inventory(d) for d in NAMES}
    byname={v:k for k,v in NAMES.items()}
    xai=[]
    count=0
    for r in evidence:
        if r['experiment']!='XAI':continue
        d=byname[r['dataset']]
        b=inv[d]
        m,k=r['arm'],r['metric']
        cohort=b['XAI']
        s=cohort['methods'].get(m,{}).get(k)
        prov='F'
        point=sd=median=finite=None
        n=cohort['expected_prefixes']
        status='missing'
        if s is not None:
            prov='A'
            status='measured' if s['n_valid'] else 'undefined'
            point,sd,median,finite=s['mean'],s['sd'],s['median'],s['n_valid']
            require(n==s['n_total'],d)
            if point is not None: require(abs(point-float(r['independent_result']))<1e-10,(d,k,point,r['independent_result']))
        elif m=='BE' and r['derived_result']!='NI':
            require(b['checkpoint']==r['checkpoint'] and n==int(r['independent_n_total']),d)
            prov='B'
            status='recovered'
            point,sd,finite=float(r['derived_result']),float(r['independent_sd']),int(r['independent_n_valid'])
            count+=1
        elif m=='BE' and r['partial_independent_result'] not in ('NA','NI','NE'):
            require(b['checkpoint']==r['checkpoint'] and n==int(r['independent_n_total']),d)
            prov='B'
            status='partial'
            point,finite=float(r['partial_independent_result']),int(r['independent_n_valid'])
            sd=None if r['independent_sd']=='NE' else float(r['independent_sd'])
        graph=b['BE']['payload_sha256'] if m=='BE' else b['AE'].get('file_sha256')
        xai.append(dict(dataset=r['dataset'],method=m if m=='BE' else 'AE-Exact',metric=k,mean=point,
                  median=median,sd=sd,finite=finite,scheduled=n,evidence=prov,status=status,checkpoint=b['checkpoint'],
                  cohort=cohort['cohort'],graph=graph,source=r['source'],paper_D=r['paper_result'],paper_sd=r['paper_sd'],
                  supplement_E=r['author_supplement_result'],reference=r['reference_source']))
    require(count==31 and len(xai)==216,(count,len(xai)))
    emit('XAI_matrix.csv',xai)
    logs=[]
    seeds=[]
    for d,b in inv.items():
        n=NAMES[d]
        s=b['E1'].get('tau_b',{})
        line=dict(dataset=n,checkpoint=b['checkpoint'],split=b['split_sha256'],n_test=b['prediction']['expected'],
            **{k:b['prediction']['metrics'][k] for k in ('accuracy','precision','recall','f1')},
            E1_variants=b['E1']['verified'],E1_expected=b['E1']['expected'],E1_lower_bound=b['E1']['lower_bound'],
            E1_tau=s.get('mean'),E1_finite=s.get('n_valid'),E1_median=s.get('median'),E1_sd=s.get('sd'))
        for key in ['E2','E2-AC']:
            if key not in b: continue
            manifest=historical(d,key)
            if manifest.exists():
                pairs=read_sealed(manifest)['pairs']
                for p in pairs:
                    require(p['checkpoint_sha256']==b[key]['seeds'][str(p['seed'])]['checkpoint']['sha256'],d)
            else:
                pairs=[]
                for seed,r in b[key]['seeds'].items():
                    path=OUT/'E2'/d/seed/'summary.json'
                    orig=OUT/'validated'/d/('E2-'+seed+'.json')
                    if path.exists():
                        result=read_sealed(path)
                        require(result['identity']['checkpoint']==b['checkpoint'] and int(seed)==result['identity']['seed'],path)
                        ck=result['identity']['modified']
                    elif orig.exists():
                        result=read_sealed(orig)['metrics']
                        ck=r['checkpoint']['sha256']
                    else: continue
                    pairs.append(dict(seed=int(seed),arm=r['arm'],completed_prefixes=result['jsd']['finite'],
                                      checkpoint_sha256=ck,jsd=result['jsd'],tvd=result['tvd']))
            for p in pairs:
                seeds.append(dict(dataset=n,experiment=key,arm=p['arm'],seed=p['seed'],observed=p['completed_prefixes'],
                    expected=line['n_test'],jsd=p['jsd']['mean'],jsd_sd=p['jsd']['sd'],tvd=p['tvd']['mean'],tvd_sd=p['tvd']['sd'],
                    model=p['checkpoint_sha256'],baseline=b['checkpoint']))
            if key=='E2':
                for arm in ('BASE','E2-FC'):
                    cohort=[p for p in pairs if p['arm']==arm]
                    full=[p for p in cohort if p['completed_prefixes']==line['n_test']]
                    line[arm+'_pairs']=sum(p['completed_prefixes'] for p in cohort)
                    line[arm+'_scheduled']=line['n_test']*5
                    line[arm+'_full_seeds']=len(full)
                    for k in ('jsd','tvd'):
                        desc=describe([p[k]['mean'] for p in full])
                        line[arm+'_'+k]=desc['mean'] if len(full)==5 else None
                        line[arm+'_'+k+'_between_sd']=desc['sd'] if len(full)==5 else None
        final=OUT/'E3'/d/'complete.json'
        if final.exists():
            ext=read_sealed(final)
            require(ext['identity']['checkpoint']==b['checkpoint'] and ext['occurrence']['finite']==b['E3']['occurrences']['expected'],d)
            line.update(E3_prefixes=ext['prefix']['finite'],E3_occurrences=ext['occurrence']['finite'],E3_status='extended',
                        E3_prefix_mean=ext['prefix']['mean'],E3_occ_mean=ext['occurrence']['mean'],E3_occ_sd=ext['occurrence']['sd'],
                        E3_occ_median=ext['occurrence']['median'])
        else:
            vals={r['metric']:r for r in evidence if r['dataset']==n and r['experiment']=='E3'}
            def value(k):
                r=vals[k]
                field='partial_independent_result' if d==BP else ('derived_result' if k.startswith('occurrence') else 'independent_result')
                return float(r[field])
            line.update(E3_prefixes=b['E3']['verified'],E3_occurrences=b['E3']['occurrences']['verified'],
                       E3_status='partial' if d==BP else 'historical',E3_prefix_mean=value('prefix_weighted_TVD_mean'),
                       E3_occ_mean=value('occurrence_weighted_TVD_mean'),E3_occ_sd=value('occurrence_weighted_TVD_sd'),
                       E3_occ_median=value('occurrence_weighted_TVD_median'))
        line.update(E3_expected=b['E3']['occurrences']['expected'],BE_edges=b['BE']['edges'],
            AE_contexts=b['AE']['verified'],AE_schedule=b['AE']['expected'],AE_edges=b['AE'].get('edges'))
        logs.append(line)
    emit('results.csv',logs)
    emit('E2_seeds.csv',seeds)
    save('matrix_receipt.json',dict(derived_BE=count,source=file_hash(MATRIX),recovery=file_hash(OUT/'experiment_state_manifest.json'),
         files={f:file_hash(OUT/f) for f in ['results.csv','E2_seeds.csv','XAI_matrix.csv']}))
    print(len(logs),len(seeds),len(xai),count)


if __name__=='__main__':
    build()
