# Báo cáo lint, kiểu và rà lỗi tiềm ẩn của nhánh `nixos/port` (Task 7)

Ngày: 22/12/2026. Phạm vi: mọi file đổi trên `nixos/port` từ `9a29cae` (bản Windows dev-2.0) đến `a4abcbf`, đọc nguyên file, kèm nơi gọi chúng.
Máy làm việc là Windows, không có Linux: mọi chỗ chỉ Linux mới xác nhận được nằm ở mục 7.

## 1. Công cụ

| Công cụ | Phiên bản | Cách chạy |
|---|---|---|
| ruff | 0.17.8 (trong `.venv`), cấu hình `ruff.toml` giữ nguyên | `python -m ruff check .` |
| pyright | 1.1.414, chế độ basic | `npx --yes pyright@1.1.414 --pythonpath <.venv python> --pythonplatform Windows\|Linux <các file .py đổi>`; Node v24.22.3. Không thêm vào `requirements*.txt` |
| Python | 3.12.10 | `.venv\Scripts\python.exe -X utf8` |
| bash | 5.3.15 (Git Bash) | `bash -n mo_cong_cu.sh kiem_tra_nixos.sh` |
| shellcheck, nix-instantiate | không chạy được ở đây | CI chạy; xem mục 3 |

## 2. Kết quả

### 2.1 Ruff

- Trước: **653**. Sau: **650**, bằng bản Windows `9a29cae` (archive sạch của `9a29cae` cũng cho 650).
- 3 phát hiện thừa đều ở `.github/scripts/parity_per_case.py` (`I001` thứ tự import, `RUF100` noqa thừa, `BLE001` bắt `BaseException`). Đã sửa, commit `fcda9a5`. `BaseException` giữ nguyên có chủ đích (một ca parity gọi `SystemExit` không được chặn các ca sau), ghi `# noqa: BLE001` kèm lý do.
- File mới: 0 phát hiện. File sửa: so từng cặp (file, mã lỗi) với `9a29cae`, không file nào có thêm phát hiện. Các test cũ như `tests/test_engine_safety.py` còn phát hiện từ trước (có ở `9a29cae`), tôi không đụng vào.
- Không đổi cấu hình ruff để giấu lỗi.

### 2.2 Pyright (basic), chạy cho cả hai nền Windows và Linux

Chạy trên 42 file `.py` mới hoặc đổi (có 22 file đã có ở `9a29cae`, chạy cả bản gốc để so).

| Nền | Tổng lỗi | Lỗi ở `9a29cae` (22 file cũ) | Lỗi nằm trên dòng đổi của nhánh |
|---|---|---|---|
| Windows | 487 | 399 | 74 |
| Linux | 474 | 397 | 63 |

Gần 400 lỗi có sẵn là của `tests/test_app.py` (315) và `tests/test_deid_skip_existing.py` (52): gốc Windows đã vậy. 74 hoặc 63 lỗi trên dòng đổi, chia theo nguyên nhân:

| Nhóm | Số (Win / Linux) | Kết luận |
|---|---|---|
| A. Thuộc tính chỉ có ở hệ kia: `signal.SIGKILL`, `os.killpg`, `os.sysconf`, `os.getsid` khi kiểm theo nền Windows; `subprocess.CREATE_NO_WINDOW` khi kiểm theo nền Linux | 13 / 2 | Báo giả. Module `hmu/system/linux.py` chỉ chạy trên Linux, `windows.py` chỉ trên Windows (chọn bằng `os.name`). Kiểm đúng nền thì hết (Linux: còn 2 lỗi `CREATE_NO_WINDOW` của `windows.py`) |
| B. `Popen(stdin/stdout=PIPE)` rồi gọi `.write/.readline` (pyright coi là `None`); `re.match(...).group` | 13 / 13 | Báo giả. `PIPE` đảm bảo có luồng; ở `hmu/system/linux.py:81-83` cùng kiểu với `windows.py`. `re.match` trong test: nếu `None` thì test lỗi rõ ràng |
| C. `shutil.which()` có thể `None` đưa vào `subprocess.run` / `symlink_to` trong test | 14 / 14 | Báo giả. Test chỉ chạy khi công cụ có (`skipUnless`) hoặc cố ý truyền `None` (`which=None`) |
| E. Suy luận kiểu từ `json`, dict hỗn hợp và PyMuPDF (`page.get_text()` trả union): `benchmarks/kiem_tra_nixos.py:152-167`, `benchmarks/corpus_hashes.py:28`, `benchmarks/scan_corpus.py:318`, `tests/nixos/test_scan_corpus.py:38`, `tests/test_app.py:481` | 34 / 34 | Báo giả. Dữ liệu đúng kiểu lúc chạy; sửa cần `cast` ở khắp nơi, không có lợi |
| Lỗi thật | 0 / 0 | |

Hai thay đổi chú thích kiểu đã làm, vì pyright báo đúng một điểm yếu: `_own_session` và `background_popen_kwargs` suy ra `dict[str, bool]` rồi bị từ chối khi giải `**kwargs` vào `Popen` (22 lỗi, ở `coordinator.py:424` và `linux.py`); mặc định `'/proc'` bị suy ra là `str` trong khi hàm nhận cả `Path` (khoảng 30 lỗi ở `tests/nixos/test_system_linux.py`). Chú thích `dict[str, Any]` và `Root = str | os.PathLike`. Commit `463cebc`, không đổi hành vi.

### 2.3 Hai script shell

Không chạy được `shellcheck`. Đã đọc kỹ cả hai và chạy `bash -n` (sạch), không có `\r`.

- **Trích dẫn:** mọi biến đều trong ngoặc kép; chuyển tham số vào `nix-shell --run` bằng `printf '%q '` (đúng); `${ban_windows:+"$ban_windows"}` đúng; chuỗi Python của `mo_cong_cu.sh` nằm trong ngoặc đơn, không có `$`.
- **`set -u` với mảng rỗng:** `"${extra[@]}"` (`mo_cong_cu.sh:40`) và `"${tham_so_tuyet_doi[@]}"` (`kiem_tra_nixos.sh:75`) có thể rỗng. Bash từ 4.4 trở lên chấp nhận; NixOS có bash 5.x nên đúng. Bash 4.3 trở xuống sẽ báo "unbound variable"; macOS không được hỗ trợ nên bỏ qua. Không đổi.
- **Mã thoát:** `mo_cong_cu.sh`: 7 (file hỏng) thành 1, 42 (cập nhật) chạy lại với `--no-browser`, mã khác được trả nguyên. Ctrl+C: máy chủ bắt SIGINT, thoát với mã 0, nên script thoát 0 và không in lỗi. `kiem_tra_nixos.sh`: không dùng `-e` có chủ đích, mã thoát cuối là `[ "$so_khong_dat" -eq 0 ]`; bẫy INT, TERM, HUP xóa thư mục tạm.
- **CI hiện chỉ chạy `shellcheck mo_cong_cu.sh`** (`.github/workflows/nixos.yml`, bước "shellcheck mo_cong_cu.sh (report only)"). Đề nghị điều phối đổi thành `shellcheck mo_cong_cu.sh kiem_tra_nixos.sh`, và thêm bước chạy `bash kiem_tra_nixos.sh` từ đầu đến cuối (xem mục 7).

## 3. Bảng rà soát (bước 4 của brief)

Cột kết luận: **đúng** hoặc **lỗi**. "Đã sửa" ghi commit; "chưa sửa" xem mục 5.

### 3.1 `\` và `/`, `ntpath` và `posixpath`, ghép đường dẫn bằng chuỗi

| Chỗ | Kết luận |
|---|---|
| `hmu/updater.py:70` và `:218` (`replace('\\', '/')`) | đúng: chuẩn hóa tên trong gói zip trước khi kiểm `..`, `:` và đường tuyệt đối |
| `hmu/delivery.py:428` `deid_key` | đúng: chỉ để so sánh, thay `\\` bằng `/`, chuẩn hóa NFC |
| `ui/js/10-review.js:191`, `50-delivery.js:13,87,91,99` `split(/[\\/]/)` | đúng với cả hai kiểu |
| `ui/js/00-core.js:197-198` `cleanErrorText` | đúng: Task 5 đã thêm dạng `/home/...` |
| `hmu/batch/store.py:102` chặn `\\\\` (UNC) | đúng: trên Linux không bao giờ khớp |
| `hmu/web/routes/review.py:21-27` `_WORKSPACE_ROOTS` toàn `D:\...` | đúng: trên Linux các thư mục này không tồn tại, bị bỏ qua |
| `hmu/web/http.py:30` `ntpath.basename(X-Original-Filename)` | đúng, có ghi chú: tên upload có `:` hoặc `\` (hợp lệ trên Linux) bị cắt phần đầu; file vẫn xử lý, chỉ đổi tên |
| `hmu/delivery.py:280` `source_pdf_name` dùng `PureWindowsPath` | đúng, có chủ ý: chặn tên cấm trên Windows (`<>:"|?*`, tên dành riêng, dấu chấm cuối) để đầu ra mang sang Windows được. Ghi chú: file Linux tên `Phiếu: A.pdf` xử lý được nhưng xuất bị từ chối với thông báo chung "Tên PDF nguồn không hợp lệ để xuất" |
| `hmu/detect/recognizers.py:1782-1789` `ntpath.basename(source_name) != source_name` | **lỗi**, chưa sửa (nằm trong `hmu/detect/`). Ca hỏng: file `BN 12:30.pdf` hoặc `a\b.pdf` (hợp lệ trên Linux) vào hàng đợi rồi bị `ValueError('Invalid source basename')`, file FAILED |
| Ví dụ đường dẫn trên trang Linux dùng `~/HoSo/CaBenh`, `~/KetQua` (`ui/js/00-core.js`) | **lỗi**, đã sửa `deeebff`. Không nơi nào trong `hmu/` gọi `expanduser`; gõ `~/KetQua` làm thư mục nhận thì `Path('~/KetQua').resolve()` thành `<thư mục công cụ>/~/KetQua`: PDF đã khử nằm trong thư mục tên `~` bên trong thư mục công cụ |

### 3.2 Phân biệt hoa thường

| Chỗ | Kết luận |
|---|---|
| Giá trị đã `casefold()` dùng làm đường dẫn thật: `release.py:215-224 _existing_group_folder`, `delivery.py:126-131 preclone`, `review.py _resolve_local_path`, `updater.py:194 _is_protected`, `release.py:351-357`, `delivery.py:341-343` | đúng: giá trị gập chỉ để so sánh; thứ trả về hoặc dùng để tạo là `child.resolve()` hoặc tên gốc. Ghi chú: trên Linux hai thư mục chỉ khác hoa thường (`ABC` và `abc`) bị gộp thành một thư mục đích, có chủ ý (`deid_key`, test `CaseOnlyQueueTests`) |
| `release.py:184 _merge_loose_release`: `staging.rglob('*.pdf')` | **lỗi**, đã sửa `166f0e0`. `Path.rglob` bỏ qua hoa thường trên Windows, không bỏ qua trên Linux. Ca hỏng: nguồn `SCAN1.PDF` (nơi khác nhận bằng `suffix.lower()`), đầu ra giữ tên, nằm lại trong thư mục tạm, thư mục tạm bị xóa ngay sau đó, mà dòng hàng đợi vẫn được ghi là đã bàn giao. Xảy ra khi bàn giao file lẻ ở `Data_Root` và khi gộp vào thư mục bệnh nhân có sẵn (chế độ bỏ qua file đã có) |
| `glob('*.pdf')` và `glob('*.xml')` ở `hmu/detect/pipeline.py:784`, `hmu/detect/page_rules.py:279`, `hmu/detect/recognizers.py:1727-1728`, kèm `hmu/web/state.py:218`, `hmu/batch/worker.py:64` | **lỗi**, chưa sửa (đa số nằm trong `hmu/detect/`). Cùng nguyên nhân: file `X.PDF` trong thư mục ca bệnh bị bỏ qua trên Linux. `page_rules.folder_values` (giá trị mã bệnh án/mã bệnh nhân lấy từ các PDF cùng thư mục để che ở file khác) sẽ thiếu giá trị của các file `.PDF`, nên có thể che thiếu |
| Thứ tự `sorted(Path)` ở `pipeline.py:784` | **lỗi nhỏ**, chưa sửa. `Path` Windows so sánh không phân biệt hoa thường, Linux thì có (`B.pdf` trước `a.pdf`), nên số `file_001...` và "tối đa 5 file bìa làm hạt giống" có thể khác giữa hai hệ khi tên file lẫn hoa và thường |

### 3.3 Giới hạn tên 255 byte (mọi nơi tạo file hoặc thư mục từ tên người dùng)

| Nơi tạo | Kết luận |
|---|---|
| Xuất một ca: `delivery.export_reviewed_folder`, gọi `check_export_path_length` ở `delivery.py:376,378` (kiểm theo byte ở dòng 264, gồm `.qc.json` và `manifest.json`) | đúng |
| Bàn giao hàng đợi: `release.py:362,375` | đúng |
| Thư mục `X_CopyN` (`resolve_target_folder_with_copy`) | đúng: lần kiểm thứ hai (`[target_folder]`) chạy sau khi biết `N` |
| **Khởi tạo workspace**: `delivery.init_desktop_workspace` tạo `Desktop/<tên gõ vào>/Data_Root` | **lỗi**, đã sửa `79f9908`. Ca hỏng: tên 86 chữ `ệ` (258 byte) cho `OSError: [Errno 36] File name too long` thô khi `mkdir`; giờ bị chặn bằng thông báo tiếng Việt trước khi tạo thư mục nào |
| `preclone_patient_folders` (`delivery.py:126-131`): tạo thư mục bệnh nhân theo tên thư mục nguồn | đúng: tên đã tồn tại ở nguồn nên không quá 255 byte, trừ nguồn trên NTFS hoặc exFAT gắn vào Linux (tên tới 255 ký tự UTF-16); trường hợp này sẽ ra lỗi hệ thống thô, hiếm |
| Thư mục ca và thư mục job trong `HMU_JOBS` | đúng: tên là `file_NNN` hoặc id ngẫu nhiên, mã nghiên cứu `[A-Za-z0-9_-]{1,64}` |
| File tạm: `save_json` (`.tmp`), `.pending_<hex>`, `_write_atomic` (`.tmp`) | đúng: hậu tố tạm không dài hơn phần đuôi thật (`X.qc.json` thành `X.qc.tmp`); `.pending_` có độ dài cố định |

### 3.4 Quyền file và cờ thực thi

| Chỗ | Kết luận |
|---|---|
| `review.py:248-262` `_make_writable`, `_clear_readonly`: xóa job khi thư mục cha mất quyền ghi | đúng (Task 2). Ghi chú: `os.chmod(path, 0o700)` trên file Linux thêm cờ thực thi, vô hại vì file bị xóa ngay; `chmod` theo symlink nhưng liên kết đã bị từ chối từ trước (`_deletable_work_dirs`) |
| `routes/review.py:260,317` `mkdir(mode=0o700)` cho thư mục upload | đúng |
| Thư mục `HMU_JOBS` và file `*_private.*` theo umask 022 | không phải lỗi, nhưng cần biết: trên máy nhiều người dùng, dữ liệu gốc của bệnh nhân đọc được nếu thư mục công cụ nằm ngoài thư mục nhà (mặc định NixOS: thư mục nhà 0700). Không đổi; chủ dự án quyết định có ép `chmod 700` cho `HMU_JOBS` hay không |
| Cập nhật làm mất cờ thực thi (`_write_atomic` tạo file mới) | đúng: không file nào cần cờ này, `mo_cong_cu.sh` luôn chạy bằng `bash` (đã ghi trong hướng dẫn) |
| Nguồn điện: `power_ok` tính mọi nguồn `Battery`, kể cả pin chuột và bàn phím không dây (`scope` = `Device`) | **lỗi**, đã sửa `cf5761c`. Ca hỏng: máy bàn có chuột Bluetooth, không có mục `Mains`: `power_ok` False mãi, hàng đợi hiện "Chờ cắm nguồn điện" và không chạy |

### 3.5 Tiến trình

| Chỗ | Kết luận |
|---|---|
| `hmu/system/linux.py _own_session` dùng `preexec_fn` | **lỗi tiềm ẩn**, đã sửa `328478c`. Xem giải thích bên dưới bảng |
| Zombie và thu dọn | đúng: `_kill_group` luôn `process.wait(10)`; `_reap_active_workers` gọi `poll()` rồi `close()`; bộ giữ máy thức cũng được `wait`. `xdg-open` (`open_in_explorer`) không được `wait`, chỉ thành zombie tới lần `Popen` kế (Python tự dọn), vô hại |
| `killpg` trên nhóm đã `wait` | đúng, rủi ro lý thuyết: nhóm còn thành viên thì kernel giữ số pid (không cấp lại), nên `killpg` chỉ diệt đúng tiến trình mồ côi. Nhóm trống rồi pid được cấp lại cho một tiến trình mới lại phải là trưởng nhóm mới trúng nhầm; khoảng hở là vài mili giây giữa `poll()` và `close()` |
| Tesseract mồ côi khi worker chết | đúng, giới hạn đã biết, có chặn trên. Worker chết còn coordinator sống: `close()` sau `poll()` (`coordinator.py`, `_reap_active_workers`) `killpg` cả nhóm, gồm tesseract mồ côi. Coordinator chết: `PDEATHSIG` chỉ diệt worker; tesseract chạy nốt tile hiện tại (tối đa phần còn lại của hạn chót lô, mặc định 120 s) rồi chết khi ghi vào ống đã đóng (SIGPIPE) |
| Ghi chú nhỏ: `close()` có thể ném `TimeoutExpired` nếu tiến trình kẹt ở trạng thái D quá 10 s sau SIGKILL | không sửa, rất hiếm (ổ mạng treo) |

**`preexec_fn` và luồng.** Python ghi rõ `preexec_fn` không an toàn khi tiến trình cha có luồng: sau `fork()` chỉ còn luồng đang gọi, mã Python chạy trong tiến trình con có thể kẹt vì một khóa mà luồng khác đang giữ. Ở coordinator hiện tại **không thể kẹt**: `python -m hmu.batch run` chạy trên luồng chính, không luồng phụ (`threading` ở đó chỉ là `Event`). Nhưng `ManagedProcess` là hàm dùng chung (test, benchmark, và bất kỳ luồng nào thêm sau này, như luồng canh `stop_event`), nên đã thay. Đã cân nhắc:

- `os.posix_spawn` với `setsid`: không đặt được `PR_SET_PDEATHSIG`, mất đối tượng `Popen` (và `killpg` theo `.pid`, `.wait`, `.poll` mà code đang dùng). Loại.
- Bỏ `PDEATHSIG`: coordinator chết thì worker chạy tiếp mồ côi, không còn chủ; Windows có Job Object lo việc này. Loại.
- **Chọn: gói khởi động bằng một lệnh `python -I -S -c <3 dòng>`**: tiến trình con mới tự gọi `prctl(PR_SET_PDEATHSIG, SIGKILL)`, kiểm `getppid()` còn bằng pid cha (chặn khoảng hở khi cha chết trước `prctl`) rồi `os.execvp` vào lệnh thật. Không còn mã Python chạy giữa `fork` và `exec`. Cùng pid, cùng nhóm tiến trình, cùng tín hiệu, `killpg` và `poll` giữ nguyên; tín hiệu `PDEATHSIG` được giữ qua `exec`. Phí: khoảng 20 ms mỗi lần khởi động worker. Dùng `-I -S` để không đọc `PYTHONPATH` hay thư mục hiện tại và không nạp `site`.

### 3.6 Mã hóa văn bản

| Chỗ | Kết luận |
|---|---|
| `open()`, `read_text()`, `write_text()` không `encoding=` | đúng: quét AST toàn `hmu/`, `benchmarks/`, `ui/`, `.github/`: chỉ còn `hmu/web/routes/review.py:186,188` (số revision, ASCII) |
| `subprocess ... text=True` không `encoding=`: `hmu/system/__init__.py:129,138,143,170`, `hmu/ocr/windows.py:90`, `benchmarks/kiem_tra_nixos.py:49` | đúng: mọi tiến trình HMU chạy `-X utf8` (`mo_cong_cu.sh`, `worker_command`, `start_background`), nên mã hóa mặc định là UTF-8 trên cả hai hệ. Ghi chú: `_xdg_desktop` không bắt `UnicodeDecodeError` nếu `xdg-user-dir` in byte không phải UTF-8; gần như không xảy ra |
| `hmu/ocr/tesseract.py`, `hmu/updater.py` | đúng: `encoding='utf-8'` rõ ràng |
| NFC và NFD cho tên tiếng Việt | đúng: `deid_key` chuẩn hóa NFC; `_resolve_local_path` thử cả NFC lẫn NFD; hạt giống tên từ tên file đi qua NFC (`recognizers.py:1731,1796`) |
| Tên file không phải UTF-8 hợp lệ (surrogateescape) | **chưa kiểm được trên Windows**: nếu có, `json.dumps` ghi UTF-8 và `sqlite3` sẽ ném `UnicodeEncodeError`, và `enqueue` dừng cả lô. Cần một test Linux (tạo tên bằng `os.fsencode`); chưa sửa |

### 3.7 Còn lại

| Mục | Kết luận |
|---|---|
| CRLF: file app ghi rồi so từng byte | đúng: so sánh JSON đi qua `json.loads`; `.gitattributes` ép LF cho `*.py *.js *.html *.md *.sh *.nix`; `updater` so byte của gói zip với file trên đĩa, cùng LF. Ghi chú có sẵn: `ui/build_review.py` ghi `review.html` bằng CRLF trong thư mục làm việc Windows, git chuẩn hóa về LF khi commit |
| Thư mục tạm (`/tmp` có thể là tmpfs) | đúng, rủi ro thấp: `hmu/ocr/__init__.py:174,275` render vào `tempfile` chỉ những trang chưa có ảnh dựng sẵn (trang xoay, hoặc không có `pre_rendered_dir`); trang thường dùng ảnh trong thư mục job. `qc.py` dùng `dir=job`. Đổi chỗ bằng `TMPDIR` (đã ghi ở đầu `kiem_tra_nixos.sh`) |
| Khóa file: `msvcrt.locking` (1 byte) và `fcntl.flock` (cả file) | đúng: `flock` khóa theo mô tả file mở, không theo tiến trình, nên điều "khóa mất khi đóng bất kỳ fd nào" chỉ đúng với `lockf/fcntl`, không đúng với `flock`. Mở hai lần cùng file trong một tiến trình thì lần hai bị từ chối, giống Windows. fd khóa không lọt vào tiến trình con (`close_fds`, `O_CLOEXEC`). Riêng trên NFS `flock` đổi thành khóa byte; hàng đợi phải ở ổ cục bộ |
| Updater: `os.replace` đè lên `mo_cong_cu.sh` đang chạy | đúng: file mới có inode mới, bash đang chạy vẫn đọc inode cũ (test Linux `tests/test_updater.py`, "OLD"/"NEW") |
| Updater: symlink trong zip | đúng: không tạo liên kết, `zipfile.read` trả chữ đường dẫn đích và file được ghi như file thường; repo không có symlink (`git ls-files -s` không có chế độ 120000); `..`, `:`, đường tuyệt đối bị từ chối |
| Updater: nhánh cố định `dev-2.0` | **lỗi** trên NixOS, đã sửa `a1b9ab6` (mục 4) |
| Máy chủ: `allow_reuse_address = False` | **lỗi**, đã sửa `59bbd4c`. `LocalServer` đặt giá trị này cho cách bind độc quyền của Windows. Trên Linux không có `SO_REUSEADDR` thì sau bất kỳ yêu cầu nào cổng nằm ở `TIME_WAIT` khoảng 60 s (máy chủ đóng kết nối trước), và `bind()` lỗi `Address already in use`. Ca hỏng: nút Cập nhật thoát với mã 42, `mo_cong_cu.sh` bật lại sau vài giây, báo "Không mở được cổng 8765" và dừng; Ctrl+C rồi chạy lại ngay cũng vậy |

## 4. Lỗi đã sửa (mỗi lỗi một commit, kèm test)

| Commit | Nội dung | Test |
|---|---|---|
| `fcda9a5` | ruff của `.github/scripts/parity_per_case.py`: 653 xuống 650 | `ruff check .` |
| `a1b9ab6` | **Mục 6 của brief**: `hmu/updater.py` lấy nhánh từ `HMU_UPDATE_BRANCH` (chỉ `[A-Za-z0-9._/-]{1,100}`, không chứa `..`; sai thì dùng `dev-2.0`), `shell.nix` đặt `"nixos/port"` kèm ghi chú đổi về `dev-2.0` khi hợp nhánh, cảnh báo trong `HUONG_DAN_SU_DUNG.md` viết lại, và ô "Có bản mới" nêu tên nhánh đang theo (`check_for_updates` trả thêm `branch`) | `UpdateBranchTests` (mặc định `dev-2.0`, biến được dùng, giá trị sai quay về mặc định), `test_shell_nix_names_a_branch_the_updater_accepts`, `test_ui_platform.js` mục 5. Test cũ về `ZIP_URL` được đổi để không phụ thuộc môi trường: trong `nix-shell` biến này luôn có |
| `4e8c152` | **Mục 7 của brief**: mục 4 của danh sách kiểm tay trong `docs/nixos/plan.md` ghi rõ "chưa có nút mở thư mục", không thêm nút | chỉ tài liệu |
| `59bbd4c` | máy chủ dùng lại cổng trên Linux | `tests/nixos/test_server_restart.py` (đỏ trên Linux khi chưa sửa; trên Windows luôn xanh) |
| `328478c` | worker và bộ giữ máy thức gắn với coordinator bằng lệnh bọc `exec`, không dùng `preexec_fn` | `OwnSessionTests` (cấu trúc, mã của lệnh bọc chạy với `ctypes`, `getppid` và `execvp` giả: chạy cả trên Windows; hai test thật chỉ Linux) |
| `deeebff` | ví dụ đường dẫn trên trang Linux là đường tuyệt đối | `tests/test_ui_platform.js` kiểm mọi ví dụ Linux bắt đầu bằng `/` |
| `79f9908` | tên workspace quá 255 byte bị chặn bằng tiếng Việt trước khi tạo thư mục | `NameBytesTests` (đỏ khi bỏ dòng sửa) |
| `cf5761c` | pin chuột/bàn phím không dây (`scope` = `Device`) không làm máy bàn thành "đang dùng pin" | `PowerTests` (đỏ khi bỏ dòng sửa) |
| `463cebc` | chú thích kiểu (pyright) | không đổi hành vi |
| `166f0e0` | bàn giao file đuôi `.PDF` hoa trên Linux không còn mất | `tests/nixos/test_extension_case.py` làm `rglob` phân biệt hoa thường nên đỏ cả trên Windows khi bỏ dòng sửa |

Kết quả Windows sau tất cả commit: xem mục 6.

## 5. Lỗi chưa sửa và lý do

| Lỗi | Lý do chưa sửa | Cách sửa đề nghị |
|---|---|---|
| `glob('*.pdf')`/`'*.xml'` phân biệt hoa thường trên Linux: `hmu/detect/pipeline.py:784` (`prepare_case`: thư mục ca chỉ có `X.PDF` báo "Không tìm thấy file PDF", lẫn thì bỏ file hoa không báo), `hmu/detect/page_rules.py:279` (`folder_values`: thiếu giá trị để che ở file khác), `hmu/detect/recognizers.py:1727-1728` (`.XML`, tên ứng viên); và `hmu/web/state.py:218`, `hmu/batch/worker.py:64` đi theo | Trong `hmu/detect/`, nên chờ bạn đồng ý. Kết quả xử lý trên Windows không đổi, nhưng mã băm của `hmu/detect/**` đổi nên tệp đang xử lý dở phải làm lại (cùng lúc với đổi băm OCR khi hợp nhánh) | `rglob/glob('*', ...)` lọc `p.suffix.lower() == '.pdf'`, như `store.discover_sources`. Dùng đối số `case_sensitive=False` (Python 3.12) sẽ không chạy trên Python 3.10 mà `OldPythonTests` còn mô phỏng. Tái hiện trên Linux: `mkdir c; cp x.pdf c/X.PDF; python -c "from hmu.detect import pipeline; pipeline.prepare_case('c','job')"` |
| `sorted(Path)` khác thứ tự giữa Windows và Linux (`pipeline.py:784`) | như trên | `sorted(..., key=lambda p: (str(p).lower(), str(p)))` |
| `recognizers.py:1782` từ chối tên có `:` hoặc `\` | như trên | bỏ kiểm `ntpath.basename` hoặc đổi sang `os.path.basename`/kiểm `/` và `\x00`; nhưng `source_pdf_name` cũng sẽ chặn khi xuất, xem mục 3.1 |
| Tên file không phải UTF-8 hợp lệ | không có cách tái hiện trên Windows | test Linux dựng tên bằng `os.fsencode(b'a\xe9.pdf')`; `discover_sources` nên báo tiếng Việt thay vì để `sqlite3` ném lỗi |
| PNG của OCR không có khối `pHYs` (`hmu/pdf/render.py:_write_png`), nên Tesseract coi là 70 dpi và in cảnh báo | `hmu/pdf/` bị cấm sửa; chưa có số đo cho thấy chất lượng giảm (CI parity: `scan50`, `mixed10`, `largephoto2` bằng Windows) | nếu công cụ đo chất lượng scan (Task 8) cho thấy che thiếu trên Linux, thử `--dpi 200` trong `hmu/ocr/tesseract.py` trước |
| `power_ok`: nguồn cắm qua USB-C (kiểu `USB`/`USB_PD`) mà máy không có mục `Mains` bị coi là dùng pin | suy đoán, chưa thấy trên máy thật | tính mọi nguồn không phải `Battery` mà `online` = 1 |
| `HMU_JOBS` theo umask | quyết định chủ dự án | `os.chmod(root, 0o700)` khi khởi tạo trên Linux |
| `/workspace/open_explorer` nhận cả `GET` có tác dụng phụ (mở `xdg-open`) | có sẵn ở bản Windows | chỉ nhận `POST` |
| `hmu/ocr/windows.py` | cấm sửa: nhánh `fix/ocr-nghieng` đang sửa (góc nghiêng văn bản). File này không đổi trên `nixos/port` nên không nằm trong phạm vi rà | Không có phát hiện nào để báo |

## 6. Kiểm tra sau cùng (máy Windows)

Sau commit `166f0e0` (commit cuối của các sửa lỗi):

- Toàn bộ test: `Ran 1027 tests in 596s`, **OK (skipped=33)**; 33 test bỏ qua là test chỉ chạy trên Linux. Lúc bắt đầu Task 7 là 973 test (Task 6) cộng test của Task 8 và test mới ở đây.
- `node tests/test_ui_*.js`: cả 13 file thoát 0.
- `benchmarks/parity.py snapshot` mới rồi `compare docs/nixos/baseline/windows_parity.json`: **PARITY OK**.
- `ruff check .`: **650**.

## 7. Cần Linux CI hoặc máy NixOS thật xác nhận

Chạy trong `nix-shell` của CI (nơi `HMU_UPDATE_BRANCH=nixos/port` và `HMU_NIX=1` đã đặt).

1. Test chỉ chạy trên Linux, mới và đổi: `OwnSessionTests` (hai test thật của `prctl`: `PR_GET_PDEATHSIG` trả 9; cha giả thì không chạy gì); `ProcessOwnershipTests` mọi test, nhất là `test_a_worker_whose_coordinator_is_killed_dies_too` (tín hiệu qua `exec` của lệnh bọc) và `test_worker_waits_for_start...`; `test_keep_awake_enters_and_exits_without_error`.
2. `tests/nixos/test_server_restart.py::test_the_port_can_be_bound_again_right_after_a_stop`: đỏ ở bản trước, phải xanh.
3. `UpdateBranchTests`, `test_shell_nix_names_a_branch_the_updater_accepts` và test cũ về `latest_commit` khi biến môi trường có giá trị `nixos/port`.
4. `python -I -S -c` chạy được với `sys.executable` của môi trường Python NixOS (`python.withPackages`): được các test ở mục 1 phủ.
5. Còn 3 mục của danh sách kiểm tay của bạn: nút cập nhật bấm xong có bật lại được (phụ thuộc cổng, `59bbd4c`), pin chuột không dây, tên workspace dài.
6. `shellcheck kiem_tra_nixos.sh` và một lần chạy `bash kiem_tra_nixos.sh` đầy đủ (đề nghị thêm vào `.github/workflows/nixos.yml`, cùng `node tests/test_ui_*.js` mà CI chưa chạy).
7. Các lỗi chưa sửa ở mục 5 cần số liệu hoặc test Linux (tên không phải UTF-8, `--dpi`).
