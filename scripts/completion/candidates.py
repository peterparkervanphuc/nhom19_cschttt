"""Recover or train exclusively the historical consistency reference seeds."""
from common import *
from ledger import inventory
from recover import model
from e2 import checkpoint
from bounded import load_net
from nhom19_process_xai.evaluate.xai import weight_distance
from nhom19_process_xai.model.training import run_lock
import torch


def selection(d):
    b=inventory(d)
    result=OUT/'XAI'/d/'selection.json'
    if result.exists():
        obj=read_sealed(result)
        require(obj['baseline']==b['checkpoint'] and all(file_hash(Path(r['path']))==r['sha256'] for r in obj['models']),result)
        return obj
    historical='file' in b['XAI']
    baseline=load_net(b,'cpu')
    if not historical:
        require(guard()['system_available_ram_bytes']>4*(DATA/(d+'.json')).stat().st_size+850*1024**2,'training RAM')
        p=read_sealed(DATA/(d+'.json'))
        require(fingerprint(p)==b['dataset_sha256'],d)
    models=[]
    for seed in range(3001,3006):
        guard()
        if historical:
            path=Path(b['XAI']['file']).parent/'candidates'/str(seed)/'checkpoint.pt'
        else:
            path=checkpoint(d,b,p,seed,'BASE',None)
        receipt=model(path,b,'BASE',seed)
        net=load_net({**b,'checkpoint':receipt['sha256'],'reference':receipt},'cpu')
        receipt.update(distance=weight_distance(baseline,net),seed=seed)
        models.append(receipt)
    selected=min(models,key=lambda r:(-r['distance'],r['seed']))
    if historical:
        path=Path(b['XAI']['file']).parent/'candidate-graphs'/'coverage.json'
        require(read_sealed(path)['identity']['checkpoint']==selected['sha256'],path)
    obj=dict(historical=historical,baseline=b['checkpoint'],dataset=b['dataset_sha256'],split=b['split_sha256'],
             selected=selected,models=models,cohort=b['XAI']['cohort'],code=file_hash(Path(__file__)))
    save(result,obj)
    progress(f"XAI {d} · đối chiếu 5 ứng viên 3001–3005, chọn {selected['seed']} theo khoảng cách trọng số lớn nhất. Đồ thị ứng viên "+('đã đối chiếu checkpoint.' if historical else 'cần dựng.'))
    return obj


if __name__=='__main__':
    torch.set_num_threads(1)
    for d in sys.argv[1:] or [d for d in LOGS if 'file' in inventory(d)['XAI']]:
        require(d in LOGS,d)
        with run_lock(OUT/'XAI'/d):
            selection(d)
