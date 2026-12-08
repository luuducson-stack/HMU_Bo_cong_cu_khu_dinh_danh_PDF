# Nhận diện ICD-10, toast, lỗi tiếng Việt và danh sách file lỗi — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** (1) Mã ICD-10 không còn khớp nhầm "chữ N cuối tên + ngày 15"; (2) thanh thông báo dài không bị móp/cắt; (3) mọi thông báo lỗi hiển thị bằng tiếng Việt và nêu chỗ gây lỗi; (4) file lỗi/không duyệt được hiện đúng file, đúng trang, đúng vùng trong danh sách bên dưới thanh công cụ.

**Architecture:** Giữ nguyên các `raise` tiếng Anh (test và mã đang dựa vào chúng); dịch ở một chỗ duy nhất `error_pipeline.vi_message()` và truyền vị trí lỗi qua ngoại lệ có cấu trúc `engine.ReviewError(message, **where)`. `record_error_event`, các HTTP handler và danh sách `pending` đều dùng cùng bản dịch. UI thêm một danh sách `#fileIssues` nuôi từ `error_detail.where` và `pending[].where`.

**Tech Stack:** Python 3.12 `unittest`, PyMuPDF, JS thuần (test bằng `node:vm`), CSS.

**Spec:** yêu cầu của người dùng ngày 10/11/2026 (ảnh chụp trang file `EMR_BA083…` và 3 yêu cầu) + `KET_QUA_TEST_HANG_DOI/BAO_CAO_TEST_HANG_DOI.md`.

## Global Constraints

- Mọi chữ hiển thị cho người dùng: tiếng Việt có dấu. Không đưa nội dung chữ của bệnh nhân vào thông báo lỗi/`where` (chỉ trang, loại vùng, mã ICD-10 lâm sàng).
- Không đổi ý nghĩa an toàn: vùng che chạm chữ lâm sàng vẫn bị chặn xuất ở chế độ ca đang mở.
- Các `raise` tiếng Anh hiện có giữ nguyên chuỗi gốc (test hiện tại dùng `assertRaisesRegex` với chuỗi Anh).
- Python chạy bằng `.venv\Scripts\python.exe -X utf8`; sau khi sửa `ui/*` phải chạy `ui/build_review.py`.

## Review Focus

1. **Mã ICD-10 ghi có khoảng trắng do OCR trên cùng dòng** ("C 34", "N 15.0") vẫn phải được bảo vệ; chỉ chữ + số bị xuống dòng hoặc là ngày mới bị loại.
2. **Ngày viết theo nhiều kiểu** ("N 15/04/2026", "N 15-04", "N 15 tháng 4") không được coi là ICD-10.
3. **Tên file dài không có khoảng trắng** (`15_2_Phiếu_hoàn_thành_sử_dụng_thuốc_SoPhieu_1776169514792.pdf`) trong toast không được tràn/cắt.
4. **Thông báo chưa có trong bảng dịch** vẫn phải ra tiếng Việt (tiền tố "Lỗi hệ thống" + nội dung gốc) và không làm hỏng ghi log.
5. **Lỗi của file A không hiện dưới file B**, và lỗi lặp lại của cùng file/trang không tạo nhiều dòng.

---

### Task 1: ICD-10 không khớp qua xuống dòng và ngày tháng

**Files:**
- Modify: `hmu_recognizers.py:74` (`ICD_RE`)
- Test: `test_hmu_recognizers.py` (lớp mới `IcdProtectionTests`)

**Interfaces:**
- Consumes: `hmu_recognizers.protected_hits(text) -> list[(kind, start, end, text)]`
- Produces: `ICD_RE` mới; `protected_hits` không đổi chữ ký.

- [x] **Step 1: Viết test đỏ** — `test_letter_at_line_end_and_day_on_next_line_is_not_icd` (`'Điều dưỡng: Nguyễn Văn N\n15/04/2026'` → không có hit `ICD10`); `test_initial_followed_by_date_is_not_icd` cho `'N 15/04/2026'`, `'N 15-04'`, `'N 15 tháng 4'`; `test_real_icd_codes_still_protected` cho `'Chẩn đoán: C34'`, `'N15.0'`, `'C 34'` (cùng dòng), `'S46.0/ Rách chóp xoay'` → có hit `ICD10`.
- [x] **Step 2: Chạy** `.venv\Scripts\python.exe -X utf8 -m unittest test_hmu_recognizers.IcdProtectionTests -v` → FAIL ở hai test đầu.
- [x] **Step 3: Sửa `ICD_RE`**: khoảng trắng giữa chữ và số chỉ là `[ \t]*` (không xuống dòng) và thêm `(?!\s*(?:[/\-]\s*\d|th[aáàảãạ]ng\b))` sau phần số.
- [x] **Step 4: Chạy** lớp test trên + `test_hmu_recognizers` + `test_engine_safety` → PASS.

### Task 2: Toast dài không bị móp

**Files:**
- Modify: `ui/review.css:64-73` (`.pill-toast`, `.toast-container`), `ui/review.js` (`notify`)
- Test: `test_ui_batch.js` (assert thuộc tính DOM), kiểm bằng trình duyệt thật.

**Interfaces:** `notify(msg, type, duration)` giữ nguyên chữ ký; thêm click để đóng.

- [x] **Step 1: Test đỏ (Node)** — sau `notify('x'.repeat(300),'err')` phần tử toast có `title` = toàn bộ thông báo (để đọc khi bị rút gọn) và `onclick` đóng được.
- [x] **Step 2: CSS** — `.pill-toast`: `max-width:100%; box-sizing:border-box; border-radius:16px; line-height:1.45; white-space:pre-wrap; overflow-wrap:anywhere; max-height:45vh; overflow-y:auto`; `.toast-container`: bỏ `overflow-x:hidden`, đặt `width:min(440px,calc(100vw - 32px))`.
- [x] **Step 3: JS** — `notify`: gán `t.title=msg`, `t.onclick` đóng ngay.
- [x] **Step 4: Build + xem trên trình duyệt** với thông báo thật dài và tên file dài: không cắt chữ, không thanh cuộn ngang.

### Task 3: Việt hóa thông báo lỗi và nêu chỗ gây lỗi

**Files:**
- Modify: `error_pipeline.py` (`vi_message`, `record_error_event`), `engine.py` (`ReviewError`, `validate_redaction_regions`, `apply_review_to_page`, `_write_export_pair`, `export_case`), `delivery.py` (pending), `batch.py` (pending, `error`), `app.py` (trường `error` của HTTP handler, `run_task`)
- Test: `test_error_messages.py` (mới)

**Interfaces:**
- Produces: `error_pipeline.vi_message(text: str, where: dict | None = None) -> str`; `engine.ReviewError(ValueError)` với `.where: dict` (khóa tùy chọn: `page:int`, `kind:str`, `rect:list[float]`, `code:str`, `pages:list[int]`, `file:str`); `record_error_event` trả thêm `where` và `message_original`.
- Consumes: `record_error_event(...)` hiện có.

- [x] **Step 1: Test đỏ**
  - `test_clinical_overlap_message_names_page_region_and_code`: dựng job như `QcFeedbackTests.prepared_job`, bảo vệ vùng `N15` giao với đề xuất `SIGNATURE_IMAGE`; `engine.export(job)` ném `ReviewError`; `vi_message(str(e), e.where)` chứa `Trang 2`, `vùng ký`, `N15`, `bỏ chọn`; `e.where['file']` là tên file nguồn.
  - `test_unreviewed_pages_message_lists_pages`: `export(job, draft=False)` khi trang 1,3 chưa duyệt → chứa `Chưa duyệt hết`, `1, 3`, `bản nháp`.
  - `test_every_user_facing_raise_has_a_vietnamese_message`: quét AST các `raise ValueError/RuntimeError/Conflict(<chuỗi>)` trong `engine app batch delivery output_qc ocr_helper batch_worker batch_runtime`; thay `{…}` của f-string bằng `1`; mỗi chuỗi sau `vi_message` phải chứa chữ có dấu tiếng Việt.
  - `test_record_error_event_stores_vietnamese_message_and_original`: `record_error_event(None, ValueError('Empty PDF'), stage='X')['message']` bằng bản Việt và `message_original == 'Empty PDF'`.
- [x] **Step 2: Chạy** → FAIL (thiếu `ReviewError`, `vi_message`).
- [x] **Step 3: Cài `ReviewError` và các điểm raise** (giữ chuỗi gốc Anh): mở rộng `validate_redaction_regions(rects, protected_rects, pn, labels=None, texts=None)` truyền `kind`, `rect`, `code`; `_write_export_pair` thêm `where['file']=data.get('source_file')`; `export_case` thêm tên file theo `item['source_name']`.
- [x] **Step 4: Cài `vi_message`**: bảng `(regex, mẫu)` cho toàn bộ chuỗi quét được ở Step 1 + lỗi thư viện thường gặp (`cannot open broken document`, `[WinError 32]`, `Permission denied`); không khớp → `'Lỗi hệ thống: ' + text`.
- [x] **Step 5: Nối vào** `record_error_event` (message, root_cause), HTTP handler (`'error': record['message']`), `delivery.export_folder` và `batch.release_folder` (`reason`, thêm `where`), `batch` lỗi worker (`error`).
- [x] **Step 6: Chạy** `test_error_messages` + toàn bộ test Python; sửa các test bị ảnh hưởng bởi thông báo HTTP đổi sang tiếng Việt.

### Task 4: Danh sách file lỗi đúng file / đúng chỗ

**Files:**
- Modify: `ui/review.html` (thêm `<section id="fileIssues">` ngay dưới thanh công cụ trong `#workflow`), `ui/review.css`, `ui/review.js`
- Test: `test_ui_batch.js`, `test_ui_local_folder.js`

**Interfaces:**
- Produces (JS): `addFileIssue({file, page, message, index})`, `clearFileIssue(file)`, `renderFileIssues()`, `reportFileError(err, fallbackFile)`; trạng thái `fileIssues: Map<tên file, issue>`.
- Consumes: `err.detail.where` / `pending[].where` từ Task 3.

- [x] **Step 1: Test đỏ (Node)** — (a) `output(false)` thất bại với `detail={message:'…', source_file:'a.pdf', where:{page:2,file:'a.pdf'}}` → `#fileIssues` có một dòng chứa `a.pdf`, `Trang 2` và nút `Đến trang 2`; gọi lại cùng lỗi → vẫn một dòng; lỗi của `b.pdf` → dòng thứ hai riêng. (b) `exportFolder` trả `pending` có `where` → mỗi file một dòng với nút `Mở / duyệt`. (c) xuất thành công file `a.pdf` → dòng của `a.pdf` bị xóa.
- [x] **Step 2: Chạy** → FAIL.
- [x] **Step 3: Cài** các hàm trên; `output()` / `exportFolder()` / `showResult()` gọi `reportFileError` / `addFileIssue`; `clearFileIssue` khi xuất thành công và khi mở ca mới; đánh dấu `⚠` trước tên file trong `#caseFile`.
- [x] **Step 4: Build + kiểm trên trình duyệt** bằng ca thật `EMR_BA083…SoPhieu_8217938.pdf` (trang 2): bấm "Xuất PDF chính thức" → dòng lỗi đúng file/trang/vùng, tiếng Việt.

### Task 5: Hồi quy và báo cáo

- [x] Chạy toàn bộ `unittest` (13 module + test mới) và 4 file `test_ui_*.js`; ghi kết quả vào `KET_QUA_TEST_HANG_DOI/BAO_CAO_TEST_HANG_DOI.md` (mục "Đợt cải tiến 10/11").
- [x] Dựng lại ca `QuangVu_Dot2\...2510282657...` trong thư mục tạm: file thứ 28 hết `Clinical overlap on page 2`; đếm số file còn lỗi xuất nháp (trước: 2).
