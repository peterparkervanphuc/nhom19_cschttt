"""Two independent temporary test runs, actual checkpoint and real prefix inputs."""
from tempfile import TemporaryDirectory
from common import *
from e2 import add_pairs,measure
from ledger import inventory
from nhom19_process_xai.model.predictor import Predictor

b=inventory(CM)
p=read_sealed(DATA/(CM+'.json'))
a=Predictor(Path(b['reference']['path']),p)
m=Predictor(Path(b['E2']['seeds']['2008']['checkpoint']['path']),p)
groups={}
for i,r in enumerate(p['prefixes']['test'][:50]):
    groups.setdefault(tuple(r['activities']),[]).append(i)
groups=list(groups.items())
id_={'checkpoints':[a.checkpoint_id,m.checkpoint_id],'dataset':b['dataset_sha256']}
calls=[]
def run(labels,check):
    calls.append(labels)
    return measure(a,m,labels,check)

with TemporaryDirectory(dir=OUT) as directory:
    f=Path(directory)
    target=add_pairs(f/'continuous',id_,groups,run,batch=3)
    calls.clear()
    partial=add_pairs(f/'paused',id_,groups,run,batch=3,limit=6)
    require(len(partial)<len(target) and len(calls)==6,'pause')
    resumed=add_pairs(f/'paused',id_,groups,run,batch=3)
    require(target==resumed and len(resumed)==50 and len(calls)==len(set(calls))==len(groups),'recovery')
    result=dict(exact=True,identity=id_,units=len(resumed),first_session=len(partial),second_session=len(resumed)-len(partial),
                unique_inputs=len(calls),result_sha256=fingerprint(target))
    save('resume_test.json',result)
    progress(f"Kiểm thử dừng sau {len(partial)} ID, tiếp tục đủ 50/50, khớp tuyệt đối với lượt liên tục. Không lặp đầu vào đã ghi.")
