# Kiến trúc mã nguồn (dành cho người bảo trì)

Công cụ khử định danh PDF bệnh án chạy offline trên Windows và NixOS. Toàn bộ mã nằm trong gói `hmu/`; thư mục gốc chỉ giữ lối vào `app.py`, các file vỏ và các file cài đặt (`.bat` cho Windows, `shell.nix` và `mo_cong_cu.sh` cho NixOS). Việc tổ chức lại không đổi hành vi che, `POLICY`, định dạng `review.json`, schema SQLite, `manifest.json`, `qc.json`.

## 1. Cây thư mục

```text
app.py                  Lối vào (4 dòng, gọi hmu.web.server.main). MO_CONG_CU.bat và mo_cong_cu.sh chạy file này; thoát với mã 42 thì launcher khởi động lại (cập nhật xong).
mo_cong_cu.sh           Launcher NixOS: kiểm file nguồn hỏng, chạy `nix-shell --run "python -X utf8 app.py ..."`, mã 42 thì chạy lại với --no-browser. Luôn chạy bằng `bash`, vì updater không giữ cờ thực thi.
shell.nix               Môi trường NixOS cho nix-shell: dùng nix/pkgs.nix, đặt HMU_NIX=1 (updater thấy biến này thì không chạy pip).
nix/pkgs.nix            Ghim một commit nixpkgs; Python 3.12 với pymupdf 1.26.6 và pypdf 6.10.0 (wheel PyPI, trùng requirements.txt), tkinter, Tesseract có vie và eng, zenity, xdg-user-dirs, xdg-utils.
kiem_tra_nixos.sh       Script kiểm tay trên máy NixOS thật (môi trường, test, so mốc Windows, chất lượng trang scan); chỉ in số đếm. Phần chạy thật nằm ở benchmarks/kiem_tra_nixos.py.
<12 file vỏ>.py         engine, batch, batch_runtime, batch_worker, ocr_helper, output_qc, deid_rules,
                        hmu_recognizers, delivery, case_approval, error_pipeline, updater (mỗi file đúng 1 dòng, xem mục 4).
hmu/
  __init__.py           REPO_ROOT, VERSION, POLICY và cài đặt text của PyMuPDF (hình học chữ phụ thuộc vào nó).
  __main__.py           CLI: python -m hmu prepare|export|prepare-case|export-case|recover
  errors.py             Ghi và phân loại lỗi, error_report.json.
  fingerprint.py        Danh sách file tạo nên "mã xử lý" và hàm băm nội dung (mục 5).
  system/               Mọi thứ phụ thuộc hệ điều hành: khóa file, Desktop, console, hộp chọn thư mục, tiến trình worker.
    windows.py          Job object, đo tài nguyên, giữ máy thức.
    linux.py            Nhóm tiến trình và PR_SET_PDEATHSIG cho worker, đọc /proc và /sys, giữ máy thức bằng systemd-inhibit, kiểm tên file theo byte.
  ocr/                  OCR dùng chung: dựng ô ảnh, ghép bản đồ ký tự.
    windows.py          Bộ OCR của Windows (Windows.Media.Ocr qua PowerShell).
    tesseract.py        Bộ OCR của NixOS: chạy `tesseract <ảnh> stdout -l vie+eng tsv`, đọc dòng chữ (level 5) thành {t, x, y, w, h}.
  detect/               Nhận diện và đề xuất vùng che.
    recognizers.py      Nhận diện PHI tiếng Việt bằng regex và ngữ cảnh.
    page_rules.py       Quy tắc cấp trang (đầu trang, mã biểu mẫu, tên nhân viên...).
    names.py            Hình học tên người, địa chỉ, giá trị bảo hiểm.
    signatures.py       Chữ ký, cột ký nhân viên, ảnh trên trang chữ và trang scan.
    graphics.py         Mã vạch, QR vector, ô ngày sinh/BHYT/tuổi.
    proposals.py        Gộp, mở rộng, sửa đề xuất; phản hồi từ QC.
    pipeline.py         prepare, prepare_case, recover_job: ghép các bước thành job + review.json.
  pdf/                  Cơ học PDF.
    text.py  render.py  watermark.py  redact.py  export.py
  jobs/                 Thư mục job.
    store.py            Đọc, kiểm, lưu review.json; từ chối review không an toàn.
    audit.py            Báo cáo audit dạng Markdown.
  qc.py                 Kiểm PDF đã xuất; machine PASS không thay người duyệt.
  batch/                Hàng đợi SQLite. __init__.py re-export mọi tên của batch.py cũ (batch.X vẫn chạy).
    store.py  coordinator.py  worker.py  review.py  release.py  workspace.py  __main__.py
  delivery.py           Xuất thư mục bàn giao, công bố thư mục dùng chung.
  case_approval.py      Duyệt cả ca (Ca đang mở).
  updater.py            Kiểm tra, áp dụng, hoàn tác bản cập nhật.
  web/                  Máy chủ localhost.
    server.py           Kiểm Host/token, một khóa, main().
    state.py  http.py   Trạng thái dùng chung; Request/Reply.
    routes/             review, batch, workspace, case, update, errors; bảng ROUTES ở routes/__init__.py.
ui/                     review.html (khung), review.css, js/00-core.js ... 90-boot.js, build_review.py.
review.html             Trang một file do build_review.py tạo ra; HMU phục vụ file này.
tests/                  Test để phẳng (test_*.py, test_ui_*.js, ui_source.js, fakes.py).
benchmarks/             parity.py (mốc so khớp), real_ocr_tests.py, benchmark_workflow.py, ...
```

## 2. Hướng phụ thuộc

Mũi tên là import cấp đầu file (test kiểm không có vòng). Mọi module được phép dùng `hmu` (VERSION, POLICY) và `errors`.

```text
web/*            -> batch, delivery, case_approval, updater, detect/pipeline, pdf/export, jobs, system
batch/{coordinator,review,release,workspace} -> batch/store -> system;  release, workspace -> review
batch/worker     -> batch, fingerprint;  gọi detect/pipeline, pdf/export, qc bằng import trong hàm
case_approval    -> batch, detect, jobs
delivery         -> pdf/export, jobs, system
detect/pipeline  -> detect/*, jobs/{store,audit}, pdf/{text,render,watermark}, ocr
qc               -> detect/*, jobs/store, pdf/{text,render}, ocr, fingerprint
pdf/export       -> jobs/{store,audit}, pdf/redact
jobs/audit       -> pdf/redact -> jobs/store, pdf/watermark -> detect/recognizers
jobs/store       -> detect/recognizers, pdf/text, ocr
detect/{names,signatures,graphics,page_rules} -> detect/recognizers, pdf/text (names, signatures, graphics)
ocr -> ocr/{windows,tesseract}        system -> system/{windows,linux} (chỉ import module của hệ đang chạy)        updater -> system
Đáy (không import module hmu nào khác): detect/recognizers, pdf/text, pdf/render, ocr/windows, ocr/tesseract, system/windows, system/linux
```

## 3. Muốn sửa X thì sửa file nào

| Việc | File |
|---|---|
| Thêm nhãn/quy tắc che chữ (tên, ngày sinh, SĐT, CCCD, BHYT, địa chỉ) | `detect/recognizers.py`; quy tắc theo trang: `detect/page_rules.py` |
| Che sót tên người, địa chỉ | `detect/names.py` |
| Che sót chữ ký, cột ký, ảnh chữ ký | `detect/signatures.py` |
| Mã vạch, QR, ô ngày sinh/BHYT/tuổi | `detect/graphics.py` |
| Gộp/sửa đề xuất, xử lý phản hồi QC | `detect/proposals.py` |
| Thứ tự các bước chuẩn bị job | `detect/pipeline.py` |
| Đọc/ghi/kiểm `review.json` | `jobs/store.py` (audit: `jobs/audit.py`) |
| Xóa pixel, bỏ ảnh, watermark, dựng PDF xuất | `pdf/redact.py`, `pdf/watermark.py`, `pdf/export.py` |
| OCR | `ocr/` (Windows: `ocr/windows.py`; NixOS: `ocr/tesseract.py`) |
| Kiểm PDF đầu ra | `qc.py` |
| Trạng thái hàng đợi, bảng SQLite | `batch/store.py` |
| Điều phối worker, RAM/đĩa | `batch/coordinator.py` (tiến trình worker: `batch/worker.py`) |
| Khóa duyệt, xử lý cảnh báo, thử lại, xóa | `batch/review.py` |
| Cảnh báo và duyệt workspace | `batch/workspace.py` |
| Bàn giao | `batch/release.py`, `delivery.py` |
| Thêm API | `web/routes/<nhóm>.py` và một dòng trong `ROUTES` (`web/routes/__init__.py`) |
| Giao diện | `ui/js/NN-*.js`, `ui/review.css`, `ui/review.html`, rồi build lại (mục 7) |
| Khác biệt Windows/Linux | `system/`, `ocr/` |
| Phiên bản, `POLICY` | `hmu/__init__.py` (đổi là mọi job chạy lại) |

## 4. Quy tắc cho người bảo trì

- **Hệ điều hành:** `os.name`, `sys.platform` chỉ xuất hiện trong `hmu/system/` và `hmu/ocr/` (test kiểm).
- **Gọi `system.X` qua module:** `from hmu import system` rồi `system.resources(...)`, không `from hmu.system import resources`. Test chỉ cần vá một chỗ.
- **Vá đúng nơi tra tên:** `patch('a.b.ten')` chỉ có tác dụng ở module tra `ten` lúc chạy. Các module trong `hmu/batch/` import tên của nhau (`from hmu.batch.store import ...`), nên một tên có thể phải vá ở nhiều module; tìm bằng `grep -rn "<tên>" hmu`. Không vá qua `hmu/batch/__init__.py`: các module con không import qua file đó.
- **Không vòng import cấp đầu file** giữa các module `hmu` (`tests/test_architecture.py`). Cần vòng thì import trong hàm.
- **Mọi module `hmu` có docstring** một dòng nói file làm việc gì. Không viết README riêng cho từng gói.
- **File vỏ ở gốc:** mỗi module cũ (`engine.py`, `batch.py`, ...) chỉ còn một dòng `raise ImportError('<tên>.py đã chuyển vào gói hmu (<đường dẫn mới>). Xem ARCHITECTURE.md.')`. Updater cũ không xóa file, nên bản cũ nằm trên máy sẽ bị ghi đè bằng vỏ này, nhờ đó script cũ (`import batch, engine`, `python batch.py ...`) báo lỗi rõ thay vì âm thầm chạy luồng xử lý cũ trên hàng đợi mới. Vỏ không re-export gì; không thêm mã vào vỏ. Chuyển thêm một module ở gốc vào `hmu/` thì để lại vỏ và thêm tên vào `STUBS`, `STUB_TARGETS` trong `tests/test_architecture.py`.

| File vỏ | Nay nằm ở |
|---|---|
| `engine.py` | `hmu/detect/`, `hmu/pdf/`, `hmu/jobs/` |
| `batch.py`, `batch_worker.py` | `hmu/batch/`, `hmu/batch/worker.py` |
| `batch_runtime.py` | `hmu/system/` |
| `ocr_helper.py` | `hmu/ocr/` |
| `hmu_recognizers.py`, `deid_rules.py` | `hmu/detect/recognizers.py`, `hmu/detect/page_rules.py` |
| `output_qc.py` | `hmu/qc.py` |
| `delivery.py`, `case_approval.py`, `updater.py` | cùng tên trong `hmu/` |
| `error_pipeline.py` | `hmu/errors.py` |

## 5. Fingerprint: sửa đâu thì mọi job phải chạy lại

Mỗi job ghi băm nội dung của "mã xử lý". Sửa **bất kỳ byte nào** (kể cả chú thích, định dạng bằng `ruff format`) trong các file dưới đây thì mọi job coi như làm bằng mã khác và phải chạy lại:

- `hmu/detect/`, `hmu/pdf/`, `hmu/ocr/`, `hmu/jobs/` (mọi file)
- `hmu/qc.py`
- `hmu/batch/worker.py`
- `hmu/__init__.py` (chứa `VERSION`, `POLICY` và cài đặt text toàn cục của PyMuPDF)

Bộ kiểm (`fingerprint.VERIFIER`) lấy cùng danh sách trừ `batch/worker.py`; quy tắc (`RULES`) là `detect/page_rules.py`. Không nằm trong fingerprint: `web/`, `batch/` (trừ `worker.py`), `delivery.py`, `case_approval.py`, `updater.py`, `system/`, `errors.py`, `ui/`. Sửa các file đó không bắt job chạy lại. Danh sách khai báo ở `hmu/fingerprint.py`; `tests/test_architecture.py` kiểm nó phủ hết mã phát hiện. `hmu/ocr/*.py` nằm trong cả hai danh sách vì chữ OCR đã lưu trong job (`analysis_private/`) và vùng che dựng từ nó phụ thuộc mã và bộ OCR đã đọc ra chúng; vì thế sửa hay thêm file ở đó (như `tesseract.py`) đổi `ocr_settings_fingerprint` trên mọi máy, và job làm dở có trang OCR phải chuẩn bị lại (mục 6). Cần sửa nhận diện thì gom thành một lần sửa, vì mỗi lần là một lần mọi hồ sơ chưa bàn giao phải xử lý lại.

## 6. Hiệu năng

Các tối ưu dưới đây giữ nguyên kết quả che (kiểm bằng `benchmarks/parity.py`, xem `benchmarks/README.md`). Mỗi ý ghi module chứa nó.

**Chuẩn bị (prepare)**
- PDF làm việc được lưu với `garbage=1, deflate=True, use_objstms=1` (`hmu/detect/pipeline.py`, `_write_working_pdf`). Không dùng `garbage=4` vì gộp trùng đối tượng/luồng rất tốn thời gian mỗi trang: đo trên bộ mẫu watermark + vector, chi phí tăng xấp xỉ lũy thừa 1,3 theo số trang (khoảng 17-29 giây cho 6 trang so với khoảng 127 giây cho 30 trang); chỉ đo trên bộ mẫu đó. `garbage=1` chỉ bỏ đối tượng mồ côi. Hệ quả: PDF làm việc không còn được gộp trùng nên nặng khoảng 1,0-1,2 lần file nguồn (trước đây khoảng 0,1-0,27 lần).
- Cache văn bản theo trang: `page_words`, `page_dict`, `page_image_info` (`hmu/pdf/text.py`) để mỗi trang chỉ dựng một TextPage. Cache chỉ đúng khi trang chưa bị sửa; vì vậy **không** dùng trong `watermark.py`, `redact.py`, `export.py` (các nơi đó sửa trang hoặc cần đọc lại sau khi sửa). Trong prepare, cache cũng được đọc ngay sau `_watermark_proof`: chỉ đúng vì bằng chứng đó khôi phục mọi luồng nó làm rỗng (xem chú thích ở `hmu/pdf/text.py` và `hmu/detect/pipeline.py`).
- `span_rects` (`hmu/pdf/text.py`) tính trên tuple số thực, mô phỏng float32 của Rect; gặp ô NaN/inf/quá lớn thì quay về bản Rect nguyên văn.
- `PreviewWriter` (`hmu/pdf/render.py`): luồng nền nén deflate và ghi file PNG xem trước; không đối tượng MuPDF nào đi qua luồng khác (chỉ byte đã lấy ra).
- `clip_text_masks_to_grid` (`hmu/detect/signatures.py`) cắt mặt nạ theo lát byte thay vì từng điểm ảnh.
- Bằng chứng watermark tính một lần mỗi trang, truyền qua `_finish` -> `generate_audit_markdown(watermark_proofs=)` -> `apply_review_to_page(watermark_proof=)`. `_proof_fits` (`hmu/pdf/redact.py`) kiểm các xref vẫn thuộc trang; không khớp thì tính lại. Xuất (export) luôn tính lại.
- Đường quét (scan): `scan_color_ink_proposals` (`hmu/detect/page_rules.py`) dùng số nguyên lớn trên các mặt phẳng màu; ảnh PNG/ô cho OCR do `save_preview` (`hmu/pdf/render.py`, dùng trong `hmu/ocr`) ghi trực tiếp cho pixmap RGB không alpha.

**Xuất (export)** (`hmu/pdf/export.py`)
- Ảnh trang được ghi thành đối tượng Flate riêng, không tính md5 (`insert_image(pixmap=)` tính md5 từng trang rất chậm); không gian màu ảnh xuất là `/DeviceRGB`. Trang giống hệt trang trước thì dùng lại đối tượng ảnh.
- `analyses` do bước đọc review trả về được chuyển cho bước audit (có giới hạn dung lượng `ANALYSIS_KEEP_BYTES`), `validate_review` chỉ chạy một lần mỗi lần xuất, và lưu cuối bằng `garbage=4`. Riêng `export_case` với `approve_all` kiểm hai lần mỗi file (một lần trong `approve_all_pages`, một lần trước khi xuất): thêm một lượt so với xuất đơn.

**Giao diện duyệt / máy chủ**
- `ui/js/10-review.js`: bộ nhớ đệm ảnh trang tải trước, khóa theo `job_id|trang`, tối đa 6 mục, LRU, blob URL được thu hồi khi đổi job. Khóa **không** chứa revision: `/page/N` phục vụ `pages/N.png`, file này chỉ được ghi trong prepare dưới một `job_id` ngẫu nhiên mới, nên lưu review không làm ảnh đổi. Máy chủ vẫn gửi `Cache-Control: no-store`; đệm chỉ nằm trong bộ nhớ tab.
- `save_page` đọc `review.json` một lần, sửa tại chỗ, và `review.json` được ghi dạng nén gọn.

**Hàng đợi / RAM**
- `coordinator.peak_estimate(row, *, ocr_workers)` (`hmu/batch/coordinator.py`) thay mức giữ chỗ cố định cho mỗi worker; các hằng số nằm trong `QueueLimits` (`hmu/batch/store.py`), nguồn số liệu ghi ngay trong chú thích. Kết quả worker có thêm `peak_rss_bytes` (`hmu/batch/worker.py`).
- Máy chủ chạy `fitz.TOOLS.store_shrink(100)` sau mỗi tác vụ mở/xuất (`hmu/web/state.py`). Không đặt được trần cho store của MuPDF trong PyMuPDF 1.26.6 (`store_maxsize` chỉ là hàm giả), nên chỉ thu nhỏ sau tác vụ.

**Kiểm thử hiệu năng**
- `tests/perf/`: test tỉ lệ tốc độ so với bản sao nguyên văn của cài đặt cũ, test tương đương kết quả, test đếm số lần gọi qua `perf.counters.count_calls`. Test tỉ lệ chỉ chập chờn khi máy bận nặng: chạy lại riêng lẻ. `HMU_PERF_TIMING=1` bật các test đo giờ chậm.
- `tests/e2e/`: kịch bản Playwright (xem `tests/e2e/README.md`).

**Fingerprint**: xem mục 5. Sửa `hmu/detect|pdf|ocr|jobs`, `hmu/qc.py`, `hmu/batch/worker.py` đổi fingerprint XỬ LÝ (`processing_fingerprint`): checkpoint cũ không còn khớp nên job đã chuẩn bị phải chạy lại từ PDF gốc. Sửa `hmu/ocr/*.py` còn đổi `ocr_settings_fingerprint` (băm các file `*.py` trực tiếp trong `hmu/ocr/`, không đệ quy, cùng DPI, tên nền tảng và `backend.recognizer_language()`: ngôn ngữ của OCR Windows, hoặc phiên bản Tesseract cùng `vie+eng`). Hệ quả với job làm dở bằng bản cũ (`ensure_job` ở `hmu/jobs/store.py`, `current_verification` ở `hmu/batch/review.py`, `hmu/batch/worker.py`):

1. Job đã chuẩn bị, không có trang OCR: vẫn mở được, nhưng kết quả kiểm đầu ra đã cũ (bộ kiểm đổi, `StaleOutput`), nên phải xuất lại và chạy lại QC trước khi bàn giao.
2. Job có trang OCR chưa phát hành: không mở được (`OCR settings changed; prepare again`), phải chuẩn bị lại từ PDF gốc.
3. Dòng hàng đợi đã chuẩn bị xong nhưng chưa xuất hoặc kiểm xong (có checkpoint): lỗi `Processing version changed`; phải bấm nút thử lại (tạo thế hệ mới), hàng đợi không tự chuẩn bị lại.

Vì vậy hãy làm xong và bàn giao mọi hồ sơ trước khi cập nhật.

## 7. Lệnh thường dùng (chạy từ thư mục gốc)

```powershell
# Kiểm thử Python và giao diện
.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests
node tests/test_ui_batch.js          # từng file tests/test_ui_*.js

# Dựng lại review.html sau khi sửa ui/js hoặc ui/review.css
.venv\Scripts\python.exe ui/build_review.py

# CLI một hồ sơ / một ca (trước kia: engine.py ...)
.venv\Scripts\python.exe -X utf8 -m hmu prepare "benh_an.pdf" --job "HMU_JOBS\CASE_001"
.venv\Scripts\python.exe -X utf8 -m hmu export --job "HMU_JOBS\CASE_001"      # thêm --draft hoặc --approve-all
.venv\Scripts\python.exe -X utf8 -m hmu prepare-case "thu_muc_ca" --job "HMU_JOBS\CA_001"
.venv\Scripts\python.exe -X utf8 -m hmu export-case --job "HMU_JOBS\CA_001"
.venv\Scripts\python.exe -X utf8 -m hmu recover --job "<job_cu>" --source "<pdf_nguon>" --new-job "<job_moi>"

# Hàng đợi (trước kia: batch.py ...)
.venv\Scripts\python.exe -X utf8 -m hmu.batch enqueue --queue HMU_JOBS/batch/queue.sqlite3 --input-dir "E:\HoSo\Dot01"
.venv\Scripts\python.exe -X utf8 -m hmu.batch run --queue HMU_JOBS/batch/queue.sqlite3 --jobs 3
.venv\Scripts\python.exe -X utf8 -m hmu.batch status --queue HMU_JOBS/batch/queue.sqlite3   # còn pause, resume

# Parity: mốc nội dung che trên bộ PDF tổng hợp (không dữ liệu bệnh nhân)
.venv\Scripts\python.exe -X utf8 benchmarks/parity.py snapshot HMU_JOBS/parity/before.json    # trước khi sửa
.venv\Scripts\python.exe -X utf8 benchmarks/parity.py snapshot HMU_JOBS/parity/after.json     # sau khi sửa
.venv\Scripts\python.exe -X utf8 benchmarks/parity.py compare HMU_JOBS/parity/before.json HMU_JOBS/parity/after.json   # in PARITY OK

# Test nào chạy bộ OCR thật (lệnh vá OCR hỏng sau khi chuyển module thì test vẫn xanh nhưng chậm)
.venv\Scripts\python.exe -X utf8 benchmarks/real_ocr_tests.py tests HMU_JOBS/parity/real_ocr.txt
```

Làm một thay đổi chỉ chuyển/tổ chức mã (không đổi nhận diện): chạy bộ test Python, các test giao diện, rồi `parity snapshot` + `compare` với mốc trước đó (phải in `PARITY OK`) và so danh sách `real_ocr_tests.py` trước/sau (phải trống khi `diff`). `HMU_JOBS/parity/` bị `.gitignore`; chỉ dùng dữ liệu tổng hợp, không đặt PDF bệnh án vào repo hay test.

Windows (Python 3.10-3.12) và NixOS x86_64 (Python 3.12, môi trường ở `shell.nix`) được hỗ trợ. macOS không được hỗ trợ. Phần chạy trên NixOS ghi ở `HUONG_DAN_SU_DUNG.md` (mục "Chạy trên NixOS"); bản đồ khảo sát và kế hoạch nằm ở `docs/nixos/`.
