"""Freeze a small, self-checked handoff without touching training or historical artifacts."""
from common import *
import csv,zipfile,datetime
from statistics import mean
from watch import probe


def read_table(name):
    with (OUT/name).open(encoding='utf8') as f:return list(csv.DictReader(f))


def fmt(x):
    return f'{float(x):.5f}'.replace('.',',') if x not in ('',None) else 'chưa đủ'


def handoff():
    state=read_sealed(OUT/'coverage_after.json')
    for name,h in state['files'].items():require(file_hash(OUT/name)==h,name)
    for row in read_table('provenance.csv'):require(file_hash(OUT/row['path'])==row['sha256'],row['path'])
    logs=read_table('full_results.csv')
    pairs=read_table('XAI_paired.csv')
    require(len(logs)==12 and len(read_table('XAI_full.csv'))>=216 and len(read_table('AE/validation.csv'))==36,'inventory')
    total=sum(int(x['n_test'])*10 for x in logs)
    done=sum(int(x['BASE_pairs'])+int(x['E2-FC_pairs']) for x in logs)
    n=sum(int(x['E3_prefixes']) for x in logs)
    occ=sum(int(x['E3_occurrences']) for x in logs)
    require(all(x['E3_prefixes']==x['n_test'] and x['E3_occurrences']==x['E3_expected'] for x in logs),'E3')
    lines=['# ProcessTransformer | Kết quả bổ sung sau báo cáo cuối kỳ','',
        'Thời điểm chốt bảng số liệu '+state['as_of']+'. Các phép đo hoàn tất sau mốc này được giữ riêng trong thư mục làm việc.','',
        '## Kết quả chính','',
        f'Đã kiểm tra 12 mô hình dự đoán, 12 đồ thị BE và toàn bộ E3 trên {n:,} tiền tố, {occ:,} vị trí. E1 có 9 lịch đầy đủ và 3 lịch lấy mẫu. E2 đủ BASE và FC trên 10 bộ, với {done:,}/{total:,} cặp đã xác minh trên toàn bộ 12 bộ ({done/total:.2%}). Số cặp này chỉ tính các seed đã đủ ID.','',
        'BPIC12_O là bộ thứ tư có đánh giá ghép cặp BE và AE chính xác. Trên 6.210 tiền tố, AE nâng recall từ 0,724316 lên 1,000000, giảm precision từ 0,258248 xuống 0,236485 và tăng F1 từ 0,358011 lên 0,366795. Phần tăng F1 nhỏ, mang tính mô tả. Nhận định AE giảm F1 chỉ đúng trên ba bộ ghép cặp ban đầu.','',
        'Hai mô hình trên BPIC12_O cho cùng 28 cạnh AE. Mỗi nguồn có cạnh đến cả bảy lớp đích. Phạm vi hệ quả rộng giải thích vì sao recall rất cao trong khi precision thấp. Điểm consistency 0,992213 trên 4.073 cặp hợp lệ cần được đọc cùng mức độ chọn lọc đó.','',
        '## Dự đoán, E1 và E3','',
        'Dấu * chỉ E1-Sampled với seed 5101. Số đứng sau τb là số tiền tố hữu hạn trên số tiền tố kiểm tra. TVD nằm trên thang 0–1.','',
        '| Nhật ký | F1 dự đoán | τb trung bình | Hữu hạn | TVD/tiền tố | TVD/vị trí |',
        '|---|---:|---:|---:|---:|---:|']
    for x in logs:
        mark='*' if x['sample_tau'] else ''
        lines.append(f"| {x['dataset']} | {fmt(x['f1'])} | {fmt(x['sample_tau'] or x['E1_tau'])}{mark} | {x['sample_finite'] or x['E1_finite']}/{x['n_test']} | {fmt(x['E3_prefix_mean'])} | {fmt(x['E3_occ_mean'])} |")
    lines+=['','Helpdesk và BPIC12_W có τb lần lượt 0,90314 và 0,10709. Xếp hạng theo attention và theo tác động của nhiễu đồng thuận ở mức khác nhau giữa các quy trình. Sequence đạt F1 dự đoán 1,0000 nhưng correctness của AE bằng −0,7742. Giá trị âm phản ánh sự đảo thứ hạng tầm quan trọng khi so đồ thị với phép can thiệp.','',
        'BPIC12 đã bổ sung 63.052 tiền tố E3 vào 10.690 tiền tố cũ. Trên 1.469.525 vị trí, TVD trung bình là 0,02039421 so với 0,02030644 trên phần cũ. Khi mỗi tiền tố có cùng trọng số, trung bình là 0,10097316. Chuỗi dài có nhiều cơ hội đóng góp hơn vào trung bình theo vị trí. Số bổ sung của tác giả cho trung bình theo vị trí là 0,02263314. Khác biệt toán tử che giới hạn khả năng so sánh trực tiếp.','',
        '## E2 | So sánh các lần huấn luyện','',
        'Mỗi ô số là trung bình của năm seed. Hai cột số lượng cho biết số seed đã đóng. Xem E2_seeds.csv và full_results.csv để phân biệt SD trong từng seed với SD giữa các seed.','',
        '| Nhật ký | BASE | JSD | TVD | FC | JSD | TVD |','|---|---:|---:|---:|---:|---:|---:|']
    for x in logs:
        lines.append('| '+x['dataset']+' | '+' | '.join(x[k]+'/5' if 'seeds' in k else fmt(x[k]) for k in
            ['BASE_full_seeds','BASE_jsd','BASE_tvd','E2-FC_full_seeds','E2-FC_jsd','E2-FC_tvd'])+' |')
    lines+=['','Complex Model giữ nguyên 107.775 cặp BASE và bổ sung 44.576 cặp FC. Trên BPIC12_WC, FC có JSD 0,23472 và TVD 0,05231. Sepsis có JSD nhỏ hơn (0,02068) nhưng TVD lớn hơn (0,14864). Hai đại lượng không biến thiên đồng nhất. Các thành phần ngoài attention cũng được huấn luyện, nên phép đối chiếu chưa cô lập tác động của riêng attention.','',
        '## BE và AE | So sánh trên cùng tiền tố','',
        'Δ là trung bình của AE trừ BE trên giao hữu hạn. Mỗi F1 được tính trước khi lấy trung bình. Seed 6101 được chọn làm kết quả chính cho AE-Sampled. Hai seed còn lại dùng để xem độ nhạy.','']
    for name in ['AE-Exact','AE-Sampled-6101']:
        lines+=['### '+name,'','| Nhật ký | n F1 | Δ Precision | Δ Recall | F1 BE | F1 AE | Δ F1 |','|---|---:|---:|---:|---:|---:|---:|']
        for x in logs:
            r={v['metric']:v for v in pairs if v['dataset']==x['dataset'] and v['method']==name}
            if not r:continue
            f=r['completeness_f1']
            lines.append('| '+x['dataset']+' | '+f['paired_n']+' | '+' | '.join(map(fmt,[r['completeness_precision']['AE_minus_BE'],r['completeness_recall']['AE_minus_BE'],f['BE'],f['AE'],f['AE_minus_BE']]))+' |')
        lines.append('')
    lines+=['Trên BPIC12_WC, recall của AE-Sampled thấp hơn BE. Đồ thị nền có 11 cạnh giống nhau ở ba seed. Độ ổn định này chưa cho biết sai số so với phép duyệt toàn bộ. XAI_full.csv giữ riêng các trường hợp chưa có kết quả chính xác. XAI_paired.csv ghi số cặp hữu hạn và mã băm tập ID của từng thước đo.','',
        '## Kiểm định và chi phí','',
        'Ba bộ kiểm định có tổng cộng 8.191 tiền tố chấm XAI. Khi duyệt hết, cả CPU và GPU khôi phục đúng tập cạnh AE. Trên CPU, việc chiếu lại đồ thị và so sánh chín chỉ số theo tiền tố đạt dung sai tuyệt đối 10⁻¹⁰. Bộ kiểm thử gốc có 96 ca đạt. Tệp regression_tests.json ghi lệnh và mã băm nhật ký.','',
        'Trên Helpdesk, giới hạn 64 lựa chọn thay thế trong E1 cho sai số tuyệt đối lớn nhất của trung bình là 0,006444 và MAE ghép cặp là 0,008757. Với AE, mức 16 tập con mỗi kích thước khớp đồ thị nền ở cả chín lượt kiểm định. Sai khác consistency trên Sequence có thể đạt 0,011709 do đồ thị ứng viên. Các mức được chọn trên ba bộ kiểm định, chưa được kiểm tra trên một nhóm độc lập khác.','',
        '| Nhật ký | Lịch E1 đầy đủ | Đã lấy mẫu | Giờ dự kiến nếu duyệt hết sau gộp |','|---|---:|---:|---:|']
    for d in [BP,CM,'sepsis-v1']:
        x=read_sealed(OUT/'E1'/d/'pilot.json')
        z=read_sealed(OUT/'E1'/d/'sampled/5101/summary.json')
        lines.append(f"| {d} | {z['target']:,} | {z['logical_sampled']:,} | {min(t['expected_hours_unique_prefix_schedule'] for t in x['runs'].values()):.2f} |")
    lines+=['','Thời gian là ngoại suy từ phép thử giới hạn. Các lịch này vượt ngân sách 24 giờ mỗi công việc. Chỉ seed 5101 được dùng vào bảng chính. Hai lần chạy bổ sung trên log lớn chưa được dùng để suy luận về phương sai. Lượt thử E1 ban đầu thiếu một số mẫu sử dụng GPU. telemetry.jsonl chỉ theo dõi một phần thời gian chạy và ghi mức sử dụng chung của thiết bị.','',
        '## Những phần cần cập nhật trong báo cáo đã nộp','',
        '- Thay cận E3 BPIC12 trong Bảng 6.4 và Phụ lục B.3 bằng hai thống kê trên toàn bộ lịch, giữ số liệu cũ làm mốc đối chiếu.',
        '- Bổ sung kết quả E2 Complex Model và bảng E1-Sampled riêng. Không nhập τb ước lượng vào cột E1 chính xác.',
        '- Rà các bảng 6.8–6.10 và phần kết luận về XAI. Thêm BPIC12_O vào nhóm chính xác, tách nhóm AE-Sampled. Ghi rõ quan hệ giữa tập dựng và tập chấm trên Helpdesk.',
        '- Giữ giới hạn so sánh Bảng 2 và Bảng 3 của bài báo. reference_comparison.csv và XAI_full.csv tách nguồn D, E và chênh lệch mô tả.','',
        '## Phạm vi bàn giao','',
        'Bảng coverage_before.csv mô tả trạng thái ban đầu. coverage_after.json ghi dấu thời gian và mã băm bảng mới. Các tệp thống kê chỉ dùng lượt đã kiểm tra đủ đơn vị. Xem execution_state.json để biết phần đang chạy và METHODS.md để tra công thức, lấy mẫu và điều kiện so sánh. RESUME.md liệt kê lệnh. Các tệp dữ liệu lớn, checkpoint và lô suy luận vẫn nằm trên máy, ngoài gói tổng hợp. Báo cáo và slide gốc được giữ nguyên.']
    current=probe()
    se=OUT/'AE/sepsis-v1/sampled'
    if all((se/role/'16/summary.json').exists() for role in ['baseline','candidate']):
        lines+=['','### Sepsis | Đồ thị từ hai mô hình','',
            'AE-Sampled đã xử lý 1.141.062 ngữ cảnh trên mô hình nền và 1.123.718 trên mô hình đối chứng cho mỗi seed. Đồ thị nền có 45 cạnh, đồ thị đối chứng có 40 cạnh. Trong từng mô hình, tập cạnh trùng nhau ở cả ba seed. Độ ổn định này chưa bảo đảm trùng với AE chính xác. Các chỉ số chấm theo tiền tố chỉ được tổng hợp khi có biên nhận toàn bộ mẫu.']
    lines+=['','## Các lịch chưa khép tại thời điểm chốt','',
        '| Nhật ký | Cặp E2 còn thiếu theo seed chưa khép | Đánh giá BE | Đánh giá AE |',
        '|---|---:|---|---|']
    labels={'historical':'Đã kiểm tra bản lưu','derived subset':'Có một phần chỉ số','mixed E1-Sampled':'Có chỉ số dùng E1-Sampled',
            'exact':'Đã xác minh','sampled':'AE-Sampled','pending':'Chưa đủ cặp'}
    for r in logs:
        left=int(r['n_test'])*10-int(r['BASE_pairs'])-int(r['E2-FC_pairs'])
        if left or r['AE_evaluation']=='pending' or r['BE_evaluation']=='mixed E1-Sampled':
            lines.append(f"| {r['dataset']} | {left} | {labels[r['BE_evaluation']]} | {labels[r['AE_evaluation']]} |")
    lines+=['','Với BPIC13_CP, lịch AE chính xác có 809.189.178 ngữ cảnh mô hình nền. Tại lần kiểm tra gần nhất, số lô đã ghi là '+str(current.get('AE/bpic13-cp-v1/exact/baseline',['xem nhật ký'])[0])+' trên 1.547. Đánh giá ghép cặp còn cần đồ thị của mô hình đối chứng. Không dùng các lô rời để công bố chỉ số cho toàn lịch.',
        '', 'Máy đã có lúc chạm ngưỡng RAM và dung lượng dự phòng. Phần đã ghi được kiểm tra trước khi tiếp tục. Số epoch và số lô trong execution_state.json mô tả checkpoint gần nhất, kể cả lượt đang tạm dừng. Xem nhật ký và kiểm tra PID trước khi chạy lại.',
        '', 'Để cập nhật sau thời điểm này, chạy lần lượt scripts/completion/coverage.py và scripts/completion/bundle.py bằng Python của môi trường .venv. Mỗi lần đóng gói tạo một ZIP có dấu thời gian mới.']
    report('FINAL_EXPERIMENTAL_REPORT.md','\n'.join(lines)+'\n')
    save('execution_state.json',current)
    print(done,total,len(pairs),state['as_of'])


if __name__=='__main__':handoff()
