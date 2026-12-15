"""Repeat the fixed E1 sampling design without concurrent CUDA sampling clients."""
from remaining import room
from common import *
import subprocess


if __name__=='__main__':
    for seed in (5102,5103):
        for d in ['sepsis-v1',CM,BP]:
            primary=OUT/'E1'/d/'sampled/5101/summary.json'
            ref=read_sealed(primary)
            result=primary.parents[1]/str(seed)/'summary.json'
            if result.exists():
                require(read_sealed(result)['identity']==dict(ref['identity'],seed=seed),result)
                continue
            while True:
                commit,ram=room()
                require(time.monotonic()-START<86400,'queue lifetime')
                if commit>8.1 and ram>3.2:break
                time.sleep(45)
            guard(max(1024**3,ref['storage']*3))
            key=f"repeat-{d}-{seed}-"+time.strftime('%Y%m%d-%H%M%S')
            cmd=[shutil.which('python3.11.exe'),'-B','-X','utf8','-u','scripts/completion/e1_sampled.py',d,str(seed),'cuda']
            print(time.ctime(),commit,ram,cmd,flush=True)
            with (OUT/'logs'/(key+'.log')).open('xb') as out,(OUT/'logs'/(key+'.err')).open('xb') as err:
                subprocess.run(cmd,cwd=ROOT,stdout=out,stderr=err,check=True)
            require(read_sealed(result)['identity']==dict(ref['identity'],seed=seed),result)
