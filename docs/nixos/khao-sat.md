# Khảo sát: dùng lại bản Windows (dev-2.0) để làm bản NixOS

Ngày khảo sát: 22/12/2026. Bản được khảo sát: `dev-2.0` tại commit `9a29cae`. Nhánh làm bản NixOS: `nixos/port`, tách từ commit đó.

Mục tiêu: một bản HMU chạy trên NixOS, đủ chức năng và đạt chất lượng như bản Windows. Tiêu chí đo nằm ở mục 11 của spec
`docs/superpowers/specs/2026-12-18-to-chuc-lai-kien-truc-va-nixos-design.md`, bạn đã duyệt spec này trước đây.

## 1. Kết luận nhanh

| Chỉ số | Số liệu |
|---|---|
| Dòng mã Python trong `hmu/` | 14.153 |
| Dòng chỉ dành cho Windows (`hmu/system/windows.py`, `hmu/ocr/windows.py`) | 444, khoảng 3% |
| Dòng có nhánh Windows lẫn trong file dùng chung (`hmu/system/__init__.py`) | khoảng 90 |
| Giao diện (`ui/`, 2.311 dòng) | dùng lại toàn bộ; vài chuỗi chữ cần đổi theo hệ điều hành |
| Phụ thuộc chạy | chỉ `pymupdf==1.26.6`, `pypdf==6.10.0`, cả hai đều có bản Linux |

Khoảng 95% mã dùng lại được nguyên trạng: toàn bộ phần nhận diện, che, QC, xuất, hàng đợi, web và giao diện. Kiến trúc đã gom phần
phụ thuộc hệ điều hành vào `hmu/system/` và `hmu/ocr/`. `tests/test_architecture.py` có test chặn việc kiểm `os.name` hay `sys.platform`
ở chỗ khác, nên phần phải viết mới tập trung ở đúng hai chỗ này, cộng thêm phần cài đặt và khởi động.

**Phần khó nhất là OCR, không phải code.** NixOS không có Windows OCR nên phải dùng Tesseract. Các quy tắc nhận diện trang scan đang
được tinh chỉnh theo kết quả của Windows OCR, ví dụ `SCAN_MIN_TEXT = 150` trong `hmu/detect/page_rules.py` và các mẫu chữ chịu lỗi như
`tudi`, `gibi tinh`. Vì vậy chất lượng trang scan trên NixOS phải được đo, không được giả định là bằng Windows.

## 2. Cách phân loại

| Ký hiệu | Nghĩa |
|---|---|
| **A** | Dùng lại nguyên, không sửa |
| **B** | Dùng lại, cần sửa nhỏ; ghi rõ sửa gì |
| **C** | Viết mới cho NixOS |
| **D** | Chỉ dành cho Windows; giữ trong repo, NixOS không dùng tới |

## 3. Thư mục gốc

| File / thư mục | Loại | Ghi chú |
|---|---|---|
| `app.py` | A | Lối vào chung: `python -X utf8 app.py --root … --port …` chạy được trên cả hai hệ. |
| 12 file vỏ cũ (`batch.py`, `batch_runtime.py`, `batch_worker.py`, `case_approval.py`, `deid_rules.py`, `delivery.py`, `engine.py`, `error_pipeline.py`, `hmu_recognizers.py`, `ocr_helper.py`, `output_qc.py`, `updater.py`) | A | Chỉ `raise ImportError` để báo đã chuyển vào `hmu/`. Giữ lại cho updater cũ trên máy Windows, NixOS không gọi tới. |
| `MO_CONG_CU.bat` | D | Thay bằng `mo_cong_cu.sh`. Không được sửa file này, vì updater cũ không ghi đè nó. |
| `CAI_DAT_WINDOWS.bat` | D | Trên NixOS, `shell.nix` lo phần cài đặt. |
| `requirements.txt` | A | Phiên bản phải trùng với `shell.nix`; sẽ có test kiểm hai nơi không lệch nhau. |
| `requirements-dev.txt`, `ruff.toml`, `.git-blame-ignore-revs` | A | Công cụ phát triển. |
| `.gitattributes` | B | Thêm `*.sh text eol=lf` và `*.nix text eol=lf`. Nếu file `.sh` bị Windows đổi xuống dòng thành CRLF thì bash chạy lỗi. Đây là rủi ro thật vì người phát triển làm trên Windows. |
| `.gitignore` | A | |
| `review.html` | B | File sinh ra từ `ui/`; sinh lại sau khi đổi chuỗi chữ ở `ui/`. |
| `README.md` | B | Mục "Linux / NixOS / macOS" hiện hướng dẫn venv và pip, không đúng với NixOS. Thay bằng `bash mo_cong_cu.sh`. |
| `HUONG_DAN_SU_DUNG.md` | B | Thêm mục NixOS: cài, chạy, cập nhật, khác biệt về OCR. |
| `ARCHITECTURE.md` | B | Dòng 194 ghi "Hiện chỉ Windows được hỗ trợ đầy đủ"; cập nhật bảng `system/` và `ocr/`. |
| `shell.nix` | C | Ghim một commit nixpkgs; cung cấp Python 3.12, `pymupdf` 1.26.6, `pypdf` 6.10.0, `tkinter`, `tesseract` có `vie` và `eng`, `zenity`; đặt biến `HMU_NIX=1`. |
| `mo_cong_cu.sh` | C | Bản `.bat` cho NixOS: `nix-shell --run "python -X utf8 app.py …"`, mã thoát 42 thì chạy lại với `--no-browser`. |
| `kiem_tra_nixos.sh` | C | Script để bạn chạy trên máy NixOS thật: kiểm môi trường, chạy test, so chất lượng, chỉ in số đếm. |
| `.github/workflows/nixos.yml` | C | Chạy kiểm tra trên cloud (xem plan, mục giả lập). |
| `nixos/vm-test.nix` | C | Test bằng máy ảo NixOS thật trên cloud. |

## 4. Gói `hmu/`

### 4.1 Lớp hệ điều hành: `hmu/system/` (phần phải viết nhiều nhất)

| File | Loại | Ghi chú |
|---|---|---|
| `hmu/system/windows.py` | D | Job Object, `GlobalMemoryStatusEx`, Toolhelp32, `SetThreadExecutionState`. Các hàm tự báo lỗi "Batch OCR requires Windows" khi chạy ngoài Windows. |
| `hmu/system/__init__.py` | B | Hiện luôn `from hmu.system.windows import …`. Phải chọn `windows` hoặc `linux` theo hệ điều hành. Trên Linux, import `ctypes.wintypes` ở đầu `windows.py` có thể lỗi ở một số bản Python; cần kiểm ngay ở bước đầu trên CI. Các phần đã chạy được trên Linux: `try_lock`/`unlock` (`fcntl`), `pick_folder_dialog` (tkinter → zenity → kdialog), `open_in_explorer` (`xdg-open`), `venv_python`, `is_junction`, `rmtree`. Cần sửa `resolve_desktop_path`: thêm `xdg-user-dir DESKTOP`, vì máy NixOS tiếng Việt có thể đặt Desktop ở `~/Màn hình nền`. `MAX_PATH = None` trên Linux là đúng. |
| `hmu/system/linux.py` | C | Cùng API với `windows.py`: `process_alive` (`os.kill(pid, 0)`, tiến trình zombie coi là chết), `ManagedProcess` (`start_new_session`, `PR_SET_PDEATHSIG`, `killpg`, giữ giao thức `START`), `resources` (`/proc/meminfo`, `/sys/class/power_supply`), `tree_rss` (`/proc/*/stat`, `/proc/*/statm`), `keep_awake` (`systemd-inhibit`). Chỉ dùng thư viện chuẩn, không thêm `psutil`. |

Ai gọi các hàm này (phải chạy đúng trên Linux): `batch/coordinator.py` (`ManagedProcess`, `resources`, `keep_awake`), `batch/worker.py`
(`tree_rss`), `batch/store.py` (`try_lock`), `web/state.py` (`process_alive`), `web/routes/workspace.py` (chọn và mở thư mục),
`delivery.py` (`resolve_desktop_path`), `updater.py` (`venv_python`), `web/server.py` (`configure_console`, trên Linux không làm gì).
**Nếu không có `linux.py` thì cả hàng đợi không chạy được trên NixOS**, vì bộ điều phối không tạo được tiến trình worker.

### 4.2 OCR: `hmu/ocr/`

| File | Loại | Ghi chú |
|---|---|---|
| `hmu/ocr/windows.py` | D | Windows.Media.Ocr qua PowerShell. Trả `{key: [{t, x, y, w, h}]}` theo pixel và báo `PAGE_DONE:<trang>` từng ô ảnh. |
| `hmu/ocr/__init__.py` | B | Phần dùng chung giữ nguyên: render ô ảnh tối đa 4096 px, chồng mép 256 px, xoay trang, ghép từ về tọa độ PDF, gộp từ trùng. Cần sửa 2 chỗ: (1) dòng 226 gọi thẳng `windows.run_batch`, phải chọn backend theo hệ điều hành; (2) `ocr_settings_fingerprint` dòng 35 dùng `windows.recognizer_language()`, trên Linux thay bằng phiên bản Tesseract và danh sách ngôn ngữ. |
| `hmu/ocr/tesseract.py` | C | Gọi lệnh `tesseract`, ngôn ngữ `vie+eng`, đầu ra TSV. Lấy dòng `level == 5`, `conf >= 0`, chữ khác rỗng, rồi đổi về đúng dạng `{t, x, y, w, h}`. Phải tôn trọng `timeout` và số worker như bản Windows. Thiếu `tesseract` hoặc thiếu dữ liệu `vie` thì báo lỗi tiếng Việt rõ ràng, không âm thầm bỏ qua OCR. |

Lưu ý: thay đổi trong `hmu/ocr/*.py` làm đổi `ocr_settings_fingerprint` **trên cả máy Windows** khi bản NixOS được hợp vào dev-2.0. Hệ quả
giống mỗi lần cập nhật có đổi mã OCR: file làm dở có trang OCR phải chuẩn bị lại. Plan có bước giảm thiểu rủi ro này.

### 4.3 Nhận diện, PDF, QC: dùng lại nguyên (A)

| File | Loại | Ghi chú |
|---|---|---|
| `hmu/detect/` (8 file: `recognizers.py`, `pipeline.py`, `page_rules.py`, `signatures.py`, `names.py`, `proposals.py`, `graphics.py`, `__init__.py`) | A | Thuần Python cộng PyMuPDF. Chỉ sửa nếu đo chất lượng trang scan cho thấy Tesseract cần quy tắc riêng. Mọi sửa ở đây đổi kết quả của cả bản Windows, nên phải hỏi bạn trước. |
| `hmu/pdf/` (`export.py`, `redact.py`, `render.py`, `text.py`, `watermark.py`, `__init__.py`) | A | MuPDF cho ra cùng kết quả nếu đúng phiên bản 1.26.6. Đây là lý do `shell.nix` phải ghim đúng phiên bản. |
| `hmu/jobs/` (`store.py`, `audit.py`, `__init__.py`) | A | |
| `hmu/qc.py` | A | QC đọc lại mọi trang bản xuất bằng OCR, nên trên NixOS QC dùng Tesseract. Tốc độ QC trên NixOS phải đo. |
| `hmu/fingerprint.py`, `hmu/__init__.py`, `hmu/__main__.py`, `hmu/case_approval.py` | A | |
| `hmu/errors.py` | B | Thêm câu tiếng Việt cho lỗi mới: thiếu Tesseract, thiếu dữ liệu `vie`, không chạy được `systemd-inhibit`. |

### 4.4 Hàng đợi, bàn giao, cập nhật

| File | Loại | Ghi chú |
|---|---|---|
| `hmu/batch/` (`store.py`, `review.py`, `release.py`, `workspace.py`, `worker.py`, `__init__.py`, `__main__.py`) | A | Chỉ gọi qua `hmu.system`. |
| `hmu/batch/coordinator.py` | B | Dòng 424 dùng `CREATE_NO_WINDOW` (đã có dự phòng `getattr`, nên chạy được). Trên Linux, tiến trình điều phối chạy nền nên tách khỏi terminal (`start_new_session`) để đóng terminal không giết hàng đợi giữa chừng. Việc này nên làm qua một hàm trong `hmu/system/`. |
| `hmu/delivery.py` | B | Trên Linux giới hạn là **255 byte mỗi tên file/thư mục, tính theo UTF-8**, không phải 259 ký tự cho cả đường dẫn như Windows. Một chữ Việt có dấu chiếm 2–3 byte, nên tên hồ sơ khoảng 90 chữ có thể vượt giới hạn. Hiện code bỏ qua kiểm tra khi `MAX_PATH is None`; cần thêm kiểm tra theo byte, đặt ở `hmu/system/`. |
| `hmu/updater.py` | B | (1) Khi `HMU_NIX=1` thì không chạy `pip`, vì `shell.nix` lo phụ thuộc. (2) Không ghi đè `mo_cong_cu.sh` khi nó đang chạy: `os.replace` tạo inode mới nên bash đang chạy vẫn đọc bản cũ, nhưng vẫn cần test xác nhận. (3) Cờ thực thi của `.sh` mất sau khi ghi đè, nên tài liệu luôn ghi `bash mo_cong_cu.sh`. (4) Nếu cài bằng `git clone` thì updater ghi đè làm thư mục git bị đổi; tài liệu cần ghi cách cập nhật được khuyên dùng. |

### 4.5 Web

| File | Loại | Ghi chú |
|---|---|---|
| `hmu/web/server.py`, `http.py`, `routes/*.py` | A | `http.py` dùng `ntpath.basename`, cắt được cả `/` lẫn `\`, nên đúng trên Linux. |
| `hmu/web/state.py` | B | Gửi thêm tên hệ điều hành trong `/state` để giao diện hiện đúng chữ (xem mục 5). |
| `hmu/web/routes/workspace.py` | A | Gọi `system.open_in_explorer` và `system.pick_folder_dialog`, cả hai đã có nhánh Linux. |

## 5. Giao diện `ui/`

| File | Loại | Ghi chú |
|---|---|---|
| `ui/build_review.py`, `ui/review.css` | A | |
| `ui/js/10-review.js`, `30-workspace.js`, `40-case.js`, `50-delivery.js`, `60-root-scan.js`, `70-shortcuts.js`, `80-update.js`, `90-boot.js` | A | Tách tên file bằng `split(/[\\/]/)`, đúng cho cả `/` lẫn `\`. |
| `ui/js/00-core.js` | B | Dòng 184–185 làm gọn đường dẫn kiểu Windows trong thông báo lỗi; cần thêm dạng `/home/...` để không lộ đường dẫn file nguồn. |
| `ui/js/20-queue.js` | B | Dòng 112–116 báo "Hãy bật lại MO_CONG_CU.bat"; trên NixOS phải là `bash mo_cong_cu.sh`. |
| `ui/review.html` | B | Tiêu đề "Windows 11 Desktop Workspace" (dòng 13) và chỗ gợi ý `E:\HoSo\…`, `E:\KetQua` (dòng 43, 66, 75) phải đổi theo hệ điều hành. |

## 6. Test và benchmark

| File / thư mục | Loại | Ghi chú |
|---|---|---|
| `tests/` (32 file `test_*.py`, `fakes.py`) | A phần lớn | Chạy bằng `nix-shell --run "python -X utf8 -m unittest discover -s tests"`. Các test chỉ dành cho Windows đã có `skipUnless(os.name == 'nt')`: đường dẫn dài, junction, quyền sở hữu tiến trình (`test_batch_runtime.py`, `test_batch_worker.py`, `test_batch_manage.py`, `test_deid_skip_existing.py`, `test_workspace_approval.py`, `test_app.py`). |
| `tests/test_architecture.py` | B | `test_every_hmu_module_imports` sẽ import cả `hmu.system.windows` và `hmu.ocr.windows` trên Linux; cần bỏ qua module của hệ khác. |
| `tests/test_ocr_backend_seam.py` và 7 chỗ patch `hmu.ocr.windows` hay `hmu.system.os.name` | B | Đang patch thẳng `hmu.ocr.windows.run_batch`; trên Linux backend khác nên cần patch qua một điểm chung. |
| `tests/perf/` (12 file test, `counters.py`) | A phần lớn | `test_scan_path.py`, `test_ram_estimate.py`, `test_preview_audit.py` có nhắc tới Windows; xem lại khi chạy trên CI. |
| `tests/test_ui_*.js` (12 file), `tests/ui_source.js` | A | Chạy bằng Node, không phụ thuộc hệ điều hành. |
| `tests/e2e/` (kịch bản Playwright) | B | Đang ghép đường dẫn bằng `\\` (ví dụ `DATA_DIR + 'singles\\' + …`); cần ghép theo hệ điều hành. |
| `benchmarks/parity.py`, `compare_outputs.py`, `benchmark_accuracy.py`, `compare_measurements.py` | A | Công cụ chính để so chất lượng Windows với NixOS. |
| `benchmarks/real_ocr_tests.py` | B | Chỉ nhận ra OCR thật khi thấy tiến trình `powershell`; thêm nhận dạng `tesseract`. |
| `benchmarks/benchmark_workflow.py`, `write_report.py` | B | Có nhánh `os.name != 'nt'` và câu lệnh PowerShell trong báo cáo. |
| `benchmarks/results/` | A | Số đo cũ của bản Windows, dùng làm mốc. |

## 7. Tài liệu

| File / thư mục | Loại | Ghi chú |
|---|---|---|
| `docs/superpowers/` (spec và plan cũ) | A | Lưu lịch sử, không sửa. |
| `docs/nixos/` | C | Thư mục này: khảo sát, plan, sau này là báo cáo nghiệm thu NixOS. |

## 8. Rủi ro đã thấy khi khảo sát

| # | Rủi ro | Mức | Cách xử lý (chi tiết trong plan) |
|---|---|---|---|
| 1 | Tesseract đọc khác Windows OCR, nên trang scan có thể che thiếu | Cao | Đo trên bộ scan tổng hợp, so với kết quả Windows; NixOS không được lộ gì mà Windows đã che. Không đạt thì báo bạn quyết định. |
| 2 | `pymupdf` trong nixpkgs khác 1.26.6, nên trang chữ che khác Windows | Cao | Ghim đúng phiên bản trong `shell.nix`; test so ảnh trang chữ với Windows phải giống hệt. |
| 3 | Thiếu `linux.py` thì hàng đợi không chạy | Cao | Viết đủ API ở mục 4.1. |
| 4 | Import `ctypes.wintypes` lỗi trên Linux | Trung bình | Chỉ import `windows.py` khi đang ở Windows. |
| 5 | Tên file tiếng Việt vượt 255 byte trên Linux | Trung bình | Kiểm theo byte trước khi ghi, báo lỗi tiếng Việt. |
| 6 | File `.sh` bị đổi thành CRLF khi làm trên Windows | Trung bình | `.gitattributes`, cộng test kiểm file `.sh` và `.nix` chỉ có LF. |
| 7 | Đóng terminal làm dừng hàng đợi giữa chừng | Trung bình | Tách tiến trình điều phối khỏi terminal. |
| 8 | Tesseract chậm hơn Windows OCR; QC đọc lại mọi trang | Trung bình | Đo và ghi số. Chậm hơn 3 lần thì báo bạn (theo spec). |
| 9 | Khi hợp vào dev-2.0, máy Windows nhận fingerprint OCR mới | Thấp | Hợp vào lúc các máy đã bàn giao xong; có ghi trong ghi chú phát hành. |
| 10 | Hệ tệp Linux phân biệt chữ hoa, chữ thường | Thấp | Code đang so tên bằng `casefold`, tức là hướng an toàn: coi `A.pdf` và `a.pdf` là trùng. Chỉ cần một test xác nhận. |

## 9. Chưa khảo sát được

- Chưa chạy thử code nào trên Linux: máy phát triển là Windows, không có WSL, Docker hay Tesseract. Mọi kết luận "chạy được trên Linux"
  ở trên là đọc code, chưa chạy. Bước đầu tiên của plan là chạy bộ test hiện có trên cloud để biết chính xác test nào hỏng.
- Chưa biết phiên bản `pymupdf` và `tesseract` cụ thể trong nixpkgs sẽ ghim.
- Chưa có dữ liệu so chất lượng OCR thật giữa Windows và Tesseract.
