"""Local sequential queue. Only new output folders, no changes to historical locks."""
from common import *
import subprocess
from nhom19_process_xai.model.training import run_lock


def jobs(lane):
    if lane=='exact':
        for d in ('bpic12-o-v1','bpic13-cp-v1'):
            for role in ('baseline','candidate'):
                yield shutil.which('python3.11.exe'),f'ae_exact.py {d} {role} cuda',OUT/'AE'/d/'exact'/role/'summary.json',1900
    elif lane=='train':
        for d in (CM,W,BP):
            yield sys.executable,f'compact_training.py XAI {d}',OUT/'XAI'/d/'selection.json',2300
    else:raise ValueError(lane)


def queue(lane):
    for exe,args,target,mib in jobs(lane):
        if target.exists():
            read_sealed(target)
            continue
        while resource_snapshot(OUT)['system_available_ram_bytes']<mib*1024**2:
            time.sleep(30)
        guard()
        name=f"{lane}-{time.strftime('%Y%m%d-%H%M%S')}"
        cmd=[exe,'-B','-X','utf8','-u',str(Path(__file__).parent/args.split()[0]),*args.split()[1:]]
        print(cmd,flush=True)
        with (OUT/'logs'/(name+'.log')).open('xb') as out,(OUT/'logs'/(name+'.err')).open('xb') as err:
            code=subprocess.call(cmd,stdout=out,stderr=err,cwd=ROOT)
        if code:
            progress(f'Lượt {args} dừng với mã {code}. Xem logs/{name}.err và tiếp tục bằng cùng lệnh.')
            raise SystemExit(code)
        read_sealed(target)


if __name__=='__main__':
    lane=sys.argv[1]
    require(lane in ('train','exact'),'lane')
    with run_lock(OUT/'queues'/lane):queue(lane)
