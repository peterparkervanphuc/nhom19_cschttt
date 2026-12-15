"""Recover medians and denominators in one streaming read of each sealed E3-PAPER ledger."""
from ledger import *
from matrix import NAMES,MATRIX


def collect(d):
    b=inventory(d)
    path=OUT/'E3'/d/'statistics.json'
    if path.exists():
        require(read_sealed(path)['checkpoint']==b['checkpoint'],d)
        return
    if d==BP:
        f=OUT/'E3'/d/'complete.json'
        a=read_sealed(f)
        require(a['identity']['checkpoint']==b['checkpoint'],d)
        obj=dict(checkpoint=b['checkpoint'],prefix=a['prefix'],occurrence=a['occurrence'],source=file_hash(f))
    else:
        e=b['E3']
        vals=np.empty(e['occurrences']['expected'])
        avg=[]
        idx=0
        pids=[]
        with ledger(e) as db:
            for pid,raw in db.execute('select prefix_id,payload from records'):
                a=decode(raw)
                require(a['checkpoint']==b['checkpoint'] and pid==a['prefix_id'] and a['profile']=='E3-PAPER',pid)
                sample=[r['prediction_tvd_input_vs_score'] for r in a['records']]
                require(abs(fsum(sample)/len(sample)-a['prediction_tvd']['mean'])<1e-12,pid)
                vals[idx:idx+len(sample)]=sample
                idx+=len(sample)
                pids.append(pid)
                avg.append(a['prediction_tvd']['mean'])
                if len(avg)%1000==0:guard()
        require(idx==len(vals) and np.all((vals>=0)&(vals<=1)) and fingerprint(sorted(pids))==b['prefix_ids_sha256'],d)
        obj=dict(checkpoint=b['checkpoint'],prefix=describe(avg),occurrence=describe(vals),source=e['ledger_sha256'])
        historical_stat=read_sealed(historical(d,'E3'))['pairs'][0]['prediction_tvd']
        require(abs(historical_stat['mean']-obj['prefix']['mean'])<1e-10,d)
    save(path,obj)
    print(d,obj['prefix']['mean'],obj['occurrence']['mean'])


if __name__=='__main__':
    for d in LOGS:collect(d)
    progress('E3 · đã kiểm tra thống kê TVD theo hai đơn vị cho 12 log, gồm trung vị, SD mẫu và mẫu số.')
