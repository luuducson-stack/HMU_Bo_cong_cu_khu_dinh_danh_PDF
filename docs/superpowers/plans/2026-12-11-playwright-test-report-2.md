# Báo cáo test Playwright lần 2 (toàn bộ chức năng và giao diện) - 2026-12-11

Môi trường: bản sao của project trong thư mục tạm, `HMU_DESKTOP_PATH` trỏ vào Desktop giả, dữ liệu là PDF tự tạo (tên/SĐT giả). Không dùng workspace thật. Chromium của Playwright, viewport 1440 / 1024 / 768 / 480 / 375. Code là bản đã sửa lỗi nhẹ (702 test Python + test_ui_*.js xanh). Lần này chỉ test và ghi nhận, không sửa code. Ảnh chụp: `playwright-screens-2/`.

## Kết quả PASS

**Workspace và khởi động**
- Tên workspace không hợp lệ (`a/b:c`) -> thông báo lỗi rõ, không tạo thư mục. Tên hợp lệ -> tạo `Data_Root`, `Data_Deidentified`, hiện đường dẫn.

**Ca đang mở: Duyệt cả ca**
- Mở thư mục 3 file: nút "Duyệt cả ca" hiện; dialog liệt kê file + số trang chưa duyệt.
- Nút xác nhận chỉ bật khi tích đồng ý và người duyệt >= 2 ký tự (rỗng/khoảng trắng bị chặn); bỏ tích -> tắt lại. Mỗi lần mở lại dialog bỏ tích đồng ý.
- Tab / Shift+Tab xoay vòng trong dialog; Escape và "Hủy" đóng; phím tắt A/D/F không chạy phía sau dialog.
- Nhấp đôi "Đồng ý" -> chỉ 1 request `/case/approve`. Kết quả: 1 toast + dòng trạng thái, `fileSelect` thành (2/2).
- Bấm lại khi đã duyệt hết -> toast "Tất cả 3 file ... đã được duyệt", không mở dialog.
- Xuất ca: 3 PDF + manifest + qc.json; PDF xuất phẳng (không còn text layer), không lộ tên/SĐT.
- Ca có trang scan phẳng chưa xem: dialog tách nhóm "trang scan 1" + nút "Mở", dòng cảnh báo "KHÔNG được duyệt"; duyệt xong chỉ 1/2 file, toast info giải thích, danh sách "Mở / duyệt" ở phần xuất. Nút "Mở" chuyển đúng file và đóng dialog.
- Khoanh tay thêm vùng ("Vùng bổ sung 1"), "Duyệt tất cả trang" có hộp xác nhận riêng cho trang scan. Sau đó ca duyệt đủ 2/2 và xuất 2 PDF.
- Ca có file scan kiểu giấy tờ (có "CCCD") -> trang bị che toàn trang (FULL_MASK), được duyệt cả ca đúng thiết kế.
- Xung đột hai tab: tab thứ 2 duyệt trước; tab 1 (dialog cũ) bấm xác nhận -> server trả 409, UI toast "[Lỗi Xung đột] ...", đóng dialog, bỏ tích đồng ý, tải lại trạng thái "Tất cả 2 file ... đã được duyệt". Không duyệt đôi.

**Hàng đợi / Data_Root (Task 2)**
- Quét lần 1: 6 thư mục mới + 1 thư mục không PDF + PDF rời; thêm 9 file; tạo sẵn 5 thư mục bệnh án rỗng.
- Chạy -> 9 chờ duyệt, QC PASS; "Duyệt workspace" -> xuất 9 PDF đúng cấu trúc (thư mục lồng `x/b.pdf`, PDF rời), không lộ text.
- Quét lại -> "Không có ca mới: tất cả 6 thư mục đã có đủ", không có nút thêm.
- Kịch bản người dùng: xóa 1 file ở đích, xóa hẳn 1 thư mục bệnh án ở đích, thêm file con mới vào ca cũ, thêm ca mới + thư mục đích rỗng khác hoa/thường. Quét nhận đúng: Thiếu file / Mới / Thư mục đích trống. Thêm đúng 2 file; xuất ra 5 PDF (3 khôi phục + 2 mới), bỏ qua 6 file đã có, **không tạo `_Copy`**, ghi vào thư mục cũ `2305_hoang van em` (không tạo thư mục trùng tên).
- Mở file hàng đợi ("Mở / duyệt") không ghi đè ô "Thư mục nhận kết quả" (lỗi đã sửa lần trước không tái phát).
- Xóa 1 mục khỏi hàng đợi: hộp xác nhận, file nguồn và PDF đã xuất vẫn còn.
- Lọc hàng đợi, Chọn tất cả / Bỏ chọn, "Làm mới" hoạt động.

**Chức năng có sẵn**
- Phím tắt A/D (trang), E/Q (file), Space (duyệt trang), W (lưu), \` (bật/tắt bàn phím tay trái).
- Báo cáo Markdown (Z) mở/Escape đóng; dialog "Phiên bản & Cập nhật" mở/đóng (không bấm cập nhật).
- Mở PDF tải lên, "Xuất PDF thử" (link `HMU_CASE_0001_DRAFT.pdf` tải được), "Xuất PDF chính thức" bị chặn khi chưa duyệt hết trang với thông báo rõ; sau khi duyệt xuất được, file `application/pdf`.
- File PDF hỏng trong Data_Root: không crash, dòng "Lỗi" kèm "Thử lại / Mở thử / Xóa"; Thử lại báo lại lỗi, không treo hàng đợi.

**Giao diện / an toàn**
- Không tràn ngang ở 1440, 1024, 768, 480, 375 (tab Ca và tab Hàng đợi); dialog quét vừa màn hình 375px.
- A11y tự động: không nút/ô nhập thiếu nhãn, không trùng id, không tabindex dương, 5 dialog có role/aria-modal/aria-labelledby.
- Chế độ tối của hệ điều hành: giao diện luôn sáng, đọc được (không có style tối).
- API: POST không token hoặc sai token -> 403 (`/case/approve`, `/batch/scan_root`, `/batch/enqueue`, `/batch/release_folder`); Host lạ -> 403; `/batch/enqueue` với `skip_existing` bỏ qua đường dẫn client gửi (dùng workspace_config).
- Không có exception JS; không có traceback ở server. Console chỉ có 3 lỗi 4xx do chính test gây ra (tên workspace sai, `save_page` thiếu trường, xung đột 409).

## Trạng thái sửa lỗi (cập nhật sau khi sửa)
Lỗi 1-5 ĐÃ SỬA, có test và đã kiểm lại bằng Playwright (ảnh `playwright-screens-2/pw-13-queue-fixed.png`):
1. `ui/review.js` `refreshBatch`: bảng "Cảnh báo trong workspace" đọc lại một lần khi trạng thái các file đổi lúc hàng đợi rảnh (xuất, lỗi lúc thêm, xóa). Đang chạy thì chờ chạy xong; tab Ca đang mở hoặc chưa có workspace thì không tải. Kiểm lại: sau xuất "chờ xuất 0 · đã xuất 11", sau xóa/thêm file lỗi "không xuất được" đổi ngay, không cần bấm "Làm mới". Test: `test_ui_workspace_issues.js`.
2. `error_pipeline.py`: thêm 2 câu dịch cho lỗi thư viện PDF với file không phải PDF ("Failed to open file…", "code=7: no objects found"). `ui/review.js`: `cleanErrorText` bỏ dấu `\` kép, thay đường dẫn bản làm việc `source_private.pdf` bằng tên file thật, bỏ tên lớp lỗi (`FileDataError:`) ở lỗi không phải lỗi code; vị trí `@ batch.py:180` chỉ còn ở lỗi code; toast không lặp lại câu thông báo trong "Gốc lỗi". Test: `test_error_messages.py`, `test_ui_queue_polish.js`. Lưu ý: dòng lỗi đã lưu trong hàng đợi từ trước vẫn giữ chữ tiếng Anh cũ cho tới khi file đó xử lý lại.
3. Lọc không có kết quả hiện dòng "Không có file nào ở trạng thái "…". Chọn "Tất cả"…"; hàng đợi trống (sau lần tải đầu) hiện hướng dẫn thêm file. `#batchEmpty` trong `ui/review.html`. Test: `test_ui_queue_polish.js`.
4. Dòng hàng đợi hiện `to_1.pdf (2301_NGUYEN VAN AN)`; thư mục lồng hiện `(2306_X/x)`; PDF rời trong Data_Root không có ngoặc; đường dẫn đầy đủ nằm ở tooltip. Test: `test_ui_queue_polish.js`.
5. Dialog "Duyệt workspace" chỉ nêu các câu có số khác 0 ("Sẽ duyệt 1 file. Không file nào còn cảnh báo."); thông báo sau duyệt khi không có cảnh báo: "…không có cảnh báo nào cần chấp nhận. Biên bản duyệt: …". File biên bản vẫn được ghi mỗi lần duyệt (người duyệt, thời gian, digest), nên không bỏ file. Test: `test_ui_workspace_issues.js`.

## Lỗi và vấn đề mới tìm thấy (gốc, trước khi sửa)
1. TRUNG BÌNH (số liệu sai tạm thời): bảng "Cảnh báo trong workspace" không tự làm mới sau khi xuất hàng đợi và sau khi một file báo lỗi. Ví dụ sau xuất: "Đã duyệt, chờ xuất: 2 · Đã xuất: 9 · Không xuất được: 0"; bấm "Làm mới" mới ra "chờ xuất 0 · Đã xuất 10 · Không xuất được 1". `exportFolder` (nhánh batch) gọi `refreshBatch()` nhưng không gọi `loadWorkspaceIssues()` (`ui/review.js` quanh dòng 1142). Cần xác minh có sẵn hay do thay đổi gần đây.
2. THẤP, UX: file PDF hỏng hiện thông báo kỹ thuật: tiếng Anh ("Failed to open file"), lặp "Lỗi hệ thống:", đường dẫn có `\\` kép, đuôi `@ batch.py:180` trong dòng hàng đợi. Sau "Thử lại", nội dung lộ đường dẫn nội bộ `...\jobs\batch\jobs\<hash>\source_private.pdf` (phần sửa lần trước chỉ thay tên trong tiêu đề `[Lỗi File: ...]`, không xử lý nội dung).
3. THẤP, UX: lọc hàng đợi theo trạng thái không có kết quả (ví dụ "Lỗi" khi không có lỗi) -> vùng trống, không có dòng "Không có file nào ở trạng thái này".
4. THẤP, UX: dòng trong hàng đợi chỉ có tên file (`to_1.pdf` xuất hiện 3 lần), không kèm tên thư mục bệnh án; bảng cảnh báo bên dưới thì có.
5. THẤP, UX: dialog "Duyệt workspace" khi cả hai số bằng 0 vẫn ghi "0 file còn cảnh báo sẽ được ghi là đã chấp nhận ... 0 file không xuất được sẽ bị bỏ qua"; vẫn sinh file `DANH_SACH_CANH_BAO_DA_DONG_Y_*.md` dù không có cảnh báo nào.
6. THẤP, a11y: `#auditModal` thiếu `role="dialog"`, `aria-modal`, `aria-labelledby` (5 dialog còn lại đủ).
7. THẤP, giao diện: ở 375px tiêu đề "Khử định danh PDF" bị bẻ thành 4 dòng cạnh logo.
8. THẤP, giao diện: 3 toast xếp chồng ở góc phải che nút "Xuất các PDF đã duyệt" vài giây.
9. QUAN SÁT (engine, không sửa được vì thuộc fingerprint QC): trang scan phẳng "Ho ten benh nhan: BUI VAN KHOA" chỉ khoanh "BUI VAN", thiếu "KHOA". Người duyệt phải khoanh tay (đã thử, khoanh được). Hệ thống chặn "Duyệt cả ca" với trang scan chưa xem nên không lọt tự động.
10. THIẾT KẾ có sẵn, ghi nhận: mở ca local khi đã kết nối workspace tạo sẵn thư mục rỗng cùng tên ca trong Data_Deidentified (kể cả khi chưa xuất). Với Task 2 thư mục này tính là "đích trống" nên không gây lỗi. Xuất lần 2 của ca local vào cùng đích vẫn tạo `_Copy1` (khác với chế độ Hàng đợi) và có toast giải thích.

## Chưa kiểm tra
"Kiểm tra & cập nhật" / "Quay lại bản trước" (gọi GitHub và có thể ghi đè code), hộp chọn thư mục của hệ điều hành ("Chọn thư mục..."), tài liệu OCR thật/chữ viết tay, trạng thái QC chặn (stale), dữ liệu thật trên Desktop, hàng nghìn file, trình duyệt khác Chromium.
