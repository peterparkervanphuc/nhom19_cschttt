"""Schedule missing sampling and read-only reductions under Windows commit pressure."""
from common import *
import ctypes
import subprocess


class Perf(ctypes.Structure):
    _fields_=[('cb',ctypes.c_ulong)]+[(s,ctypes.c_size_t) for s in
          'total limit peak physical available cache kernel paged nonpaged pagesize'.split()]+[
          (s,ctypes.c_ulong) for s in ['handles','processes','threads']]


def room():
    info=Perf()
    info.cb=ctypes.sizeof(info)
    require(ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(info),info.cb),'memory probe')
    return (info.limit-info.total)*info.pagesize/2**30,info.available*info.pagesize/2**30


def tasks():
    logs=['bpic12-wc-v1','sepsis-v1','synthetic-looped-and','bpic13-i-v1',CM,W,BP]
    for d in logs:
        path=OUT/'AE'/d/'sampled'
        if (path/'candidate/16/summary.json').exists():continue
        if d in ('synthetic-looped-and','bpic13-i-v1') or (OUT/'XAI'/d/'candidate-graphs/verification.json').exists():
            yield d,'ae_sampled.py cpu '+d,path/'candidate/16/summary.json'
        elif not (OUT/'XAI'/d/'selection.json').exists() and not (path/'baseline/16/summary.json').exists():
            yield d,'ae_sampled.py cpu '+d,path/'baseline/16/summary.json'
    if len(list(OUT.glob('E3/*/statistics.json')))<12:
        yield 'stats','e3_stats.py',OUT/'E3/synthetic-sequence/statistics.json'


def main():
    busy={}
    failed=set()
    while time.monotonic()-START<86400:
        for d,(process,args,path,key) in list(busy.items()):
            if process.poll() is None:continue
            del busy[d]
            if process.returncode or not path.exists():
                failed.add(d)
                progress(f"Xem logs/{key}.err. Lệnh khôi phục .venv/Scripts/python.exe -B -X utf8 scripts/completion/{args}")
            else:read_sealed(path)
        if not busy and len(list(OUT.glob('AE/*/sampled/candidate/16/summary.json')))==10 and len(list(OUT.glob('E3/*/statistics.json')))==12:
            return
        if not busy:
            head,ram=room()
            for d,args,path in tasks():
                if d in busy or d in failed:continue
                if head<(7.3 if d in [BP,W] else 6.5) or ram<2.5:continue
                guard()
                key=d+'-bounded-'+time.strftime('%Y%m%d-%H%M%S')
                cmd=[sys.executable,'-B','-X','utf8','-u','scripts/completion/'+args.split()[0],*args.split()[1:]]
                print(time.ctime(),head,ram,cmd,flush=True)
                with (OUT/'logs'/(key+'.log')).open('xb') as out,(OUT/'logs'/(key+'.err')).open('xb') as err:
                    proc=subprocess.Popen(cmd,cwd=ROOT,stdout=out,stderr=err)
                busy[d]=proc,args,path,key
                break
        if failed and not busy:raise RuntimeError(failed)
        time.sleep(45)
    raise TimeoutError('Check child processes before resuming')


if __name__=='__main__':
    marker=OUT/'queues/remaining.pid'
    with marker.open('x') as f:f.write(str(os.getpid()))
    try:main()
    finally:marker.unlink()
