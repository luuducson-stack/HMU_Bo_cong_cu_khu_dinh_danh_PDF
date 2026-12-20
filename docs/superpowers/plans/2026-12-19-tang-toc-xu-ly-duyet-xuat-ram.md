# Tăng tốc xử lý, duyệt, xuất và tối ưu RAM — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Làm nhanh bốn phần (xử lý file, duyệt, xuất, RAM và số file chạy cùng lúc) bằng cách sửa đúng các điểm nghẽn đã đo, không đổi kết quả che và không phá kiến trúc `hmu/`.

**Architecture:** Giữ nguyên gói `hmu/` và các cổng kiểm tra của đợt tổ chức lại. Mỗi task sửa một điểm nghẽn đã đo trong spec §3. Task nào cũng phải:

- viết test trước (ưu tiên test đếm số lần gọi, cho kết quả ổn định);
- giữ `PARITY OK`;
- đo A/B với cây `d9d4b39` trong cùng phiên.

**Tech Stack:** Python 3.10–3.12, PyMuPDF 1.26.6, pypdf 6.10.0, http.server thư viện chuẩn, JS thuần (test UI chạy bằng Node), Playwright (qua MCP) cho kiểm thử đầu-cuối.

**Spec:** `docs/superpowers/specs/2026-12-19-tang-toc-xu-ly-duyet-xuat-ram-design.md`

**Nhánh:** `perf/tang-toc`, tách từ `refactor/hmu-package` tại `d9d4b39`.

## Global Constraints

- Thư viện chạy chỉ gồm `pymupdf==1.26.6` và `pypdf==6.10.0`. `requirements.txt` không đổi. Không thêm numpy, PIL hay bất kỳ gói nào khác.
- Python 3.10–3.12: không dùng cú pháp mới hơn 3.10.
- Giữ bố cục `hmu/`. Chỉ `hmu/system` và `hmu/ocr` được rẽ nhánh theo hệ điều hành. Không có vòng import ở cấp module. Mọi module `hmu` mới đều có docstring. `tests/test_architecture.py` phải xanh.
- Không đụng `app.py`, 12 file vỏ ở thư mục gốc và `MO_CONG_CU.bat`.
- Đề xuất che và ảnh trang đầu ra giống hệt bản trước: mỗi task phải in `PARITY OK`. Báo cáo audit Markdown giống từng byte sau khi đã chuẩn hoá mã job, ngày giờ và đường dẫn (cổng G9).
- Ảnh trang vẫn gửi với `Cache-Control: no-store`. Nạp sẵn chỉ được giữ trong bộ nhớ của tab.
- Chỉ dùng dữ liệu tổng hợp. Không mở `C:\Users\Admin\Desktop\QuangVu_dot*` hay bất kỳ thứ gì trong `HMU_JOBS`, trừ `HMU_JOBS/parity/`.
- Quy tắc patch trong test: patch tên ở module tra cứu nó lúc chạy. Hàm của `hmu.system` luôn được gọi dạng `system.X`.
- Git:
  - commit bằng `git -c user.name="Claude" -c user.email="noreply@anthropic.com" commit`;
  - không push, không hợp nhánh, không đổi cấu hình git;
  - không rebase qua `8c7c0cf`.
- Subagent không được tự gọi subagent khác.
- Test mới:
  - nằm trong `tests/perf/` và import dạng `from perf.counters import count_calls`, vì `tests/` là thư mục gốc của lần discover (không có `tests/__init__.py`);
  - test nào gọi `pipeline.prepare` trên file có trang scan hay ảnh (`scan`, `mixed`, `largephoto`, `large`) phải bọc bằng `fakes.patch_prepare_ocr(...)`, không để chạy OCR thật. Cổng G4 sẽ bắt lỗi này.
- Phần chạy Playwright (Task 10 Step 5 và Task 14 Step 2) do người điều phối chạy, vì công cụ trình duyệt nằm ở phiên điều phối. Implementer viết kịch bản, dựng dữ liệu và bật hai server (cũ ở 8801, mới ở 8802), rồi báo lại; người điều phối chạy kịch bản và trả số đo.

## Cổng kiểm tra (gates)

`$PY` là `.venv/Scripts/python.exe`. Chạy từ thư mục gốc repo.

| Cổng | Lệnh | Đạt khi |
|---|---|---|
| G1 | `$PY -X utf8 -m unittest discover -s tests` | `OK (skipped=1)`, và số test = 769 cộng số test mới đã thêm. Từ Task 1 số này gồm cả `tests/perf` |
| G2 | `for f in tests/test_ui_*.js; do node "$f" \|\| exit 1; done` | mã thoát 0 |
| G3 | `$PY -X utf8 benchmarks/parity.py snapshot HMU_JOBS/parity/after.json && $PY -X utf8 benchmarks/parity.py compare HMU_JOBS/parity/baseline2.json HMU_JOBS/parity/after.json` | in `PARITY OK`. `baseline2.json` do Task 1 tạo, có thêm audit |
| G4 | `$PY -X utf8 benchmarks/real_ocr_tests.py tests HMU_JOBS/parity/real_ocr_after.txt && diff HMU_JOBS/parity/real_ocr_before.txt HMU_JOBS/parity/real_ocr_after.txt` | `diff` không in gì. Chỉ có nghĩa khi G1 xanh |
| G5 | `$PY -m ruff check hmu app.py tests benchmarks` | không có lỗi mới so với `d9d4b39` |
| G8 | `$PY -X utf8 benchmarks/benchmark_workflow.py --source-dir HMU_JOBS/parity/tree_d9d4b39 --cases <ca của task> --runs 3 --output HMU_JOBS/parity/perf_A_T<n>.json`, rồi chạy đúng lệnh đó nhưng bỏ `--source-dir` và ghi ra `perf_B_T<n>.json`, rồi `$PY -X utf8 benchmarks/compare_measurements.py HMU_JOBS/parity/perf_A_T<n>.json HMU_JOBS/parity/perf_B_T<n>.json HMU_JOBS/parity/perf_cmp_T<n>.json` | Đạt mục tiêu của task, và không ca nào chậm hơn 10%. Nếu một ca lệch trong khoảng ±15%, đo lại theo thứ tự B rồi A và lấy kết quả tốt hơn cho mỗi bên. Chạy nền vì có thể mất hơn 10 phút |
| G9 | đi kèm G3 (audit nằm trong `baseline2.json`) | `PARITY OK` |

Mỗi task kết thúc bằng G1, G2, G3, G4, G5. Task nào có mục "Mục tiêu đo" thì chạy thêm G8.

## Review Focus

Năm loại tình huống mà spec ngầm đòi hỏi nhưng chưa có test nào phủ:

1. **Bộ nhớ đệm chữ trả dữ liệu cũ sau khi trang bị sửa.** Phần chứng minh watermark dùng `update_stream` để xoá rồi khôi phục luồng nội dung. Nếu cache còn giữ chữ cũ thì đề xuất sai. Kỳ vọng: kết quả với cache giống hệt khi không có cache. Test nằm ở Task 3.
2. **Lệch số thực khi bỏ `fitz.Rect`.** `fz_union_rect` tính bằng float 32 bit, còn Python tính bằng float 64 bit, nên khung chữ có thể lệch 0,001. Kỳ vọng: kết quả đã làm tròn giống từng số so với cách cũ. Test so với bản cài đặt cũ giữ làm chuẩn, nằm ở Task 4.
3. **Nạp sẵn hiện nhầm trang của file khác.** Đây là lỗi nhầm bệnh nhân. Kỳ vọng: khoá cache gồm `job_id`, `revision` và số trang; đổi file hay đổi revision thì cache bị xoá. Test nằm ở Task 10.
4. **Ước RAM quá thấp cho file scan lớn,** khiến máy chạy quá nhiều file cùng lúc và phải dùng swap. Kỳ vọng: với 71 trang scan và 4 luồng OCR, mức ước ≥ 697 MiB (đỉnh đo trên file thật, ghi trong `benchmarks/README.md`). Test nằm ở Task 12.
5. **PDF trung gian to ra khi hạ mức `garbage`.** File này nằm trong job, và có chỗ đọc cả file vào RAM (`hmu/batch/workspace.py:360`). Kỳ vọng: không lớn hơn 1,5 lần file nguồn trên bộ dữ liệu. Test nằm ở Task 2.

## Giao việc cho subagent

| Vai | Model | Effort |
|---|---|---|
| Implementer của mỗi task | Sonnet 5.5 (`model: sonnet`) | `xhigh` (người dùng yêu cầu "extra") |
| Reviewer của mỗi task | Sonnet 5.5 | `xhigh` |
| Sửa lỗi vòng 1–3 | gửi tiếp cho đúng implementer đó (SendMessage) | |
| Sửa lỗi vòng 4–5 | Opus 5.5 | |
| Review toàn nhánh cuối | Opus 5.5 theo skill SDD; người dùng có thể đổi sang Sonnet 5.5 | |

Các task chạy **lần lượt**, mỗi lúc một implementer. Task 2–9 cùng sửa `pipeline.py`, `text.py`, `watermark.py` và `export.py`, nên không chạy song song được. Task 10–13 độc lập với nhau, nhưng vẫn chạy lần lượt để các cổng đơn giản.

Mỗi lần giao việc, implementer nhận:

- đường dẫn brief của task (do `scripts/task-brief` tách ra);
- Global Constraints và bảng cổng;
- con trỏ tới số đo mốc (`HMU_JOBS/parity/perf_baseline.md`, tạo ở Task 1);
- đường dẫn file báo cáo.

---

### Task 1: Mốc đo, cổng audit, thư mục `tests/perf` và `tests/e2e`

**Subagent:** Sonnet 5.5, effort xhigh.

**Files:**
- Modify: `benchmarks/benchmark_workflow.py` (dict `cases` ở dòng 247–259)
- Modify: `benchmarks/parity.py`
- Create: `tests/perf/__init__.py`, `tests/perf/counters.py`, `tests/perf/test_counters.py`
- Create: `tests/e2e/README.md`, `tests/e2e/perf_load_api.js`, `tests/e2e/perf_single.js`, `tests/e2e/perf_batch.js`, `tests/e2e/func.js`, `tests/e2e/ui.js`, `tests/e2e/make_data.py`, `tests/e2e/diff_func.py`
- Create (không commit, git bỏ qua): `HMU_JOBS/parity/tree_d9d4b39/`, `HMU_JOBS/parity/baseline2.json`, `HMU_JOBS/parity/perf_baseline.md`

**Interfaces:**
- Produces:
  - `tests/perf/counters.py::count_calls(target: str, by_page: bool = False) -> ContextManager[Counter]`: đếm số lần gọi một hàm. Bọc hàm thật chứ không thay thế.
    - Với `by_page=True` (dùng cho method của `fitz.Page`), đếm theo `self.number`.
    - Ngược lại, đếm dưới khoá `'total'`.
    - Lưu ý: module nào đã `from x import f` thì không bị đếm. Test dùng hàm này phải patch đúng tên mà code tra cứu lúc chạy.
  - Các ca mới `watermark30: (30, 'watermark')` và `native300: (300, 'native')` trong `benchmark_workflow.py`.
  - `parity.py snapshot` có thêm cờ `--source-dir DIR` (chạy code của cây khác). Mỗi file trong bản ghi có thêm khoá `audit_sha256`, là sha256 của báo cáo audit đã thay mã job, ngày giờ và đường dẫn bằng ký hiệu cố định.

- [ ] **Step 1: Viết test cho `count_calls`.** Đặt ở `tests/perf/test_counters.py`, trên một PDF tổng hợp 3 trang:
  ```python
  with count_calls('fitz.Page.get_textpage', by_page=True) as c:
      for p in doc: p.get_text('words'); p.get_text('words')
  assert c == {0: 2, 1: 2, 2: 2}
  with count_calls('json.loads') as c:
      json.loads('1'); json.loads('2')
  assert c == {'total': 2}
  ```
- [ ] **Step 2:** Chạy `$PY -X utf8 -m unittest discover -s tests -p "test_counters.py"`. Kỳ vọng FAIL vì chưa có module.
- [ ] **Step 3:** Cài `count_calls` bằng cách `patch.object` hàm thật, bọc lại và đếm theo `self.number`. Tạo `tests/perf/__init__.py` rỗng, có docstring.
- [ ] **Step 4:** Chạy lại Step 2, kỳ vọng PASS. Chạy G1 và xác nhận số test tăng đúng 1, tức là `tests/perf` đã được discover.
- [ ] **Step 5: Audit trong parity.** Thêm `audit_sha256` và `--source-dir` vào `parity.py`. Chạy `snapshot` hai lần liên tiếp trên cây hiện tại, rồi `compare`: phải in `PARITY OK`. Nếu không, phần chuẩn hoá chưa đủ; sửa tới khi đạt.
- [ ] **Step 6: Cây mốc.**
  - `git archive d9d4b39 | tar -x -C HMU_JOBS/parity/tree_d9d4b39`
  - `$PY -X utf8 benchmarks/parity.py snapshot --source-dir HMU_JOBS/parity/tree_d9d4b39 HMU_JOBS/parity/baseline2.json`
  - So `baseline2.json` với một snapshot của cây hiện tại: phải in `PARITY OK`.
- [ ] **Step 7: Số đo mốc.** Chạy `benchmark_workflow.py --source-dir HMU_JOBS/parity/tree_d9d4b39 --cases native150,native300,scan50,vector20,watermark10,watermark30,case50,largephoto2 --runs 3 --output HMU_JOBS/parity/perf_baseline.json`. Chạy nền, `watermark30` dự kiến hơn 2 phút mỗi lần. Ghi bảng trung vị `prepare`/`export`/RSS vào `perf_baseline.md`. Ghi thêm số lần `get_textpage` mỗi trang cho từng ca, đếm bằng `count_calls` trong một script tạm không commit.
- [ ] **Step 8: `tests/e2e`.**
  - Chép các kịch bản Playwright từ `.playwright-mcp/`.
  - Gộp cặp `_old`/`_new` thành một file. Cổng và nhãn lấy từ một hằng `TARGETS = {old: 8801, new: 8802}` ở đầu file; hàm nhận `page` như cũ.
  - Đường dẫn dữ liệu đọc từ hằng `DATA_DIR` ở đầu file.
  - `README.md` ghi: cách dựng dữ liệu bằng `make_data.py`, cách chạy hai server, cách chạy qua Playwright MCP (`browser_run_code_unsafe` với `filename`), và cách so bằng `diff_func.py`.
  - Không thêm thư viện Node.
- [ ] **Step 9:** Chạy G1–G5.
- [ ] **Step 10: Commit.** `git add benchmarks tests/perf tests/e2e`, rồi commit với message `test: perf counters, audit parity, e2e scripts; perf baseline cases`.

**Xong khi:**
- G1–G5 xanh;
- `baseline2.json` và `perf_baseline.md` có trong `HMU_JOBS/parity/`;
- báo cáo của implementer chép lại bảng mốc.

---

### Task 2: PDF trung gian lưu không qua bước dọn rác chậm

**Subagent:** Sonnet 5.5, effort xhigh.

**Files:**
- Modify: `hmu/detect/pipeline.py::_write_working_pdf` (dòng 564–574)
- Create: `tests/perf/test_working_pdf.py`

**Interfaces:** không đổi chữ ký. `_write_working_pdf(source, job) -> (Path, watermarks)`.

- [ ] **Step 1: Viết test** trong `tests/perf/test_working_pdf.py`:
  - `test_save_not_dominated_by_garbage_collection`: dựng `build_pdf` loại `watermark` 6 trang. Thời gian `_write_working_pdf` ≤ 5 lần thời gian `doc.save(path, garbage=0, deflate=True)` trên cùng tài liệu, đo trong cùng tiến trình. Với code cũ tỉ lệ này khoảng 85 lần (17 s so với 0,2 s); với `garbage=1` khoảng 1 lần. Đo tỉ lệ thay vì số giây tuyệt đối để máy chậm không làm test sai. (Lưu ý: thời gian của `garbage=4` tăng nhanh hơn tuyến tính chứ không đúng bình phương: 17 s cho 6 trang, 129 s cho 30 trang. Vì vậy không dùng phép so 6 trang với 24 trang, phép đó không đỏ trên code cũ.)
  - `test_working_pdf_size_bounded`: trên 4 loại `native`, `vector`, `watermark`, `scan`, kích thước `working_private.pdf` ≤ 1,5 lần kích thước file nguồn.
  - `test_working_pdf_renders_same`: ảnh trang (dpi 72, sha256 của `samples`) giống hệt khi lưu bằng `garbage=4`.
- [ ] **Step 2:** Chạy test, kỳ vọng `test_save_not_dominated_by_garbage_collection` FAIL (mất khoảng 20 giây).
- [ ] **Step 3: Chọn tham số `save`.** Đo `garbage` ở các mức 1, 2, 3, có và không có `use_objstms=1`, trên 4 loại file. Ghi bảng thời gian và kích thước vào báo cáo. Chọn mức nhanh nhất mà vẫn qua cả 3 test. Số đo nháp ở spec §3: `garbage=1` lưu watermark 30 trang trong 0,48 s. Ghi một dòng chú thích lý do ngay trên dòng `save`.
- [ ] **Step 4:** Chạy test, kỳ vọng PASS.
- [ ] **Step 5:** Chạy G1–G5. Chạy G8 với `--cases watermark10,watermark30,vector20`.
- [ ] **Step 6: Commit** với message `perf(prepare): working PDF save without the slow garbage pass`.

**Mục tiêu đo:**
- `watermark30`, `prepare`: nhanh gấp ít nhất 10 lần ngay sau task này.
- Không ca nào chậm hơn 10%.

---

### Task 3: Mỗi trang chỉ trích chữ một lần cho bộ phát hiện

**Subagent:** Sonnet 5.5, effort xhigh.

**Files:**
- Modify: `hmu/pdf/text.py` (thêm hàm)
- Modify: các lời gọi `get_text('words')`, `get_text('dict', ...)` và `get_text('text')` trên trang chỉ đọc, trong:
  - `hmu/detect/page_rules.py` (dòng 86, 299, 641, 803)
  - `hmu/detect/names.py`
  - `hmu/detect/signatures.py`
  - `hmu/detect/pipeline.py:582`
- Create: `tests/perf/test_text_cache.py`

**Interfaces:**
- Produces trong `hmu/pdf/text.py`:
  - `page_words(page) -> list[tuple]`: kết quả giống hệt `page.get_text('words')`.
  - `page_dict(page) -> dict`: kết quả giống hệt `page.get_text('dict', flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)`.

  Cả hai dựng một `TextPage` cho mỗi trang (`page.get_textpage(flags=...)` rồi truyền `textpage=`), và nhớ theo **đối tượng trang** bằng `weakref.WeakKeyDictionary`.
  - Nếu `fitz.Page` không nhận weakref, gắn kết quả lên chính đối tượng trang qua một thuộc tính riêng.
  - Không nhớ theo số trang. Hai tài liệu khác nhau luôn là hai đối tượng trang khác nhau, và test `test_cache_not_shared_across_documents` kiểm điều đó.
  - `doc[i]` gọi hai lần sẽ cho hai đối tượng khác nhau và cache trượt. Điều đó chấp nhận được; `prepare` truyền cùng một đối tượng trang cho các luật trên trang đó.
- Consumes: `count_calls` từ Task 1.
- **Cấm:**
  - dùng cache trong `hmu/pdf/watermark.py`, `hmu/pdf/redact.py` và `hmu/pdf/export.py`, vì ba file này sửa trang;
  - dùng cache ở bất kỳ chỗ nào chạy sau `update_stream`, `apply_redactions` hay `clean_contents` trên cùng một đối tượng trang.

- [ ] **Step 1: Viết test.**
  - `test_textpage_builds_per_page`: chạy `pipeline.prepare` trên `native` 10 trang và `vector` 10 trang trong `count_calls('fitz.Page.get_textpage', by_page=True)`. Mỗi trang ≤ 4 lần; mốc hiện tại khoảng 19 lần.
  - `test_cache_matches_direct`: trên 4 loại file, `page_words(p) == p.get_text('words')` và `page_dict(p) == p.get_text('dict', flags=...)`.
  - `test_cache_not_shared_across_documents`: hai tài liệu khác nhau, cùng trang 0, cho ra hai kết quả khác nhau.
  - `test_cache_not_used_by_page_mutators`: mã nguồn `hmu/pdf/watermark.py`, `redact.py` và `export.py` không chứa chuỗi `page_words` hay `page_dict`. Kiểm bằng cách đọc file.
- [ ] **Step 2:** Chạy test, kỳ vọng `test_textpage_builds_per_page` FAIL.
- [ ] **Step 3: Cài.** Đổi lần lượt từng lời gọi trong các file của mục Files. Sau mỗi file, chạy G3.
- [ ] **Step 4:** Chạy test, kỳ vọng PASS.
- [ ] **Step 5:** Chạy G1–G5. Chạy G8 với `--cases native150,vector20,watermark10`.
- [ ] **Step 6: Commit** với message `perf(detect): one text extraction per page`.

**Mục tiêu đo:** `vector20`, `prepare` nhanh thêm ít nhất 15% so với sau Task 2.

---

### Task 4: Toán khung chữ bằng số thực thay cho `fitz.Rect`

**Subagent:** Sonnet 5.5, effort xhigh.

**Files:**
- Modify: `hmu/pdf/text.py::span_rects` và `combine_page_maps`
- Modify: `hmu/detect/names.py::_name_boxes_connected`
- Modify: `hmu/detect/signatures.py::clip_text_masks_to_grid`
- Modify: `hmu/jobs/audit.py` (hàm lồng `boxes` trong `build_review_markdown`)
- Create: `tests/perf/test_rect_math.py`

**Interfaces:** chữ ký không đổi; giá trị trả về giống hệt từng số.

- [ ] **Step 1: Viết test.**
  - Chép nguyên văn `span_rects` hiện tại vào file test, đặt tên `_span_rects_reference`.
  - `test_span_rects_identical`: so trên mọi trang của 4 loại file tổng hợp, mọi khoảng `(a, b)` theo từng từ và từng dòng; cộng thêm 5000 khoảng ngẫu nhiên với `random.seed(7)`. Đòi `span_rects(...) == _span_rects_reference(...)`.
  - Làm tương tự cho `boxes` trong audit.
  - `test_span_rects_fast`: trang `native` có 2000 ký tự, 1000 lần gọi `span_rects` theo từ mất ≤ 0,5 lần thời gian của bản reference.
- [ ] **Step 2:** Chạy test; reference test PASS ngay, còn `test_span_rects_fast` FAIL.
- [ ] **Step 3: Cài.** Gộp khung bằng `min`/`max` trên số thực của Python. Nếu `test_span_rects_identical` lệch ở chữ số thứ ba, mô phỏng float 32 bit cho đúng chỗ MuPDF làm tròn: `struct.unpack('f', struct.pack('f', v))[0]`. Ghi một dòng chú thích vì sao. Phải giữ đúng ngữ nghĩa của `|=` (`fz_union_rect`): khung rỗng (`x0 >= x1` hoặc `y0 >= y1`) bị bỏ qua khi gộp, và khung đầu tiên của một dòng chỉ gộp với khung kế khi đúng điều kiện `r.x0 - last.x1 <= max(12, r.height)`. Thêm vào test một ca có ký tự rộng bằng 0 (khung rỗng) ở đầu, giữa và cuối dòng.
- [ ] **Step 4:** Chạy test, kỳ vọng PASS. Chạy G3; cổng này bao gồm audit (G9).
- [ ] **Step 5:** Chạy G1–G5. Chạy G8 với `--cases native150,native300,vector20`.
- [ ] **Step 6: Commit** với message `perf(detect): rectangle math on floats`.

**Mục tiêu đo:** sau Task 3 và Task 4, `native150`, `prepare` nhanh gấp ít nhất 2 lần so với mốc.

---

### Task 5: Ảnh xem trước và báo cáo audit khi `prepare`

**Subagent:** Sonnet 5.5, effort xhigh.

**Files:**
- Modify: `hmu/pdf/render.py::save_preview`
- Modify: `hmu/detect/pipeline.py` (gọi `save_preview` ở dòng 518; `_finish` ở dòng 758–762)
- Modify: `hmu/jobs/audit.py` nếu cần
- Create: `tests/perf/test_preview_audit.py`

**Interfaces:** `save_preview(pix, path)` giữ nguyên chữ ký. PNG giải mã ra phải giống hệt từng điểm ảnh; byte của file PNG được phép khác.

- [ ] **Step 1: Viết test.**
  - `test_preview_pixels_identical`: trên 4 loại file, `fitz.Pixmap(new_png).samples == fitz.Pixmap(old_png).samples`. Ảnh cũ được ghi bằng bản `save_preview` cũ chép vào file test.
  - `test_preview_fast`: 30 trang `native`, bản mới ≤ 0,6 lần thời gian bản cũ.
  - `test_audit_written_once_per_prepare`: `count_calls('hmu.jobs.audit.build_review_markdown')` trong một lần `prepare` chỉ được gọi một lần cho mỗi trang. Đây là test canh giữ: trên code hiện tại nó đã xanh (đã đo: 150 lần gọi cho 150 trang), nên báo cáo ghi "RED không áp dụng" cho test này.
- [ ] **Step 2:** Chạy test, kỳ vọng hai test tốc độ và đồng nhất điểm ảnh FAIL hoặc PASS đúng như mô tả; riêng `test_preview_fast` phải FAIL.
- [ ] **Step 3: Cài.**
  - Bỏ vòng lặp chép từng hàng bằng Python. Có hai cách:
    - (a) một lần `bytes` join các lát `memoryview` có kèm byte lọc;
    - (b) `pix.tobytes('png')` nếu nhanh hơn.
    
    Đo cả hai, chọn cách nhanh hơn, giữ zlib mức 1.
  - Nếu audit được dựng hai lần trong `prepare`, bỏ lần thừa.
  - Chỉ dựng ảnh xem trước bằng render pool khi đo thấy lợi trên 64 trang (mẫu `_render_scan_pages`). Nếu làm, ghi số đo vào báo cáo.
- [ ] **Step 4:** Chạy test, kỳ vọng PASS.
- [ ] **Step 5:** Chạy G1–G5. Chạy G8 với `--cases native150,native300,case50`.
- [ ] **Step 6: Commit** với message `perf(prepare): faster previews, audit built once`.

**Mục tiêu đo:** `native150`, `prepare` nhanh gấp ít nhất 2,5 lần so với mốc (cộng dồn Task 3–5).

---

### Task 6: Chứng minh watermark một lần mỗi trang

**Subagent:** Sonnet 5.5, effort xhigh.

**Files:**
- Modify: `hmu/pdf/watermark.py` (`_watermark_proof`, `_non_watermark_state`, `rotated_watermark_rects`)
- Modify: `hmu/detect/pipeline.py:281`
- Modify: `hmu/pdf/redact.py::apply_review_to_page` (dòng 215 gọi `_watermark_proof` lần thứ hai; `prepare` gọi hàm này qua phần kiểm đầu ra)
- Create: `tests/perf/test_watermark_proof.py`

**Interfaces:**
- `_watermark_proof(page) -> dict[int, list]` giữ nguyên kết quả.
- `apply_review_to_page(page, review, pno, *, watermark_proof=None)`: thêm tham số từ khoá tuỳ chọn. Khi được truyền, hàm dùng lại thay vì tính lại. Chỉ truyền khi trang chưa bị sửa kể từ lúc tính chứng minh (xref của luồng nội dung còn nguyên). Mặc định `None` giữ hành vi cũ, nên các nơi gọi khác (xuất) không đổi.
- Trong một lần `prepare`, mỗi trang chỉ được chứng minh một lần. Nếu cần kết quả ở hai chỗ, truyền kết quả đi, không gọi lại.

- [ ] **Step 1: Viết test.**
  - `test_proof_calls_per_page`: đếm cả hai tên mà code tra cứu lúc chạy, `count_calls('hmu.detect.pipeline._watermark_proof')` và `count_calls('hmu.pdf.redact._watermark_proof')`, trong `prepare` file `watermark` 6 trang. Tổng phải đúng 1 lần mỗi trang; hiện tại là 2.
  - `test_textpage_builds_watermark`: trong `prepare` file `watermark` 6 trang, mỗi trang dựng `get_textpage` ≤ 12 lần; hiện tại khoảng 55.
  - `test_proof_unchanged`: trên `build_pdf` loại `watermark` 6 trang và trên mọi fixture watermark có sẵn trong `tests/`, kết quả `_watermark_proof` giống bản cũ chép vào test.
- [ ] **Step 2:** Chạy test, kỳ vọng FAIL.
- [ ] **Step 3: Cài.**
  - Gọi proof một lần ở `pipeline.py`, rồi truyền kết quả vào `apply_review_to_page(..., watermark_proof=proof)` ở chỗ `prepare` gọi nó.
  - Trong proof, `rotated_watermark_rects` và `_non_watermark_state` cùng dựng một `TextPage` sau mỗi lần xoá luồng, không mỗi hàm một lần.
  - Bỏ qua sớm các luồng không có toán tử `Tj`, `TJ`, `'` hay `"`.
  - Không dùng `page_words`/`page_dict` của Task 3 ở đây, vì trang bị sửa.
- [ ] **Step 4:** Chạy test, kỳ vọng PASS.
- [ ] **Step 5:** Chạy G1–G5. Chạy G8 với `--cases watermark10,watermark30`.
- [ ] **Step 6: Commit** với message `perf(watermark): prove each page once`.

**Mục tiêu đo:**
- `watermark10`, `prepare` nhanh gấp ít nhất 5 lần so với mốc.
- `watermark30`, `prepare` nhanh gấp ít nhất 20 lần so với mốc.

---

### Task 7: Phần ngoài OCR của trang scan

**Subagent:** Sonnet 5.5, effort xhigh.

**Files:**
- Modify: `hmu/detect/page_rules.py::scan_color_ink_proposals` (dòng 882 trở đi)
- Modify: `hmu/ocr/__init__.py` (dòng 180 và 194: `pix.save(img_path)` và `tile.save(path)`)
- Create: `tests/perf/test_scan_path.py`

**Interfaces:** không đổi chữ ký. Ảnh OCR giải mã ra giống hệt từng điểm ảnh, nên kết quả OCR không đổi.

**Lưu ý:** sửa `hmu/ocr/*.py` làm đổi `ocr_settings_fingerprint`. Ghi điều này vào báo cáo để người điều phối đưa vào ghi chú phát hành.

- [ ] **Step 1: Viết test.**
  - `test_color_ink_identical`: trên `build_pdf` loại `scan` và `largephoto`, cộng mọi fixture scan có sẵn, kết quả `scan_color_ink_proposals` giống bản cũ chép vào test.
  - `test_color_ink_fast`: bản mới ≤ 0,5 lần thời gian bản cũ trên `largephoto` 2 trang.
  - `test_ocr_png_pixels_identical`: PNG đưa vào OCR giải mã ra giống hệt bản cũ.
- [ ] **Step 2:** Chạy test, kỳ vọng FAIL ở hai test tốc độ.
- [ ] **Step 3: Cài.**
  - Với mực màu: bỏ vòng `max`/`min` theo từng điểm ảnh. Dùng thao tác trên `bytes`/`memoryview` theo cả hàng, hoặc `Pixmap` thu nhỏ, sao cho kết quả vẫn giống hệt.
  - Với PNG cho OCR: ghi bằng `hmu.pdf.render.save_preview` (zlib mức 1) thay cho `pix.save`. Cách này chỉ dùng được với ảnh RGB không có kênh alpha; ảnh không thoả thì giữ cách cũ.
- [ ] **Step 4:** Chạy test, kỳ vọng PASS.
- [ ] **Step 5:** Chạy G1–G5. G4 là bắt buộc ở task này. Chạy G8 với `--cases scan50,largephoto2,mixed10`.
- [ ] **Step 6: Commit** với message `perf(scan): color-ink scan and OCR PNGs without per-pixel Python`.

**Mục tiêu đo:**
- `largephoto2`, `prepare` nhanh gấp ít nhất 1,5 lần so với mốc.
- `scan50` không chậm hơn.

---

### Task 8: Xuất — bỏ việc làm lại và làm thừa

**Subagent:** Sonnet 5.5, effort xhigh.

**Files:**
- Modify: `hmu/pdf/export.py` (`_write_export_pair`, `export`, dòng 96 `final.save(garbage=4, ...)`)
- Modify: `hmu/pdf/redact.py::apply_review_to_page`, nếu có đọc file lặp
- Create: `tests/perf/test_export_path.py`

**Interfaces:** `export(job, draft=...)` và `export_case(...)` giữ nguyên chữ ký và nội dung file ra. Đầu ra được kiểm bằng PARITY (sha256 ảnh trang) và bằng các test verify có sẵn.

- [ ] **Step 1: Viết test.**
  - `test_export_json_loads`: `count_calls('json.loads')` trong `export` của file `native` 10 trang ≤ 10 + số file JSON tổng. Ghi con số mốc vào test; hiện tại là 61 lần cho 30 trang.
  - `test_export_audit_once`: `count_calls('hmu.pdf.export.generate_audit_markdown')` = 1 mỗi lần xuất. Export import tên này trực tiếp.
  - `test_export_no_md5_per_page`: `count_calls('pymupdf.mupdf.fz_md5_pixmap2')` = 0. Nếu không tránh được md5 mà vẫn giữ ảnh đầu ra giống hệt, đổi thành ≤ 1 lần mỗi trang và ghi lý do.
  - `test_export_raster_identical`: ảnh trang của file xuất (dpi 100) giống bản cũ trên 4 loại file.
- [ ] **Step 2:** Chạy test, kỳ vọng FAIL.
- [ ] **Step 3: Cài.**
  - Đọc `review.json` và các file phân tích một lần.
  - Chèn ảnh trang theo cách không tính md5. Đo các cách: `insert_image(stream=...)` với PNG tự ghi bằng zlib mức 1, `insert_image(pixmap=...)` kèm `xref` dùng lại, hoặc ghi ảnh qua `doc.add_image`/`update_stream` nếu bản 1.26.6 có. Chọn cách nhanh nhất mà ảnh giải mã ra giống hệt.
  - Đo `final.save` ở `garbage` 1 và 3 so với 4, chọn mức nhanh nhất mà vẫn qua PARITY.
  - Dùng lại chứng minh watermark của trang, đúng cách Task 6 đã làm, nếu export gọi lại.
- [ ] **Step 4:** Chạy test, kỳ vọng PASS.
- [ ] **Step 5:** Chạy G1–G5. Chạy G8 với `--cases native150,vector20,watermark10,case50`.
- [ ] **Step 6: Commit** với message `perf(export): single review load, no per-page md5, cheaper save`.

**Mục tiêu đo:**
- `native150` và `vector20`, xuất: nhanh gấp ít nhất 2 lần so với mốc.
- `watermark10`, xuất: nhanh gấp ít nhất 3 lần so với mốc.

---

### Task 9 (có điều kiện): Vẽ trang song song khi xuất file lớn

**Subagent:** Sonnet 5.5, effort xhigh.

**Điều kiện:** chỉ làm nếu sau Task 8, `native300`, xuất vẫn chưa nhanh gấp 2 lần so với mốc. Nếu đã đạt, người điều phối ghi `Ruling: bỏ Task 9 — đã đạt mục tiêu xuất ở Task 8` vào ledger.

**Files:**
- Modify: `hmu/pdf/export.py`
- Tham khảo: `hmu/pdf/render.py::_render_scan_pages`, dùng đúng mẫu render pool đang có: tiến trình riêng, tối đa 2, chỉ bật từ 64 trang
- Create: `tests/perf/test_export_parallel.py`

**Interfaces:** `export(job, draft=..., render_workers: int | None = None)`. Trị mặc định giống `prepare`: dưới 64 trang thì chạy tuần tự.

- [ ] **Step 1: Viết test.**
  - `test_parallel_export_identical`: file `native` 70 trang xuất với 1 worker và với 2 worker cho ra ảnh trang giống hệt nhau.
  - `test_small_export_serial`: file 10 trang không tạo tiến trình con; đếm bằng `count_calls('subprocess.Popen')` hoặc đúng điểm vào của render pool.
- [ ] **Step 2:** Chạy test, kỳ vọng FAIL.
- [ ] **Step 3:** Cài theo mẫu render pool: chia trang theo cụm và ghép theo đúng thứ tự trang.
- [ ] **Step 4:** Chạy test, kỳ vọng PASS.
- [ ] **Step 5:** Chạy G1–G5. Chạy G8 với `--cases native300,native150`.
- [ ] **Step 6: Commit** với message `perf(export): render pages in parallel for large files`.

**Mục tiêu đo:** `native300`, xuất nhanh gấp ít nhất 2 lần so với mốc.

---

### Task 10: Duyệt — nạp sẵn trang kề trong bộ nhớ

**Subagent:** Sonnet 5.5, effort xhigh.

**Files:**
- Modify: `ui/js/10-review.js` (chỗ gán `img.src=...`)
- Modify: `ui/js/00-core.js` (biến trạng thái `img`, `data`)
- Create: `tests/test_ui_prefetch.js`, theo mẫu dùng `tests/ui_source.js`

**Interfaces:**
- Trong `10-review.js`, `pageImageCache`: `Map` từ khoá `job_id|revision|page` sang `objectURL` (blob). Giữ tối đa 6 mục; mục cũ nhất bị bỏ trước và gọi `URL.revokeObjectURL`.
- `prefetchAround(pn)` nạp sẵn trang `pn-1`, `pn+1` và `pn+2` bằng `fetch` (vẫn đi qua server, server vẫn trả `no-store`).
- Khi `data.job_id` hoặc `data.revision` đổi: xoá toàn bộ cache và revoke mọi URL.
- Chế độ xem PDF đã khử (`previewOutput`) không dùng cache này.

- [ ] **Step 1: Viết test** `tests/test_ui_prefetch.js`:
  - mở trang 1 thì có yêu cầu `/page/2` và `/page/3`;
  - sang trang 2 thì ảnh lấy từ cache, không có yêu cầu `/page/2` mới;
  - đổi `job_id` thì cache rỗng và mọi URL đã bị revoke;
  - đổi `revision` cũng vậy;
  - cache không bao giờ quá 6 mục.
- [ ] **Step 2:** Chạy `node tests/test_ui_prefetch.js`, kỳ vọng FAIL.
- [ ] **Step 3:** Cài theo Interfaces.
- [ ] **Step 4:** Chạy test, kỳ vọng PASS. Chạy G2 với mọi test UI.
- [ ] **Step 5: Đo bằng Playwright.**
  - Chạy `tests/e2e/perf_single.js` cho hai server: 8801 chạy cây `d9d4b39`, 8802 chạy cây hiện tại.
  - Kỳ vọng: trung vị lật trang kề ≤ 15 ms ở bản mới, đo từ lúc bấm tới khi ảnh vẽ xong. Đo bằng `requestAnimationFrame` sau khi `img.onload` chạy.
- [ ] **Step 6:** Chạy G1–G5.
- [ ] **Step 7: Commit** với message `perf(ui): prefetch adjacent pages in memory`.

**Mục tiêu đo:** lật trang kề ≤ 15 ms; mốc hiện tại là 70 ms.

---

### Task 11: Duyệt — phía server (`save_page`, `/state`, mở file trong hàng đợi)

**Subagent:** Sonnet 5.5, effort xhigh.

**Files:**
- Modify: `hmu/web/routes/review.py` (`save`, `state`), `hmu/web/state.py` (`read_review`, `state`)
- Modify: `hmu/web/routes/batch.py::open_job`, nếu đo thấy chậm
- Modify: `hmu/jobs/store.py`, chỉ ở chỗ ghi `review.json`, và không đổi định dạng file
- Create: `tests/perf/test_review_server.py`

**Interfaces:** định dạng JSON trả về giữ nguyên khoá và giá trị; `tests/test_web_routes.py` và `tests/test_app.py` phải xanh không sửa.

- [ ] **Step 1: Đo.** Dựng job `native` 150 trang và 600 trang. Đo trung vị 20 lần cho `save_page`, `/state` và `/batch/open_job`. Ghi số đếm `json.loads`, `json.dumps` và số lần đọc `review.json` cho mỗi yêu cầu. Đo bằng một script dùng `urllib`, gọi server tạo bằng `app.py --root <thư mục tạm> --port <cổng> --no-browser`. Mỗi POST phải có header `X-HMU-Token`, lấy từ khoá `token` của `GET /state`, và header `Host: 127.0.0.1:<cổng>`.
- [ ] **Step 2: Viết test.**
  - `test_save_page_reads_review_once`: mỗi `save_page` đọc `review.json` đúng 1 lần và ghi đúng 1 lần.
  - `test_save_page_latency`: trên job 150 trang, trung vị 20 lần ≤ 30 ms. Test này bỏ qua (`skipUnless`) khi biến môi trường `HMU_PERF_TIMING=1` không được đặt, vì máy đang tải có thể làm sai số.
- [ ] **Step 3:** Chạy test, kỳ vọng FAIL.
- [ ] **Step 4: Cài.** Bỏ đọc, phân tích và ghi thừa. Giữ đúng cơ chế khoá ứng dụng, kiểm `revision` (409) và ghi nguyên tử đang có.
- [ ] **Step 5:** Chạy test, kỳ vọng PASS. Chạy lại bước đo ở Step 1 và ghi số vào báo cáo.
- [ ] **Step 6:** Chạy G1–G5.
- [ ] **Step 7: Commit** với message `perf(web): single review read per request`.

**Mục tiêu đo:**
- `save_page` trên file 150 trang ≤ 30 ms.
- Trên file 600 trang, không quá 4 lần số của file 150 trang.

---

### Task 12: RAM — giữ chỗ theo từng file, worker ghi đỉnh RAM

**Subagent:** Sonnet 5.5, effort xhigh.

**Files:**
- Modify: `hmu/batch/store.py::QueueLimits` (thêm hằng số)
- Modify: `hmu/batch/coordinator.py` (`_admit_pending_workers` dòng 165–229, `can_admit`)
- Modify: `hmu/batch/worker.py` (khối `result` ở dòng 246–261; vòng heartbeat)
- Create: `tests/perf/test_ram_estimate.py`

**Interfaces:**
- Produces `coordinator.peak_estimate(row: dict, *, ocr_workers: int) -> int` (byte). Công thức là `BASE + pages * PER_PAGE + OCR_PER_PROCESS * ocr_processes`, chặn trong khoảng `[QueueLimits.MIN_WORKER_PEAK_BYTES, QueueLimits.MAX_WORKER_PEAK_BYTES]`.
  - `ocr_processes = 1` nếu `pages < 64`, ngược lại `= ocr_workers`. Đây đúng là quy tắc `prepare` đang dùng: OCR chạy tuần tự dưới 64 trang.
  - Lúc xếp hàng chưa biết file có trang scan hay không, nên luôn tính phần OCR cho chắc.
  - Các hằng số lấy từ số đo đỉnh RAM ở Task 1 và thêm vào `QueueLimits`.
- `_admit_pending_workers` thay `QueueLimits.WORKER_PEAK_BYTES` bằng `peak_estimate(row, ...)` ở cả ba chỗ: lúc kiểm, lúc trừ `available_ram` và lúc cộng `batch_rss`. Phải ước trước khi `claim_next`, nên lấy dòng kế tiếp bằng cách xem trước (peek) hoặc dùng `pending[0]`.
- Worker thêm `peak_rss_bytes` vào `result`: đỉnh của `system.tree_rss(os.getpid())`, lấy mẫu trong vòng heartbeat đang có. Kết quả cũ vẫn đọc được khi thiếu khoá này.
- `WORKER_PEAK_BYTES` giữ lại làm mặc định khi không có `pages`.

- [ ] **Step 1: Viết test.**
  - `test_estimate_small_file`: 10 trang, ước ≤ 400 MiB.
  - `test_estimate_large_scan`: 71 trang, 4 luồng OCR, ước ≥ 697 MiB.
  - `test_estimate_clamped`: 5000 trang, ước ≤ `MAX_WORKER_PEAK_BYTES`.
  - `test_admit_three_small_with_2_5gib_available`: dùng `resources` giả với 12 GiB tổng, 2,5 GiB còn trống và 3 file 10 trang. `_admit_pending_workers` với `jobs=3` nhận cả 3. Với mức cố định 512 MiB hiện tại, file thứ ba bị từ chối vì 2,5 − 1,5 < 1,2 GiB, nên chỉ nhận được 2. Patch `system.ManagedProcess` và `claim_next` theo quy tắc patch.
  - `test_admit_refuses_big_scan_when_low`: 1,5 GiB trống và một file scan 200 trang thì không nhận.
  - `test_worker_result_has_peak_rss`: chạy worker trên một job `native` 3 trang (có `fakes.patch_prepare_ocr`) thì `result['peak_rss_bytes'] > 0`.
- [ ] **Step 2:** Chạy test, kỳ vọng FAIL.
- [ ] **Step 3:** Cài theo Interfaces.
- [ ] **Step 4:** Chạy test, kỳ vọng PASS.
- [ ] **Step 5:** Chạy G1–G5. Chạy thử hàng đợi thật bằng `tests/e2e/perf_batch.js` trên bản mới. Ghi thời gian chờ RAM và `peak_rss_bytes` của 5 file vào báo cáo.
- [ ] **Step 6: Commit** với message `perf(queue): per-file RAM estimate; worker reports peak RSS`.

**Mục tiêu đo:** trên máy còn khoảng 2,5 GB trống, 3 file nhỏ chạy cùng lúc thay vì phải chờ RAM.

---

### Task 13: RAM — server chạy lâu không phình

**Subagent:** Sonnet 5.5, effort xhigh.

**Files:**
- Modify: `hmu/web/server.py::main` hoặc `create_server`. Không sửa `hmu/__init__.py`, để PROCESSING fingerprint không đổi.
- Modify: chỗ kết thúc mở file và xuất file trong `hmu/web/state.py` (`run_task`)
- Create: `tests/perf/test_server_memory.py`

**Interfaces:**
- Khi server khởi động: `fitz.TOOLS.store_maxsize = <MB chọn theo số đo>`.
- Sau mỗi tác vụ mở hoặc xuất: `fitz.TOOLS.store_shrink(100)`.
- Không đổi hành vi nào khác.

- [ ] **Step 1: Viết test** `test_rss_stable_over_cycles`:
  - tạo server bằng `create_server` trên thư mục tạm;
  - 20 vòng `open_path` một file `native` 30 trang, `approve_all`, rồi `export`;
  - RSS của tiến trình sau vòng 20 ≤ RSS sau vòng 2 cộng 30 MB.
  
  Đặt `skipUnless(HMU_PERF_TIMING)` nếu chạy lâu hơn 60 giây.
- [ ] **Step 2:** Chạy test, kỳ vọng FAIL, hoặc ghi lại số tăng hiện tại nếu nó đã đạt.
- [ ] **Step 3: Cài.** Thử `store_maxsize` ở 32, 64 và 128 MB, đo cả RSS lẫn thời gian lật trang và xuất. Chọn mức nhỏ nhất mà không làm chậm quá 5%.
- [ ] **Step 4:** Chạy test, kỳ vọng PASS.
- [ ] **Step 5:** Chạy G1–G5.
- [ ] **Step 6: Commit** với message `perf(web): cap and shrink the MuPDF store in the long-running server`.

**Mục tiêu đo:** server tăng ≤ 30 MB sau 20 vòng.

---

### Task 14: Nghiệm thu, Playwright cũ/mới, tài liệu

**Subagent:** Sonnet 5.5, effort xhigh.

**Files:**
- Modify: `ARCHITECTURE.md`: thêm mục "Hiệu năng" gồm các điểm nghẽn đã sửa, `tests/perf` và `tests/e2e`.
- Modify: `benchmarks/README.md`: các ca mới và lệnh A/B.
- Modify: `HUONG_DAN_SU_DUNG.md`: một dòng về việc bàn giao trước khi cập nhật, vì OCR fingerprint đổi. Gộp với ghi chú đang có, không thêm ghi chú thứ ba.
- Create: `docs/superpowers/plans/2026-12-19-bao-cao-tang-toc.md`

- [ ] **Step 1:** Chạy G8 đầy đủ với `--cases native150,native300,scan50,vector20,watermark10,watermark30,case50,largephoto2,mixed10 --runs 3`, A là `tree_d9d4b39`, B là cây hiện tại. Lập bảng so với từng mục tiêu ở spec §4.
- [ ] **Step 2:** Chạy bộ Playwright trong `tests/e2e` theo README, cũ ở 8801 và mới ở 8802:
  - **hiệu năng:** tải trang, API, một file, hàng đợi;
  - **chức năng:** `diff_func.py` chỉ được khác ở các điểm đã biết; 7/7 PDF đầu ra giống hệt;
  - **giao diện:** cùng kích thước ảnh; điểm ảnh lệch chỉ nằm ở vùng đã che.
- [ ] **Step 3:** Chạy G1–G5 trên Python 3.12. Chạy G1 trên Python 3.10 nếu máy có; nếu không có, ghi rõ.
- [ ] **Step 4:** Viết báo cáo gồm: bảng mục tiêu và số đo thật, các phán quyết, và phần chưa kiểm. Phần chưa kiểm phải có dòng "chưa đo trên file bệnh án thật; người dùng có thể tự chạy `benchmarks/benchmark_real_workflow.py` theo `benchmarks/README.md`".
- [ ] **Step 5: Commit** với message `docs: performance results and how to measure`.

---

### Sau Task 14 (người điều phối làm)

- Review toàn nhánh theo `references/final-review.md` của skill SDD, trên Opus 5.5.
- Hỏi người dùng trước khi hợp nhánh `perf/tang-toc` vào đâu. Nhánh này nằm trên `refactor/hmu-package`, và nhánh đó cũng chưa hợp vào `dev-2.0`.
- Không push.

## Checklist tổng (cho người điều phối)

- [ ] Task 1 — mốc đo, cổng audit, `tests/perf`, `tests/e2e`
- [ ] Task 2 — PDF trung gian (bước lưu chậm bất thường của file watermark)
- [ ] Task 3 — mỗi trang trích chữ một lần
- [ ] Task 4 — toán khung chữ bằng số thực
- [ ] Task 5 — ảnh xem trước và audit khi `prepare`
- [ ] Task 6 — chứng minh watermark một lần mỗi trang
- [ ] Task 7 — phần ngoài OCR của trang scan
- [ ] Task 8 — xuất: bỏ làm lại và làm thừa
- [ ] Task 9 — (có điều kiện) xuất song song cho file lớn
- [ ] Task 10 — duyệt: nạp sẵn trang kề
- [ ] Task 11 — duyệt: phía server
- [ ] Task 12 — RAM: giữ chỗ theo file, đỉnh RAM của worker
- [ ] Task 13 — RAM: server không phình
- [ ] Task 14 — nghiệm thu và tài liệu
- [ ] Review toàn nhánh (Opus)
- [ ] Hỏi người dùng về hợp nhánh
