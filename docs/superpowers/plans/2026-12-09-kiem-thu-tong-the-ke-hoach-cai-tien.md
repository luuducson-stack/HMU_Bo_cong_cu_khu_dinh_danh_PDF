# Kiểm thử tổng thể (commit 18f0fcf) – kết quả và kế hoạch cải tiến

Ngày 2026-12-09. Ba subagent Sonnet 5.5 kiểm thử: giao diện (high), chức năng (high), hiệu năng/độ chính xác (xhigh). Opus điều phối và tự kiểm lại các lỗi mức Cao trong code. Không agent nào sửa source code. Báo cáo chỉ ghi số đếm, không có dữ liệu bệnh nhân.

## Tóm tắt kết quả

- **Giao diện:** 23 phát hiện (3 Cao, 10 Trung bình, 10 Thấp).
- **Chức năng:** 13 phát hiện (2 Cao, 5 Trung bình, 6 Thấp). Bộ test unittest: 620 test, 3 FAIL và 8 ERROR. 7 trong 11 lỗi nằm ở updater/git; test UI chỉ `test_ui_shortcuts` versionBadge lỗi.
- **Hiệu năng:**
  - dot16 jobs=2 chạy 1731 s (3,55 s/file). Lần trước 3020 s nhưng tải máy lúc đó không rõ.
  - Tỉ lệ thời gian: prepare 65–69%, verify 26–30%, export khoảng 5%.
- **Độ chính xác dot16 so với Claude tự duyệt:**
  - Tên bệnh nhân lộ thật: 0. 37 từ đếm là "lộ" đều là nhãn "Tuổi", do cách đo.
  - SĐT 44/44, BHYT 76/76.
  - Che thừa 0,027%.
  - Rule Ths.BS và dấu ký chỉ thay đổi 11 từ.

## Lỗi mức Cao đã kiểm lại trong code

| # | Lỗi | Vị trí | Hậu quả |
|---|---|---|---|
| C1 | Bấm hoặc khoanh vùng trên canvas: `targetRow.children.find` không tồn tại (HTMLCollection), nên ném lỗi trước `draw()` và `saveSoon()` | ui/review.js:509 (gọi ở 558, 567) | Người duyệt tưởng đã che hoặc bỏ che nhưng không được lưu. Test dùng DOM giả (mảng) nên không bắt được |
| C2 | `key()` xoá NBSP nên tên dính thành 1 từ và bị loại bởi điều kiện ≥ 2 từ | engine.py:757 | Bản sửa "lan truyền tên" dot16 không có tác dụng trong pipeline thật |
| C3 | PDF nằm thẳng trong Data_Root có đích là chính Data_Deidentified, nên `staging.rename` ném FileExistsError | batch.py:1144, delivery.py:274 | Xuất hỏng giữa chừng |
| C4 | Hai đề xuất cùng một hộp: hộp chưa chọn vẽ đè lên hộp đã chọn | ui/review.js:464 | Hiển thị sai trạng thái che |
| C5 | Phím F / "Duyệt tất cả trang" duyệt ngay, không hỏi lại, kể cả trang scan | ui/review.js:574, phím 1019 | Trái nguyên tắc "xem từng trang" |

## Kế hoạch

### Giai đoạn 0: lỗi gây lộ hoặc mất dữ liệu (làm trước, mỗi mục có test)

1. **C1:** dùng `Array.from(targetRow.children).find(...)`. Thêm test với children kiểu HTMLCollection (không có `.find`).
2. **C2:** trong `key()`, đổi mọi khoảng trắng (kể cả NBSP) thành dấu cách trước khi lọc. Test với tên có NBSP.
3. **C3:** file lẻ ở gốc Data_Root được ghi thẳng vào Data_Deidentified, không rename thư mục.
4. **`release_folder`** (batch.py:1109-1161): đánh dấu đã xuất sau từng nhóm. Hiện nhóm 2 lỗi thì nhóm 1 đã ra đĩa nhưng DB chưa ghi, chạy lại tạo `_Copy1` trùng.
5. **`release_job`** (batch.py:968-1011): xuất lại cùng job, hoặc 2 file cùng bệnh nhân lần lượt, phải vào cùng thư mục thay vì `_Copy1`.
6. **SĐT** (deid_rules.py:298, 341):
   - bỏ dấu ngoặc ở đầu/cuối trước khi so;
   - bắt dạng `+84 …` và `0912 345 678` bằng cách ghép các từ liền kề.
   - Hiện "(0987654321)" và "+84 912 345 678" lộ, QC cũng không bắt.
7. **C4:** vẽ hộp đã chọn sau cùng.
8. **C5:** hỏi xác nhận trước khi duyệt tất cả trang, kèm số trang scan.

### Giai đoạn 1: logic và trải nghiệm

- **Duyệt workspace:**
  - tự làm mới danh sách cảnh báo trước khi mở hộp thoại;
  - toast không hiện "[Lỗi Code: batch.py:…]";
  - sau khi duyệt có trạng thái "Đã duyệt, chờ xuất", tắt nút duyệt và cập nhật số đếm.
- **Trạng thái hiển thị:**
  - có nhãn cho hàng đợi "Tạm dừng";
  - sửa file "Đã bàn giao" thì cảnh báo rằng bản đã giao sẽ thành cũ.
- **Thư mục con trong folder bệnh nhân:** lấy seed tên/mã theo folder bệnh nhân (con trực tiếp của Data_Root), và khi xuất giữ cấu trúc con thay vì làm phẳng hoặc tạo thư mục tên hex (batch_worker.py:32, 48; batch.py:1094).
- **File trùng nội dung ở folder bệnh nhân khác:** không im lặng bỏ. Ghi lý do rõ hoặc cho xuất cả hai (batch.py:174).
- **Che lẹm chữ khi khớp tên folder:** `folder_name_proposals` đang che "van hai" trong "hở van hai lá" và che lẹm nhãn. Nên cho token tên folder qua bộ lọc từ y khoa và kiểm tra chữ hoa như `_medical_word` (deid_rules.py:534-556).
- **Thông báo lỗi:**
  - worker hết giờ thì nói rõ "quá thời gian";
  - khoá bận thì không báo "đã có bộ điều phối";
  - đường dẫn quá dài (kể cả thư mục `.pending_`) thì báo rõ trước khi xuất;
  - bỏ nhãn "[Lỗi File: Tệp]" vô nghĩa.
- **Bàn phím và focus:**
  - `focusItemInList` không focus checkbox, để phím A/D/Space còn chạy;
  - đổi trang thì cuộn về đầu trang;
  - khoá focus trong dialog và trả focus về nút đã mở dialog;
  - tắt chế độ khoanh khi đổi trang hoặc file.
- **Thao tác hàng loạt:** "Chọn/Bỏ chọn tất cả" có hoàn tác hoặc hỏi lại.
- **Tên loại đề xuất:** hiện bằng tiếng Việt thay cho CODE_IMAGE, IMAGE_REVIEW và tên rule nội bộ.

### Giai đoạn 2: tốc độ (ước tính bằng thời gian máy trên dot16)

| # | Việc | Vị trí | Lợi | Công |
|---|---|---|---|---|
| P1 | Lọc từ OCR trùng lớp chữ bằng số thực thay vì `fitz.Rect &` (đã thử: nhanh hơn 150 lần, 0 khác biệt quyết định trên 106 trang) | deid_rules.py:589-591 | khoảng 20% (tới 60% ở trang dày) | khoảng 10 dòng |
| P2 | Tính `ocr_settings_fingerprint` một lần cho cả hàng đợi | ocr_helper, output_qc:30, engine.prepare | khoảng 10% | nhỏ |
| P3 | Cache `_strip_accents` (60k–316k lần gọi mỗi file) | hmu_recognizers | vài % | 1 dòng |
| P4 | Giữ một tiến trình OCR PowerShell sống thay vì mở mới mỗi lần gọi | ocr_helper.ocr_pdf_pages | khoảng 23% | trung bình |
| P5 | Cho phép jobs=3: nhanh hơn 1,3–1,6 lần so với jobs=2; jobs=4 chỉ thêm 5–10% | batch.py:31-33 | tuỳ máy | nhỏ, cần chọn mặc định an toàn cho laptop |

P1, P2 và P3 công nhỏ, cộng lại khoảng 30%. P4 và P5 làm sau. Tái dùng worker giữa các file (khoảng 16%) không làm, vì mất tính cách ly từng file.

### Giai đoạn 3: độ chính xác

- Còn 141 cảnh báo QC ở 69 file bị chặn, chủ yếu là tên nhân viên hoặc người chưa phân loại. Thử nâng các rule ứng viên `memorized_*` có độ chính xác cao thành tự chọn, sau khi đo lại với tham chiếu Claude dot16.
- Cài gói OCR tiếng Việt cho Windows (máy hiện chỉ có en-US). Đây là thay đổi môi trường, lợi ích chưa đo.
- Đưa script so sánh vào `benchmarks/` và loại nhãn "Tuổi" khỏi phép đo.
- Nghi ngờ, cần dữ liệu: tên viết thường sau nhãn, tên 1 chữ, tên người nhà trong câu, tên không nhãn trong bảng.

### Giai đoạn 4: bộ test

- Sửa 11 test lỗi:
  - test_updater: API `get_current_version_info`, `switch_version`, `fetch` đã đổi;
  - assert tiếng Anh nay là tiếng Việt;
  - WinError 32 do queue.sqlite3 còn bị giữ khi dọn thư mục tạm.
- Thêm test UI chạy trên DOM thật cho luồng canvas.

## Chưa kiểm được

- Nút tạo workspace trên Desktop thật, nhóm BLOCKED/RUNNING trên UI, updater.
- Ảnh chụp nghiêng hoặc chữ viết tay; OOM, ngắt điện khi đang xuất.
- Tham chiếu độc lập cho dot18.
- Đo tốc độ có nhiễu tới 50% vì ba agent chạy cùng lúc.

Script và dữ liệu đo nằm trong scratchpad của phiên (`uitest`, `functest`, `perftest`). Các file so sánh có chứa dữ liệu bệnh nhân chỉ để ở máy.

## Kết quả thực hiện (2026-12-09)

Đã làm cả 5 giai đoạn. Bộ test: 627 test Python OK (1 bỏ qua), 6/6 file test UI qua.

**Giai đoạn 0**
- **C1:** bỏ `.children.find` và không còn focus vào checkbox; phím A/D/Space chạy lại.
- **C2:** khoá so tên giữ ký tự NBSP.
- **C3:** PDF lẻ ở gốc Data_Root được xuất thẳng vào Data_Deidentified và gộp vào manifest gốc.
- **`release_folder`:** ghi DB sau từng nhóm.
- **`release_job`:** xuất lại cùng revision thì trả về bản đã giao.
- **SĐT:** bắt dạng có ngoặc, có dấu cách và dạng `+84`.
- **C4:** hộp đã chọn được vẽ sau cùng.
- **C5:** phím F / "Duyệt tất cả trang" hỏi lại trước.

**Giai đoạn 1**
- **Nhóm mới `APPROVED`** ("Đã duyệt, chờ xuất"): duyệt workspace không xử lý lại các file này.
- **Nút Duyệt workspace** tự làm mới danh sách trước khi mở hộp thoại.
- **Thông báo lỗi:**
  - toast lỗi quy tắc (ValueError) không còn kèm dòng code;
  - bỏ nhãn "Tệp";
  - báo rõ khi worker quá giờ hoặc khoá bận;
  - báo rõ đường dẫn quá dài trước khi xuất;
  - báo nơi có bản gốc của file trùng.
- **Trạng thái hiển thị:**
  - hiện trạng thái Tạm dừng;
  - cảnh báo khi sửa file đã bàn giao.
- **Thao tác:**
  - hỏi lại trước khi "Bỏ chọn tất cả";
  - đổi trang hoặc mở file thì cuộn về đầu trang và tắt chế độ khoanh.
- **Hộp thoại duyệt:** giữ focus trong hộp thoại và trả focus về nút đã mở.
- **Tên loại đề xuất** hiện bằng tiếng Việt; thêm aria-label.
- **Thư mục con của folder bệnh nhân:**
  - nhận seed tên/mã theo folder bệnh nhân gần nhất;
  - xuất giữ nguyên cấu trúc con.
- **Che lẹm chữ theo tên folder:** cụm phải có họ và không chứa nhãn.

**Giai đoạn 2**
- **Lọc từ OCR trùng lớp chữ** dùng số thực.
- **Fingerprint OCR** truyền từ coordinator sang worker.
- **`_strip_accents`** được cache.
- **Cho phép 3 worker:** mặc định 3 khi máy có từ 8 luồng, còn lại 2.

**Giai đoạn 3**
- **Tự chọn 4 rule đã kiểm trên dot16.** Số lần Claude cũng che / số lần công cụ để chưa chọn:

  | Rule | Claude che / để chưa chọn |
  |---|---|
  | `memorized_staff_mid_given` | 648/648 |
  | `memorized_staff_sur_given` | 43/43 |
  | `memorized_patient_ocr_full` | 29/29 |
  | `v20_title_name` | 20/20 |

  Không tự chọn hai trường hợp:
  - đề xuất bị gắn cờ hình học (tên vắt qua ô/cột);
  - cặp đệm+tên không dấu ("Van Hai" cũng là chữ lâm sàng).

  Các rule dưới 100% hoặc ít mẫu vẫn để duyệt.
- **`benchmarks/compare_outputs.py`:** script so sánh, đã loại nhãn "Tuổi:" khỏi phép đo tên.

**Giai đoạn 4**
- Viết lại test updater theo API tải zip hiện tại.
- Assert đổi sang thông báo tiếng Việt.
- Đóng các handle sqlite còn mở trong test.
- Test focus khớp hành vi mới.

**Chạy thật dot18** (53 file, 3 worker, bản sao tạm đã xoá)
- Xử lý mất 225 s. Các lần chạy cũ với jobs=2/3 mất 179–296 s, nên chênh lệch nằm trong nhiễu và chưa chứng minh được là nhanh hơn.
- Danh sách cảnh báo: 13 Bị chặn, 1 Cần xem trang scan, 39 Sẵn sàng duyệt.
- Duyệt workspace và xuất được 52 file: 39 `WORKSPACE_APPROVED`, 13 `ACCEPTED_WARNINGS`.
- Tự chọn mới: 29 theo rule đã kiểm, 47 theo tên lặp lại trong tài liệu.
- So từng chữ với bản xuất cũ:
  - tên 289 che, 0 lộ; SĐT 5/5; BHYT 11/11;
  - 0 chữ đổi trạng thái trong các file có ở cả hai bản;
  - bản mới xuất thêm 1 file.

**Chưa làm hoặc chưa đo**
- Giữ một tiến trình OCR sống lâu (P4): công trung bình, để sau.
- Tái dùng worker giữa các file: bỏ, vì mất tính cách ly từng file.
- Gói OCR tiếng Việt: là thay đổi môi trường máy.
- Đo lại độ chính xác dot16 với rule mới.
- Đo tốc độ trên máy không tải.
- File trùng ở folder khác: chỉ báo rõ lý do, chưa tự xuất cả hai.
- Hai file cùng bệnh nhân xuất lần lượt bằng nút từng file vẫn ra 2 thư mục, đúng quy ước `_CopyN` trong hướng dẫn.
