"""Dựng dữ liệu tổng hợp cho các kịch bản Playwright trong thư mục này (không có dữ liệu bệnh nhân).

Dùng: python make_data.py DATA_DIR
Tạo trong DATA_DIR: corpus/ (4 thư mục BN, 5 file), single_30trang.pdf, singles/{old,new}_{1,2,3,func}.pdf,
not_a_pdf.bin, và cho mỗi bên (old, new): ws_<bên>/ (Data_Root + Data_Deidentified) và jobs_<bên>/ (--root của server).
Chạy lại sẽ dựng lại ws_*, jobs_* và singles/ từ đầu; corpus/ được giữ nếu đã có.
"""

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from benchmarks.benchmark_workflow import build_pdf

S = Path(sys.argv[1]).resolve()
src = S / 'corpus'
if not src.exists():
    plan = {
        'BN_A_native': [('ho_so_10trang.pdf', 10, 'native')],
        'BN_B_scan': [('phieu_scan_5trang.pdf', 5, 'scan')],
        'BN_C_vector': [('xet_nghiem_20trang.pdf', 20, 'vector')],
        'BN_D_watermark': [('watermark_6trang.pdf', 6, 'watermark'), ('mixed_4trang.pdf', 4, 'mixed')],
    }
    for folder, files in plan.items():
        (src / folder).mkdir(parents=True)
        for name, n, kind in files:
            build_pdf(src / folder / name, n, kind)
    build_pdf(S / 'single_30trang.pdf', 30, 'native')
(S / 'not_a_pdf.bin').write_text('not a pdf\n', encoding='utf-8')  # func.js: the "file is not a PDF" error case
shutil.rmtree(S / 'singles', ignore_errors=True)
(S / 'singles').mkdir()
for side in ('old', 'new'):
    for name in ('1', '2', '3', 'func'):
        shutil.copy(S / 'single_30trang.pdf', S / 'singles' / f'{side}_{name}.pdf')
    ws = S / f'ws_{side}'
    shutil.rmtree(ws, ignore_errors=True)
    shutil.copytree(src, ws / 'Data_Root')
    (ws / 'Data_Deidentified').mkdir()
    root = S / f'jobs_{side}'
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir()
    (root / 'workspace_config.json').write_text(
        json.dumps(
            {
                'workspace_name': f'ws_{side}',
                'workspace_dir': str(ws.resolve()),
                'data_root': str((ws / 'Data_Root').resolve()),
                'data_deidentified': str((ws / 'Data_Deidentified').resolve()),
            }
        ),
        encoding='utf-8',
    )
print('ok')
