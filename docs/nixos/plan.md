# Plan: bản HMU chạy trên NixOS

**Mục tiêu:** bản HMU chạy được trên NixOS, đủ chức năng và đạt chất lượng như bản Windows (dev-2.0).

**Xuất phát:** `dev-2.0` tại commit `9a29cae`. Làm trên nhánh riêng `nixos/port`. Khi bạn thử trên máy thật thấy ổn và đồng ý thì mới hợp vào dev-2.0.

**Căn cứ:**
- spec `docs/superpowers/specs/2026-12-18-to-chuc-lai-kien-truc-va-nixos-design.md`, mục 7, 8, 11 (bạn đã duyệt);
- khảo sát `docs/nixos/khao-sat.md`.

**Cách làm:** một mã nguồn chung. Phần riêng Linux nằm ở `hmu/system/linux.py`, `hmu/ocr/tesseract.py` và các file cài đặt. Bản
Windows không đổi hành vi.

## 1. Ràng buộc chung (mọi task đều phải theo)

1. Phụ thuộc chạy chỉ có `pymupdf==1.26.6` và `pypdf==6.10.0`. Không thêm `psutil` hay gói Python OCR. Trên Linux, phần hệ thống chỉ dùng
   thư viện chuẩn (`/proc`, tín hiệu, `ctypes` gọi libc).
2. Kiểm `os.name` hay `sys.platform` chỉ được nằm trong `hmu/system/` và `hmu/ocr/`. `tests/test_architecture.py` đang chặn việc này.
3. **Bản Windows giữ nguyên kết quả.** Sau mỗi task:
   - toàn bộ test trên Windows vẫn xanh (hiện là 887 test);
   - `benchmarks/parity.py compare` với mốc Windows in `PARITY OK`;
   - ruff không quá 650 cảnh báo, và không có cảnh báo mới.
4. NixOS dùng `shell.nix` ghim một commit nixpkgs, không dùng flakes, không dùng Docker. Chỉ hỗ trợ x86_64. Python 3.12 trên NixOS;
   Windows vẫn phải chạy được Python 3.10–3.12.
5. Lỗi mới hiện cho người dùng phải bằng tiếng Việt, qua `hmu/errors.py`.
6. Không dùng dữ liệu bệnh nhân. Test và đo trên cloud chỉ dùng dữ liệu tổng hợp.
7. **Không sửa `hmu/detect/`** khi chưa hỏi bạn, vì mọi sửa ở đó đổi kết quả của cả bản Windows.
8. Không sửa `MO_CONG_CU.bat`.
9. Mọi test mới đặt trong thư mục riêng `tests/nixos/`, trừ khi sửa test đang có.
10. Mỗi task một commit hoặc vài commit nhỏ trên `nixos/port`. Không đẩy lên GitHub khi bạn chưa đồng ý (xem mục 3).

## 2. Ai làm gì

| Vai | Làm gì | Model |
|---|---|---|
| Điều phối (phiên này) | Chuẩn bị mốc Windows; giao việc; review từng task; chạy kiểm Windows sau mỗi task; ghi sổ theo dõi; báo cáo cho bạn | Opus 5.5 |
| **Agent 1, viết mã nguồn** | Task 1–6 (mục 4) | Sonnet 5.5 |
| **Agent 2, lint/type và lỗi tiềm ẩn** | Task 7: phân tích tĩnh, rà các giả định về hệ điều hành, sửa lỗi tìm được | Sonnet 5.5 |
| **Agent 3, viết test** | Task 8: bộ test Linux, bộ đo chất lượng so với Windows, kịch bản Playwright chạy được trên Linux | Sonnet 5.5 |
| **Agent 4, chạy test trên cloud** | Task 9: dựng CI giả lập NixOS, chạy, phân loại lỗi, chuyển lỗi về Agent 1 hoặc 2 | Sonnet 5.5 |
| Review cuối | Review toàn nhánh trước khi giao bạn thử | Opus 5.5 |
| **Bạn** | Duyệt các quyết định ở mục 3; thử trên máy NixOS thật theo checklist ở mục 6; gửi lại kết quả | |

Agent không tự gọi agent khác. Lỗi do Agent 4 tìm ra đi qua điều phối rồi mới về Agent 1 hoặc 2, để mỗi bản sửa đều được review.

## 3. Giả lập NixOS trên cloud

Máy phát triển là Windows, không có WSL, Docker hay Tesseract, nên việc kiểm trên Linux chạy trên **GitHub Actions** của repo, ở nhánh
`nixos/port`. Có hai tầng:

| Tầng | Chạy gì | Giống NixOS thật tới đâu |
|---|---|---|
| **1. Ubuntu cài Nix** (`ubuntu-24.04` + `cachix/install-nix-action`) | `nix-shell` từ đúng `shell.nix` đã ghim; chạy toàn bộ test, parity, đo chất lượng OCR, Playwright, và cả `bash mo_cong_cu.sh` | Python, PyMuPDF, Tesseract, zenity lấy từ cùng nixpkgs như trên máy NixOS, nên kết quả xử lý giống nhau. Khác ở hệ điều hành bên dưới (systemd, nguồn điện, Desktop). |
| **2. Máy ảo NixOS thật** (`nixos/vm-test.nix`, `pkgs.testers.runNixOSTest`, chạy trên KVM của runner) | Khởi động NixOS có một người dùng, chạy app từ cùng môi trường Python, kiểm HTTP, chạy hàng đợi qua API, kiểm `systemd-inhibit`, tiến trình worker, `/proc`, đường dẫn Desktop theo XDG | Là NixOS thật. Không có giao diện đồ họa, nên hộp thoại chọn thư mục và mở thư mục để bạn kiểm tay. |

Hai tầng dùng chung `nix/pkgs.nix` (nixpkgs ghim cộng môi trường Python), để máy ảo không cần mạng mà vẫn đúng gói.

**Cần bạn đồng ý trước khi chạy:** đẩy nhánh `nixos/port` lên GitHub để Actions chạy. Nhánh này không ảnh hưởng máy đang dùng, vì
updater chỉ tải `dev-2.0`. Nhánh chỉ chứa mã và dữ liệu tổng hợp. Nếu không muốn dùng GitHub Actions, cách thay thế là thuê máy ảo
NixOS trên cloud (tốn phí, cần tài khoản), hoặc chỉ kiểm trên máy NixOS của bạn.

## 4. Các task

Thứ tự: Task 0 → 1 → (2, 3, 4, 5 tuần tự) → 6 → 7 → 8 → 9 → review cuối → bạn thử thật. Agent 4 dựng phần khung CI ngay sau Task 1,
để Task 2–5 được kiểm trên Linux ngay khi xong.

### Task 0: mốc Windows (điều phối làm, trên máy Windows)

- Sinh bộ dữ liệu tổng hợp cố định (các case parity có sẵn: `native10`, `scan50`, `mixed10`, `vector20`, `case50`, `watermark10`,
  `largephoto2`; cộng bộ e2e `tests/e2e/make_data.py`). Kiểm lại rằng sinh lại trên Linux ra **đúng từng byte** (băm file). Nếu không,
  commit luôn file PDF tổng hợp vào `tests/nixos/data/` (cần thêm ngoại lệ trong `.gitignore`, vì hiện `*.pdf` bị bỏ qua).
- Chụp mốc trên Windows: `parity.py snapshot` cho mọi case, lưu `docs/nixos/baseline/windows_parity.json`. Lưu thêm danh sách vùng đã
  che trên trang scan của Windows, dùng cho phép đo "NixOS không lộ thêm" ở Task 8.
- Ghi số đo tốc độ Windows trên cùng bộ dữ liệu để so.
- **Xong khi:** hai file mốc đã commit; README ngắn trong `docs/nixos/baseline/` ghi cách tạo lại.

### Task 1: `shell.nix`, `mo_cong_cu.sh`, cài đặt (Agent 1)

- Files: tạo `nix/pkgs.nix`, `shell.nix`, `mo_cong_cu.sh`; sửa `.gitattributes`.
- `nix/pkgs.nix`: ghim nixpkgs (tarball + sha256); Python 3.12 với `pymupdf` **đúng 1.26.6** và `pypdf` 6.10.0; `tkinter`; `tesseract` có
  `vie` và `eng`; `zenity`; `xdg-user-dirs`. Nếu phiên bản trong nixpkgs khác thì override nguồn. Đây là quyết định của Agent 1, ghi lý
  do vào commit.
- `shell.nix`: dùng `nix/pkgs.nix`, đặt `HMU_NIX=1`.
- `mo_cong_cu.sh`:
  - vào thư mục của script;
  - kiểm tra file nguồn hỏng như `.bat` (byte null, `0xFF`);
  - chạy `nix-shell --run "python -X utf8 app.py …"`, truyền tiếp tham số dòng lệnh;
  - mã thoát 42 thì chạy lại với `--no-browser`;
  - mã khác 0 thì in đường dẫn `HMU_JOBS/error_report.json`.
- `.gitattributes`: thêm `*.sh text eol=lf`, `*.nix text eol=lf`.
- Test (Agent 1 viết, trong `tests/nixos/test_nix_files.py`, chạy được cả trên Windows):
  - phiên bản trong `requirements.txt` có trong `nix/pkgs.nix`;
  - `.sh` và `.nix` chỉ có LF;
  - `mo_cong_cu.sh` xử lý mã thoát 42.
- **Xong khi:** trên CI tầng 1, `fitz.VersionBind` và `fitz.VersionFitz` trùng với Windows (PyMuPDF 1.26.6, MuPDF 1.26.11), và
  `bash mo_cong_cu.sh --no-browser` trả HTTP 200.

### Task 2: lớp hệ thống Linux (Agent 1)

- Files: tạo `hmu/system/linux.py`; sửa `hmu/system/__init__.py`, `hmu/batch/coordinator.py`, `hmu/delivery.py`, `hmu/errors.py`.
- `hmu/system/__init__.py` chọn `windows` hoặc `linux` theo hệ điều hành; chỉ import `windows.py` khi đang ở Windows.
- `linux.py` đủ API theo bảng ở mục 7 của spec:
  - `process_alive`, với tiến trình zombie coi là đã chết;
  - `ManagedProcess`: `start_new_session`, `PR_SET_PDEATHSIG`, `killpg` khi `close()`, giữ giao thức `START`;
  - `resources`: `/proc/meminfo`, nguồn điện từ `/sys/class/power_supply`; không có pin thì coi `power_ok=True`;
  - `tree_rss`: quét `/proc/*/stat`, tách theo dấu `)` cuối;
  - `keep_awake`: `systemd-inhibit`; không có thì bỏ qua.
- `resolve_desktop_path` trên Linux: `HMU_DESKTOP_PATH` → `xdg-user-dir DESKTOP` → `~/Desktop`.
- Tiến trình điều phối chạy nền tách khỏi terminal, qua một hàm mới trong `hmu/system/` mà `coordinator.py` gọi.
- Kiểm tên file tiếng Việt theo **byte**: mỗi thành phần đường dẫn không quá 255 byte UTF-8. Hàm đặt trong `hmu/system/`; `delivery.py`
  gọi nó thay cho chỗ đang bỏ qua khi `MAX_PATH is None`. Báo lỗi tiếng Việt.
- Test (`tests/nixos/test_system_linux.py`):
  - phần đọc `/proc` dùng thư mục `/proc` giả, chạy được cả trên Windows;
  - phần chạy thật dùng `skipUnless(sys.platform.startswith('linux'))`: worker con bị giết khi cha chết, `tree_rss` tăng khi có con,
    `keep_awake` không lỗi.
- **Xong khi:** trên CI tầng 1, hàng đợi 5 file chạy xong và đạt QC; các test kể trên xanh trên Linux. Trên Windows mọi thứ giữ nguyên (ràng
  buộc 3).

### Task 3: OCR bằng Tesseract (Agent 1)

- Files: tạo `hmu/ocr/tesseract.py`; sửa `hmu/ocr/__init__.py`, `hmu/errors.py`, `tests/test_ocr_backend_seam.py`.
- `tesseract.py` cùng chữ ký với `windows.run_batch(items, work_dir, index, timeout, on_page_done)`:
  - trả `{key: [{t, x, y, w, h}]}` theo pixel;
  - gọi `on_page_done` từng ô ảnh;
  - tôn trọng `timeout`;
  - chạy `tesseract <ảnh> stdout -l vie+eng tsv`, lấy dòng `level == 5`, `conf >= 0`, chữ khác rỗng.
- `hmu/ocr/__init__.py`:
  - chọn backend theo hệ điều hành, qua một điểm chung để test patch được trên mọi hệ;
  - `ocr_settings_fingerprint` trên Linux băm thêm `tesseract --version` và danh sách ngôn ngữ;
  - **giữ nguyên kết quả OCR trên Windows** (parity). Dấu vân tay OCR và dấu vân tay xử lý trên Windows **sẽ đổi** khi hợp nhánh,
    vì chúng băm mã nguồn của `hmu/ocr/`; không tránh được. Hệ quả giống mỗi lần cập nhật có đổi mã OCR: file đang làm dở có trang scan
    phải chuẩn bị lại. Vì vậy chỉ hợp vào dev-2.0 khi các máy đã bàn giao xong.
- Thiếu `tesseract` hoặc thiếu dữ liệu `vie` thì báo lỗi tiếng Việt rõ ràng, không âm thầm bỏ qua OCR.
- Test (`tests/nixos/test_tesseract_tsv.py`, chạy được ở mọi hệ):
  - đọc TSV mẫu có chữ Việt, dòng rỗng, `conf = -1`;
  - lỗi khi thiếu lệnh;
  - timeout.
- **Xong khi:** trên CI tầng 1, case `scan50` chạy hết và đạt QC; bản Windows giữ nguyên fingerprint và parity.

### Task 4: updater trên NixOS (Agent 1)

- File: sửa `hmu/updater.py`.
- `HMU_NIX=1` thì không chạy `pip`.
- Kiểm khói dùng Python của `nix-shell`.
- Không làm hỏng `mo_cong_cu.sh` đang chạy: ghi bằng `os.replace` nên bash vẫn đọc bản cũ. Viết test xác nhận.
- Test bổ sung vào `tests/test_updater.py`.
- **Xong khi:** trên CI tầng 1, cập nhật từ một gói zip giả trên máy (không gọi GitHub thật) rồi tự khởi động lại; rollback cũng chạy.

### Task 5: giao diện theo hệ điều hành (Agent 1)

- Files: sửa `hmu/web/state.py`, `ui/review.html`, `ui/js/00-core.js`, `ui/js/20-queue.js`; sinh lại `review.html`.
- `/state` trả thêm tên hệ điều hành. Giao diện đổi theo đó:
  - tiêu đề "Windows 11 Desktop Workspace";
  - chỗ gợi ý `E:\HoSo\…`;
  - câu "Hãy bật lại MO_CONG_CU.bat" → `bash mo_cong_cu.sh`;
  - làm gọn đường dẫn `/home/...` trong thông báo lỗi như đang làm với `C:\...`.
- **Trên Windows giao diện phải giống hệt bản cũ.** Kiểm bằng kịch bản `ui.js`: ảnh chụp lệch không quá mức đã đo trước đây, tối đa
  khoảng 0,3%.
- Test: thêm một file `tests/test_ui_*.js` cho chuỗi chữ theo hệ điều hành.

### Task 6: tài liệu (Agent 1)

- Files: sửa `README.md`, `HUONG_DAN_SU_DUNG.md`, `ARCHITECTURE.md`; tạo `kiem_tra_nixos.sh`.
- Tài liệu ghi: cài bằng chép thư mục hoặc `git clone`; luôn chạy `bash mo_cong_cu.sh`; lần đầu cần mạng; cách cập nhật; `HMU_JOBS` không
  chuyển giữa Windows và NixOS; trang scan trên NixOS có thể khác Windows.
- `kiem_tra_nixos.sh`:
  - kiểm môi trường (phiên bản PyMuPDF, Tesseract, có `vie`);
  - chạy test;
  - chạy đo chất lượng trên thư mục bạn chọn;
  - chỉ in số đếm, không in tên hay nội dung.

### Task 7: lint, type và lỗi tiềm ẩn (Agent 2)

Chạy sau Task 1–6, trên toàn bộ phần đã đổi.

- **Ruff:** trên Windows và trên CI; không có cảnh báo mới, tổng không quá 650.
- **Kiểm kiểu bằng pyright, chế độ basic:** chỉ cho file mới hoặc file đã sửa. Pyright là công cụ phát triển, không thêm vào
  `requirements.txt`.
- **`shellcheck mo_cong_cu.sh kiem_tra_nixos.sh`** và **`nix-instantiate --parse`** cho các file `.nix`, chạy trên CI.
- Rà tay các giả định về hệ điều hành, mỗi mục kết luận "đúng" hoặc "lỗi":
  - dấu `\` và `/`, `ntpath` hay `posixpath`;
  - phân biệt chữ hoa, chữ thường;
  - giới hạn byte của tên file;
  - quyền file và cờ thực thi;
  - tín hiệu và tiến trình zombie;
  - mã hóa chữ (UTF-8, NFC);
  - CRLF;
  - đường dẫn tạm (`/tmp`);
  - khóa file `fcntl` khi có nhiều tiến trình.
- Mỗi lỗi tìm được: viết test tái hiện trước, sửa sau, mỗi lỗi một commit.
- **Xong khi:** có báo cáo `docs/nixos/bao-cao-lint.md` (công cụ, kết quả, danh sách lỗi đã sửa và chưa sửa kèm lý do), và mọi kiểm tra
  của ràng buộc 3 vẫn xanh.

### Task 8: bộ test và bộ đo chất lượng (Agent 3)

- **`tests/nixos/`:** bổ sung test Linux cho những gì Task 2–5 chưa phủ:
  - tên file Việt dài theo byte;
  - hai file chỉ khác chữ hoa, chữ thường;
  - đóng terminal giữa lúc hàng đợi chạy;
  - thiếu `systemd-inhibit`;
  - thiếu dữ liệu `vie`.
- **Bộ đo chất lượng `benchmarks/nixos_quality.py`:** đọc mốc Windows (Task 0), chạy cùng bộ dữ liệu trên máy hiện tại, rồi in:
  - trang chữ: ảnh trang sau khi che giống hệt mốc Windows (băm raster);
  - trang scan: mọi vùng Windows đã che thì NixOS cũng che, tức là **không lộ thêm**. Che nhiều hơn thì được;
  - nhãn thông tin cá nhân trên dữ liệu tổng hợp (tên, SĐT, BHYT, ngày sinh, địa chỉ): tỷ lệ bắt được của NixOS và của Windows, dùng
    `benchmarks/benchmark_accuracy.py`;
  - số cảnh báo QC;
  - thời gian chạy so với Windows, đánh dấu nếu chậm hơn 3 lần.
- **Playwright:** sửa `tests/e2e/` cho chạy được trên Linux: ghép đường dẫn theo hệ điều hành; thêm `tests/e2e/run.mjs` để chạy kịch bản
  bằng Node và Playwright, không cần MCP. Phủ đủ chức năng như bản Windows: 5 bước workspace, Ca đang mở, hàng đợi, xuất thư mục, bàn
  giao, cập nhật, phím tắt, ảnh chụp giao diện.
- **Xong khi:** mọi test mới chạy được (phần Linux chạy trên CI); bộ đo in kết quả dạng bảng có thể chép thẳng vào báo cáo.

### Task 9: chạy trên cloud (Agent 4)

- **Files:** `.github/workflows/nixos.yml`, `nixos/vm-test.nix`.
- **Các job:**
  1. **unit:** `nix-shell --run "python -X utf8 -m unittest discover -s tests"`. Ghi lại test nào bị bỏ qua và vì sao; không test nào được
     bỏ qua mà không có lý do.
  2. **quality:** `benchmarks/nixos_quality.py` so với mốc Windows.
  3. **e2e:** chạy server bằng `bash mo_cong_cu.sh --no-browser --port …`, rồi chạy `tests/e2e/run.mjs`; lưu ảnh chụp giao diện làm
     artifact.
  4. **vm:** máy ảo NixOS thật (mục 3, tầng 2).
- **Chạy sớm** (ngay sau Task 1) chỉ với job unit, để có danh sách test hỏng trên Linux cho Task 2–5.
- **Mỗi lần CI đỏ:** phân loại do code (về Agent 1), do lint hay giả định hệ điều hành (về Agent 2), do test sai (về Agent 3), hoặc do môi
  trường CI. Ghi vào `docs/nixos/bao-cao-cloud.md`, chuyển cho điều phối.
- **Xong khi:** cả 4 job xanh trên cùng một commit; có báo cáo kết quả kèm bảng chất lượng và tốc độ.

### Review cuối (Opus 5.5)

Review toàn bộ nhánh `nixos/port` so với dev-2.0. Mọi lỗi mức Critical hoặc Important được sửa trong một đợt, rồi chạy lại toàn bộ kiểm
tra ở cả Windows và CI. Sau đó giao bạn thử thật.

## 5. Tiêu chí đạt (từ spec mục 11)

| Hạng mục | Đạt khi | Ai kiểm |
|---|---|---|
| Chức năng | Chạy hết 5 bước workspace, Ca đang mở, xuất thư mục, bàn giao, cập nhật, chọn và mở thư mục, giữ máy thức khi chạy | CI (trừ hộp thoại) và bạn |
| Trang chữ | Che giống hệt bản Windows | CI, so mốc |
| Trang scan | Không lộ tên, SĐT, BHYT, ngày sinh, địa chỉ nào mà bản Windows đã che. Che nhiều hơn và có nhiều cảnh báo QC hơn thì chấp nhận | CI trên dữ liệu tổng hợp, bạn trên dữ liệu thật |
| Test | Toàn bộ test xanh trên NixOS; test bỏ qua đều có lý do | CI |
| Bản Windows | Test, parity, giao diện giữ nguyên | Điều phối, trên Windows |
| Tốc độ | Có số đo so với Windows; chậm hơn 3 lần thì báo bạn | CI và bạn |

Nếu Tesseract không đạt trên một loại trang nào đó, mình báo bạn kèm số liệu và các cách xử lý: tăng dpi, thêm quy tắc (phải sửa
`hmu/detect/`), hoặc che cả trang. Mình không tự nới tiêu chí.

## 6. Phần bạn kiểm tay trên máy NixOS thật

Làm sau khi CI xanh. Mỗi mục ghi Đạt hoặc Không đạt, kèm ghi chú nếu có.

1. Chép thư mục công cụ hoặc `git clone` nhánh `nixos/port`, chạy `bash mo_cong_cu.sh`. Lần đầu sẽ tải gói, mất vài phút. Trình duyệt tự
   mở `http://127.0.0.1:8765`.
2. Tạo workspace ngoài Desktop: thư mục `Data_Root` và `Data_Deidentified` hiện đúng chỗ, kể cả khi Desktop có tên tiếng Việt.
3. Nút "Chọn thư mục…": hộp thoại hiện ra, chọn được thư mục.
4. Nút mở thư mục: **chưa có**. Không nút nào trong giao diện gọi `/workspace/open_explorer`, ở bản Windows cũng vậy, nên không có gì để bấm;
   ghi "Không có nút". Việc mở thư mục bằng `xdg-open` phía sau chỉ được kiểm bằng test (`tests/test_app.py`). Thêm nút là một việc riêng, chưa làm.
5. Ca đang mở: mở một PDF, lật trang, khoanh vùng, duyệt, xuất bản thử và bản chính thức.
6. Hàng đợi: thêm vài file, trong đó có file scan; chạy; mở duyệt; bàn giao.
7. Trong lúc hàng đợi chạy, máy không tự ngủ.
8. Đóng terminal trong lúc hàng đợi chạy, mở lại: hàng đợi chạy tiếp hoặc báo rõ cách chạy tiếp.
9. Nút "Phiên bản & Cập nhật": kiểm tra cập nhật được; báo lỗi tiếng Việt nếu mất mạng.
10. Chạy `bash kiem_tra_nixos.sh <thư mục hồ sơ thật bạn chọn>`: gửi lại phần số đếm mà script in ra. Script không in tên hay nội dung.
11. Mở vài file bàn giao có trang scan, xem bằng mắt còn sót thông tin cá nhân không.

Bạn gửi kết quả từng mục. Mục Không đạt sẽ thành task sửa: về Agent 1 hoặc 2, qua review, chạy lại CI, rồi bạn kiểm lại đúng mục đó.

## 7. Quyết định cần bạn

| Lúc nào | Quyết định |
|---|---|
| Trước Task 9 (hoặc sớm hơn, để CI chạy ngay sau Task 1) | Đồng ý đẩy nhánh `nixos/port` lên GitHub để chạy Actions |
| Nếu cần | Sửa `hmu/detect/` để Tesseract đạt tiêu chí trang scan (đổi kết quả cả bản Windows) |
| Nếu chậm hơn 3 lần | Chấp nhận, hay tìm cách tăng tốc |
| Cuối cùng | Hợp `nixos/port` vào dev-2.0 |

### Khi hợp vào dev-2.0

Làm trước khi xóa nhánh `nixos/port`:

1. Một commit cuối ngay trên `nixos/port`, rồi mới hợp:
   - đổi `HMU_UPDATE_BRANCH` trong `shell.nix` thành `"dev-2.0"`;
   - đổi `NON_WINDOWS_DEFAULT_BRANCH` trong `hmu/updater.py` (dòng ghi TEMPORARY) thành `'dev-2.0'`, và hai test mặc định của Linux trong
     `UpdateBranchTests` (`tests/test_updater.py`) thành `dev-2.0`.

   Nếu bỏ qua, bản cài đang theo `nixos/port` sẽ gặp "Không tìm thấy nhánh nixos/port" sau khi nhánh bị xóa và không có đường thoát ngay trong ứng dụng.
2. Máy Windows chuẩn bị lại các file có trang OCR từ PDF gốc: dấu vân tay OCR và dấu vân tay nhận diện (`hmu/detect`) đổi khi hợp. File chưa có
   trang OCR vẫn mở được, nhưng phải xuất lại và chạy lại QC.
3. Bàn giao hết công việc đang làm dở trên mọi máy trước khi bấm Cập nhật.

## 8. Ước lượng

| Phần | Thời gian làm của agent |
|---|---|
| Task 0 | 30 phút |
| Task 1–6 (Agent 1) | 3–4 giờ |
| Task 7 (Agent 2) | 1 giờ |
| Task 8 (Agent 3) | 1,5–2 giờ |
| Task 9 (Agent 4) và các vòng sửa CI | 2–3 giờ; phụ thuộc số lần CI đỏ, mỗi lần chạy CI có tầng máy ảo mất khoảng 15–30 phút |
| Review cuối và sửa | 1 giờ |

Tổng khoảng 9–12 giờ làm việc của agent, chưa tính thời gian bạn thử trên máy thật. Đợt tăng tốc trước từng chạm giới hạn 5 giờ của API;
đợt này có thể phải chia làm 2–3 phiên.

## 9. Sổ theo dõi

Điều phối ghi tiến độ, quyết định và kết quả review vào `.superpowers/sdd/nixos-port/progress.md`. Thư mục này git bỏ qua, nên các phiên
sau tiếp tục được từ đó.
