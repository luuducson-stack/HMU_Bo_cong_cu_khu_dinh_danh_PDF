# Thiết kế: Tổ chức lại kiến trúc mã nguồn và thêm bản chạy trên NixOS

Ngày: 2026-12-18 · Nhánh gốc: `dev-2.0` (commit `2d94700`) · Trạng thái: đã qua reviewer đọc thử, chờ người dùng duyệt

## 1. Mục đích

Mã nguồn chạy đúng và có 748 test Python + 11 test UI, nhưng khó bảo trì:

- 13 file Python nằm phẳng ở gốc cùng 25 file test. Hai file quá lớn: `engine.py` (2.481 dòng, ôm đọc PDF, quy tắc hình học, quản lý job, xuất PDF) và `app.py` (một hàm `create_server` ~800 dòng, 60+ nhánh `if path ==`, trạng thái chung qua `nonlocal`).
- Quy tắc nhận diện rải ở ba nơi (`hmu_recognizers.py`, `deid_rules.py`, `engine.py`); vá một lỗi che sót phải tìm ở ba chỗ.
- Code viết nén: `engine.py` có 192 dòng nối bằng `;`, dòng dài tới 353 ký tự; `ui/review.js` 1.900 dòng, ~40 biến toàn cục, dòng dài tới 1.342 ký tự.
- Fingerprint xử lý băm nguyên file `engine.py`, nên sửa cả phần không liên quan nhận diện cũng buộc mọi job chạy lại.

Người dùng muốn **tổ chức lại** (không viết lại) để mã được chia nhỏ, một lập trình viên đã được hướng dẫn nhưng không có AI hỗ trợ vẫn bảo trì được. Đồng thời một số máy dùng **NixOS** không chạy được bản hiện tại; lần sửa này phải thêm bản cho NixOS.

## 2. Mục tiêu, không làm, thất bại nếu

**Mục tiêu**
1. Mã nằm trong một gói `hmu/`, chia theo việc; mỗi file một việc; quy tắc nhận diện ở một chỗ (`hmu/detect/`).
2. Tầng web tách thành bảng route + các hàm xử lý thường, test được không cần dựng server.
3. Mọi rẽ nhánh theo hệ điều hành chỉ nằm trong `hmu/system/` và `hmu/ocr/`.
4. Chạy được đầy đủ (giao diện, Ca đang mở, Hàng đợi, Workspace, Bàn giao, Cập nhật) trên NixOS, chức năng và chất lượng như bản Windows (tiêu chí đo ở mục 11). **Làm sau cùng**: sau khi tổ chức lại xong và sau các cập nhật khác người dùng sẽ yêu cầu; lúc đó lập kế hoạch riêng. Lần tổ chức lại chỉ tạo sẵn chỗ cắm (`system/`, `ocr/`).
5. Có một trang `ARCHITECTURE.md` trả lời "muốn sửa X thì vào đâu".

**Không làm (lần này)**
- Không đổi hành vi nhận diện/che, không đổi chuỗi `POLICY` (`…_v21`), không đổi định dạng `review.json`, schema SQLite, `manifest.json`, `qc.json`.
- Không thêm tính năng, không đổi giao diện người dùng thấy.
- Không FastAPI, không Docker, không Rust (xem mục 4).
- Không chuyển trạng thái tiến trình (`coordinator_status.json`, `progress.json`) vào SQLite. Ghi nhận là việc sau.
- Không đổi biến toàn cục của UI thành module ES.
- Không dựng CI.

**Thất bại nếu (dù test xanh)**
- Trên cùng một file nguồn, bản mới che khác bản cũ (kiểm parity, mục 12) trên Windows.
- Máy đang dùng bấm "Cập nhật" mà cập nhật hỏng hoặc bị quay về bản cũ.
- Bản Windows phải cài thêm thư viện chạy (runtime dependency).

## 3. Ràng buộc

- **Windows 10/11 offline** là môi trường chính. Python 3.10, 3.11, 3.12 đều phải chạy (không dùng cú pháp chỉ có từ 3.11+; giữ các hàm tương thích sẵn có như `is_junction`, `rmtree` trong `batch_runtime.py`).
- **Phụ thuộc chạy chỉ có** `pymupdf==1.26.6`, `pypdf==6.10.0`. Công cụ dev (formatter) không được thành phụ thuộc chạy.
- **Updater cũ trên máy đang dùng** sẽ áp bản mới, nên bản mới phải hợp với hành vi của nó (`updater.py` hiện tại):
  - tải zip nhánh `dev-2.0`, ghi đè file thay đổi, **không xóa** file cũ;
  - **không bao giờ ghi** `MO_CONG_CU.bat`, `HMU_JOBS*`, `.venv`, `.git`;
  - chỉ chạy `pip install` khi `requirements.txt` đổi;
  - kiểm khói bằng `python -c "import app"` với Python đang chạy (có thể là 3.10).
  - Đã kiểm: đường dẫn `hmu/...`, `tests/...`, `shell.nix`, `mo_cong_cu.sh` không bị updater cũ chặn.
- `MO_CONG_CU.bat` (không cập nhật được) gọi `app.py` ở gốc và khởi động lại khi mã thoát là 42. Hai điều này phải giữ.
- Không có dữ liệu bệnh nhân trong repo; test chỉ dùng dữ liệu tổng hợp. Dữ liệu thật trên Desktop chỉ đọc; nếu cần đo thì chép vào scratchpad, chỉ in số đếm, xóa sau.
- Máy phát triển (Windows) không có WSL, Docker, Tesseract. Phần NixOS phải kiểm trên máy NixOS của người dùng (có một máy, đã có `nix-shell`).
- `HMU_JOBS` và workspace **không bao giờ** chuyển giữa Windows và NixOS, cũng không chuyển giữa hai máy. Không cần hỗ trợ đường dẫn di động; hướng dẫn ghi rõ điều này.

## 4. Các hướng đã cân nhắc

Phần lõi chung: gom mã vào gói `hmu/`, chia theo việc, chuyển từng bước, test luôn xanh. Khác nhau ở tầng web:

| | A: HTTP thư viện chuẩn | B: FastAPI cài thẳng | B + Docker |
|---|---|---|---|
| Dùng, quản lý | 5: 2 thư viện, updater và launcher giữ nguyên | 4: +~6 thư viện, mỗi lần cập nhật chạy pip | 3: hai cách cài; trong container không mở được hộp chọn/mở thư mục, phải ánh xạ đường dẫn |
| Phát triển | 4: route là hàm thường, test không cần server; tự kiểm dữ liệu vào, không có `/docs` | 5: tự kiểm dữ liệu vào, `/docs`, tài liệu nhiều | 5 |
| Bản NixOS | 5: khớp 2 thư viện giữa hai hệ | 4: khớp ~8 thư viện | 3: như ô "dùng, quản lý"; máy offline phải chép image |
| Tổng | **14** | 13 | 11 |

Rust bị loại: người dùng chọn tổ chức lại, không viết lại; và thời gian chậm nằm ở MuPDF (C) và OCR, không ở Python (benchmark: 10 trang chữ, phần Python ~0,1s; file thật 71 trang 128–170s trong đó OCR 22–50s).

**Người dùng đã chọn A.** Thiết kế A viết route thành hàm thuần (nhận dữ liệu, trả kết quả, không dính HTTP) để sau này nếu cần có thể thay vỏ bằng FastAPI mà không viết lại route.

## 5. Kiến trúc đích

```
app.py                      Lối vào duy nhất ở gốc (~5 dòng): gọi hmu.web.server.main()
engine.py, batch.py, …      File vỏ 1 dòng báo "đã chuyển vào hmu" (mục 16.1); không nằm trong danh sách import kiểm của CAI_DAT_WINDOWS.bat và updater
hmu/
  __init__.py               VERSION, POLICY
  errors.py                 ← error_pipeline.py
  updater.py                ← updater.py
  system/                   Mọi thứ riêng của hệ điều hành (không đặt tên `platform` để khỏi nhầm module chuẩn `platform` của Python)
    __init__.py             Chọn windows/linux; API chung (mục 7)
    windows.py              ← batch_runtime.py (ctypes, Job Object) + phần Windows của hộp chọn thư mục, Desktop, Explorer, giới hạn 260 ký tự
    linux.py                Mới
  ocr/
    __init__.py             ocr_pdf_pages, ocr_pdf_regions, ocr_settings_fingerprint: render ô ảnh, ghép toạ độ (dùng chung), gọi backend theo OS
    windows.py              ← phần PowerShell/WinRT của ocr_helper.py
    tesseract.py            Mới (Linux)
  detect/                   Mọi quy tắc nhận diện
    recognizers.py          ← hmu_recognizers.py (nhận diện trên chữ)
    page_rules.py           ← deid_rules.py (tiêu chí /deid theo trang)
    names.py                ← engine: hình học tên, địa chỉ, BHYT
    signatures.py           ← engine: chữ ký, cột ký, mực chữ ký, ảnh trong ô ký
    graphics.py             ← engine: mã vạch, QR vector, ô ngày sinh/BHYT/tuổi kẻ ô, watermark xoay
    proposals.py            ← engine: gộp/bao proposal, seed bổ sung
    pipeline.py             ← engine: prepare, prepare_case, recover_job (điều phối các bước nhận diện; recover_job lên đây để gỡ vòng jobs → detect)
  pdf/
    text.py                 ← engine: char_map, span_rects, combine_page_maps
    render.py               ← engine: render trang/ảnh xem trước
    watermark.py            ← engine: phát hiện và gỡ watermark
    redact.py               ← engine: apply_review_to_page, gỡ ảnh được chọn
    export.py               ← engine: export, export_case, ghi cặp PDF/QC, công bố thế hệ
  jobs/
    store.py                ← engine: ensure_job, recover_job, save_json, sha, validate_review, validate_redaction_regions, approve_all_pages, deselect_clinical_overlaps, apply_qc_feedback
    audit.py                ← engine: generate_audit_markdown, build_review_markdown
  qc.py                     ← output_qc.py
  batch/
    store.py                ← batch.py: schema, enqueue, get/list/claim, trạng thái, pause/resume/recover, discover_sources
    coordinator.py          ← batch.py: run_queue, nhận worker, can_admit, queue_lock, start_background, run_if_idle
    worker.py               ← batch_worker.py
    review.py               ← batch.py: review_lock, verification, resolve_finding, reprocess/cancel/retry/delete
    release.py              ← batch.py: release_job, release_folder
    workspace.py            ← batch.py: workspace_issues, approve_workspace, issue_crop_png
    __main__.py             ← batch.py main(): `python -m hmu.batch enqueue|run|status`
  delivery.py               ← delivery.py (bỏ phần riêng OS sang system/)
  case_approval.py          ← case_approval.py
  web/
    server.py               LocalServer, Handler (kiểm Host/token, đọc body, tra bảng route, ánh xạ lỗi), main()
    state.py                AppState: trạng thái phiên + các hàm hiện là closure trong create_server
    routes/
      __init__.py           ROUTES: bảng (method, path) → hàm, kèm cờ "chạy trong khóa hay không"
      review.py             /state /progress /page/* /audit /download /upload /open_path /select_file /save /save_page /approve_all /export /export_folder /session/save
      batch.py              /batch/*
      workspace.py          /workspace/* /pick_folder
      case.py               /case/*
      update.py             /update/*
      errors.py             /errors/report
ui/
  review.html, review.css   Giữ
  js/NN-ten.js              ← tách review.js (mục 10)
  build_review.py           Nối thành review.html như hiện nay
tests/                      ← các test_*.py, test_ui_*.js; để phẳng (nhiều file test chạm nhiều gói), chạy `python -m unittest discover -s tests` từ gốc
benchmarks/                 Giữ (đổi import)
shell.nix, mo_cong_cu.sh    Mới (NixOS)
ARCHITECTURE.md             Mới
```

Tên file trong gói là gợi ý; **ranh giới theo việc là bắt buộc**. Hàm riêng tư đi cùng hàm dùng nó.

**Hướng phụ thuộc.** Tầng trên được import tầng dưới, không ngược lại, không vòng. Thứ tự lấy theo import thật hiện nay (`case_approval` gọi `batch`; `batch` gọi `delivery`; `delivery` gọi `engine.export`; `ensure_job` gọi OCR):

```
web, updater
case_approval
batch
delivery
qc
detect        (prepare, page_rules, quy tắc hình học)
pdf
jobs
ocr
detect/recognizers.py (chỉ xử lý chữ, không import gì trong hmu) · system · errors
```

Hàm nào làm phát sinh vòng thì chuyển lên tầng cao hơn trong hai tầng (ví dụ `apply_qc_feedback`, `deselect_clinical_overlaps` nếu chúng dùng hàm của `detect` thì về `detect/proposals.py`, không nằm ở `jobs`). Vòng hiện có `batch ↔ batch_worker` phải gỡ: worker chỉ gọi `batch.store`, coordinator khởi worker bằng `python -m hmu.batch.worker` thay vì import.

## 6. Tầng web (hướng A)

- `AppState` giữ đúng các biến hiện là closure: `root`, `active`, `case_root`, `active_queue_id`, `token`, `lock` (RLock), `progress`, `session_meta`, `validated_jobs`, `batch_db`, `session_path`, `repo_dir`; và các hàm `save_session`, `read_review`, `state`, `check_identity`, `set_progress`, `run_task`, `find_reusable_open_path`, `batch_status`. Không đổi logic.
- Mỗi route là hàm `xu_ly(app, req) -> resp`. `req` có method, path, query, body thô, JSON đã parse khi cần, và các header đang dùng (`X-Original-Filename`, `X-Study-ID`, `X-HMU-Async`). `resp` là dict (→ 200 JSON) hoặc (mã, dữ liệu, kiểu nội dung). Hình dạng cụ thể do người làm chọn.
- `ROUTES` trong `hmu/web/routes/__init__.py` là danh sách duy nhất mọi endpoint. Đọc một file là thấy hết API.
- Một hàm nhỏ dùng chung để lấy và kiểm trường trong JSON vào (kiểu, bắt buộc), thay cho các `req.get(...)` rải rác. Chỉ dùng khi chuyển route; không thêm kiểm tra mới làm đổi phản hồi.
- **Phải giữ nguyên từng chi tiết** (test_app 62 test qua HTTP là lưới bảo vệ, chỉ đổi import):
  - kiểm `Host` ở mọi request; POST cần `X-HMU-Token`; đọc bỏ body ≤64 KiB của request bị từ chối; giới hạn 200 MiB;
  - header `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`;
  - các GET chạy **ngoài khóa**: `/`, `/favicon.ico`, `/ui/review.js`, `/ui/review.css`, `/batch/workspace_issues`, `/batch/issue_crop`; còn lại chạy trong khóa;
  - nhả khóa quanh hộp chọn thư mục (`/pick_folder`) và quanh tác vụ đồng bộ của `run_task`; tác vụ bất đồng bộ trả 202 khi có `X-HMU-Async: 1`;
  - chặn `/upload`, `/open_path`, `/export`, `/export_folder` khi coordinator đang chạy; chặn `/batch/open_job` khi đang có tác vụ;
  - `Conflict` → 409 với `code: CONFLICT`; lỗi khác → 400; ghi lỗi qua `record_error_event` với đúng stage (`WORKSPACE_INIT`, `OPEN_PATH`, `UPLOAD`, `HTTP_API`, `CONFLICT`) và `source_file` như hiện nay;
  - `repo_dir` mặc định là **thư mục gốc dự án** (không phải `hmu/web/`); `review.html` đọc từ gốc; `/ui/*` đọc từ `ui/`;
  - mã thoát 42 để launcher khởi động lại sau cập nhật.

## 7. Ranh giới hệ điều hành: `hmu/system/`

API chung (mọi nơi khác chỉ gọi qua đây):

| Hàm | Windows (giữ nguyên code hiện có) | Linux (mới, chỉ thư viện chuẩn) |
|---|---|---|
| `process_alive(pid)` | OpenProcess + WaitForSingleObject | `os.kill(pid, 0)`; tiến trình zombie (`/proc/<pid>/stat` trạng thái `Z`) tính là đã chết |
| `ManagedProcess(command, log_path)` | Job Object, KILL_ON_JOB_CLOSE, giao thức `START` qua stdin | `Popen(start_new_session=True)`, con nhận SIGKILL khi cha chết (`prctl(PR_SET_PDEATHSIG)` qua ctypes libc), giữ giao thức `START`; `close()` giết cả nhóm bằng `os.killpg` |
| `resources(dir)` | GlobalMemoryStatusEx, GetSystemPowerStatus | `/proc/meminfo` (MemTotal, MemAvailable); nguồn: cắm điện (`/sys/class/power_supply/*` loại `Mains` online) hoặc không có pin → `power_ok=True` |
| `tree_rss(root_pid)` | Toolhelp32 + GetProcessMemoryInfo | quét `/proc/[0-9]*/stat` lấy cha–con (tách theo dấu `)` cuối), RSS từ `/proc/<pid>/statm` × kích thước trang |
| `keep_awake()` | SetThreadExecutionState | có `systemd-inhibit` thì chạy `systemd-inhibit --what=sleep:idle … sleep infinity` và giết khi thoát; không có thì bỏ qua |
| `pick_folder(start)` | tkinter → PowerShell FolderBrowserDialog | tkinter → zenity → kdialog (code hiện có) |
| `open_folder(path)` | `explorer` | `xdg-open` (code hiện có) |
| `desktop_path()` | `HMU_DESKTOP_PATH` → SHGetKnownFolderPath → OneDrive → USERPROFILE | `HMU_DESKTOP_PATH` → `xdg-user-dir DESKTOP` → `~/Desktop` |
| `check_export_path_length(...)` | giới hạn 259/247 ký tự | không làm gì |
| khóa file hàng đợi | `msvcrt.locking` | `fcntl.flock` (đã có) |
| console UTF-8 | `_configure_windows_console` | không làm gì |

Không dùng `psutil`: thêm một phụ thuộc cho vài chục dòng đọc `/proc` là không đáng, và nó không thay được Job Object trên Windows.

## 8. OCR: `hmu/ocr/`

- Giữ nguyên chữ ký hàm `ocr_pdf_pages`, `ocr_pdf_regions`, `ocr_settings_fingerprint` và dạng kết quả. Phần render ô ảnh PNG (giới hạn cạnh, chồng mép), xoay trang, ghép từ về toạ độ PDF, gộp từ trùng là **dùng chung**, chuyển nguyên trạng vào `ocr/__init__.py`.
- Backend nhận danh sách ảnh và trả, cho mỗi ảnh, danh sách từ `{t, x, y, w, h}` theo pixel (đúng dạng JSON PowerShell đang trả), báo tiến độ từng ảnh, tôn trọng `timeout` và số worker như hiện nay.
- **Windows**: script PowerShell/WinRT hiện tại, không đổi.
- **Linux**: gọi lệnh `tesseract` (không thêm gói Python), ngôn ngữ `vie+eng`, đầu ra TSV; lấy dòng `level == 5`, `conf >= 0`, chữ khác rỗng. Gọi từng ảnh hay một danh sách ảnh do người làm chọn.
- `ocr_settings_fingerprint` trên Linux băm: mã nguồn `ocr/`, dpi, `platform.platform()`, phiên bản `tesseract --version`, danh sách ngôn ngữ dùng.
- Thiếu `tesseract` hoặc thiếu dữ liệu `vie` → lỗi tiếng Việt rõ ràng qua `errors.py`, không âm thầm bỏ OCR (QC đọc lại **mọi trang** bản xuất bằng OCR; thiếu OCR thì không file nào qua QC).
- Lưu ý cho người làm: Windows OCR hiện chạy bộ nhận dạng tiếng Anh trên chữ Việt; các regex đã có dạng chịu lỗi (bỏ dấu, `tudi`, `gibi tinh`). Tesseract `vie` trả chữ có dấu; regex gập dấu nên phần lớn vẫn khớp, nhưng kết quả che trang scan và cảnh báo QC trên NixOS **sẽ khác** Windows. Mức chấp nhận: xem mục 11.

## 9. Fingerprint

- `processing_fingerprint`: `source_sha256`, `POLICY`, và băm từng file `.py` (khóa là đường dẫn tương đối dạng posix, sắp xếp) trong `hmu/detect/`, `hmu/pdf/`, `hmu/ocr/`, `hmu/jobs/`, `hmu/qc.py`, `hmu/batch/worker.py`, và `hmu/__init__.py` (chứa thiết lập `fitz.TOOLS.set_small_glyph_heights` mà mọi hình học chữ phụ thuộc).
- `verifier_fingerprint`: như trên trừ `batch/worker.py`, cộng `ocr_settings_fingerprint()`.
- Băm "quy tắc" cho cache giá trị theo folder (`batch_worker.py:59`) đổi sang `hmu/detect/page_rules.py`.
- Kiểm "mã đổi trong lúc chạy job" (`batch_worker.py:167`) dùng cùng danh sách.
- Hệ quả (chấp nhận, ghi vào hướng dẫn và ghi chú phát hành): bản mới đổi fingerprint một lần.
  - Job đang dở trong hàng đợi báo "Processing version changed"; QC cũ của mọi job hết hiệu lực.
  - `ocr_settings_fingerprint` băm nội dung file mã OCR, và `ensure_job` (`engine.py:1515`) từ chối mở mọi job có trang đã OCR khi fingerprint này đổi ("OCR settings changed; prepare again"). Nghĩa là job chưa bàn giao có trang scan/ảnh **không mở được nữa**, chỉ còn cách xóa và thêm lại từ PDF gốc.
  - Vì vậy: bàn giao xong mọi đợt đang làm trên máy trước khi bấm Cập nhật. Không cố giữ fingerprint OCR cũ (đổi cách băm để né lần này là thêm rủi ro bỏ sót thay đổi OCR thật về sau).
- Sau lần này, sửa `web/`, `batch/` (trừ worker), `delivery`, `ui/` không còn làm job chạy lại.

## 10. Giao diện

- Tách `ui/review.js` thành các **script thường** (không phải module ES) trong `ui/js/`, đặt tên có số thứ tự để sắp xếp theo tên là đúng thứ tự nạp, chia theo màn hình:
  `00-core` (biến toàn cục, `$`, request, thông báo, lỗi) · `10-review` (canvas, danh sách vùng, lưu, chuyển trang/file) · `20-queue` · `30-workspace` · `40-case` · `50-root-scan` · `60-shortcuts` · `70-update` · `90-boot` (đoạn từ `fetch('/state')` trở đi).
- `ui/build_review.py` nối các file theo thứ tự tên thành `review.html` như hiện nay. Test UI đọc cùng các file theo cùng thứ tự (một hàm đọc nhỏ dùng chung), vẫn cắt trước `fetch('/state')`.
- Chỉ di chuyển; không đổi logic, không đổi biến toàn cục, không định dạng lại. Cắt theo dải dòng liền nhau, giữ thứ tự, để nối các file lại ra **đúng từng byte** `review.js` cũ (kiểm được, và `review.html` sinh lại không đổi).

## 11. Bản NixOS

- `shell.nix` ghim một commit nixpkgs (tarball + sha256), cung cấp: Python 3.12 với `pymupdf`, `pypdf` đúng phiên bản trong `requirements.txt` (nếu nixpkgs khác phiên bản thì override nguồn), `tkinter`; `tesseract` có `eng` và `vie`; `zenity`. Đặt biến `HMU_NIX=1`. Dùng `shell.nix` (không cần bật flakes).
- `mo_cong_cu.sh`: vào thư mục của script, chạy `nix-shell --run "python -X utf8 app.py …"`; mã thoát 42 → chạy lại với `--no-browser` (mỗi lần chạy lại đánh giá lại `shell.nix`, nên phụ thuộc mới có hiệu lực sau cập nhật); mã khác 0 → in đường dẫn `HMU_JOBS/error_report.json`.
- Cài: chép thư mục công cụ (hoặc `git clone`) vào thư mục người dùng ghi được, chạy `bash mo_cong_cu.sh`. Tài liệu luôn ghi `bash mo_cong_cu.sh` (không cần cờ thực thi), vì `_write_atomic` của updater không giữ cờ thực thi khi ghi đè file. Lần đầu cần mạng để tải nixpkgs và gói. Chỉ hỗ trợ x86_64.
- Updater: khi `HMU_NIX=1` thì không chạy pip (phụ thuộc do `shell.nix` lo). Thêm một test nhỏ: phiên bản `pymupdf`/`pypdf` trong `requirements.txt` phải xuất hiện trong `shell.nix`, để hai nơi không lệch.
- **Tiêu chí đạt** (người dùng: "chạy được trên NixOS, chức năng và chất lượng giống bản Windows"):
  - Chức năng: chạy hết 5 bước workspace, Ca đang mở, Xuất thư mục, Cập nhật, chọn/mở thư mục, giữ máy thức khi đang chạy; test xanh trên NixOS.
  - Chất lượng: chạy cùng một bộ file trên máy Windows và máy NixOS, so bằng `benchmarks/compare_outputs.py`. Bản NixOS **không được để lộ** tên, SĐT, BHYT, ngày sinh, địa chỉ nào mà bản Windows đã che. Trang chữ (không OCR) phải che giống hệt. Trang scan được phép khác ở chỗ NixOS che **nhiều hơn**. Cảnh báo QC nhiều hơn thì chấp nhận được.
  - Kết quả giống hệt từng điểm ảnh trên trang scan là không thể vì hai hệ dùng hai bộ OCR khác nhau; tiêu chí trên là cách đo "chất lượng giống".
  - Nếu Tesseract không đạt trên một loại trang, báo người dùng quyết định, không tự nới tiêu chí.
  - Tốc độ: ghi lại số đo so với Windows; chậm hơn quá 3 lần thì báo người dùng.
  - Người kiểm: người dùng chạy script kiểm (do người làm viết sẵn) trên máy NixOS, gửi lại kết quả chỉ gồm số đếm. Dữ liệu dùng để so do người dùng chọn trên máy đó.
- Test chạy được trên NixOS: `nix-shell --run "python -X utf8 -m unittest discover -s tests"`. Test chỉ dành cho Windows giữ `skipUnless(os.name == 'nt')`; test cho `system/linux.py` dùng `skipUnless(sys.platform.startswith('linux'))`. Bộ đọc TSV của tesseract test bằng TSV mẫu, chạy được ở mọi nơi.

## 12. Lộ trình

Làm trên nhánh riêng (ví dụ `refactor/hmu-package`), mỗi bước một commit, hợp vào `dev-2.0` **một lần** khi xong giai đoạn 6 (máy đang dùng tự cập nhật từ `dev-2.0`, không được nhận bản dở). Người dùng chọn lúc hợp, sau khi các máy đã bàn giao xong (mục 9). Bản NixOS (giai đoạn 7) có kế hoạch và lần hợp riêng, làm sau cùng.

**Ngừng vá nhận diện trong giai đoạn 1–3.** Không sửa `engine.py`, `deid_rules.py`, `hmu_recognizers.py`, `ocr_helper.py`, `output_qc.py`, `batch_worker.py` trên `dev-2.0` cho tới khi xong giai đoạn 3. Từ giai đoạn 4 trở đi, bản vá làm thẳng trên nhánh tổ chức lại (file đã ở chỗ mới); nếu buộc phải vá gấp trên `dev-2.0` thì chuyển bản vá sang nhánh mới và đo lại mốc parity.

Mỗi bước phải: test Python đủ số (hiện 748, 1 bỏ qua) và 11 test UI xanh; parity giống mốc; ở bước chuyển file, diff của test **chỉ** được đổi dòng import và chuỗi đích `patch(...)` (176 chỗ patch hiện trỏ tới `engine.*`, `output_qc.*`, `batch.*`, `app.*`…), không đổi assert.

| Giai đoạn | Việc | Xong khi |
|---|---|---|
| 0. Mốc | Ghi số test; tạo ảnh chụp parity (dưới) trên Windows | Có file mốc parity ngoài repo |
| 1. Định dạng | `ruff format` (line 120) toàn bộ Python; thêm `.git-blame-ignore-revs` | Một commit chỉ định dạng; test + parity giống |
| 2. Chuyển file | Tạo `hmu/` và chuyển theo bảng mục 5, từ đáy lên: errors, system (chỉ Windows), ocr, detect (recognizers, page_rules), engine → jobs/pdf/detect, qc, batch, delivery, case_approval, updater; test sang `tests/`; sửa import ở mã, test, benchmarks | Gốc chỉ còn `app.py` và các file vỏ báo lỗi (mục 16.1); hướng phụ thuộc đúng mục 5 |
| 3. Web | `create_server` → `hmu/web/` (mục 6); `app.py` còn lối vào | test_app xanh không đổi assert |
| 4. Tách hàm dài | `prepare` (~420 dòng) thành các bước có tên trong `detect/pipeline.py`; nếu cắt sạch được thì cả `release_folder`, `run_queue` | Parity giống sau từng lần tách; khối nào không cắt sạch thì để nguyên |
| 5. UI | Tách `review.js` (mục 10) | 11 test UI xanh; `review.html` sinh lại khớp |
| 6. Tài liệu, người gọi | `ARCHITECTURE.md`; README, HUONG_DAN (lệnh CLI mới, mục cấu trúc mã, ghi chú "bàn giao xong trước khi cập nhật"); `CAI_DAT_WINDOWS.bat` (danh sách import kiểm); `DEFAULT_CORE_MODULES` của updater; script và `SKILL.md` của skill `/deid` | Lệnh trong tài liệu chạy đúng. **Hợp vào `dev-2.0`.** |
| — | _Các cập nhật khác người dùng yêu cầu (ngoài thiết kế này)_ | |
| 7. NixOS (sau cùng, kế hoạch riêng) | `system/linux.py`, `ocr/tesseract.py`, `shell.nix`, `mo_cong_cu.sh`, updater bỏ pip dưới Nix, Desktop theo XDG, mục NixOS trong hướng dẫn, script kiểm cho người dùng chạy | Đạt tiêu chí mục 11 trên máy NixOS của người dùng |

**Parity (bước 0, dùng lại mỗi bước):** dùng lại bộ sinh PDF tổng hợp của `benchmarks/benchmark_workflow.py` (native10, scan50, mixed10, vector20, case50, watermark10, largephoto2). Với mỗi file, chạy prepare + export và ghi: danh sách proposal (`kind`, `rule`, rect làm tròn 0,01pt, `selected`) và SHA-256 ảnh raster từng trang của PDF xuất (render cố định dpi). Bỏ các trường đổi mỗi lần (job_id, thời gian, fingerprint). So sánh phải giống hệt. Không thêm hạ tầng mới ngoài một script nhỏ.

**Tốc độ:** sau giai đoạn 2, 3, 4 chạy lại benchmark; chậm hơn quá ±10% so với mốc thì phải tìm nguyên nhân.

## 13. Tài liệu cho người bảo trì

- `ARCHITECTURE.md`, một trang: cây thư mục, hướng phụ thuộc, bảng "muốn sửa X → file nào" (thêm nhãn che chữ → `detect/recognizers.py` hoặc `detect/page_rules.py`; che sót chữ ký → `detect/signatures.py`; mã vạch/QR → `detect/graphics.py`; thêm API → `web/routes/*` và `ROUTES`; trạng thái hàng đợi → `batch/store.py`; OCR → `ocr/`; khác biệt Windows/Linux → `system/`), quy tắc fingerprint ("sửa detect/pdf/ocr/jobs/qc/worker ⇒ mọi job phải chạy lại"), cách chạy test và parity trên Windows và NixOS.
- Đầu mỗi file một dòng docstring nói file làm việc gì.
- Không viết README riêng cho từng gói.

## 14. Những nơi phải sửa theo

- Toàn bộ test (import, đích `patch`), `benchmarks/*.py` (6 file import trực tiếp module cũ).
- Skill `/deid` ngoài repo (`C:\Users\Admin\.claude\skills\deid\scripts`, 9 file; dùng `batch.list_jobs`, `review_lock`, `release_folder`, `run_if_idle`, `resume_queue`, `resolve_finding`, `reprocess_job`, `get_job`, `current_verification`, `can_admit`, `review_issues`, `engine.ensure_job`, `approve_all_pages`, `save_json`, `ocr_helper.ocr_pdf_pages`, `batch_worker.processing_fingerprint`) và `SKILL.md`.
- `CAI_DAT_WINDOWS.bat` (dòng import kiểm), README, HUONG_DAN (lệnh `engine.py …`, `batch.py …` → `python -m hmu …` (prepare/export/prepare-case/export-case/recover), `python -m hmu.batch …`).
- `MO_CONG_CU.bat` không đổi (và không đổi được qua updater).

## 15. Câu trả lời của người dùng (2026-12-18)

1. **NixOS đạt khi** chạy được trên NixOS, chức năng và chất lượng giống bản Windows. Cách đo: mục 11.
2. **Vá nhận diện trong lúc tổ chức lại:** theo đề xuất, ngừng vá trong giai đoạn 1–3 (mục 12).
3. **Máy NixOS:** có một máy, đã có `nix-shell` để khởi động chương trình. Người dùng tự chạy kiểm trên máy đó.
4. **Không chuyển** `HMU_JOBS`/workspace giữa Windows và NixOS, cũng không giữa hai thiết bị.
5. **NixOS làm sau cùng**, sau khi tổ chức lại kiến trúc và sau các cập nhật khác.

## 16. Quyết định của Claude (người dùng soát lại)

1. Tên gói `hmu/`; gốc giữ `app.py` (lối vào). Mỗi module cũ ở gốc (`engine.py`, `batch.py`, `batch_worker.py`, `batch_runtime.py`, `ocr_helper.py`, `output_qc.py`, `deid_rules.py`, `hmu_recognizers.py`, `delivery.py`, `case_approval.py`, `error_pipeline.py`, `updater.py`) được thay bằng một file vỏ 1 dòng **báo lỗi rõ ràng** khi bị import hoặc chạy, ví dụ `raise ImportError("engine.py đã chuyển vào gói hmu (xem ARCHITECTURE.md)")`. Lý do: updater cũ không xóa file, nên nếu bỏ hẳn thì bản cũ của các file này vẫn nằm trên máy đang dùng. Script của skill `/deid` (`sys.path.insert(0,'.')`, `import batch, engine`) và lệnh `python batch.py …` trong hướng dẫn khi đó sẽ **âm thầm chạy luồng xử lý cũ trên hàng đợi mới** (ví dụ ghi fingerprint kiểu cũ vào `prepare_checkpoint.json`). File vỏ được updater cũ ghi đè lên bản cũ nên chặn được việc này. Vỏ không re-export gì (không phải lớp tương thích phải bảo trì). Skill `/deid` và cài đặt `-dev` trên Desktop phải được cập nhật cùng lúc.
2. Formatter `ruff format`, chỉ là công cụ dev, một commit riêng.
3. Linux dùng thư viện chuẩn (`/proc`, tín hiệu), không `psutil`.
4. OCR Linux: lệnh `tesseract`, ngôn ngữ `vie+eng`.
5. NixOS dùng `shell.nix` ghim nixpkgs và `mo_cong_cu.sh`; không flakes, không Docker.
6. UI tách thành script thường có số thứ tự, không module ES (giữ cách 11 test UI đang nạp mã).
7. Làm trên nhánh riêng, hợp vào `dev-2.0` một lần sau giai đoạn 6; NixOS hợp riêng về sau.
8. Không đổi `POLICY`, schema, định dạng file.
9. Thứ tự: định dạng → chuyển file → web → tách hàm dài → UI → tài liệu → (cập nhật khác) → NixOS. Giai đoạn 4 và 5 có thể dừng giữa chừng mà không ảnh hưởng phần trước.
10. "Chất lượng giống Windows" được đo bằng: trang chữ che giống hệt; trang scan không lộ thêm gì so với Windows (được che nhiều hơn). Giống hệt từng điểm ảnh trên trang scan là không thể vì khác bộ OCR.
11. Tốc độ NixOS không có ngưỡng chặn; chậm hơn 3 lần thì báo người dùng.
12. Khi lập kế hoạch (2026-12-18) chốt thêm: gói `hmu/system/` (không phải `platform/`) và `hmu/batch/` (không phải `queue/`, cùng lý do: trùng tên module chuẩn; `hmu/batch/__init__.py` re-export tên của `batch.py` cũ để các lời gọi `batch.X` giữ nguyên); `detect/pipeline.py` (không phải `prepare.py`) và `recover_job` ở đó; CLI `python -m hmu`; test để phẳng trong `tests/`; quy tắc phụ thuộc kiểm ở mức module (không vòng import cấp đầu file); giới hạn đường dẫn Windows lấy từ `system.MAX_PATH`.

## 17. Để lại cho người làm

- Tên file cụ thể trong mỗi gói và nơi đặt hàm riêng tư.
- Hình dạng `req`/`resp` của route và hàm kiểm trường JSON.
- Dạng script parity (mở rộng benchmark có sẵn hay file mới nhỏ).
- Commit nixpkgs cụ thể và cách override phiên bản PyMuPDF.
- Gọi tesseract theo từng ảnh hay theo danh sách.
- Có thêm một test nhỏ kiểm hướng import (mục 5) hay không.
- Thứ tự chi tiết trong giai đoạn 2 nếu phụ thuộc đòi khác.
