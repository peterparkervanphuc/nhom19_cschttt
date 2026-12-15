"""Portable summary bundle. Checkpoint paths are indexed, large ledgers stay on their original volume."""
from snapshot import *
from io import BytesIO
from collections import Counter


def pack():
    handoff()
    fields=read_table('XAI_full.csv')
    expected=Counter((r['dataset'],r['method']) for r in fields)
    require(len(expected)>=25 and all(x==9 for x in expected.values()),'XAI')
    for r in fields:
        if r['finite']:require(0<=int(r['finite'])<=int(r['scheduled']),r['dataset'])
    manifest=read_sealed(OUT/'coverage_after.json')
    require(len(manifest['logs'])==12,'logs')
    progress('Chốt gói số liệu lúc '+manifest['as_of']+' · chỉ tính các lượt có biên nhận. BPIC12_O đã chấm đủ 6.210 tiền tố. Các lượt tiếp theo ghi riêng. Xem execution_state.json và RESUME.md.')
    files={p for p in OUT.iterdir() if p.is_file() and p.suffix in ('.md','.csv','.json','.jsonl')}
    for pattern in ['AE/validation.csv','AE/choice.json','AE/*/pilot-*.json','AE/*/validation/cpu/sweep.json',
            'AE/*/exact/*/summary.json','AE/*/sampled/*/16/summary.json','E1/selection.json','E1/*/validation.json',
            'E1/*/pilot.json','E1/*/regression.json','E1/*/sampled/5101/summary.json','E3/*/statistics.json',
            'E3/*/complete.json','E3/*/distribution.png','E3/*/benchmark.json','XAI/*/validation.json',
            'device/cpu.json','device/cuda.json','logs/pytest-*.log','E2/*/*/summary.json','models/*/*/run.json']:
        files.update(OUT.glob(pattern))
    files.update(OUT/r['path'] for r in read_table('provenance.csv'))
    for pat in ('AE/*/exact/*/progress.json','AE/*/sampled/*/16/progress.json','XAI/*/extended/progress.json',
                'XAI/*/candidate-graphs/verification.json','XAI/*/check/summary.json','AE/*/validation/cpu/*-*.json',
                'E1/*/schedule.json','E1/*/sampled/5101/progress.json'):
        files.update(OUT.glob(pat))
    data={f.relative_to(OUT).as_posix():f.read_bytes() for f in sorted(files)}
    model_list=[]
    for path in OUT.glob('models/*/*/run.json'):
        run=json.loads(data[path.relative_to(OUT).as_posix()])
        if run['status']!='completed':continue
        cp=path.with_name('checkpoint.pt')
        require(file_hash(cp)==run['checkpoint_sha256'] and run['completed_epochs']==10,cp)
        model_list.append(dict(path=str(cp),sha256=run['checkpoint_sha256'],epochs=10))
    data['verified_new_checkpoints.json']=encoded(seal(model_list))
    for f in Path(__file__).parent.iterdir():
        if f.suffix in ('.py','.md'):data['scripts/completion/'+f.name]=f.read_bytes()
    for name,h in manifest['files'].items():require(hashlib.sha256(data[name]).hexdigest()==h,name)
    data['SHA256SUMS.txt']=''.join(hashlib.sha256(v).hexdigest()+'  '+k+'\n' for k,v in sorted(data.items())).encode()
    zipname=OUT/('ProcessTransformer_'+time.strftime('%Y%m%d_%H%M%S')+'.zip')
    stream=BytesIO()
    with zipfile.ZipFile(stream,'w',zipfile.ZIP_DEFLATED,compresslevel=4) as z:
        for k,v in data.items():z.writestr(k,v)
    guard()
    atomic_write(zipname,lambda p:p.write_bytes(stream.getvalue()))
    with zipfile.ZipFile(zipname) as z:
        require(z.testzip() is None and len(z.namelist())==len(data) and
                all(z.read(k)==v for k,v in data.items()),zipname)
    print(zipname,len(data),zipname.stat().st_size,file_hash(zipname))


if __name__=='__main__':pack()
