"""Resource probes and masked FP32 inference for separately validated experiments."""
from common import *
from contextlib import contextmanager
import subprocess
import threading
import numpy as np
import torch
from nhom19_process_xai.model.transformer import ProcessTransformer,ModelConfig


def load_net(b,device):
    path=Path(b['reference']['path'])
    require(file_hash(path)==b['checkpoint'],path)
    model=torch.load(path,weights_only=True,map_location='cpu')
    require(model['identity']['dataset_sha256']==b['dataset_sha256'] and model['identity']['vocabulary']==b['vocabulary']
            and model['epoch']==10 and model['identity']['model']==b['model'],path)
    torch.set_num_threads(1)
    torch.backends.cuda.matmul.allow_tf32=False
    torch.backends.cudnn.allow_tf32=False
    torch.set_float32_matmul_precision('highest')
    net=ProcessTransformer(ModelConfig(**b['model']))
    net.load_state_dict(model['model_state'])
    return net.eval().to(device)


@contextmanager
def meter():
    r=guard()
    done=threading.Event()
    probes=[]
    def probe():
        while True:
            try:
                line=subprocess.check_output(['nvidia-smi','--query-gpu=utilization.gpu,memory.used,temperature.gpu',
                      '--format=csv,noheader,nounits'],text=True,timeout=4,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                probes.append(tuple(map(float,line.strip().split(','))))
            except (OSError,ValueError,subprocess.SubprocessError):
                break
            if done.wait(2):break
    worker=threading.Thread(target=probe,daemon=True)
    worker.start()
    start,cpu=time.perf_counter(),time.process_time()
    try:yield r
    finally:
        seconds=time.perf_counter()-start
        r.update(seconds=seconds,cpu_core_percent=100*(time.process_time()-cpu)/seconds,
                 final=guard(),gpu_samples=len(probes),
                 gpu_mean_utilization=float(np.mean([x[0] for x in probes])) if probes else None,
                 gpu_memory_MiB_device_peak=max((x[1] for x in probes),default=None),
                 gpu_temperature_C_max=max((x[2] for x in probes),default=None),
                 gpu_process_peak=torch.cuda.max_memory_allocated())
        done.set()
        worker.join(5)


@torch.inference_mode()
def forward(net,inputs,batch=128):
    """Return probabilities and incoming attention mass, preserving original slot indices."""
    device=next(net.parameters()).device
    if device.type=='cuda': require(torch.cuda.mem_get_info()[0]>512*1024**2,'VRAM floor')
    result={}
    groups={}
    for key in inputs:groups.setdefault(len(key),[]).append(key)
    for n,items in groups.items():
        size=max(1,min(batch,1500000//max(n*n,1)))
        for i in range(0,len(items),size):
            part=items[i:i+size]
            tok=torch.tensor(part,device=device,dtype=torch.long)
            value=net(tok,tok!=0)
            prob=value.probabilities.cpu().numpy().astype(float)
            mass=value.attention_raw.sum((1,2),dtype=torch.float64).cpu().numpy()
            require(abs(prob.sum(-1)-1).max()<1e-6 and np.isfinite(mass).all(),'invalid batch')
            result.update(zip(part,zip(prob,mass)))
    return result
