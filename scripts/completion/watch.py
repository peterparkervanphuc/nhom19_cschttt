"""Read-only observation of receipts, queue owners and resource usage. No stale-lock removal."""
from common import *
import subprocess


def probe():
    snap=resource_snapshot(OUT)
    info={'time':time.strftime('%Y-%m-%d %H:%M:%S %z'),'remaining_MiB':round(
        (snap['disk_free_bytes']-shutil.disk_usage(OUT).total*.2)/2**20),'available_RAM_MiB':snap['system_available_ram_bytes']//2**20}
    try:
        out=subprocess.check_output(['nvidia-smi','--query-gpu=utilization.gpu,memory.used,temperature.gpu',
            '--format=csv,noheader,nounits'],text=True,timeout=5,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        info['GPU_pct_MiB_C']=list(map(float,out.split(',')))
    except (OSError,ValueError,subprocess.SubprocessError):info['GPU_pct_MiB_C']=None
    for pat in ['models/*/*/run.json','E1/*/sampled/*/progress.json','AE/*/exact/*/progress.json',
                'AE/*/sampled/*/*/progress.json','XAI/*/extended/progress.json']:
        for p in OUT.glob(pat):
            if (p.parent/'summary.json').exists():continue
            if p.name=='run.json':
                v=json.loads(p.read_bytes())
                if v['status']=='completed':continue
                val=[v['completed_epochs'],v['expected_epochs']]
            else:
                v=read_sealed(p)
                val=([v['next_block'],v['blocks']] if 'next_block' in v else
                    [v['completed'],v.get('groups',v.get('blocks',None))])
            info[p.parent.relative_to(OUT).as_posix()]=val
    info['E2_full_seeds']={d:len(list((OUT/'E2'/d).glob('*/summary.json'))) for d in [CM,W,BP]}
    info['XAI_selected']=len(list(OUT.glob('XAI/*/selection.json')))
    info['E3_stats']=len(list(OUT.glob('E3/*/statistics.json')))
    info['AE_exact_new']=len(list(OUT.glob('AE/*/exact/*/summary.json')))
    info['AE_sampled_new']=len([p for p in OUT.glob('AE/*/sampled/*/16/summary.json') if p.parents[3].name not in [
        'synthetic-sequence','synthetic-long-dist-dep','helpdesk-v1']])
    info['XAI_new']=len(list(OUT.glob('XAI/*/extended/summary.json')))+len(list(OUT.glob('XAI/*/replay.json')))
    return info


if __name__=='__main__':
    duration=int(sys.argv[1]) if len(sys.argv)>1 else 0
    cutoff=time.time()-2
    while True:
        r=probe()
        print(json.dumps(r,ensure_ascii=False),flush=True)
        if duration and r['remaining_MiB']>128:
            with (OUT/'telemetry.jsonl').open('a',encoding='utf8') as f:f.write(json.dumps(r,ensure_ascii=False)+'\n')
        if time.monotonic()-START>=min(duration,86400) or r['XAI_new']==9:break
        time.sleep(120)
