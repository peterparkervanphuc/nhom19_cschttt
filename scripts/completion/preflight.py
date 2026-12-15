"""Generate the pre-execution evidence matrix. Closed runs stay sealed and read-only."""
import csv,io,subprocess
from common import *
from ledger import read_archive
from nhom19_process_xai.model.training import source_hash


def snapshot():
    inv=read_sealed(OUT/'experiment_state_manifest.json')
    require(set(inv['logs'])==set(LOGS) and len(LOGS)==12,'missing recovery logs')
    csvfile=io.StringIO()
    writer=csv.writer(csvfile)
    header=['log','prediction','E1 variants','E2 BASE','E2 FC','E3 prefix','E3 occurrence','BE prefix','AE context','XAI methods (saved)']
    writer.writerow(header)
    lines=['# Đối chiếu trước khi chạy bổ sung','',
           'Số đã ghi / lịch. Dấu ≥ chỉ cận dưới của lịch E1. Số prefix E3 được xác định bằng khóa duy nhất, số vị trí trên lịch cũ dựa vào độ dài prefix. Các lịch đóng có SHA-256 trùng với manifest. Các lịch đang thiếu được kiểm tra thêm từng bản ghi trước khi ghép.',
           '',' | '.join(header),' | '.join(['---']*len(header))]
    for d,b in inv['logs'].items():
        def count(obj):
            return str(obj['verified'])+'/'+('≥' if obj.get('lower_bound') else '')+str(obj['expected'])
        def arm(a):
            return str(sum(r['verified'] for r in b['E2']['seeds'].values() if r['arm']==a))+'/'+str(b['E2']['expected']//2)
        row=[d,count(b['prediction']),count(b['E1']),arm('BASE'),arm('E2-FC'),count(b['E3']),count(b['E3']['occurrences']),
             count(b['BE']),count(b['AE']),','.join(b['XAI']['methods']) or 'chưa có evaluation.json']
        writer.writerow(row)
        lines.append(' | '.join(row))
    lines+=['','## Nguồn và phương án tiếp tục','',
        'Đã đối chiếu cấu hình, dữ liệu thô, nội dung JSON chuẩn hóa, tập chia, nhãn, thứ tự lớp, checkpoint CPU, dự đoán, ID và khóa SQLite. Kiểm tra E1 gồm tổng, ordinal và mã băm, chưa phải tái sinh từng biến thể. BE được kiểm tra theo tệp niêm phong và tập prefix. Tệp XAI lưu sẵn được kiểm tra theo mẫu seed 404 và số hữu hạn riêng từng thước đo. Việc kiểm tra này không thay thế đối soát toàn bộ phiếu AE hay diễn giải nhân quả.',
        '', 'Các khóa ghi cũ được giữ nguyên. Thư mục mới ghi phần bù theo ID. Không mở cơ sở dữ liệu gốc để ghi. Lịch FC dùng seed 2006–2010 và BASE dùng 2001–2005. Helpdesk AC được kiểm tra riêng. Tệp manifest chứa thông tin mỗi log và mã băm kiểm tra.',
        '','| Log | Số cặp E2 trong progress | Số cặp SQLite | Thiếu E2 | Checkpoint cần huấn luyện |','|---|---:|---:|---:|---|']
    for d in (CM,W,BP):
        obj=inv['logs'][d]['E2']
        lines.append(f"| {d} | {obj['manifest_count']} | {obj['unique_units']} | {obj['remaining']} | "+', '.join(s for s,v in obj['seeds'].items() if v['checkpoint'] is None)+' |')
    lines+=['','Ưu tiên Complex Model → BPIC12_W → BPIC12. Đối chiếu độc lập E3 BPIC12 trước khi tính bù. Các lịch E1 và AE lớn cần thí điểm trước khi quyết định chạy đủ hoặc lấy mẫu. Đánh giá XAI sử dụng seed ứng viên 3001–3005, không thay bằng seed E2.','',
            'Nguồn cũ tại D và %LOCALAPPDATA%/nhom19_cschttt/round4. Mã xử lý mới nằm trong scripts/completion. Tệp nguồn của mô hình, huấn luyện, E2, E3 và metric số học được đối chiếu byte với snapshot f6d7c71. Các khác biệt trong gói liên quan đến CLI và chạy đánh giá đồ thị, do đó mã băm toàn gói mới được lưu riêng.']
    for rel in ['model/training.py','model/transformer.py','model/predictor.py','experiments/studies.py','experiments/streaming.py','evaluate/metrics.py']:
        path=Path('src/nhom19_process_xai')/rel
        require(file_hash(ROOT/path)==file_hash(ART/'source-snapshots/f6d7c71'/path),rel)
    report('EXPERIMENT_RECOVERY_AUDIT.md','\n'.join(lines)+'\n')
    report('coverage_before.csv',csvfile.getvalue())
    return inv


def hardware():
    import importlib.metadata as m
    import platform
    cpu=read_sealed(OUT/'device/cpu.json')
    gpu=read_sealed(OUT/'device/cuda.json')
    def command(*args):
        return subprocess.check_output(args,text=True).strip()
    info=dict(packages={k:m.version(k) for k in ('torch','numpy','scipy','scikit-learn','networkx')},
        cpu=command('powershell','-NoProfile','-Command','(Get-CimInstance Win32_Processor).Name'),
        platform=platform.platform(),exe=sys.executable,source=source_hash(),lock=file_hash(ROOT/'requirements-cpu.lock'),
        head=command('git','rev-parse','HEAD'),author=command('git','-C',str(ROOT.parent/'transformer-explainability'),'rev-parse','HEAD'),
        gpu=command('nvidia-smi','--query-gpu=name,driver_version,memory.total,memory.free','--format=csv,noheader'),
        snapshot=guard(),disks={p:shutil.disk_usage(p)._asdict() for p in ('C:/','D:/')})
    save('environment.json',info)
    lines=['# Kiểm tra môi trường và độ tương thích','',str(info['cpu'])+' · '+info['gpu'],
        f"RAM khả dụng {info['snapshot']['system_available_ram_bytes']/2**30:.2f} GiB trên {info['snapshot']['system_total_ram_bytes']/2**30:.2f} GiB tại thời điểm đo.",
        '','CPU dùng .venv Python '+cpu['python'].split()[0]+' · '+str(info['packages'])+'. CUDA dùng Python '+gpu['python'].split()[0]+' · torch '+gpu['torch']+'.',
        '','| Ổ | Trống (GiB) | Tỷ lệ |','|---|---:|---:|']
    for k,r in info['disks'].items(): lines.append(f"| {k} | {r['free']/2**30:.2f} | {100*r['free']/r['total']:.2f}% |")
    lines+=['','Sử dụng ổ C cho kết quả mới, dừng trước ngưỡng 20% cộng biên 128 MiB. Mỗi tiến trình tối đa 24 giờ, kiểm tra theo lô. Môi trường CPU và CUDA tách biệt. Không dùng TF32 trên GPU, FP16 hay AMP.',
            '','## Kiểm tra FP32','',
            'Trên mỗi log lấy 12 prefix đầu theo ID có độ dài 2–10. So từng lần che tại từng vị trí, phân bố, attention trước và sau can thiệp, JSD giữa attention gốc và sau can thiệp đã chuẩn hóa, TVD hai nhánh, Kendall E1, cạnh BE và completeness trên tập nhỏ. Sai số tuyệt đối tối đa cho xác suất, attention và TVD là 10⁻⁵ để bao quát sai số tích lũy FP32. JSD dùng 10⁻⁶. Yêu cầu top-1 và đồ thị trùng, τ không lệch quá 10⁻¹⁰. Đây là kiểm tra suy luận, không kiểm tra tương đương huấn luyện.',
            '','| Log | Vị trí | Δp lớn nhất | Δattention | ΔJSD | ΔTVD | Δτ | Đổi top-1 | BE & completeness | CPU / CUDA mẫu/s (batch 128) |','|---|---:|---:|---:|---:|---:|---:|---:|---|---|']
    for d,r in gpu['logs'].items():
        e=r['errors']
        lines.append(f"| {d} | {r['n_occ']} | {e['probabilities']:.3g} | {max(e['raw'],e['effective']):.3g} | {e['jsd']:.3g} | {e['tvd']:.3g} | {e['tau']} | {e['top1_changes']} | {r['be_equal'] and r['completeness_equal']} | {r['cpu'][2]:.0f} / {r['cuda'][2]:.0f} |")
    lines+=['','Thông lượng dùng 100 lượt trên cùng một prefix dài nhất, có chuyển kết quả về CPU. Với batch 1 CPU nhanh hơn trên ba log. Tiếp tục E2 bằng CPU FP32 để khớp lịch cũ. CUDA có lợi ở batch lớn, cần đối chiếu lại trên BPIC12 trước khi dùng cho E3.','',f"Git {info['head']} · nguồn đối chiếu {info['author']} · SHA-256 lockfile {info['lock']}."]
    report('HARDWARE_ENVIRONMENT_AUDIT.md','\n'.join(lines)+'\n')


if __name__=='__main__':
    snapshot()
    hardware()
    progress('Đã tạo bảng coverage_before.csv và kiểm tra CPU/CUDA. Ưu tiên E2 Complex Model. Lệnh tiếp tục .venv/Scripts/python.exe -B scripts/completion/e2.py synthetic-complex-model')
