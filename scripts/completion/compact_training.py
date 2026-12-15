"""Low-RAM entry point. Bind full streamed digest to the validated training projection only."""
from common import *
import types
from nhom19_process_xai.model.training import train,run_lock
from nhom19_process_xai.model.predictor import Predictor
from ledger import inventory
import e2
import candidates


def open_data(d,b):
    require(file_hash(DATA/(d+'.json'))==b['prepared_file'],'prepared file changed')
    view,full_hash=prepared(d,train=True)
    require(full_hash==b['dataset_sha256'] and view['vocabulary']==b['vocabulary'] and
            fingerprint(view['split'])==b['split_sha256'] and view['processed_sha256']==b['processed_sha256'],d)
    # The training runner needs only token IDs/targets from train, and test lengths.
    # Bind to a private function namespace, without changing any library global.
    retained=fingerprint(view)
    def verified_hash(x):
        digest=fingerprint(x)
        if x is view:
            require(digest==retained,'projection changed')
            return full_hash
        return digest
    def bind(fn):
        return types.FunctionType(fn.__code__,{**fn.__globals__,'fingerprint':verified_hash},
                                  fn.__name__,fn.__defaults__,fn.__closure__)
    class ViewPredictor(Predictor):
        __init__=bind(Predictor.__init__)
    e2.train=bind(train)
    e2.Predictor=ViewPredictor
    save('projections/'+d+'.json',dict(dataset=full_hash,retained=retained,prepared=b['prepared_file'],
        split=b['split_sha256'],code=file_hash(Path(__file__)),source=e2.source_hash()))
    return view


def execute(d,kind):
    b=inventory(d)
    require(e2.torch.__version__==b['torch_version'] and e2.platform.python_version()==b['python_version'],d)
    require(guard()['system_available_ram_bytes']>1450*1024**2,'RAM reserve')
    if kind=='E2':
        require(d in (W,BP,CM) and file_hash(Path(b['E2']['ledger']))==b['E2']['ledger_sha256'],d)
        p=open_data(d,b)
        a=e2.Predictor(Path(b['reference']['path']),p)
        require(a.checkpoint_id==b['checkpoint'],d)
        rows={r['prefix_id']:r for r in p['prefixes']['test']}
        ids=sorted(rows)
        require(fingerprint(ids)==b['prefix_ids_sha256'],d)
        progress(f"Tiếp tục .venv/Scripts/python.exe -B scripts/completion/compact_training.py E2 {d} · PID {os.getpid()}.")
        for seed in range(2001,2011):
            guard()
            e2.seed_job(d,b,p,ids,rows,a,seed)
        results={}
        for arm,start in [('BASE',2001),('E2-FC',2006)]:
            values=[read_sealed(OUT/'E2'/d/str(s)/'summary.json') for s in range(start,start+5)]
            require(all(r['jsd']['finite']==r['tvd']['finite']==len(ids) and r['identity']['arm']==arm and
                         r['identity']['seed']==start+i and r['identity']['checkpoint']==b['checkpoint'] for i,r in enumerate(values)),arm)
            results[arm]={k:e2.describe([r[k]['mean'] for r in values]) for k in ('jsd','tvd')}
            results[arm].update(pairs=len(ids)*5,seeds=values)
        save(OUT/'E2'/d/'complete.json',results)
        progress(f"E2 {d} · đủ {10*len(ids)} cặp.")
    elif kind=='XAI':
        require('file' not in b['XAI'],d)
        if (OUT/'XAI'/d/'selection.json').exists():
            candidates.selection(d)
            return
        p=open_data(d,b)
        base=candidates.load_net(b,'cpu')
        models=[]
        for seed in range(3001,3006):
            cp=e2.checkpoint(d,b,p,seed,'BASE',None)
            info=e2.model(cp,b,'BASE',seed)
            net=candidates.load_net({**b,'checkpoint':info['sha256'],'reference':info},'cpu')
            info.update(distance=candidates.weight_distance(base,net),seed=seed)
            models.append(info)
        best=min(models,key=lambda x:(-x['distance'],x['seed']))
        save(OUT/'XAI'/d/'selection.json',dict(historical=False,baseline=b['checkpoint'],dataset=b['dataset_sha256'],
             split=b['split_sha256'],selected=best,models=models,cohort=b['XAI']['cohort'],code=file_hash(Path(__file__))))
        progress(f"XAI {d} · chọn seed {best['seed']} trong 5 ứng viên.")
    else: raise ValueError(kind)


if __name__=='__main__':
    kind,d=sys.argv[1:]
    require(d in LOGS and kind in ('E2','XAI'),'arguments')
    folder=OUT/'E2'/d/'jobs/all' if kind=='E2' else OUT/'XAI'/d
    with run_lock(folder): execute(d,kind)
