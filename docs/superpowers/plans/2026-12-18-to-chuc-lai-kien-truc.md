# Tổ chức lại kiến trúc mã nguồn (giai đoạn 0–6) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Gom 12 module Python ở gốc vào gói `hmu/` chia theo việc, tách tầng web thành bảng route, tách `review.js`, mà kết quả che **không đổi một điểm ảnh** trên Windows.

**Architecture:** Chuyển từng module từ đáy lên (errors → system → ocr → detect → engine → qc → batch → phần còn lại), sau mỗi bước chạy đủ test + so parity với mốc. Module cũ ở gốc thành file vỏ 1 dòng báo lỗi. `app.py` giữ làm lối vào. Bản NixOS (giai đoạn 7) **không** nằm trong kế hoạch này.

**Tech Stack:** Python 3.10–3.12 (thư viện chuẩn), PyMuPDF 1.26.6, pypdf 6.10.0, SQLite, Windows OCR qua PowerShell, Node (chỉ chạy test UI), ruff (công cụ dev).

**Spec:** `docs/superpowers/specs/2026-12-18-to-chuc-lai-kien-truc-va-nixos-design.md` (mục 5, 6, 7, 9, 10, 12, 13, 14, 16).

## Global Constraints

- Python 3.10, 3.11, 3.12 đều chạy; không dùng cú pháp/thư viện chỉ có từ 3.11 (`except*`, `tomllib`, `typing.Self`…).
- Phụ thuộc chạy chỉ có `pymupdf==1.26.6`, `pypdf==6.10.0`. `ruff` chỉ nằm trong `requirements-dev.txt`.
- Không đổi `POLICY = 'remove_names_dob_phone_address_staff_signatures_ids_codes_header_keep_age_gender_clinical_geometry_v21'`, định dạng `review.json`, schema SQLite, `manifest.json`, `qc.json`, nội dung phản hồi HTTP.
- Không đổi hành vi che: parity (Task 2) giống hệt mốc sau **mọi** task.
- `app.py` ở gốc, mã thoát 42 để khởi động lại; `MO_CONG_CU.bat` không sửa.
- Mọi rẽ nhánh theo hệ điều hành (`os.name`, `sys.platform`) chỉ nằm trong `hmu/system/` và `hmu/ocr/`.
- Hàm của `hmu.system` luôn được gọi qua module (`from hmu import system` … `system.resources(...)`), để test chỉ cần vá một chỗ.
- Không vòng import cấp đầu file giữa các module `hmu`.
- Không dữ liệu bệnh nhân trong repo hay test. Mốc parity (dữ liệu tổng hợp) để trong `HMU_JOBS/parity/` (đã bị gitignore).
- Trong lúc làm Task 1–14, không ai sửa `engine.py`, `deid_rules.py`, `hmu_recognizers.py`, `ocr_helper.py`, `output_qc.py`, `batch_worker.py` trên `dev-2.0`.
- Làm trên nhánh `refactor/hmu-package`. Không push, không hợp vào `dev-2.0` khi người dùng chưa đồng ý.
- Commit kết thúc bằng dòng `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Test vẫn xanh nhưng đã thôi giả OCR** vì đích `patch(...)` chuyển chỗ mà không vá đúng module mới → danh sách test gọi OCR thật (Task 3) phải giống mốc sau mỗi task chuyển file (cổng G4).
2. **Máy đang dùng được updater cũ (Python 3.10) áp bản mới** → Task 18 áp thật bằng `updater.py` của commit `2d94700` lên một bản sao cũ và kiểm `import app` chạy, `import engine` báo lỗi rõ.
3. **Coordinator/worker khởi bằng `-m` khi thư mục hiện hành không phải thư mục công cụ** → Task 12 có test khẳng định cả hai lần spawn truyền `cwd=REPO_ROOT`.
4. **Lối vào cũ** (`import engine` trong script `/deid`, `python batch.py status`) sau cập nhật → Task 6 test: mọi file vỏ ném `ImportError` có chữ `hmu`.
5. **Server chuyển vào `hmu/web/` mà đọc `review.html`/`repo_dir` theo thư mục của chính nó** (updater sẽ ghi bản cập nhật vào `hmu/web/`) → Task 14 test: `repo_dir == REPO_ROOT` và `GET /` trả đúng `review.html` ở gốc.

---

## Quy ước chạy lệnh (Git Bash, ở gốc repo)

```bash
PY=.venv/Scripts/python.exe
```

**Cổng kiểm G** (mọi task từ Task 4 trở đi phải qua trước khi commit):

| | Lệnh | Đạt khi |
|---|---|---|
| G1 | `$PY -X utf8 -m unittest discover -s tests` (trước Task 5: `-s .`) | `Ran N tests` với N = 748 + số test mới đã thêm, `OK (skipped=1)` |
| G2 | `for f in tests/test_ui_*.js; do node "$f" \|\| exit 1; done` (trước Task 5: `test_ui_*.js`) | mã thoát 0 |
| G3 | `$PY -X utf8 benchmarks/parity.py snapshot HMU_JOBS/parity/after.json && $PY -X utf8 benchmarks/parity.py compare HMU_JOBS/parity/baseline.json HMU_JOBS/parity/after.json` | in `PARITY OK` |
| G4 | `$PY -X utf8 benchmarks/real_ocr_tests.py tests HMU_JOBS/parity/real_ocr_after.txt && diff HMU_JOBS/parity/real_ocr_before.txt HMU_JOBS/parity/real_ocr_after.txt` | `diff` không in gì |
| G5 (task chuyển file) | `$PY -m ruff check --select F401,F811,F821 hmu app.py && $PY -m ruff check --select F821 tests benchmarks` | `All checks passed!` (nếu ở Task 4 `tests`/`benchmarks` đã có lỗi F821 sẵn, ghi lại; chỉ được không thêm lỗi mới) |
| G7 (Task 13, 14, 15) | `$PY -X utf8 benchmarks/benchmark_workflow.py --output HMU_JOBS/parity/speed_<task>.json --runs 3` rồi `benchmarks/compare_measurements.py` với `HMU_JOBS/parity/speed_before.json` (đo ở Task 4) | không ca nào chậm hơn 10% |
| G6 (task chuyển file) | Với mỗi file test bị sửa: `git show HEAD:<file> \| grep -c assert` bằng `grep -c assert <file>` | bằng nhau; diff test chỉ đổi dòng import, đích `patch`, biểu thức đường dẫn và tiền tố module của lời gọi (`engine.prepare(` → `pipeline.prepare(`), không đổi tham số hay giá trị mong đợi |

---

## Giai đoạn 0 — Mốc

### Task 1: Nhánh, môi trường dev, mốc test

**Files:**
- Create: `requirements-dev.txt`
- Commit sẵn: spec và file kế hoạch này

- [ ] **Step 1:** `git switch -c refactor/hmu-package`
- [ ] **Step 2:** `py -3.12 -m venv .venv && $PY -m pip install -r requirements.txt ruff` rồi ghi `requirements-dev.txt` = `-r requirements.txt` + dòng `ruff==<phiên bản vừa cài>` (lấy từ `$PY -m pip freeze | grep -i ruff`).
- [ ] **Step 3:** Chạy G1 (`-s .`) và G2 (gốc). Mong đợi: `Ran 748 tests`, `OK (skipped=1)`; 11 file UI thoát 0. Nếu khác, dừng và báo người dùng (mốc sai thì mọi so sánh sau vô nghĩa).
- [ ] **Step 4:** `$PY -X utf8 -m unittest discover -s . --durations 30 > HMU_JOBS/parity/durations_before.txt 2>&1` (tạo thư mục trước).
- [ ] **Step 5: Commit**

```bash
git add requirements-dev.txt docs/superpowers/specs/2026-12-18-to-chuc-lai-kien-truc-va-nixos-design.md docs/superpowers/plans/2026-12-18-to-chuc-lai-kien-truc.md
git commit -m "docs: design and plan for the hmu package reorganisation"
```

### Task 2: Công cụ parity

**Files:**
- Create: `benchmarks/parity.py`
- Test: `test_parity_tool.py` (gốc; Task 5 chuyển vào `tests/`)

**Interfaces:**
- Produces: `snapshot(out: Path) -> None`, `compare(a: Path, b: Path) -> list[str]`; CLI `parity.py snapshot OUT` / `parity.py compare A B` (in `PARITY OK`, thoát 0; hoặc in từng khác biệt, thoát 1).

- [ ] **Step 1: Test đỏ**

```python
class ParityCompareTests(unittest.TestCase):
    def test_identical_snapshots_have_no_difference(self):
        # ghi cùng một dict vào a.json và b.json
        self.assertEqual(parity.compare(a, b), [])
    def test_a_moved_rect_is_reported_with_file_and_page(self):
        # b khác a đúng một proposal: rect [10,10,50,20] -> [10,10,50,21] ở native10/input.pdf trang 2
        diffs = parity.compare(a, b)
        self.assertEqual(len(diffs), 1)
        self.assertIn('native10/input.pdf', diffs[0]); self.assertIn('page 2', diffs[0])
    def test_a_changed_output_raster_is_reported(self):
        # b khác a ở raster_sha256 của trang 1
        self.assertEqual(len(parity.compare(a, b)), 1)
```

- [ ] **Step 2:** `$PY -X utf8 -m unittest test_parity_tool -v` → FAIL (không có module `parity`).
- [ ] **Step 3: Viết `benchmarks/parity.py`.** Sinh corpus bằng `benchmark_workflow.build_pdf` cho các ca `native10, scan50, mixed10, vector20, case50, watermark10, largephoto2` (đúng tham số `cases` trong `benchmark_workflow.main`) vào thư mục tạm. Mỗi ca: `prepare`/`prepare_case` + `export(..., draft=True)`/`export_case(..., draft=True)` vào job mới. Ghi JSON `{ "<ca>/<file>": {"pages": [{"page": n, "proposals": [[kind, rule, [x0,y0,x1,y1] làm tròn 0.01, selected], ...] sắp xếp}], "raster_sha256": [sha256 của `page.get_pixmap(dpi=72, alpha=False).samples` từng trang PDF xuất]} }`. Không ghi job_id, thời gian, fingerprint, đường dẫn tạm. Import các hàm từ nơi chúng đang ở (Task 10 sửa import).
- [ ] **Step 4:** Test xanh. Chạy `$PY -X utf8 benchmarks/parity.py snapshot HMU_JOBS/parity/baseline.json`, rồi snapshot lần hai ra `again.json` và `compare` → `PARITY OK` (chứng minh công cụ tất định).
- [ ] **Step 5: Commit** `test(parity): snapshot and compare redaction output on the synthetic corpus`

### Task 3: Bộ dò test gọi OCR thật

**Files:**
- Create: `benchmarks/real_ocr_tests.py`
- Test: `test_real_ocr_tests.py` (gốc)

**Interfaces:**
- Produces: CLI `real_ocr_tests.py <start_dir> <out.txt>`: chạy `unittest` discover ở `<start_dir>`, ghi ra `<out.txt>` danh sách id test (sắp xếp, mỗi dòng một id) đã gọi `subprocess.Popen` với lệnh chứa `powershell` **và** `-File` (chỉ OCR; truy vấn ngôn ngữ dùng `-Command` nên không tính). Hàm `record(start_dir: str) -> list[str]`.

- [ ] **Step 1: Test đỏ** `test_records_the_test_that_starts_powershell_ocr`: tạo thư mục tạm có một file test gồm hai test, một test gọi `subprocess.Popen(['powershell','-NoProfile','-File','x.ps1'])` (Popen đã bị bộ dò thay bằng bản ghi, không chạy thật), một test không gọi gì; `record(tmp)` trả đúng một id kết thúc bằng tên test thứ nhất.
- [ ] **Step 2:** Chạy → FAIL.
- [ ] **Step 3:** Thay `subprocess.Popen` bằng một lớp ghi lại id test đang chạy (lấy qua `TestResult.startTest`) rồi ủy quyền cho Popen thật; không đổi hành vi test.
- [ ] **Step 4:** Test xanh. `$PY -X utf8 benchmarks/real_ocr_tests.py . HMU_JOBS/parity/real_ocr_before.txt`.
- [ ] **Step 5: Commit** `test: list tests that reach the real Windows OCR`

## Giai đoạn 1 — Định dạng

### Task 4: `ruff format` toàn bộ Python

**Files:**
- Create: `ruff.toml` (`line-length = 120`; `[format] quote-style = "preserve"`; `[lint.per-file-ignores] "__init__.py" = ["F401"]` vì `__init__` dùng để re-export), `.git-blame-ignore-revs`
- Modify: mọi `*.py`

- [ ] **Step 1:** `$PY -m ruff format .`
- [ ] **Step 2:** G1, G2, G3, G4 (`-s .`, gốc). Fingerprint đổi là bình thường (parity không ghi fingerprint). Đo mốc tốc độ: `$PY -X utf8 benchmarks/benchmark_workflow.py --output HMU_JOBS/parity/speed_before.json --runs 3`. Chạy `$PY -m ruff check --select F821 tests benchmarks` và ghi lại kết quả làm mốc cho G5.
- [ ] **Step 3: Commit** `style: ruff format (no code change)`; rồi thêm SHA commit đó vào `.git-blame-ignore-revs` và commit `chore: ignore the format commit in git blame`.

## Giai đoạn 2 — Chuyển file

Quy tắc chung cho Task 5–13:
- Dùng `git mv` khi một file chuyển nguyên, để giữ lịch sử.
- Chỉ chuyển code, không sửa logic. Ngoại lệ duy nhất là các chỗ kế hoạch ghi rõ.
- Sửa mọi nơi gọi trong cùng task: mã sản phẩm, `tests/`, `benchmarks/`, `CAI_DAT_WINDOWS.bat`.
- Đích `patch(...)` phải trỏ vào **module nơi tên được tra lúc chạy**. Khi một module cũ tách ra nhiều module, một patch cũ có thể phải thành nhiều patch: vá ở mọi module mới mà đoạn code test đang chạy có tra tên đó (tìm bằng `grep -rn "<tên>" hmu`).
- Mỗi module cũ rời gốc để lại một file vỏ đúng 1 dòng: `raise ImportError('<tên>.py đã chuyển vào gói hmu (<đường dẫn mới>). Xem ARCHITECTURE.md.')`.
- Mỗi task kết thúc bằng G1–G6.

### Task 5: Chuyển test vào `tests/`

**Files:**
- Move: `test_*.py`, `test_ui_*.js` → `tests/` (không thêm `tests/__init__.py`; chạy `python -m unittest discover -s tests` từ gốc thì cả gốc lẫn `tests/` đều nằm trong `sys.path`, nên `from test_queue_qc_improvements import …` vẫn chạy)
- Modify (biểu thức đường dẫn, gốc repo = `Path(__file__).resolve().parents[1]`): `tests/test_app.py:667`, `tests/test_deid_chain.py:1002`, `tests/test_real_workspace_e2e.py:13`, `tests/test_updater.py:10`; các file JS: `__dirname+'/ui/…'` → `path.join(__dirname,'..','ui','…')`
- Modify: `HUONG_DAN_SU_DUNG.md` mục "Cấu trúc mã và kiểm thử" (lệnh test mới)

- [ ] **Step 1:** `git mv` các file; sửa đường dẫn như trên.
- [ ] **Step 2:** G1 (`-s tests`), G2 (`tests/`), G6. G3/G4 không cần (không đụng mã sản phẩm), nhưng chạy lại G4 với `tests` để tạo `real_ocr_before.txt` mới theo id mới: `$PY -X utf8 benchmarks/real_ocr_tests.py tests HMU_JOBS/parity/real_ocr_before.txt` (số dòng phải bằng bản cũ).
- [ ] **Step 3: Commit** `test: move tests into tests/`

### Task 6: Khung gói `hmu/`, errors, fingerprint, file vỏ, test kiến trúc

**Files:**
- Create: `hmu/__init__.py`, `hmu/fingerprint.py`, `tests/test_architecture.py`
- Move: `error_pipeline.py` → `hmu/errors.py` (+ vỏ `error_pipeline.py`)
- Modify: `engine.py` (lấy `VERSION`, `POLICY` từ `hmu`; bỏ dòng `fitz.TOOLS…`), `batch_worker.py:13-17,59,167`, `output_qc.py:26-31` (dùng `hmu.fingerprint`), mọi `from error_pipeline import …` (app, batch, case_approval, delivery, batch_worker, tests), `CAI_DAT_WINDOWS.bat` dòng import kiểm

**Interfaces:**
- Produces:
  - `hmu/__init__.py`: `REPO_ROOT: Path` (`Path(__file__).resolve().parents[1]`), `VERSION`, `POLICY` (chép nguyên từ `engine.py:20-21`), và `fitz.TOOLS.set_small_glyph_heights(True)` (chuyển từ `engine.py:22`; mọi hình học chữ phụ thuộc thiết lập này, và nó phải chạy khi bất kỳ module `hmu` nào được import). `hmu/__init__.py` không import module con nào.
  - `hmu/fingerprint.py`: `PROCESSING: tuple[str, ...]`, `VERIFIER: tuple[str, ...]`, `RULES: tuple[str, ...]` (đường dẫn tương đối gốc repo hoặc glob `dir/**/*.py`), `code_hashes(patterns: tuple[str, ...]) -> dict[str, str]` (khóa: đường dẫn posix tương đối, sắp xếp; giá trị: sha256 hex của nội dung file). Giá trị ban đầu: `PROCESSING = ('engine.py','deid_rules.py','hmu_recognizers.py','ocr_helper.py','output_qc.py','batch_worker.py')`, `VERIFIER = ('output_qc.py','engine.py','deid_rules.py','hmu_recognizers.py','ocr_helper.py')`, `RULES = ('deid_rules.py',)`. Mỗi task chuyển file sau thay đường dẫn tương ứng.
  - `processing_fingerprint(row)` = `dict(source_sha256=…, policy=POLICY, code_hashes=code_hashes(PROCESSING))`; kiểm "mã đổi trong lúc chạy" (`batch_worker.py:167`) so `code_hashes(PROCESSING)` với bản đã lưu; khóa cache quy tắc (`batch_worker.py:59`) = `code_hashes(RULES)`; `verifier_fingerprint()` = sha256 của `json.dumps([code_hashes(VERIFIER), ocr_settings_fingerprint()], sort_keys=True)`.
  - `tests/test_architecture.py`, danh sách `STUBS` (tăng dần qua các task) và `STUB_TARGETS`.

- [ ] **Step 1: Test đỏ** trong `tests/test_architecture.py`:
  - `test_old_root_modules_are_stubs_pointing_to_hmu`: với mỗi tên trong `STUBS = ['error_pipeline']`, `importlib.import_module(tên)` ném `ImportError` có chuỗi `'hmu'`.
  - `test_no_import_cycles_between_hmu_modules`: đọc mọi `hmu/**/*.py` bằng `ast`, lấy `Import`/`ImportFrom` **cấp đầu file** trỏ vào `hmu.*` (giải cả import tương đối), dựng đồ thị module, khẳng định không có vòng (thông báo lỗi in đường vòng).
  - `test_os_checks_live_only_in_system_and_ocr`: không file `hmu/**/*.py` nào ngoài `hmu/system/`, `hmu/ocr/` chứa `os.name` hoặc `sys.platform`.
  - `test_every_hmu_module_imports`: `pkgutil.walk_packages(hmu.__path__, 'hmu.')`, bỏ tên kết thúc `__main__`, `importlib.import_module` từng cái không lỗi.
  - `test_every_hmu_module_says_what_it_does`: mọi module `hmu` có docstring khác rỗng.
  - `test_fingerprints_cover_only_real_code`: mọi khóa của `code_hashes(PROCESSING|VERIFIER|RULES)` là file tồn tại và không phải file vỏ (không bắt đầu bằng `raise ImportError`).
- [ ] **Step 2:** `$PY -X utf8 -m unittest tests.test_architecture -v` → FAIL.
- [ ] **Step 3:** Tạo `hmu/__init__.py`, `hmu/fingerprint.py`; `git mv error_pipeline.py hmu/errors.py`; viết vỏ; sửa import ở mọi nơi gọi; nối `batch_worker`/`output_qc` vào `hmu.fingerprint`. `CAI_DAT_WINDOWS.bat`: thay dòng `".venv\Scripts\python.exe" -c "import app, engine, …"` bằng
  `".venv\Scripts\python.exe" -c "import app, importlib, pkgutil, hmu; [importlib.import_module(m.name) for m in pkgutil.walk_packages(hmu.__path__, 'hmu.') if not m.name.endswith('__main__')]"`
- [ ] **Step 4:** Test kiến trúc xanh; G1–G6.
- [ ] **Step 5: Commit** `refactor: create the hmu package with errors, fingerprint and stub guard`

### Task 7: `hmu/system/`

**Files:**
- Move: `batch_runtime.py` → `hmu/system/windows.py` (+ vỏ `batch_runtime.py`)
- Create: `hmu/system/__init__.py`
- Modify: `app.py` (bỏ `_pick_folder_dialog`, `_configure_windows_console`), `delivery.py` (bỏ `resolve_desktop_path`, `open_in_explorer`; `check_export_path_length` dùng `system.MAX_PATH`), `batch.py` (`queue_lock` dùng `system.try_lock/unlock`; `_check_job_path` dùng `system.MAX_PATH`; mọi `batch_runtime.*`), `updater.py` (`_get_pip_python_executable` → `system.venv_python`), tests (`test_batch_runtime`, patch `batch_runtime.resources` → `hmu.system.resources`, `app._pick_folder_dialog` → `hmu.system.pick_folder_dialog`)

**Interfaces:**
- Produces (`hmu.system`, chỉ gọi qua `system.X`):
  - `MAX_PATH: int | None` (259 trên Windows, `None` nơi khác)
  - `try_lock(stream) -> None` (khóa không chờ byte 0, ném `OSError` khi đang bị giữ), `unlock(stream) -> None`
  - Từ `windows.py`, `__init__` re-export: `process_alive(pid: int) -> bool`, `ManagedProcess(command: list[str], log_path: Path, cwd: Path | None = None)` (thêm `cwd` chuyển thẳng cho `Popen`; Task 12 dùng), `resources(directory: Path) -> dict`, `tree_rss(root_pid: int | None = None) -> int`, `keep_awake()`
  - `is_junction(path) -> bool`, `rmtree(path, handler) -> None` (từ `batch_runtime`, dùng chung mọi OS)
  - `pick_folder_dialog(initial_dir: str | None = None) -> str | None`, `open_in_explorer(target_path) -> bool`, `resolve_desktop_path(override_base: Path | None = None) -> Path`, `configure_console() -> None`, `venv_python(repo_dir: Path) -> str`
- Các hàm này chuyển nguyên thân. Chỉ hai chỗ trích ra thành hàm mới: `try_lock`/`unlock` (rút từ `batch.queue_lock`) và `MAX_PATH` (thay hai phép kiểm `os.name == 'nt'`).

- [ ] **Step 1:** Thêm `'batch_runtime'` vào `STUBS` → test kiến trúc đỏ.
- [ ] **Step 2:** Chuyển và sửa như trên.
- [ ] **Step 3:** G1–G6. `test_os_checks_live_only_in_system_and_ocr` chỉ áp cho `hmu/`; nhưng `grep -n "os.name\|sys.platform" app.py batch.py delivery.py updater.py` cũng phải rỗng.
- [ ] **Step 4: Commit** `refactor: OS-specific code into hmu.system`

### Task 8: `hmu/ocr/`

**Files:**
- Move: `ocr_helper.py` → `hmu/ocr/__init__.py` (+ vỏ `ocr_helper.py`)
- Create: `hmu/ocr/windows.py`, `tests/test_ocr_backend_seam.py`
- Modify: `engine.py:17`, `output_qc.py:15`, `batch_worker.py` (`ocr_helper.INHERITED_FINGERPRINT`), `benchmarks/*` dùng `ocr_helper`, tests

**Interfaces:**
- Produces:
  - `hmu.ocr`: `ocr_pdf_pages`, `ocr_pdf_regions`, `build_char_map_from_ocr_words`, `INHERITED_FINGERPRINT` (chữ ký không đổi), `ocr_settings_fingerprint(dpi=200) -> str` = sha256 của `[sha256 nội dung hmu/ocr/__init__.py và hmu/ocr/windows.py theo thứ tự tên, dpi, platform.platform(), windows.recognizer_language()]`.
  - `hmu.ocr.windows.recognizer_language() -> str`: truy vấn PowerShell hiện có; `'OCR_UNAVAILABLE'` khi `OSError`/`SubprocessError`.
  - `hmu.ocr.windows.run_batch(items: list[dict], work_dir: Path, index: int, timeout: float, on_page_done: Callable[[int], None]) -> dict[str, list[dict]]`: `items` gồm `{'page','key','x','y','path'}`; ghi `run_ocr_{index}.ps1`, `manifest_{index}.json`, đọc `ocr_out_{index}.json`; gọi `on_page_done(pno)` cho mỗi dòng `PAGE_DONE:<pno>`; giữ nguyên thông báo lỗi `OCR PowerShell failed (exit N): …`, `OCR returned incomplete page tiles`, `Unexpected OCR page`. `_read_ocr_process` và `_PS_OCR_SCRIPT` chuyển vào đây.
  - `ocr_pdf_pages` trong `__init__` giữ việc render ô ảnh, chia lô, đếm tiến độ (`completed_tiles` tăng trong `on_page_done`), gộp kết quả; gọi `windows.run_batch(...)` qua module.
- Đích patch: `ocr_helper.subprocess`, `ocr.subprocess` → `hmu.ocr.windows.subprocess`; `ocr.platform` → `hmu.ocr.platform`; `ocr.ocr_pdf_pages` → `hmu.ocr.ocr_pdf_pages`.

- [ ] **Step 1: Test đỏ** `test_pages_are_built_from_backend_words`: PDF tổng hợp 1 trang trắng; `patch('hmu.ocr.windows.run_batch', side_effect=fake)` với `fake` trả `{item['key']: [{'t':'Glucose','x':10,'y':10,'w':80,'h':20}]}` cho mỗi item và gọi `on_page_done(item['page'])`; `ocr_pdf_pages(pdf, [1], progress_cb=calls.append)` → `'Glucose' in result[1][0]`, và `(1, 1)` nằm trong `calls` (progress_cb nhận `(done, total)`; dùng `lambda d, t: calls.append((d, t))`).
- [ ] **Step 2:** FAIL. Thêm `'ocr_helper'` vào `STUBS`.
- [ ] **Step 3:** Chuyển như trên, chỉ trích `run_batch`/`recognizer_language` ra; thân còn lại giữ nguyên.
- [ ] **Step 4:** G1–G6. `PROCESSING`/`VERIFIER`: `'ocr_helper.py'` → `'hmu/ocr/**/*.py'`.
- [ ] **Step 5: Commit** `refactor: OCR into hmu.ocr with a Windows backend module`

### Task 9: `hmu/detect/recognizers.py`, `hmu/detect/page_rules.py`

**Files:**
- Move: `hmu_recognizers.py` → `hmu/detect/recognizers.py`; `deid_rules.py` → `hmu/detect/page_rules.py` (+ hai vỏ)
- Create: `hmu/detect/__init__.py` (chỉ docstring)
- Modify: `engine.py`, `output_qc.py`, `batch.py` (import lười `deid_rules`), `batch_worker.py`, `case_approval.py`, `benchmarks/deid_parity_check.py`, tests (`d.lines_of`, `d.folder_values` → module `hmu.detect.page_rules`)

- [ ] **Step 1:** Thêm `'hmu_recognizers','deid_rules'` vào `STUBS` → đỏ.
- [ ] **Step 2:** `git mv`, đổi import (`from hmu.detect import page_rules`, `from hmu.detect import recognizers`; thay tiền tố `deid_rules.` → `page_rules.` trong thân hàm). `page_rules` import `from hmu.detect.recognizers import SURNAMES, _strip_accents`.
- [ ] **Step 3:** Fingerprint: `'deid_rules.py'` → `'hmu/detect/page_rules.py'`, `'hmu_recognizers.py'` → `'hmu/detect/recognizers.py'`, `RULES = ('hmu/detect/page_rules.py',)`. G1–G6.
- [ ] **Step 4: Commit** `refactor: text and page rules into hmu.detect`

### Task 10: Tách `engine.py`

**Files:**
- Create: `hmu/pdf/__init__.py`, `hmu/pdf/{text,render,watermark,redact,export}.py`, `hmu/jobs/__init__.py`, `hmu/jobs/{store,audit}.py`, `hmu/detect/{names,signatures,graphics,proposals,pipeline}.py`, `hmu/__main__.py`, `tests/fakes.py`
- Replace: `engine.py` → vỏ
- Modify: `app.py`, `batch.py`, `batch_worker.py`, `case_approval.py`, `delivery.py`, `output_qc.py`, `benchmarks/*`, `benchmarks/parity.py` (import), tests

**Bảng chuyển (mọi hàm/hằng cấp đầu của `engine.py` đã có chỗ; hàm riêng tư đi theo):**

| Module mới | Từ `engine.py` |
|---|---|
| `hmu/pdf/text.py` | `char_map`, `span_rects`, `combine_page_maps` |
| `hmu/pdf/render.py` | `save_preview`, `_render_page_batch`, `_render_scan_pages` |
| `hmu/pdf/watermark.py` | `remove_isolated_watermarks`, `_non_watermark_state`, `_watermark_proof`, `_watermark_xrefs`, `watermark_streams`, `rotated_watermark_rects` |
| `hmu/pdf/redact.py` | `_graphics_image_spans`, `_LocatedContentStream`, `remove_selected_image_paints`, `apply_review_to_page` |
| `hmu/pdf/export.py` | `_write_export_pair`, `_publish_generation`, `export`, `export_case` |
| `hmu/jobs/store.py` | `sha`, `save_json`, `ensure_job`, `read_review = ensure_job`, `validate_review`, `ReviewError`, `validate_redaction_regions`, `approve_all_pages` |
| `hmu/jobs/audit.py` | `generate_audit_markdown`, `_build_redacted_markdown`, `build_review_markdown` |
| `hmu/detect/names.py` | `_TAIL_KINDS`, `VALIDATED_NAME_RULES`, `_NAME_KINDS`, `complete_address_rects`, `name_geometry_valid`, `_name_boxes_connected`, `insurance_value_rects`, `staff_name_rects`, `extend_wrapped_name_tails`, `trim_titled_name_to_column`, `patient_name_value_rect`, `labelled_footer_name_rects`, `pad_name_rects`, `name_in_single_table_cell`, `validated_name_rule`, `select_confirmed_name_repeats` |
| `hmu/detect/signatures.py` | `signature_heading_confirms`, `footer_signature_fields`, `scanned_signature_proposals`, `signature_table_columns`, `signature_column_proposals`, `expand_rects_with_pixel_ink`, `clip_text_masks_to_grid`, `signature_cell_segments`, `image_in_signature_cell`, `nurse_signature_regions`, `build_image_and_signature_proposals` |
| `hmu/detect/graphics.py` | `barcode_rects`, `vector_qr_rects`, `boxed_dob_and_bhyt_proposals`, `boxed_age_proposals` |
| `hmu/detect/proposals.py` | `merge_and_subsume_proposals`, `_precompile_additional_seeds`, `additional_findings`, `deselect_clinical_overlaps`, `apply_qc_feedback` |
| `hmu/detect/pipeline.py` | `prepare`, `prepare_case`, `recover_job` (lên đây vì nó gọi `prepare`; để ở `jobs` sẽ thành vòng) |
| `hmu/__main__.py` | khối `if __name__ == '__main__'` (`engine.py:2458-2481`): lệnh `python -m hmu prepare|export|prepare-case|export-case|recover` |

Đã kiểm bằng `ast`: với bảng này, đồ thị import giữa các module mới không có vòng.

**Interfaces:**
- Produces: các tên trên ở module mới, chữ ký không đổi; `tests/fakes.py: patch_prepare_ocr(**kwargs) -> ContextManager[MagicMock]`, vá **cùng một** `MagicMock(**kwargs)` vào `hmu.detect.pipeline.ocr_pdf_pages` và `hmu.jobs.store.ocr_pdf_pages` (trước đây một patch `engine.ocr_pdf_pages` phủ cả `prepare` lẫn `ensure_job`).
- Kiểu import ở nơi gọi: chỗ cũ `from engine import X` → `from hmu.<gói>.<module> import X`; chỗ cũ gọi `engine.X(...)` → `from hmu.<gói> import <module>` rồi gọi `<module>.X(...)` (ví dụ worker: `pipeline.prepare(...)`, `store.ensure_job(...)`). Tên `engine.ocr_settings_fingerprint`, `engine._check_name_geometry` (vốn re-export từ module khác) → lấy thẳng từ `hmu.ocr`, `hmu.detect.recognizers`.
- Bảng đích patch:

| Patch cũ | Patch mới |
|---|---|
| `engine.ocr_pdf_pages`, `e.ocr_pdf_pages` (19 chỗ) | `patch_prepare_ocr(...)` (`from fakes import patch_prepare_ocr`) |
| `engine.prepare` | `hmu.detect.pipeline.prepare` |
| `e.char_map` | `hmu.detect.pipeline.char_map` và/hoặc `hmu.jobs.store.char_map` theo đường test chạy |
| `e._LocatedContentStream`, `e.ContentStream` | `hmu.pdf.redact.*` (thêm `hmu.pdf.watermark.ContentStream` nếu test chạy qua gỡ watermark) |
| `e.rotated_watermark_rects` | `hmu.detect.pipeline.rotated_watermark_rects` |
| `engine._render_scan_pages` | `hmu.detect.pipeline._render_scan_pages` |
| `engine.save_json`, `e.save_json`, `engine.sha`, `engine.ensure_job`, `engine.approve_all_pages`, `e.re` | module mà đoạn code test chạy tra tên đó (`grep -rn` trong `hmu/`); với code gọi qua module (`store.X`) thì vá `hmu.jobs.store.X` |
| `case_approval.engine` | `hmu.case_approval.store` (sau Task 13) hoặc `case_approval.store` (trước đó) |
| `ocr_helper._read_ocr_process` | `hmu.ocr.windows._read_ocr_process` (Task 8) |

**Đổi tiền tố lời gọi trong test** (`engine.X`, `e.X`, khoảng 1.000 chỗ, 60 tên): tiền tố mới là bí danh của module mà `X` chuyển tới theo bảng chuyển. Bí danh cố định: `pdf_text` (`hmu.pdf.text`), `render`, `watermark`, `redact`, `pdf_export` (`hmu.pdf.export`), `store`, `audit`, `names`, `signatures`, `graphics`, `proposals`, `pipeline`; `engine.POLICY` → `hmu.POLICY`; `e.fitz` → `fitz`; `e.deid_rules` → `page_rules`. Mỗi file test import đúng các bí danh nó dùng (ví dụ `from hmu.detect import pipeline, names`). Làm bằng một script thay thế một lần (không commit script), rồi G5 bắt tên còn sót.

- [ ] **Step 1:** Thêm `'engine'` vào `STUBS` → đỏ.
- [ ] **Step 2:** Tạo module theo bảng, chép thân hàm nguyên văn, mỗi module chỉ import đúng thứ nó dùng (G5 bắt thiếu/thừa). Mỗi file một docstring.
- [ ] **Step 3:** Sửa nơi gọi và đích patch theo hai bảng.
- [ ] **Step 4:** Fingerprint: `'engine.py'` → `'hmu/pdf/**/*.py'`, `'hmu/jobs/**/*.py'`, `'hmu/detect/**/*.py'` (cả `PROCESSING` và `VERIFIER`). G1–G6; riêng G4 là chỗ dễ sai nhất, phải giống mốc.
- [ ] **Step 5:** `$PY -X utf8 -m hmu prepare <pdf tổng hợp> --job HMU_JOBS/parity/cli_job` in JSON có `pages`.
- [ ] **Step 6: Commit** `refactor: split engine.py into hmu.pdf, hmu.jobs and hmu.detect`

### Task 11: `hmu/qc.py`

**Files:**
- Move: `output_qc.py` → `hmu/qc.py` (+ vỏ)
- Modify: `batch.py` (import lười `output_qc`), `batch_worker.py`, `app.py` (import lười), tests (`output_qc.*` → `hmu.qc.*`, `output_qc.ocr_pdf_pages` → `hmu.qc.ocr_pdf_pages`, `output_qc.ocr_settings_fingerprint` → `hmu.qc.ocr_settings_fingerprint`)

- [ ] **Step 1:** `'output_qc'` vào `STUBS` → đỏ.
- [ ] **Step 2:** `git mv`, sửa import (`from hmu.ocr import ocr_pdf_pages, ocr_settings_fingerprint` giữ kiểu import theo tên như cũ, để patch `hmu.qc.ocr_pdf_pages` tách riêng với patch OCR của bước nhận diện).
- [ ] **Step 3:** Fingerprint: `'output_qc.py'` → `'hmu/qc.py'`. G1–G6.
- [ ] **Step 4: Commit** `refactor: output QC into hmu.qc`

### Task 12: `hmu/batch/`

**Files:**
- Create: `hmu/batch/__init__.py`, `hmu/batch/{store,coordinator,review,release,workspace,__main__}.py`, `tests/test_queue_spawn.py`
- Move: `batch_worker.py` → `hmu/batch/worker.py`
- Replace: `batch.py`, `batch_worker.py` → vỏ
- Modify: `app.py`, `case_approval.py`, `delivery.py`, `benchmarks/*`, tests

**Bảng chuyển từ `batch.py`** (đã kiểm bằng `ast`: không vòng):

| Module | Tên |
|---|---|
| `store.py` | `RUNNING`, `STATES`, `GIB`, `STATE_REASONS`, `SOURCE_CHANGED`, `QueueLimits`, `_INITIALIZED_SCHEMAS`, `_FITZ_LOCK`, `_ensure_schema`, `_db`, `_record`, `_SHA_CACHE`, `_sha`, `_current_sha`, `outdated_rows`, `worker_timeout`, `discover_sources`, `JOB_INNER_PATH`, `_check_job_path`, `enqueue`, `get_job`, `_SUMMARY_FIELDS`, `list_jobs`, `_queue_snapshot`, `claim_next`, `set_stage_result`, `_write_stage_result`, `finish_worker`, `pause_queue`, `resume_queue`, `recover_queue`, `snapshot_source`, `queue_lock` |
| `coordinator.py` | `can_admit`, `disk_reservation`, `_sync_worker_progress`, `_reap_active_workers`, `_admit_pending_workers`, `run_queue`, `run_if_idle`, `default_jobs`, `start_background`, `worker_command` (mới) |
| `review.py` | `review_lock`, `StaleOutput`, `current_verification`, `review_issues`, `resolve_finding`, `_save_decisions`, `_workspace_approval`, `reprocess_job`, `cancel_job`, `retry_job`, `retry_jobs`, `_deletable_work_dir`, `_clear_readonly`, `delete_jobs`, `_deletable_work_dirs`, `_delete_jobs` |
| `release.py` | `_approved_output`, `_mark_released`, `_unchanged_release`, `release_job`, `_blocking_issues`, `_merge_loose_release`, `_release_group`, `_existing_group_folder`, `release_folder` |
| `workspace.py` | `CATEGORY_ORDER`, `SCAN_PAGES_REASON`, `_RECORD_REASONS`, `_warning_entry`, `workspace_issues`, `_workspace_snapshot`, `_approve_file`, `approve_workspace`, `issue_crop_png` |
| `__main__.py` | `main` (`python -m hmu.batch enqueue|run|status`) |

**Interfaces:**
- Produces:
  - `hmu/batch/__init__.py`: re-export (danh sách tường minh, không bọc hàm) **mọi tên cấp đầu** của `batch.py` cũ ở bảng trên trừ `main`, kể cả tên riêng tư mà test và app đang gọi (`_db`, `_sha`, `_queue_snapshot`, `_reap_active_workers`, `_approve_file`, `_workspace_snapshot`, `_ensure_schema`, `_FITZ_LOCK`…). Nhờ vậy 431 lời gọi `batch.X` trong test, các lời gọi trong `app.py` và script `/deid` chỉ đổi dòng import. Module con import nhau trực tiếp (`from hmu.batch import store`), không qua `hmu.batch` cấp gói.
  - `coordinator.worker_command(request: Path) -> list[str]` = `[sys.executable, '-X', 'utf8', '-m', 'hmu.batch.worker', '--request', str(request)]`; spawn worker bằng `system.ManagedProcess(worker_command(request), log_path, cwd=REPO_ROOT)`.
  - `start_background(...)` spawn `[sys.executable, '-X', 'utf8', '-m', 'hmu.batch', 'run', '--queue', …]` với `cwd=REPO_ROOT` (các cờ khác giữ nguyên).
  - Nơi gọi ngoài gói (app, case_approval, delivery, test, script `/deid`): `import batch` → `from hmu import batch`; các lời gọi `batch.X(...)` giữ nguyên. Riêng `patch(...)` phải trỏ vào module định nghĩa (`hmu.batch.<module>.X`), vì vá tên trên gói `hmu.batch` không ảnh hưởng lời gọi bên trong các module con.
- Đích patch: `batch.shutil` → `hmu.batch.{store|coordinator|release}.shutil` theo đường test chạy (hoặc vá thẳng module `shutil` nếu test vá hàm của nó bằng `patch.object(batch.shutil, …)`); `batch._workspace_snapshot`, `batch._approve_file` → `hmu.batch.workspace.*`; `sys.argv ['batch_worker.py', …]` giữ nguyên.

- [ ] **Step 1: Test đỏ** `tests/test_queue_spawn.py`:
  - `test_coordinator_starts_from_the_tool_folder`: `patch('hmu.batch.coordinator.subprocess.Popen')` → `start_background(db)` → kwargs `cwd == REPO_ROOT` và args chứa `'-m', 'hmu.batch', 'run'`.
  - `test_worker_starts_from_the_tool_folder`: `patch('hmu.system.ManagedProcess')`, chạy đường nhận worker một job (dùng fixture hàng đợi có sẵn trong `test_batch.py`) → lời gọi có `cwd=REPO_ROOT` và lệnh bằng `worker_command(...)`.
  - `test_queue_entry_points_answer_help`: `subprocess.run([sys.executable,'-X','utf8','-m',m,'--help'], cwd=REPO_ROOT)` với `m` là `hmu.batch`, `hmu.batch.worker` → mã thoát 0.
- [ ] **Step 2:** FAIL. Thêm `'batch','batch_worker'` vào `STUBS`.
- [ ] **Step 3:** Tách theo bảng; worker chỉ dùng `hmu.batch.store` (gỡ vòng `batch ↔ batch_worker`).
- [ ] **Step 4:** Fingerprint: `'batch_worker.py'` → `'hmu/batch/worker.py'`. G1–G6. Chạy thử một hàng đợi thật nhỏ: `$PY -X utf8 -m hmu.batch enqueue --queue HMU_JOBS/parity/q.sqlite3 --input-dir <thư mục PDF tổng hợp>` rồi `run --jobs 1 --ocr-workers 1 --render-workers 1` rồi `status` → job ở `NEEDS_REVIEW`.
- [ ] **Step 5: Commit** `refactor: split batch.py into hmu.batch`

### Task 13: `delivery`, `case_approval`, `updater`; gốc sạch

**Files:**
- Move: `delivery.py` → `hmu/delivery.py`, `case_approval.py` → `hmu/case_approval.py`, `updater.py` → `hmu/updater.py` (+ ba vỏ)
- Modify: `app.py`, `hmu/batch/release.py` (import lười `delivery`), tests (`delivery.export` → `hmu.delivery.export`, `case_approval._scan_pages` → `hmu.case_approval._scan_pages`, `updater._fetch`/`_run_smoke_test` → `hmu.updater.*`), `hmu/updater.py`: `DEFAULT_CORE_MODULES = ('app',)` (các tên cũ giờ là vỏ; import chúng sẽ hỏng kiểm khói)

- [ ] **Step 1: Test đỏ** thêm vào `tests/test_architecture.py`:
  - `test_root_python_files_are_app_and_stubs`: tập `*.py` ở gốc = `{'app.py'} ∪ {f'{s}.py' for s in STUBS}`, với `STUBS` đủ 12 tên: `error_pipeline, batch_runtime, ocr_helper, hmu_recognizers, deid_rules, engine, output_qc, batch, batch_worker, delivery, case_approval, updater`.
  - `test_processing_fingerprint_covers_all_detection_code`: tập khóa `code_hashes(PROCESSING)` = mọi `.py` dưới `hmu/detect`, `hmu/pdf`, `hmu/ocr`, `hmu/jobs` + `hmu/qc.py` + `hmu/batch/worker.py` + `hmu/__init__.py` (chứa thiết lập `fitz.TOOLS` mà mọi hình học chữ phụ thuộc); `VERIFIER` = như trên trừ `hmu/batch/worker.py`.
- [ ] **Step 2:** FAIL → chuyển 3 file, sửa import, đặt `PROCESSING`/`VERIFIER` dạng glob cuối cùng.
- [ ] **Step 3:** G1–G7.
- [ ] **Step 4: Commit** `refactor: delivery, case approval and updater into hmu; root keeps app.py and stubs`

## Giai đoạn 3 — Web

### Task 14: Tách `create_server` vào `hmu/web/`

**Files:**
- Create: `hmu/web/__init__.py`, `hmu/web/{server,state,http}.py`, `hmu/web/routes/__init__.py`, `hmu/web/routes/{review,batch,workspace,case,update,errors}.py`, `tests/test_web_routes.py`
- Modify: `app.py` → còn 4 dòng; tests (`app.create_server` patch → `hmu.web.server.create_server`; `app._is_hmu_server_running` → `hmu.web.server._is_hmu_server_running`; `app.export`, `app.export_reviewed_folder` → `hmu.web.routes.review.*`)

**Interfaces:**
- Produces:
  - `hmu/web/http.py`: `@dataclass Request(method: str, path: str, query: dict[str, list[str]], body: bytes, headers: Mapping[str, str])` với `json() -> Any` (`json.loads(body)` nếu có body, không thì `{}`) và `q(name: str, default: str = '') -> str` (giá trị query đầu tiên); `@dataclass Reply(status: int, data: Any, ctype: str = 'application/json')`.
  - `hmu/web/state.py`: `class Conflict(ValueError)`; `class AppState` với `__init__(self, root: Path, active: Path | None = None, port: int = 0, repo_dir: Path | None = None)`. Thân `__init__` là phần đầu hiện tại của `create_server`: phục hồi hàng đợi, nạp phiên, `repo_dir` mặc định `REPO_ROOT`. Thuộc tính: `root, active, case_root, active_queue_id, token, lock, progress, session_meta, validated_jobs, batch_db, session_path, repo_dir`. Phương thức (thân chép từ closure hiện tại): `save_session(**updates)`, `read_review(job) -> dict`, `state() -> dict`, `check_identity(req: dict) -> dict`, `set_progress(msg)`, `run_task(async_mode: bool, work, stage='EXPORT', source_file=None, job_id=None) -> Reply` (trả `Reply(202, {'async': True, 'task_id': …})` hoặc `Reply(200, result)`), `find_reusable_open_path(target)`, `batch_status() -> dict`, `unlocked()` (context manager nhả `self.lock` rồi lấy lại; dùng cho `/pick_folder` và `run_task` đồng bộ).
  - `hmu/web/routes/__init__.py`: `@dataclass(frozen=True) Route(handler: Callable[[AppState, Request], Reply | dict], locked: bool = True, needs_job: bool = False)`; `ROUTES: dict[tuple[str, str], Route]`; `PREFIX_ROUTES: list[tuple[str, str, Route]]` (chỉ `('GET', '/page/', …)`); `find(method: str, path: str) -> Route | None`.
  - `hmu/web/server.py`: `create_server(root, active=None, port=0, repo_dir=None) -> LocalServer` (chữ ký cũ), `main()`, `_is_hmu_server_running`, `_use_utf8_output`, `LocalServer`, `Handler`. Handler giữ: kiểm `Host` mọi request; POST cần `X-HMU-Token` (đọc bỏ body ≤64 KiB khi từ chối); giới hạn 200 MiB; header `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`; route `locked` chạy trong `state.lock` (POST thêm `ExitStack` như cũ); `needs_job` (GET) → 404 `{'error':'No active job'}` khi không có job, 409 khi `job_id` lệch, đúng như chuỗi `if not active` hiện tại; `Conflict` → 409 `{'error', 'code':'CONFLICT', 'error_detail'}`; lỗi khác → 400, stage `WORKSPACE_INIT`/`OPEN_PATH`/`UPLOAD`/`HTTP_API` và `source_file` như cũ; không có route → 404 `{'error':'Not found'}`.
  - Giữ nguyên hai chốt chặn hiện có trong chuỗi xử lý: `/upload`, `/open_path`, `/export`, `/export_folder` trả lỗi khi coordinator đang chạy (`batch_status()['coordinator'].get('active')`); `/batch/open_job` trả `Conflict('Đợi thao tác hiện tại hoàn tất trước khi chuyển file')` khi `progress['status'] == 'running'`. Đặt trong handler tương ứng.
  - Nhóm route: `review.py`: `/`, `/favicon.ico`, `/ui/review.js`, `/ui/review.css`, `/state`, `/progress`, `/audit`, `/page/`, `/download`, `/upload`, `/open_path`, `/select_file`, `/save`, `/save_page`, `/approve_all`, `/export`, `/export_folder`, `/session/save`. `batch.py`: mọi `/batch/*`. `workspace.py`: `/workspace/*`, `/pick_folder`. `case.py`: `/case/*`. `update.py`: `/update/*`. `errors.py`: `/errors/report`, `/errors/report.json`.
  - `app.py`: `from hmu.web.server import Conflict, create_server, main  # noqa: F401  (test và lối gọi cũ dùng app.*)` + `if __name__ == '__main__': main()`.

- [ ] **Step 1: Test đỏ** `tests/test_web_routes.py`:

```python
GET = {'/', '/favicon.ico', '/ui/review.js', '/ui/review.css', '/batch/workspace_issues', '/batch/issue_crop',
       '/progress', '/errors/report', '/errors/report.json', '/state', '/workspace/state', '/workspace/open_explorer',
       '/batch/status', '/batch/qc', '/batch/pdf', '/batch/preview', '/update/status', '/case/approval_summary',
       '/audit', '/download'}
POST = {'/pick_folder', '/session/save', '/workspace/init', '/workspace/open_explorer', '/update/check',
        '/update/apply', '/update/rollback', '/upload', '/open_path', '/export', '/export_folder', '/select_file',
        '/save', '/save_page', '/approve_all', '/case/approve', '/batch/enqueue', '/batch/scan_root', '/batch/pause',
        '/batch/resume', '/batch/delete', '/batch/release_folder', '/batch/retry', '/batch/approve_workspace',
        '/batch/open_job', '/batch/cancel', '/batch/reprocess', '/batch/resolve_finding', '/batch/release'}

def test_routes_table_lists_exactly_the_current_endpoints(self):
    self.assertEqual(set(ROUTES), {('GET', p) for p in GET} | {('POST', p) for p in POST})
    self.assertEqual([(m, p) for m, p, _ in PREFIX_ROUTES], [('GET', '/page/')])
def test_only_static_pages_and_workspace_reads_skip_the_lock(self):
    self.assertEqual({k for k, r in ROUTES.items() if not r.locked},
                     {('GET', p) for p in ('/', '/favicon.ico', '/ui/review.js', '/ui/review.css',
                                           '/batch/workspace_issues', '/batch/issue_crop')})
def test_job_routes_need_the_open_job(self):
    self.assertEqual({p for (m, p), r in ROUTES.items() if r.needs_job} | {p for _, p, r in PREFIX_ROUTES if r.needs_job},
                     {'/case/approval_summary', '/audit', '/page/', '/download'})
def test_page_and_updates_use_the_tool_folder(self):
    server = create_server(tmp_root)   # đóng server trong tearDown
    self.assertEqual(server.repo_dir, REPO_ROOT)
    # GET / qua HTTP thật → body == (REPO_ROOT / 'review.html').read_bytes()
```

- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** Chuyển closure thành `AppState`, mỗi nhánh `if path == …` thành một hàm handler trong file nhóm, nối vào `ROUTES`. Thân giữ nguyên; `self.send(code, data, ctype)` → `return Reply(code, data, ctype)`.
- [ ] **Step 4:** G1–G7. 62 test của `test_app.py` xanh mà assert không đổi.
- [ ] **Step 5: Commit** `refactor: web layer into hmu.web with a route table`

## Giai đoạn 4 — Tách hàm dài

### Task 15: Chia `prepare` thành các bước

**Files:**
- Modify: `hmu/detect/pipeline.py` (tùy chọn thêm `hmu/batch/release.py`, `hmu/batch/coordinator.py`)

- [ ] **Step 1:** Trong `prepare` (khoảng 420 dòng), trích các khối liền nhau thành hàm riêng tư cùng file, theo thứ tự hiện có: `_case_seeds` (gộp seed XML/ngoài), `_write_working_pdf` (gỡ watermark, lưu `working_private.pdf`), `_ocr_textless_pages` (render + OCR trang không chữ), `_analyze_document` (nhận diện mức tài liệu), `_page_review` (một trang: thân vòng lặp từng trang), `_finish` (`select_confirmed_name_repeats`, lưu `review.json`, audit). Tham số và giá trị trả về tường minh, không dùng biến toàn cục. Không tạo đối tượng ngữ cảnh trừ khi một bước cần hơn 6 giá trị dùng chung. Mỗi lần trích một khối thì chạy G1 + G3 rồi commit `refactor(pipeline): extract <tên bước>`.
- [ ] **Step 2:** Khối nào không cắt sạch được (phụ thuộc chằng chịt vào biến cục bộ) thì để nguyên và ghi một dòng lý do trong commit cuối.
- [ ] **Step 3 (tùy chọn, cùng quy tắc):** `release_folder` (~180 dòng), `run_queue`.
- [ ] **Step 4:** G1–G4 và G7; chậm quá 10% thì tìm nguyên nhân trước khi đi tiếp.

## Giai đoạn 5 — Giao diện

### Task 16: Tách `review.js`

**Files:**
- Create: `ui/js/00-core.js` (dòng 1–512), `10-review.js` (513–670), `20-queue.js` (671–840), `30-workspace.js` (841–971), `40-case.js` (972–1109), `50-delivery.js` (1110–1247), `60-root-scan.js` (1248–1353), `70-shortcuts.js` (1354–1720), `80-update.js` (1721–1903), `90-boot.js` (1904–hết); `tests/ui_source.js`
- Delete: `ui/review.js`
- Modify: `ui/build_review.py`, route `/ui/review.js` (`hmu/web/routes/review.py`), 11 test UI (đọc mã qua `ui_source.js`)

Số dòng tính theo `ui/review.js` **sau Task 4** (ruff không đụng JS nên vẫn là số hiện tại). Dòng đầu mỗi đoạn là một hàm hoặc khai báo cấp đầu.

**Interfaces:**
- Produces: `ui/build_review.py: review_js() -> str` (nối nội dung các `ui/js/*.js` theo thứ tự tên, không thêm ký tự); `render_review()` dùng nó; route `GET /ui/review.js` trả `review_js()`; `tests/ui_source.js` export hàm trả cùng chuỗi đó.

- [ ] **Step 1:** Cắt file theo dải dòng trên (giữ ký tự xuống dòng cuối mỗi đoạn).
- [ ] **Step 2:** Kiểm đúng từng byte: `$PY -c "import sys; sys.path.insert(0,'ui'); from build_review import review_js; import subprocess; old=subprocess.run(['git','show','HEAD:ui/review.js'],capture_output=True).stdout.decode('utf8'); print('SAME' if review_js()==old else 'DIFF')"` → `SAME`.
- [ ] **Step 3:** `$PY -X utf8 ui/build_review.py`; `git diff --stat review.html` → không đổi.
- [ ] **Step 4:** Sửa 11 test UI: `fs.readFileSync(path.join(__dirname,'..','ui','review.js'),'utf8')` → `require('./ui_source.js')()`. G1, G2.
- [ ] **Step 5: Commit** `refactor(ui): split review.js by screen into ui/js`

## Giai đoạn 6 — Tài liệu, kiểm chuyển tiếp, người gọi

### Task 17: Tài liệu

**Files:**
- Create: `ARCHITECTURE.md`
- Modify: `README.md` (cây thư mục, lệnh CLI), `HUONG_DAN_SU_DUNG.md` (lệnh `engine.py …` → `python -X utf8 -m hmu …`; `batch.py …` → `python -X utf8 -m hmu.batch …`; mục "Cấu trúc mã và kiểm thử"; thêm vào đầu mục "Dây chuyền workspace": "**Trước khi cập nhật bản này:** bàn giao xong mọi đợt. Job chưa bàn giao có trang scan/ảnh sẽ không mở lại được sau cập nhật; job chưa xong khác phải xuất và kiểm QC lại.")

- [ ] **Step 1:** Viết `ARCHITECTURE.md` một trang, theo mục 13 của spec: cây thư mục, đồ thị phụ thuộc mức module, bảng "muốn sửa X → file nào", quy tắc fingerprint ("sửa `hmu/detect|pdf|ocr|jobs`, `hmu/qc.py`, `hmu/batch/worker.py` ⇒ mọi job phải chạy lại"), lệnh G1–G4, quy tắc `system.X`, quy tắc file vỏ.
- [ ] **Step 2:** Chạy thử mọi lệnh có trong tài liệu (trên dữ liệu tổng hợp) → chạy được.
- [ ] **Step 3: Commit** `docs: architecture map and updated commands`

### Task 18: Kiểm chuyển tiếp bằng updater cũ và Python 3.10

**Files:**
- Create: `benchmarks/transition_check.py` (script một lần, giữ trong repo để chạy lại trước khi hợp nhánh)

**Interfaces:**
- Produces: `transition_check.py <old_commit> <python_exe>`: tạo `git worktree` của `<old_commit>` trong thư mục tạm; dựng zip từ `git archive --prefix=HMU-dev-2.0/ HEAD`, gắn comment zip = SHA của `HEAD`; trong tiến trình `<python_exe>` với `sys.path` = worktree cũ, gọi `updater.apply_update(old_dir, state_dir, run_pip=False)` của **bản cũ** với `_fetch` bị thay để trả zip đó; rồi kiểm theo Step 2; dọn worktree. In `TRANSITION OK` hoặc lý do hỏng.

- [ ] **Step 1:** `py -3.10 -m venv .venv310 && .venv310/Scripts/python.exe -m pip install -r requirements.txt`.
- [ ] **Step 2:** `$PY -X utf8 benchmarks/transition_check.py 2d94700 .venv310/Scripts/python.exe`. Mong đợi `TRANSITION OK`, gồm:
  - `apply_update` trả `status == 'updated'`;
  - trong thư mục cũ đã cập nhật, `python -c "import app"` thoát 0;
  - `python -c "import engine"` thoát khác 0, stderr chứa `hmu`;
  - `python batch.py status` thoát khác 0, stderr chứa `hmu`;
  - `MO_CONG_CU.bat` không đổi byte nào.
- [ ] **Step 3:** `.venv310/Scripts/python.exe -X utf8 -m unittest discover -s tests` → `OK (skipped=…)`. Số bỏ qua có thể khác bản 3.12; mọi test không bị bỏ qua phải xanh.
- [ ] **Step 4: Commit** `test: check the update path from 2d94700 with Python 3.10`

### Task 19: Skill `/deid` và bàn giao

**Files (ngoài repo, chỉ sửa khi người dùng đồng ý):**
- Modify: `C:\Users\Admin\.claude\skills\deid\scripts\*.py` (9 file), `C:\Users\Admin\.claude\skills\deid\SKILL.md`

Thay import: `import batch` → `from hmu import batch`; `import engine` → `from hmu.jobs import store as engine`; `import batch,engine` → hai dòng trên; `import ocr_helper` → `from hmu import ocr as ocr_helper`; `import batch_worker` → `from hmu.batch import worker as batch_worker`. Mọi tên script đang dùng (`list_jobs, review_lock, release_folder, run_if_idle, resume_queue, resolve_finding, reprocess_job, get_job, current_verification, can_admit, review_issues, ensure_job, approve_all_pages, save_json, ocr_pdf_pages, processing_fingerprint`) đều có ở đích mới (Task 10, 12).

- [ ] **Step 1:** Chép 9 script và `SKILL.md` sang một thư mục tạm, sửa bản chép. Kiểm cú pháp: `$PY -m py_compile <từng file>`. Kiểm tên: chạy `$PY -c "from hmu import batch; from hmu.jobs import store as engine; from hmu import ocr as ocr_helper; from hmu.batch import worker as batch_worker; [getattr(batch, n) for n in ('list_jobs','review_lock','release_folder','run_if_idle','resume_queue','resolve_finding','reprocess_job','get_job','current_verification','can_admit','review_issues')]; [getattr(engine, n) for n in ('ensure_job','approve_all_pages','save_json')]; ocr_helper.ocr_pdf_pages; batch_worker.processing_fingerprint"` → không lỗi.
- [ ] **Step 2:** Báo người dùng. Ghi rõ: bản sửa chỉ được chép đè vào skill **cùng lúc** với khi cập nhật bản cài `-dev` trên Desktop lên phiên bản mới, sau khi các máy đã bàn giao xong.
- [ ] **Step 3:** Hỏi người dùng có hợp `refactor/hmu-package` vào `dev-2.0` không. Không push, không hợp khi chưa có câu trả lời.
