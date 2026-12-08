# Kế hoạch & Checklist kiểm thử Chức năng + Hiệu năng

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Xác nhận toàn bộ luồng chức năng (mở ca, hàng đợi, duyệt, xuất, QC, bàn giao, cập nhật) và đo hiệu năng (server, OCR, batch, UI) của bản hiện tại sau khi sửa lỗi nhân bản phím tắt.

**Architecture:** Ba tầng kiểm thử: (1) test tự động có sẵn (Python `unittest` + Node `test_ui_*.js`), (2) kiểm thử thủ công/trình duyệt trên `http://127.0.0.1:8765` theo checklist, (3) benchmark trong `benchmarks/` so với mốc đã ghi trong `benchmarks/README.md`.

**Tech Stack:** Python 3.12 (.venv), PyMuPDF 1.26.6, pypdf 6.10.0, SQLite WAL, Node 24 (`node:vm` mock DOM), trình duyệt Edge/Chrome.

**Spec:** `README.md`, `HUONG_DAN_SU_DUNG.md`, `benchmarks/README.md`.

## Global Constraints

- Chạy 100% offline; không gửi dữ liệu bệnh án ra ngoài, không đưa PDF thật vào repo (chỉ dưới `HMU_JOBS/` đã ignore).
- Mọi lệnh Python chạy bằng `.venv\Scripts\python.exe -X utf8` (tránh `UnicodeEncodeError` cp1252 trên console Windows).
- Dữ liệu thật chỉ dùng thư mục job mới mỗi lần đo; không chạy profiler song song khi đo thời gian.
- Bản xuất phải là PDF phẳng ≥ 200 DPI, không metadata/annotation/bookmark/attachment/text layer.
- Mốc hiệu năng tham chiếu: mẫu thật 71 trang 127.8–170.4 s (≈180–240 s/100 trang); OCR 71 trang median 49.7 / 32.0 / 21.9 s với 1/2/4 worker; RAM đỉnh ≈ 697 MiB với 4 worker.

## Review Focus

1. **UI để lâu (≥ 10 phút) ở tab Hàng đợi** — số node DOM và số `.kbd-hint` mỗi nút phải không đổi (lớp lỗi vừa sửa: `pollBatch` 2 s gọi `syncShortcutHints`).
2. **Tên tệp/đường dẫn tiếng Việt có dấu, có khoảng trắng** — mở, xử lý, xuất, giữ đúng tên gốc.
3. **Đổi ca/đổi chế độ khi đang `dirty` hoặc `working`** — phải chặn hoặc lưu trước, không mất vùng khoanh.
4. **Server bị tắt giữa chừng (offline modal) rồi bật lại** — phím tắt bị khoá khi modal mở, F5 khôi phục đúng tác vụ.
5. **PDF hỏng / có mật khẩu / 0 trang / scan thuần ảnh** — báo lỗi rõ (category, stage), không treo hàng đợi.

---

### Task 0: Sửa lỗi phím tắt tự nhân lên (ĐÃ LÀM — chỉ để đối chiếu)

**Files:**
- Modify: `ui/review.js` — `removeChildKbd(btn)`
- Rebuild: `review.html` (`ui/build_review.py`)
- Test: `test_ui_shortcuts.js` (khối "Regression: real DOM `children` is an HTMLCollection")

**Root cause:** `removeChildKbd` kiểm `Array.isArray(btn.children)`; trên DOM thật `children` là `HTMLCollection` nên hàm return ngay, không xoá badge cũ. `pollBatch` (2 s) → `renderBatch` → `syncShortcutHints` append thêm 1 `<kbd>` mỗi chu kỳ. Mock DOM dùng Array nên test cũ không bắt được.

- [x] Test hồi quy fail (5 badge sau 5 lần sync) → sửa → pass.
- [x] 4/4 file `test_ui_*.js` pass; `test_app` 57/58 (lỗi còn lại `WinError 32` khoá file SQLite tạm, không liên quan).
- [x] Trình duyệt thật: 10 lần sync + 5 s polling → mỗi nút đúng 1 badge.

---

### Task 1: Chạy toàn bộ test tự động (baseline)

**Files:** tất cả `test_*.py`, `test_ui_*.js` ở thư mục gốc.

- [ ] **Step 1: UI (Node)**
  Run: `for %f in (test_ui_*.js) do node %f`
  Expected: mỗi file in dòng `PASS` / `ALL CHECKS PASSED`, exit 0.
- [ ] **Step 2: Python unit/integration**
  Run: `.venv\Scripts\python.exe -X utf8 -m unittest test_app test_batch test_batch_manage test_batch_runtime test_batch_worker test_engine_safety test_hmu_recognizers test_ocr_safety test_output_qc test_round2 test_updater test_workflow`
  Expected: `OK`. Ghi lại mọi lỗi; phân loại "môi trường Windows" (WinError 32, encoding) vs "lỗi thật".
- [ ] **Step 3: Test chậm / dữ liệu thật** (`test_speed`, `test_real_workspace_e2e`, `test_benchmark_*`) chạy riêng, ghi thời gian.
- [ ] **Step 4: Kiểm `review.html` khớp nguồn**
  Run: `.venv\Scripts\python.exe -X utf8 -m unittest test_app -k review`
  Expected: test so `render_review()` với `/` pass (nhắc: sửa `ui/*` phải chạy `ui/build_review.py`).
- [ ] **Step 5: Xử lý `WinError 32` trong `test_preclone_on_batch_enqueue_and_open_path`** — xác định có đóng kết nối SQLite/worker trước khi `TemporaryDirectory` dọn không; nếu chỉ là cleanup thì ghi nhận là nợ test, không chặn phát hành.

---

### Task 2: Checklist chức năng thủ công trên trình duyệt

Mỗi mục: **Thao tác → Kỳ vọng**. Đánh `[x]` khi đạt, ghi ảnh/ghi chú khi lỗi.

**2.1 Khởi động & Workspace**
- [ ] `MO_CONG_CU.bat` → mở `127.0.0.1:8765`, header hiện đúng phiên bản (không còn "Phiên bản: ...").
- [ ] Tạo/Kết nối Workspace `HMU_Dot1_TimMach` → tạo `Data_Root` và `Data_Deidentified` ngoài Desktop, nhãn đổi từ "Chưa kết nối".
- [ ] Tên workspace không hợp lệ (`../x`, ký tự `<>:"|?*`, rỗng) → bị từ chối, không tạo thư mục.
- [ ] "Quét toàn bộ Data_Root" → đưa đúng số PDF vào hàng đợi, bỏ qua file không phải PDF.

**2.2 Phím tắt (Review Focus #1, #4)**
- [ ] Mỗi nút có đúng **1** badge phím; để tab Hàng đợi mở 10 phút → vẫn 1 badge.
- [ ] Chế độ Mở ca: `Space`, `Q`, `W`; toàn cục `1`, `2`, `3`; `` ` `` ẩn/hiện bảng; `Esc` thoát ô nhập.
- [ ] Chế độ Duyệt ca: các phím A-S-D-F + Space thực hiện đúng nút, nút bị disabled thì phím không làm gì.
- [ ] `Ctrl+S` lưu; phím không kích hoạt khi đang gõ trong input/textarea.
- [ ] Modal offline/audit/update mở → phím tắt bị chặn; `Esc` đóng modal.
- [ ] Badge chế độ đổi đúng: "Mở ca" / "Hàng đợi" / "Duyệt ca".

**2.3 Mở ca đơn (Ca đang mở)**
- [ ] Chọn tệp PDF → xử lý → hiện canvas trang 1 với đề xuất vùng PHI.
- [ ] Nhập đường dẫn PDF hoặc thư mục cùng ca → mở được nhiều PDF, điều hướng file trước/sau.
- [ ] Mã nghiên cứu (`HMU_CASE_0001`) được dùng cho tên đầu ra.
- [ ] Đường dẫn tiếng Việt có dấu/khoảng trắng (Review Focus #2).
- [ ] PDF hỏng / có mật khẩu / 0 trang / scan thuần ảnh (Review Focus #5) → thông báo lỗi có `category`, `stage`; app vẫn dùng được.

**2.4 Duyệt trên Canvas**
- [ ] Zoom in/out, pan; khoanh thêm vùng, sửa bounding box, đổi nhãn, xoá nhầm/phục hồi.
- [ ] "Đã duyệt trang này" chuyển trang; chỉ số trang/tiến độ cập nhật.
- [ ] Auto-save; F5 giữa chừng → `resumeTask` khôi phục đúng trang và vùng.
- [ ] Đổi ca/chế độ khi `dirty` → hỏi/lưu trước (Review Focus #3); đóng tab khi `dirty|working` → cảnh báo `beforeunload`.

**2.5 Hàng đợi (Batch)**
- [ ] Enqueue nhiều file, trạng thái đi qua QUEUED → PREPARING → … → sẵn sàng duyệt; cập nhật mỗi 2 s.
- [ ] File trùng nội dung → DUPLICATE, nút "Mở bản gốc" đúng.
- [ ] Pause / Resume / Cancel / Retry / Reprocess / Delete (đơn và chọn nhiều).
- [ ] Mở duyệt một file trong khi file khác đang PREPARING.
- [ ] Bộ lọc trạng thái, đếm "đã chọn" đúng.

**2.6 Xuất, QC, bàn giao**
- [ ] Xuất ca → PDF phẳng: không text layer (`pypdf` extract rỗng), không metadata/annotation/bookmark/attachment, DPI ≥ 200.
- [ ] Vùng đã khoanh trắng hoàn toàn; vùng lâm sàng không bị che (so ROI).
- [ ] `QC.json` sinh ra; cảnh báo rò rỉ chặn release; resolve finding hoạt động.
- [ ] Export folder giữ tên file gốc; `exports/<export_id>/` bất biến, xuất lại tạo thế hệ mới.
- [ ] Audit modal hiển thị đúng bảng kiểm.

**2.7 Phiên bản & Cập nhật**
- [ ] Kiểm tra cập nhật, danh sách Tags/Commits, cập nhật lên bản mới nhất, chuyển phiên bản chọn, rollback → server restart (exit 42) và trang tự reload.
- [ ] Không có mạng → báo lỗi thân thiện, không hỏng bản đang chạy.

---

### Task 3: Kiểm thử hiệu năng

**Files:** `benchmarks/*.py`, kết quả ghi vào `benchmarks/results/<ngày>_*.json` (đã ignore).

- [ ] **Step 1: Benchmark tổng hợp (synthetic)**
  Run: `.venv\Scripts\python.exe -X utf8 benchmarks\benchmark_workflow.py --output benchmarks\results\2026-11-09_timing.json --runs 3`
  Then: `.venv\Scripts\python.exe -X utf8 benchmarks\compare_measurements.py benchmarks\results\FINAL_timing.json benchmarks\results\2026-11-09_timing.json benchmarks\results\2026-11-09_vs_FINAL.json`
  Expected: không nhóm nào chậm > 10% so với `FINAL_timing.json` (trừ khi có lý do ghi rõ).
- [ ] **Step 2: Luồng thật 71 trang** (dữ liệu riêng, `HMU_JOBS/`)
  Run: `benchmarks\benchmark_real_workflow.py <source.pdf> --root HMU_JOBS\acceptance_20261109 --review-job <reference> --output HMU_JOBS\acceptance_20261109.json --runs 3`
  Expected: mỗi lần tổng 127.8–170.4 s; báo từng tổng, median, max, RAM đỉnh lấy mẫu.
- [ ] **Step 3: OCR worker sweep**
  Run: `benchmarks\ocr_worker_sweep.py benchmarks\results\2026-11-09_workers.json 71 3 1,2,4 <source.pdf> <prerender-dir>`
  Expected: median gần 49.7 / 32.0 / 21.9 s; bản đồ OCR giống hệt giữa các số worker; RAM đỉnh ≤ ~700 MiB.
- [ ] **Step 4: Batch throughput**
  Run: `benchmarks\benchmark_batch.py --manifest <private.json> --destination <thư-mục-mới> --jobs 2 --ocr-workers 1 --render-workers 1`
  Expected: báo `exported_files_per_hour`, `machine_clear_files_per_hour`; không file nào kẹt trạng thái.
- [ ] **Step 5: Lưu (save) HTTP**
  Run: `benchmarks\benchmark_save.py` → so với `results/SAVE_timing.json`.
- [ ] **Step 6: Hiệu năng UI (trình duyệt, DevTools Performance/Memory)**
  - Để tab Hàng đợi với ≥ 50 dòng mở 10 phút: `document.querySelectorAll('*').length` và JS heap không tăng tuyến tính (chênh < 5%).
  - Mỗi chu kỳ `pollBatch` (2 s): `renderBatch` < 50 ms, không long task > 100 ms.
  - Đổi trang trên canvas PDF 100 trang: thời gian hiển thị trang < 500 ms (p95 trên 20 lần).
  - Phím tắt phản hồi (keydown → flash `kbd-active`) < 100 ms.
- [ ] **Step 7: Độ bền** — hàng đợi 100 file chạy liên tục; kill worker giữa chừng → supervisor phục hồi, không mất trạng thái, SQLite không lỗi khoá.

---

### Task 4: Tổng hợp báo cáo

- [ ] Bảng: hạng mục / đạt / lỗi / mức độ (Chặn, Cao, Trung bình, Thấp) / ảnh-log.
- [ ] Số liệu hiệu năng so với mốc; ghi rõ máy đo (CPU, RAM, ổ đĩa, nguồn điện — laptop đang dùng pin sẽ chậm hơn).
- [ ] Danh sách lỗi mới → mở task sửa riêng (mỗi lỗi một test hồi quy trước khi sửa).
