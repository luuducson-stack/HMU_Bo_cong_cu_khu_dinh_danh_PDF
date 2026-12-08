# Cập nhật & Rollback trong công cụ (không cần Git) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Một nút "Kiểm tra & cập nhật" (so với commit mới nhất của `dev`; có thì cài, không thì báo "đang dùng bản mới nhất") và một nút "Quay lại bản trước". Máy người dùng không cần Git hay tài khoản GitHub.

**Architecture:** Viết lại `updater.py` không dùng lệnh `git`:
- đọc commit mới nhất qua `info/refs` của GitHub;
- tải zip từ `codeload` (comment của zip = commit để xác minh);
- sao lưu file sắp ghi đè vào `HMU_JOBS/update_backup/`, ghi file đã đổi, cài `requirements.txt` nếu đổi, smoke-test; lỗi thì khôi phục.

Endpoint `/update/*` và cơ chế khởi động lại (exit 42) giữ nguyên. Giao diện rút gọn còn 2 nút.

**Tech Stack:** Python stdlib (`urllib.request`, `zipfile`, `shutil`), JS thuần, unittest, node vm tests.

**Spec:** `docs/superpowers/specs/2026-11-12-in-tool-update-design.md`

## Global Constraints

- `REPO = 'luuducson-stack/HMU_Bo_cong_cu_khu_dinh_danh_PDF'`, `BRANCH = 'dev'`.
- `REFS_URL = f'https://github.com/{REPO}.git/info/refs?service=git-upload-pack'`
- `ZIP_URL = f'https://codeload.github.com/{REPO}/zip/refs/heads/{BRANCH}'`
- Request header `User-Agent: hmu-updater`. Không gửi thông tin máy hay người dùng.
- **Không bao giờ ghi/xoá** đường dẫn có thành phần đầu là `HMU_JOBS*`, `.venv`, `KET_QUA_TEST*`, hoặc file `MO_CONG_CU.bat`.
- Không thêm thư viện. Không gọi lệnh `git` trong `updater.py`.
- Chuỗi giao diện tiếng Việt. Sau khi sửa `ui/*`, chạy `.venv\Scripts\python.exe ui\build_review.py`.
- Test: `.venv\Scripts\python.exe -X utf8 -m unittest <module>`; JS: `node <file>.js`.
- Unit test không dùng mạng: patch `updater.REFS_URL` / `updater.ZIP_URL` sang `Path(...).as_uri()` (file://).
- Commit: chỉ `git add` đường dẫn cụ thể, kết thúc bằng `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **GitHub không truy cập được / timeout:** `UpdateError` có chữ "Internet", không file nào bị đổi. Test ở Task 1 và Task 2.
2. **Zip chứa `../` hoặc đường dẫn tuyệt đối:** từ chối toàn bộ, không ghi file nào. Test ở Task 2.
3. **Smoke-test hoặc pip lỗi sau khi đã ghi file:** mọi file trở về như cũ (kể cả xoá file mới thêm), `updater_state.json` không đổi. Test ở Task 2.
4. **Zip có `HMU_JOBS/...`, `.venv/...`, `MO_CONG_CU.bat`:** bị bỏ qua, dữ liệu local còn nguyên. Test ở Task 2.
5. **Rollback khi không có bản sao lưu / rollback hai lần:** `UpdateError` rõ ràng, nút bị khoá. Test ở Task 3 và Task 5.

---

### Task 0: Repo phát triển (chỉ trên máy dev, máy người dùng không cần)

Thư mục này chưa có `.git` nên chưa commit/push được.

**Files:** Modify: `.gitignore`

- [ ] **Step 1:** Thêm vào `.gitignore` trước mọi `git add`: `HMU_JOBS*/` và `KET_QUA_TEST*/`.
- [ ] **Step 2:** Kết nối tại chỗ, giữ nguyên file local:
  ```bash
  git init -b dev
  git remote add origin https://github.com/luuducson-stack/HMU_Bo_cong_cu_khu_dinh_danh_PDF.git
  git fetch origin
  git reset --mixed origin/dev
  ```
- [ ] **Step 3:** Xác minh `git status --short | grep HMU_JOBS` không in gì.
- [ ] **Step 4:** Hỏi chủ dự án về các file khác nội dung mà phiên này không sửa (`test_hmu_recognizers.py`, `test_ui_batch.js`, `test_ui_shortcuts.js`, `test_batch.py`, `test_app.py`, `test_error_messages.py`, `test_ui_file_issues.js`, 2 plan ngày 09–10/11). Không tự quyết.

### Task 1: Kiểm tra phiên bản không cần Git

**Files:** Rewrite: `updater.py` (xoá toàn bộ hàm git: `_run_git`, `GitUnavailableError`, `get_current_version_info`, `check_for_updates` cũ, `list_versions`, `switch_version`, `rollback_previous`, `_restore_previous_git_state`...; giữ `_read_updater_state`, `_write_updater_state`, `_get_pip_python_executable`, `_install_requirements`, `_run_smoke_test`, `_is_excluded_path`). Rewrite: `test_updater.py`.

**Interfaces — Produces:**
```python
REPO, BRANCH, REFS_URL, ZIP_URL          # hằng số ở Global Constraints
class UpdateError(RuntimeError): ...
def latest_commit(timeout: int = 15) -> str                     # 40 ký tự hex
def current_version(state_dir) -> dict   # {'commit': str|None, 'short_commit': str, 'installed_at': str|None, 'can_rollback': bool}
def check_for_updates(state_dir, timeout: int = 15) -> dict
    # {'current': current_version(...), 'latest_commit': str, 'latest_short_commit': str, 'update_available': bool}
```
State file `HMU_JOBS/updater_state.json` gồm: `{'commit', 'installed_at', 'previous_commit'}`.

- [ ] **Step 1: Test thất bại.** Thêm helper `make_release(base, sha, files: dict[str, bytes]) -> None` trong test. Nó ghi `refs.txt` chứa `f'003f{sha} refs/heads/dev\n'` và `dev.zip` (thư mục gốc `HMU_Bo_cong_cu_khu_dinh_danh_PDF-dev/`, `zip.comment = sha.encode()`), rồi patch hai URL sang `as_uri()`.
  ```python
  def test_unknown_install_reports_update_then_latest_after_state_matches(self):
      make_release(self.base, SHA1, {'app.py': b'V=1\n'})
      res = updater.check_for_updates(self.state)
      self.assertEqual((res['current']['commit'], res['latest_commit'], res['update_available']), (None, SHA1, True))
      updater._write_updater_state(self.state, {'commit': SHA1})
      self.assertFalse(updater.check_for_updates(self.state)['update_available'])

  def test_unreachable_github_raises_update_error_mentioning_internet(self):
      updater.REFS_URL = (self.base / 'missing.txt').as_uri()
      with self.assertRaisesRegex(updater.UpdateError, 'Internet'):
          updater.latest_commit()

  def test_refs_without_dev_branch_is_an_update_error(self):
      (self.base / 'refs.txt').write_text('003fdeadbeef refs/heads/main\n'); ...
      with self.assertRaises(updater.UpdateError): updater.latest_commit()
  ```
- [ ] **Step 2:** Chạy `-m unittest test_updater` → FAIL.
- [ ] **Step 3:** Triển khai:
  - `latest_commit`: `urllib.request.urlopen(Request(REFS_URL, headers=UA), timeout)`, regex `([0-9a-f]{40}) refs/heads/dev\n`.
  - `URLError` / `OSError` / timeout → `UpdateError('Không kết nối được GitHub. Hãy kiểm tra Internet rồi thử lại.')`.
- [ ] **Step 4:** Chạy → PASS.
- [ ] **Step 5:** Commit `refactor(updater): check dev without git via GitHub info/refs`.

### Task 2: Cập nhật lên bản mới nhất, an toàn

**Files:** Modify: `updater.py`. Test: `test_updater.py`

**Interfaces — Produces:**
```python
def apply_update(repo_dir, state_dir, run_pip: bool = True, run_smoke_test: bool = True,
                 smoke_modules: tuple[str, ...] | None = ('app',), timeout: int = 60) -> dict
    # {'status': 'updated'|'noop', 'from_commit': str|None, 'to_commit': str, 'pip_installed': bool, 'changed_files': int}
```
Bản sao lưu: `state_dir/update_backup/manifest.json` = `{'from_commit', 'to_commit', 'replaced': [rel...], 'added': [rel...]}` + bản cũ ở `state_dir/update_backup/files/<rel>`. Lần cập nhật sau thay thế bản sao lưu cũ.

- [ ] **Step 1: Test thất bại** (repo giả trong temp có `app.py`, `requirements.txt`, `HMU_JOBS/last_session.json`, `HMU_JOBS_run2/r.json`, `.venv/pyvenv.cfg`, `MO_CONG_CU.bat`):
  - `test_apply_writes_changed_files_records_state_and_keeps_protected_paths`: zip gồm `app.py` mới, `new.py`, và cả `HMU_JOBS/x.json`, `.venv/evil`, `MO_CONG_CU.bat` khác nội dung. Kỳ vọng: `app.py`/`new.py` mới; `HMU_JOBS/x.json` không tồn tại; `.venv/evil` không tồn tại; `MO_CONG_CU.bat` giữ nguyên; `r.json` còn; `current_version()['commit'] == SHA2`; `can_rollback` True; `changed_files == 2`.
  - `test_apply_same_commit_is_noop`: state = SHA2, zip SHA2 → `status == 'noop'`, không tải lại file.
  - `test_zip_with_path_traversal_is_refused_and_nothing_written`: zip có mục `HMU_Bo_cong_cu_khu_dinh_danh_PDF-dev/../evil.py` → `UpdateError`, `app.py` không đổi, không có `evil.py` ở thư mục cha.
  - `test_failed_smoke_test_restores_every_file_and_state`: zip có `app.py = b'import nonexistent_mod_xyz\n'` và `new.py` → `UpdateError` chứa "khôi phục"; `app.py` như cũ; `new.py` không tồn tại; state không đổi.
  - `test_zip_comment_must_be_a_commit_sha`: comment rỗng → `UpdateError`.
  - `test_pip_runs_only_when_requirements_change`: giữ ý test cũ, patch `_get_pip_python_executable` sang `.bat` ghi log trên Windows (cách đã dùng 12/11).
- [ ] **Step 2:** Chạy → FAIL.
- [ ] **Step 3:** Triển khai `apply_update`:
  1. Tải zip vào bộ nhớ (`urlopen(..., timeout)`; lỗi → `UpdateError` "Internet"). `sha = zip.comment.decode()`, phải khớp `^[0-9a-f]{40}$`.
  2. `sha == current commit` → `noop`.
  3. Duyệt mọi mục trước khi ghi: bỏ thư mục gốc. `rel = PurePosixPath(...)`. Tuyệt đối hoặc có `..` → `UpdateError('Gói cập nhật không hợp lệ')`. Bỏ qua mục được bảo vệ. Chỉ giữ file có byte khác bản local.
  4. Ghi bản sao lưu vào `update_backup.new/`, rồi `os.replace` thành `update_backup/`.
  5. Ghi từng file qua `<file>.tmp` + `os.replace`.
  6. `requirements.txt` đổi → `_install_requirements`. `run_smoke_test` → `_run_smoke_test(repo, smoke_modules)`.
  7. Lỗi ở bước 5–6 → khôi phục (chép lại `replaced`, xoá `added`) → `UpdateError(f'Cập nhật thất bại, đã khôi phục bản cũ: {exc}')`.
  8. Ghi state `{'commit': sha, 'previous_commit': cũ, 'installed_at': ISO UTC}`.
  - Thêm comment `# shortcut: files deleted on dev stay on disk, harmless; upgrade if a stale module ever breaks import`.
- [ ] **Step 4:** Chạy `test_updater` → PASS.
- [ ] **Step 5:** Commit `feat(updater): download, verify, back up and apply dev zip with auto-restore`.

### Task 3: Quay lại bản trước

**Files:** Modify: `updater.py`. Test: `test_updater.py`

**Interfaces — Produces:**
```python
def rollback(repo_dir, state_dir, run_pip: bool = True, run_smoke_test: bool = True,
             smoke_modules: tuple[str, ...] | None = ('app',)) -> dict
    # {'status': 'rolled_back', 'to_commit': str|None}
```

- [ ] **Step 1: Test thất bại**
  - `test_rollback_restores_replaced_removes_added_and_disables_further_rollback`: apply SHA1→SHA2 (thêm `new.py`, sửa `app.py`) → `rollback` → `app.py` bản cũ, `new.py` không còn, `current_version()` = `{'commit': SHA1, 'can_rollback': False}`, thư mục `update_backup` không còn.
  - `test_rollback_without_backup_is_a_clear_error`: → `UpdateError` chứa "Không có bản trước".
- [ ] **Step 2:** Chạy → FAIL.
- [ ] **Step 3:** Đọc manifest, khôi phục (dùng chung hàm khôi phục ở Task 2), pip nếu `requirements.txt` đổi, smoke-test, rồi ghi state `commit = from_commit`, xoá `previous_commit`, xoá `update_backup/`.
- [ ] **Step 4:** Chạy → PASS.
- [ ] **Step 5:** Commit `feat(updater): one-step rollback from local backup`.

### Task 4: API

**Files:** Modify: `app.py` (khối `/update/status`, `/update/check`, `/update/apply|rollback`). Test: `test_app.py`: thay `test_update_endpoints_check_apply_rollback_and_conflict_guard` (dòng ~1212) và `test_e2e_git_update_and_rollback_lifecycle_with_real_logs` (dòng ~1367) bằng test dùng `make_release`. Giữ `test_main_restart_lifecycle_exits_with_code_42`. `test_queue_qc_improvements.py`: xoá class `NonGitUpdateStatusTests` (khái niệm "không có Git" không còn).

**Interfaces — Consumes:** Task 1–3. **Produces (JSON):**
- `GET /update/status` → `{'current': current_version(root)}`
- `POST /update/check` → `check_for_updates(root)`
- `POST /update/apply` / `POST /update/rollback` body `{'restart': bool}` → `{'result': ..., 'restarting': bool}`. Không gọi `UpdateError` là lỗi hệ thống: trả `400 {'error': <thông báo tiếng Việt>}`.

- [ ] **Step 1: Test thất bại** `test_update_endpoints_status_check_apply_rollback_and_conflict_guard`:
  - status trả `current.commit` None;
  - check trả `update_available` True;
  - apply `{"restart": false}` → 200, `result.status == 'updated'`, file trên đĩa đổi;
  - check lần 2 → `update_available` False;
  - rollback → 200;
  - `batch_status` có `coordinator.active=1` → apply 409;
  - URL hỏng → check 400 với `error` chứa "Internet".
- [ ] **Step 2:** Chạy `-m unittest test_app` → FAIL.
- [ ] **Step 3:** Sửa handler theo Interfaces. Bỏ `remote`/`branch`/`target`/`fetch`/`smoke_modules` khỏi request. Giữ guard 409, `save_session()`, restart.
- [ ] **Step 4:** Chạy `test_app test_queue_qc_improvements` → PASS.
- [ ] **Step 5:** Commit `feat(server): /update endpoints use git-free updater`.

### Task 5: Giao diện 2 nút

**Files:** Modify: `ui/review.html` (khối `#updateModal`), `ui/review.js` (khối update ~dòng 1083–1418), `ui/review.css` (xoá style không còn dùng), rebuild `review.html`. Test: `test_ui_shortcuts.js` (khối update ~dòng 490–650).

**Xoá:** `#btnUpdateLatest`, `.update-version-select-block`, `#versionSelect`, `#btnSwitchSelectedVersion`, `#updateDot`, `renderVersionSelect`, `showNoGitState`, `applyGitVersion`.
**Giữ:** `#versionBadge`, `#openUpdateModal`, `#updateModal`, `#closeUpdateModal`, `#updateCurrentInfo`, `#updateComparisonStatus`, `#updateRestartNotice`, `waitForServerRestart`.
**Đổi:** `#btnCheckUpdate` có nhãn "Kiểm tra & cập nhật". `#btnRollbackPrev` có nhãn "Quay lại bản trước".

- [ ] **Step 1: Test thất bại** (mock fetch theo mẫu `updateCalls`):
  - `loadUpdateStatus()` với `commit: null` → badge chứa "chưa xác định". `#btnRollbackPrev` disabled.
  - Bấm `#btnCheckUpdate`, check trả `update_available: false` → toast/`#updateComparisonStatus` chứa "Bạn đang dùng bản mới nhất". Không gọi `/update/apply`.
  - Bấm `#btnCheckUpdate`, check trả `update_available: true, latest_short_commit: 'f18a129'` → `confirm` nhận chuỗi chứa `f18a129` → gọi `POST /update/apply` có header `X-HMU-Token` → `#updateRestartNotice` hiện.
  - Cũng như trên nhưng `confirm` trả false → không gọi `/update/apply`.
  - `can_rollback: true` → bấm `#btnRollbackPrev` (confirm true) → `POST /update/rollback`.
  - Lỗi check (400 "Internet") → toast lỗi chứa "Internet", nút được bật lại.
- [ ] **Step 2:** Chạy `node test_ui_shortcuts.js` → FAIL.
- [ ] **Step 3:** Thêm `checkAndUpdate()`: check → nếu không có bản mới thì thông báo; có thì confirm → apply → `waitForServerRestart`. Viết lại `rollbackVersion()` theo cùng mẫu. Badge: `'Phiên bản: ' + (short_commit || 'chưa xác định')`.
- [ ] **Step 4:** `python ui/build_review.py` → mọi `node test_ui_*.js` PASS. `test_app.test_review_page_embeds_current_assets...` PASS.
- [ ] **Step 5:** Commit `feat(ui): single check-and-update button and rollback`.

### Task 6: Test thật với GitHub, hồi quy, kiểm tra tay, phát hành

**Files:** Test: `test_updater.py` (class `RealGitHubUpdateTest`, chỉ chạy khi `HMU_REAL_GITHUB=1`)

- [ ] **Step 1:** `test_check_apply_rollback_against_github`, chạy trên bản sao trong temp có `HMU_JOBS_run2/r.json` giả:
  - `latest_commit()` khớp 40 hex;
  - `check_for_updates` → `update_available` True (chưa xác định);
  - `apply_update(run_pip=False)` → `to_commit == latest_commit()`;
  - check lần 2 → False;
  - `rollback` → file trở lại;
  - `r.json` còn.
- [ ] **Step 2:** `set HMU_REAL_GITHUB=1` rồi chạy `-m unittest test_updater.RealGitHubUpdateTest` → PASS.
- [ ] **Step 3:** Hồi quy: `-m unittest discover -p "test_*.py"` → `OK`. Mọi `node test_ui_*.js` → PASS.
- [ ] **Step 4:** Commit `test(updater): opt-in end-to-end test against GitHub`.
- [ ] **Step 5: Push `dev` (cần tài khoản có quyền ghi + chủ dự án đồng ý).** Bắt buộc trước khi giao cho người dùng: nút cập nhật trên máy người dùng tải đúng những gì nằm trên `dev`.

## Checklist kiểm tra bằng tay (sau Task 6, trên công cụ thật)

- [ ] Chép công cụ vào `D:\HMU_test_update` (không chép `.git`), chạy `CAI_DAT_WINDOWS.bat` rồi `MO_CONG_CU.bat`.
- [ ] Badge: "Phiên bản: chưa xác định".
- [ ] Bấm "Kiểm tra & cập nhật" → hộp xác nhận có mã commit → Đồng ý → công cụ tự khởi động lại → badge hiện đúng 7 ký tự đầu của commit `dev` trên GitHub.
- [ ] Bấm lại "Kiểm tra & cập nhật" → "Bạn đang dùng bản mới nhất". Không cập nhật.
- [ ] "Quay lại bản trước" → tự khởi động lại → badge "chưa xác định" (hoặc commit trước). Nút rollback bị khoá.
- [ ] Rút mạng → bấm kiểm tra → báo lỗi có chữ "Internet", công cụ vẫn chạy.
- [ ] Đang chạy hàng đợi → bấm cập nhật → bị từ chối với thông báo đợi.
- [ ] `HMU_JOBS\` còn nguyên phiên làm việc, ca bệnh mở lại được.
- [ ] Cập nhật mục "Phiên bản & Cập nhật" trong `HUONG_DAN_SU_DUNG.md` (2 nút, không cần cài gì).
