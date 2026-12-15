"""Advance dependent jobs on receipt of sealed inputs. One worker per lane, bounded waits."""
from common import *
import subprocess

WC='bpic12-wc-v1'
SE='sepsis-v1'
NEW=(SE,WC,CM,W,BP)
O,CP='bpic12-o-v1','bpic13-cp-v1'
OTHERS=('synthetic-looped-and','bpic13-i-v1')


def pending(lane):
    budget=read_sealed(OUT/'AE/choice.json')['budget']
    for d in ((O,CP,*OTHERS,*NEW) if lane=='evaluate' else NEW):
        root=OUT/'XAI'/d
        ae=OUT/'AE'/d
        summary=lambda role:ae/'sampled'/role/str(budget)/'summary.json'
        ready=root/'selection.json'
        verify=root/'candidate-graphs/verification.json'
        if lane=='sample':
            if d==SE:continue
            if not summary('baseline').exists() or (verify.exists() and not summary('candidate').exists()):
                if ready.exists() and not verify.exists():continue
                yield d,f'ae_sampled.py cpu {d}',summary('candidate') if verify.exists() else summary('baseline'),1900
        elif lane=='evaluate':
            if d in NEW:
                if ready.exists() and not verify.exists():
                    yield d,f'be_candidate.py {d}',verify,1800
                elif verify.exists() and all(summary(role).exists() for role in ('baseline','candidate')) and (
                       d not in (CM,BP,SE) or (OUT/'E1'/d/'sampled/5101/summary.json').exists()):
                    yield d,f'xai_extra.py {d}',root/'extended/summary.json',2200
            elif d in (O,CP):
                if all((ae/'exact'/role/'summary.json').exists() for role in ('baseline','candidate')):
                    yield d,f'xai_replay.py {d}',root/'replay.json',1600
            elif all(summary(role).exists() for role in ('baseline','candidate')):
                yield d,f'xai_replay.py {d}',root/'replay.json',1900


def run(lane):
    dest=OUT/'queues'/lane
    dest.mkdir(exist_ok=True,parents=True)
    with (dest/'active.pid').open('x') as f:
        f.write(str(os.getpid()))
    failures=set()
    try:
        while time.monotonic()-START<86400:
            if lane=='evaluate':
                targets=[OUT/'XAI'/d/'extended/summary.json' for d in NEW]+[OUT/'XAI'/d/'replay.json' for d in (O,CP,*OTHERS)]
            else:
                budget=read_sealed(OUT/'AE/choice.json')['budget']
                targets=[OUT/'AE'/d/'sampled/candidate'/str(budget)/'summary.json' for d in NEW if d!=SE]
            if all(t.exists() for t in targets):break
            avail=resource_snapshot(OUT)['system_available_ram_bytes']/1024**2
            for d,args,target,mib in pending(lane):
                if target.exists() or args in failures or avail<mib:continue
                guard()
                name=lane+'-'+d+'-'+time.strftime('%Y%m%d-%H%M%S')
                cmd=[sys.executable,'-B','-X','utf8','-u','scripts/completion/'+args.split()[0],*args.split()[1:]]
                print(time.ctime(),cmd,flush=True)
                with (OUT/'logs'/(name+'.log')).open('xb') as out,(OUT/'logs'/(name+'.err')).open('xb') as err:
                    code=subprocess.call(cmd,stdout=out,stderr=err,cwd=ROOT)
                if code or not target.exists():
                    failures.add(args)
                    progress(f'{args} · cần kiểm tra {name}.err. Lệnh tiếp tục .venv/Scripts/python.exe -B -X utf8 scripts/completion/{args}')
                else:read_sealed(target)
                break
            else:
                if failures:raise RuntimeError(sorted(failures))
                time.sleep(30)
        else:raise TimeoutError(lane)
    finally:
        (dest/'active.pid').unlink()


if __name__=='__main__':
    require(sys.argv[1] in ('evaluate','sample'),'lane')
    run(sys.argv[1])
