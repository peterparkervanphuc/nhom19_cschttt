from common import *
import csv
import io


def select():
    rows=[]
    engine=file_hash(Path(__file__).with_name('ae_core.py'))
    for d in ['synthetic-sequence','synthetic-long-dist-dep','helpdesk-v1']:
        base=OUT/'AE'/d
        results=read_sealed(OUT/'XAI'/d/'validation.json')
        for k in (1,4,16,64):
            c=read_sealed(base/'sampled/candidate'/str(k)/'summary.json')
            for seed in range(6101,6104):
                f=base/f'validation/cpu/{k}-{seed}.json'
                a=read_sealed(f)
                require(a['identity']['engine']==c['identity']['engine']==engine,engine)
                r=results[f'{k}-{seed}']
                rows.append(dict(dataset=d,budget=k,seed=seed,contexts=a['contexts'],schedule=a['schedule'],
                    seconds=a['cost']['seconds'],peak_rss=a['cost']['final']['peak_process_rss_bytes'],bytes=f.stat().st_size,
                    candidate_jaccard=c['reference'][seed-6101]['jaccard'],**a['comparison'],
                    **{'delta_'+key:x['mean'] for key,x in r['minus_exact'].items()}))
    out=io.StringIO()
    writer=csv.DictWriter(out,fieldnames=rows[0],lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    report('AE/validation.csv',out.getvalue())
    passed=[]
    for k in (1,4,16,64):
        part=[r for r in rows if r['budget']==k]
        if all(r['jaccard']==1 and r['relative_L1']<.05 and not r['sign_gate_changes'] and
             max(abs(v or 0) for name,v in r.items() if name.startswith('delta_'))<.02 for r in part):passed.append(k)
    require(passed,'no viable budget')
    save('AE/choice.json',dict(engine=engine,budget=min(passed),passed=passed,primary_seed=6101,
        design='Exploratory post-validation choice, no author values. Min cost budget with baseline edge equality, relative L1 <5%, no sign gate flips, paired XAI mean differences <0.02 on all validation runs.',
        caveat='Candidate graphs can differ. No guarantee on long sequences. Normalized rows and edges are nonlinear.',
        csv=file_hash(OUT/'AE/validation.csv')))
    progress(f'AE-Sampled · chọn tối đa {min(passed)} tập con mỗi kích thước. Cả 9 lượt đối chiếu khớp cạnh mô hình nền. Đồ thị ứng viên có thể khác.')


if __name__=='__main__':select()
