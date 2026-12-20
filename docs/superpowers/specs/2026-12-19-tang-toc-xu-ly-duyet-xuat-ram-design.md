# Tăng tốc xử lý, duyệt, xuất và tối ưu RAM

- **Ngày:** 19/12/2026
- **Nhánh:** `perf/tang-toc`, tách từ `refactor/hmu-package` tại `d9d4b39`.
- **Plan đi kèm:** `docs/superpowers/plans/2026-12-19-tang-toc-xu-ly-duyet-xuat-ram.md`

## 1. Mục đích

Người dùng muốn công cụ nhanh hơn ở bốn chỗ:

1. xử lý file (bước `prepare`, kể cả OCR);
2. duyệt (lật trang, lưu trang, mở file trong hàng đợi);
3. xuất PDF;
4. dùng ít RAM hơn và cho phép nhiều file chạy cùng lúc hơn.

Có ba điều kiện:

- Không phá kiến trúc gói `hmu/` vừa tổ chức lại, cùng các quy tắc đi kèm (mục 6).
- Không đổi kết quả che: đề xuất và ảnh trang đầu ra phải giống hệt (cổng PARITY).
- Mọi chức năng đang chạy vẫn phải chạy.

## 2. Câu hỏi "nhanh gấp 1000 lần"

Không làm được, và không công cụ nào làm được trên cùng phần cứng. Lý do bằng số đo:

- **OCR là sàn cứng.** Một trang scan cần bộ OCR của Windows chạy khoảng 0,3 giây với 4 luồng, và 0,7 giây với 1 luồng (số đo trên file thật 71 trang, ghi trong `benchmarks/README.md`). Code của mình không làm nhanh được bộ OCR đó.
- **Đọc và vẽ một trang đã tốn vài mili-giây.** Một trang chữ hiện mất khoảng 175 ms để xử lý. Nhanh gấp 1000 lần nghĩa là 0,175 ms mỗi trang, ít hơn cả thời gian MuPDF đọc chữ của một trang (1–3 ms) hay vẽ trang ở 200 dpi (10–25 ms).
- **Duyệt là việc của người.** Trên màn hình duyệt, phần máy chạy chỉ tốn vài chục mili-giây mỗi thao tác; thời gian còn lại là người đọc trang.

Mức thực tế, dựa trên các điểm nghẽn đã đo (mục 3):

| Phần | Mức hợp lý |
|---|---|
| File có watermark | nhanh gấp 20–250 lần, vì đang có một bước lưu file chậm bất thường (129 giây cho 30 trang, trong khi chỉ cần 0,5 giây) |
| File chữ thường | nhanh gấp 2,5–3 lần |
| Xuất PDF | nhanh gấp khoảng 2 lần |
| Lật trang khi duyệt | gần như tức thì |
| File scan | phần ngoài OCR nhanh gấp khoảng 1,5 lần; tổng thời gian vẫn do OCR quyết định |

## 3. Đo trước khi lập kế hoạch

Đo ngày 19/12/2026 trên máy 4 nhân, 12 GB RAM, máy đang tải nặng nên các số dao động 10–20%. Chỉ dùng dữ liệu tổng hợp. Số đo bằng cProfile cao gấp khoảng 1,5–2 lần thời gian thật; các con số "không profiler" ghi rõ.

| Điểm nghẽn | Số đo | Vị trí |
|---|---|---|
| Lưu PDF trung gian với `garbage=4`; thời gian tăng nhanh hơn tuyến tính theo số trang (mũ khoảng 1,3 từ 6 lên 30 trang; mũ khoảng 2,3 ở `garbage=3`) | watermark 6 trang: 17 s; watermark 30 trang: **129 s**. Với `garbage=1`: 0,16 s và 0,48 s. Ảnh trang không đổi | `hmu/detect/pipeline.py::_write_working_pdf` |
| Dựng lại bảng chữ (TextPage) nhiều lần cho cùng một trang | trang chữ: 19 lần mỗi trang; trang watermark: 55 lần mỗi trang (6,4 s cho 6 trang) | `page_rules.lines_of` và các lời gọi `get_text` khác; `watermark._watermark_proof` |
| Gộp khung chữ bằng đối tượng `fitz.Rect` | khoảng 40% thời gian `prepare` của trang chữ (10,6 s profiler cho 150 trang) | `hmu/pdf/text.py::span_rects`, `names`, `signatures.clip_text_masks_to_grid`, `jobs/audit.boxes` |
| Ghi ảnh xem trước bằng vòng lặp Python | 25 ms mỗi trang | `hmu/pdf/render.py::save_preview` |
| Tạo báo cáo audit | 18 ms mỗi trang, và làm lại khi xuất | `hmu/jobs/audit.py` |
| Chứng minh watermark | gọi 2 lần mỗi trang khi `prepare`, gọi lại khi xuất (xuất 6 trang mất 3,8 s) | `hmu/pdf/watermark.py` |
| Tìm mực màu trên trang scan bằng vòng lặp từng điểm ảnh | khoảng 60 ms mỗi trang | `page_rules.scan_color_ink_proposals` |
| Ghi PNG đầu vào OCR bằng `pix.save` của MuPDF | 0,65 s mỗi ô ảnh lớn | `hmu/ocr/__init__.py` |
| Khi xuất, `insert_image` tính md5 của ảnh trang | 25 ms mỗi trang; `review.json` bị đọc 2 lần mỗi trang | `hmu/pdf/export.py` |
| Một file chữ 150 trang, không profiler | `prepare` 26 s, tức 175 ms mỗi trang | |
| Duyệt file 150 trang | lật trang 70 ms (mỗi lần tải lại ảnh từ server vì `no-store`); `save_page` 59 ms; `/state` 31 ms và nặng 143 KB | |
| RAM | tiến trình worker đạt đỉnh 65–223 MB (chưa tính tiến trình OCR). Hàng đợi luôn giữ chỗ cố định 512 MB cho mỗi file. Server 65 MB, nhưng từng thấy tăng dần khi chạy lâu (Task 15: 81 → 133 MB) | `hmu/batch/coordinator.py`, `store.QueueLimits` |

## 4. Mục tiêu nghiệm thu

Đo A/B trong cùng một phiên bằng `benchmarks/benchmark_workflow.py`, lấy trung vị 3 lần. Bên A là cây `d9d4b39`, bên B là cây hiện tại.

| Ca | Mục tiêu |
|---|---|
| `watermark30` (ca mới), `prepare` | nhanh gấp ít nhất 20 lần |
| `watermark10`, `prepare` | nhanh gấp ít nhất 5 lần |
| `native150`, `prepare` | nhanh gấp ít nhất 2,5 lần |
| `vector20`, `prepare` | nhanh gấp ít nhất 2 lần |
| `scan50`, `prepare` | không chậm hơn; phần ngoài OCR nhanh gấp ít nhất 1,5 lần |
| `native150`, `vector20`, xuất | nhanh gấp ít nhất 2 lần |
| `watermark10`, xuất | nhanh gấp ít nhất 3 lần |
| Mọi ca còn lại | không ca nào chậm hơn 10% |
| Duyệt: lật sang trang kề đã nạp sẵn | ≤ 15 ms từ lúc bấm phím tới lúc vẽ xong |
| Duyệt: `save_page` trên file 150 trang | ≤ 30 ms (trung vị) |
| RAM: giữ chỗ khi nhận file vào hàng đợi | ước theo số trang và số trang scan, thay cho mức cố định 512 MB |
| RAM: file scan lớn | mức ước ≥ đỉnh RAM đo thật của file đó |
| RAM: server sau 20 vòng mở và xuất | tăng không quá 30 MB |

Nếu một mục tiêu không đạt được sau khi đã sửa đúng điểm nghẽn, người điều phối ghi một phán quyết (ruling) kèm số đo rồi đi tiếp. Mục tiêu không phải lý do để đổi kết quả che.

## 5. Các hướng đã cân nhắc

| Hướng | Được gì | Mất gì | Quyết định |
|---|---|---|---|
| **A. Sửa đúng các điểm nghẽn đã đo, giữ nguyên kiến trúc** | Lợi lớn nhất trên mỗi dòng code; kiểm được bằng PARITY | Từng bước nhỏ, phải đo từng bước | **Chọn** |
| B. Song song hoá `prepare` trong một file theo cụm trang | Nhanh thêm khoảng 2–3 lần trên máy 4 nhân | Có trạng thái chung giữa các trang (hạt giống tên, phần đầu trang); rủi ro lệch kết quả; tốn RAM gấp nhiều lần | Không làm đợt này. Chỉ song song hoá phần vẽ trang khi xuất (Task 9), làm theo mẫu render pool sẵn có |
| C. Giữ worker sống lâu (pool) thay cho một tiến trình mỗi file | Bớt khoảng 0,5 s khởi động mỗi file | Mất cách ly và mất cơ chế dọn RAM khi tiến trình kết thúc; phải sửa Job Object và timeout | Không làm |
| D. Viết lại bằng Rust hoặc thêm numpy | Nhanh trên vòng lặp điểm ảnh | Phạm ràng buộc chỉ dùng pymupdf và pypdf; trái với quyết định trước đó | Không làm |

## 6. Ràng buộc (giữ nguyên từ đợt tổ chức lại)

- **Thư viện chạy:** chỉ `pymupdf==1.26.6` và `pypdf==6.10.0`. Không thêm thư viện; `requirements.txt` không đổi. Python 3.10–3.12.
- **Kiến trúc:**
  - Giữ bố cục `hmu/`.
  - Chỉ `hmu/system` và `hmu/ocr` được rẽ nhánh theo hệ điều hành.
  - Không có vòng import ở cấp module.
  - Mọi module `hmu` có docstring.
  - `tests/test_architecture.py` phải xanh.
- **Thư mục gốc:** `app.py`, 12 file vỏ một dòng và `MO_CONG_CU.bat` giữ nguyên.
- **Kết quả che không đổi:**
  - Mỗi task phải in `PARITY OK`.
  - Báo cáo audit Markdown giống từng byte trên bộ dữ liệu parity.
  - Danh sách test gọi OCR thật không đổi.
- **Riêng tư:**
  - Ảnh trang vẫn gửi với `Cache-Control: no-store`; nạp sẵn chỉ giữ trong bộ nhớ của tab, không ghi xuống đĩa.
  - Không mở dữ liệu bệnh nhân.
- **Dấu vân tay (fingerprint):**
  - Sửa code trong `hmu/detect`, `hmu/pdf`, `hmu/ocr`, `hmu/jobs`, `hmu/qc.py` hay `hmu/batch/worker.py` làm đổi PROCESSING fingerprint, nên file đang xếp hàng sẽ phải xử lý lại sau khi cập nhật.
  - Sửa `hmu/ocr/*.py` làm đổi `ocr_settings_fingerprint`, nên file có trang OCR chưa bàn giao sẽ không mở lại được.
  - Hướng dẫn cập nhật hiện có đã dặn bàn giao hết trước khi cập nhật; giữ nguyên lời dặn đó.
- **Git:**
  - Commit bằng `git -c user.name="Claude" -c user.email="noreply@anthropic.com"`.
  - Không push.
  - Không hợp nhánh khi chưa có đồng ý của người dùng.

## 7. Thư mục test

Mọi test đã nằm trong `tests/` (45 file, sau đợt tổ chức lại). Đợt này giữ `tests/` là thư mục test duy nhất và thêm hai thư mục con:

- `tests/perf/`: test chống chậm lại và chống tăng RAM. Ưu tiên test đếm, cho kết quả ổn định, ví dụ "mỗi trang dựng TextPage không quá N lần". Chỉ dùng tỉ lệ thời gian khi buộc phải đo thời gian. Các test này chạy chung trong `unittest discover -s tests`.
- `tests/e2e/`: các kịch bản Playwright so bản cũ và bản mới (hiệu năng, chức năng, giao diện), chuyển từ `.playwright-mcp/` vào, có README hướng dẫn chạy. Không thuộc bộ `unittest`.

`benchmarks/` vẫn là công cụ đo, không phải test.

## 8. Phần để lại cho người thực hiện

- Mức `garbage` cụ thể (1, 2 hay 3) cho PDF trung gian, và có dùng `use_objstms` hay không. Chọn theo số đo thời gian và kích thước file trên bộ dữ liệu.
- Cách nhớ đệm (cache) chữ theo trang. Yêu cầu: không bao giờ trả dữ liệu cũ khi trang đã bị sửa.
- Công thức ước RAM theo số trang. Lấy từ số đo đỉnh RAM ở Task 1.
- Mức `store_maxsize` của MuPDF trong server.
