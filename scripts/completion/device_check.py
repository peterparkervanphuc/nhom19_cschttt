"""Run first with historical .venv CPU, then with the separate CUDA interpreter."""
from common import *
import torch
import numpy as np
from nhom19_process_xai.model.predictor import Predictor,Prediction
from nhom19_process_xai.explain.algorithms import backward
from nhom19_process_xai.evaluate.metrics import jsd,tvd,completeness,tau_b
from nhom19_process_xai.experiments.studies import e1_prefix
from nhom19_process_xai.experiments.perturbations import training_dfg
from nhom19_process_xai.graphs.relations import project

LIMITS=dict(probabilities=1e-5,raw=1e-5,effective=1e-5,jsd=1e-6,tvd=1e-5,tau=1e-10)
device=sys.argv[1]
require(device in ('cpu','cuda'),'device')
torch.set_num_threads(1)
torch.backends.cuda.matmul.allow_tf32=False
torch.backends.cudnn.allow_tf32=False
torch.set_float32_matmul_precision("highest")


class Adapter:
    def __init__(self,p):
        self.p=p
        self.model=p.model.to(device)
        self.class_order=p.class_order

    @torch.inference_mode()
    def predict(self,activities,positions=()):
        ids=torch.tensor([[0 if a is None else self.p.inputs.get(a,1) for a in activities]],device=device)
        mask=torch.zeros_like(ids,dtype=torch.bool)
        if positions: mask[:,list(positions)]=True
        out=self.model(ids,ids!=0,intervention=mask,mode='E3-PAPER')
        return Prediction(*(a[0].double().cpu().numpy() for a in (out.probabilities,out.attention_raw,out.attention_effective)),
                          (ids!=0)[0].cpu().numpy(),self.p.checkpoint_id,self.class_order)


@torch.inference_mode()
def speed(net,inputs):
    rows=[]
    for n in (1,32,128):
        ids=torch.tensor([inputs]*n,device=device)
        def batch():
            out=net(ids,ids!=0)
            return out.probabilities.cpu(),out.attention_raw.cpu()
        for _ in range(5): batch()
        t=time.monotonic()
        for _ in range(100): batch()
        rows.append(n*100/(time.monotonic()-t))
    return rows


def check(d):
    p=read_sealed(DATA/(d+'.json'))
    base=Predictor(ART/d/'base/checkpoint.pt',p)
    model=Adapter(base)
    prefixes=sorted(p['prefixes']['test'],key=lambda r:r['prefix_id'])
    subset=[r for r in prefixes if 2<=len(r['activities'])<=10][:12]
    graph,starts=training_dfg(p)
    saved={k:[] for k in LIMITS}
    for r in subset:
        act=r['activities']
        a=model.predict(act)
        for j in range(len(act)):
            b=model.predict(act[:j]+[None]+act[j+1:])
            c=model.predict(act,(j,))
            for v in (a,b,c):
                for k,y in zip(('probabilities','raw','effective'),(v.probabilities,v.attention,v.effective_attention)):
                    saved[k].extend(y.ravel().tolist())
            saved['tvd'].append(tvd(b.probabilities,c.probabilities))
            x,y=a.attention.ravel(),c.effective_attention.ravel()
            saved['jsd'].append(jsd(x/x.sum(),y/y.sum()))
        e=e1_prefix(model,r,graph,starts)
        saved['tau'].append(e['tau_b'])
    be=backward(model,subset)
    edges=set(be['edges'])
    comp=[completeness(set(r['predictions']),{t for s,t in project(edges,q['activities'])})
          for r,q in zip(be['prefix_records'],subset,strict=True)]
    detail=dict(checkpoint=base.checkpoint_id,classes=list(base.class_order),prefixes=[r['prefix_id'] for r in subset],
                edges=sorted(map(list,edges)),completeness=comp,values=saved,
                throughput=speed(model.model,max(prefixes,key=lambda r:len(r['token_ids']))['token_ids']))
    save(f"device/{device}-{d}.json",detail)
    if device=='cpu': return detail['throughput']
    ref=read_sealed(OUT/f"device/cpu-{d}.json")
    require(all(detail[k]==ref[k] for k in ['checkpoint','classes','prefixes']),d)
    errors={}
    for k,x in saved.items():
        a,b=np.array(x,dtype=float),np.array(ref['values'][k],dtype=float)
        require(len(a)==len(b) and np.array_equal(np.isnan(a),np.isnan(b)),k)
        errors[k]=float(np.nanmax(abs(a-b))) if np.isfinite(a).any() else None
        if k=='probabilities':
            errors['top1_changes']=int(np.sum(a.reshape(-1,len(base.class_order)).argmax(1)!=b.reshape(-1,len(base.class_order)).argmax(1)))
    ok=(errors['top1_changes']==0 and all(errors[k] is not None and errors[k]<=v for k,v in LIMITS.items())
        and detail['edges']==ref['edges'] and comp==ref['completeness'])
    return dict(passed=ok,errors=errors,limits=LIMITS,be_equal=detail['edges']==ref['edges'],completeness_equal=comp==ref['completeness'],
        batch_sizes=[1,32,128],cpu=ref['throughput'],cuda=detail['throughput'],vram_peak=torch.cuda.max_memory_allocated(),
        tau_finite=sum(x is not None for x in saved['tau']),n_prefix=len(subset),n_occ=len(saved['tvd']))


summary=dict(python=sys.version,torch=str(torch.__version__),cuda=torch.version.cuda,logs={})
for d in ('synthetic-long-dist-dep','helpdesk-v1','synthetic-sequence'):
    summary['logs'][d]=check(d)
    print(d,summary['logs'][d],flush=True)
save('device/'+device+'.json',summary)
