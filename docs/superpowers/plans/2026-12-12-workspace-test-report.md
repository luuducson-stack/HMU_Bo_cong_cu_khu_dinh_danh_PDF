# Báo cáo test Playwright: chức năng Workspace (workspace mới) - 2026-12-12

Môi trường: bản sao code hiện tại, `HMU_DESKTOP_PATH` trỏ vào Desktop giả, workspace mới `WS_QA` và `WS_QA2`, PDF tự tạo (tên/SĐT giả). Không đụng workspace thật. Chỉ test và ghi nhận, không sửa code. Ảnh chụp: `playwright-screens-3/`.

Ghi chú môi trường: lúc test máy chỉ còn khoảng 450 MB RAM trống nên hàng đợi không nhận file ("Chờ đủ RAM hoặc dung lượng", đúng thiết kế, cần khoảng 1,7 GB). Để test tiếp, các PDF giả được xử lý bằng chính hàm worker của công cụ, chỉ bỏ qua cổng kiểm RAM. Duyệt, xuất và kiểm tra đều làm trên giao diện.

## Đạt
- Tên workspace rỗng, `CON`, có `/`, `..` bị từ chối rõ ràng; quét khi chưa có workspace hoặc Data_Root rỗng có hướng dẫn.
- Quét phân loại đúng: mới / thư mục đích trống / chỉ có manifest (kể cả tên NFD) / PDF rời / thư mục con / thư mục không có PDF.
- Nhấp đôi "Thêm vào hàng đợi" (dialog quét) và "Xuất" chỉ gửi 1 request.
- Xuất đúng cấu trúc thư mục bệnh án, thư mục con, PDF rời; không còn text lộ tên/SĐT.
- Quét lại: "Không có ca mới"; xuất lại: không file mới, không `_Copy`.
- File con mới, ca mới, file đích bị xóa, thư mục đích bị xóa: quét nhận đúng, xuất khôi phục đúng.
- Bảng "Cảnh báo trong workspace" tự cập nhật; dòng hàng đợi có tên thư mục; dialog duyệt gọn câu (các lỗi đã sửa lần trước không tái phát).
- Sửa vùng trên file đã xuất: có cảnh báo "đã sửa sau lần xuất". Sau "Xuất PDF thử" + duyệt + xóa bản cũ + xuất thì bản mới đúng vùng đã thêm.
- Quy mô 330 thư mục: quét 1,9 s, thêm vào hàng đợi 6 s, danh sách quét cắt ở 300 dòng, một lần cập nhật 342 dòng mất 0,15 s.
- 375 / 768 / 1440 không tràn ngang; không có lỗi JS. F5 làm trống ô đường dẫn hàng đợi (an toàn).

## Lỗi tìm thấy (chưa sửa)
1. CAO - đổi workspace làm trộn dữ liệu giữa hai workspace. Sau khi kết nối `WS_QA2`, ô đường dẫn hàng đợi vẫn là `WS_QA\Data_Root` còn thư mục đích đã là `WS_QA2\Data_Deidentified`. Bấm "Xuất các PDF đã duyệt" ghi 11 file bệnh án của `WS_QA` vào `WS_QA2`. Có từ bản gốc (`applyWorkspace` trong `ui/review.js` chỉ đổi thư mục đích). Danh sách hàng đợi cũng chung cho mọi workspace.
2. CAO - hai mục hàng đợi cùng đích thì xuất ra thư mục mã băm. File nguồn bị thay rồi thêm bằng nút "Thêm vào hàng đợi" tạo mục thứ hai cùng tên. Sau khi xóa bản ở đích và xuất: `3004_.../<mã>/ho_so.pdf` (cả bản cũ lẫn mới), không có `3004_.../ho_so.pdf`, thông báo "Đã xuất 2 PDF", quét sau vẫn báo "Thiếu file". Đây là giới hạn đã ghi chú `shortcut:` ở `batch.py:1149` trong phần bỏ-qua-file-đã-có (Task 2).
3. CAO - file nguồn bị thay sau khi đã vào hàng đợi thì xuất ra nội dung cũ, không cảnh báo. Thay `3007/ho_so.pdf` (nội dung "BAN MOI"), xóa bản đích, quét: "đã nằm sẵn trong hàng đợi... bấm Xuất". Bản xuất vẫn là nội dung cũ. Nếu bản đích còn, quét báo "đã có đủ".
4. TRUNG BÌNH - hướng dẫn thay bản đã xuất thiếu bước. Thông báo chỉ nói "xóa file đó trong Data_Deidentified rồi xuất lại". Làm đúng như vậy thì bản cũ mất mà 0 file được ghi ("Vùng khử hoặc phiên bản QC thay đổi; cần xuất và kiểm lại"). Đúng thứ tự: mở file, sửa, "Xuất PDF thử", "Duyệt workspace", xóa bản cũ, xuất. Dòng trạng thái còn nói "tất cả đã có trong Data_Deidentified".
5. THẤP - thư mục đích tên NFD (hay gặp khi chép từ Mac): bước tạo sẵn thư mục (`delivery.py` `preclone_patient_folders`) tạo thêm thư mục NFC rỗng trùng tên nhìn giống hệt; PDF vào thư mục cũ.
6. THẤP - nút "Thêm vào hàng đợi" báo "Đã tạo sẵn 8 thư mục bệnh án trống" dù các thư mục đã có file; tạo cả thư mục rỗng cho ca không có PDF.
7. THẤP - sau khi thêm từ dialog quét, bộ lọc còn ở "Đã bàn giao" (do lần xuất trước) nên không thấy file mới (342 file, hiện 11).
8. THẤP - "Đang xử lý: 331" trong khi "0 đang chạy" (file chờ cũng tính); dòng chưa đủ điều kiện trong kết quả xuất chỉ ghi `ho_so.pdf`, không kèm thư mục bệnh án.

## Chưa kiểm tra
Dữ liệu thật trên Desktop, PDF scan cần OCR, trạng thái QC bị chặn, hộp chọn thư mục của hệ điều hành, ổ mạng, đường dẫn rất dài, trình duyệt khác Chromium.

## Đã sửa lỗi 1-4 (2026-12-12)

Nguyên nhân gốc:
- Lỗi 1: `applyWorkspace` đổi thư mục đích nhưng không đổi ô đường dẫn hàng đợi.
- Lỗi 2, 3: hàng đợi nhận diện file theo (đường dẫn, nội dung), còn quét/xuất/duyệt chỉ nhìn đường dẫn, không so với file trên đĩa.
- Lỗi 4: thông báo thiếu bước và dòng trạng thái nói "tất cả đã có".

Đã sửa:
- `ui/review.js`: đổi workspace thì ô đường dẫn đi theo; thông báo ghi đủ thứ tự thay bản cũ; không còn nói "tất cả đã có" khi đích đang giữ bản cũ; dialog quét liệt kê file nguồn đã đổi.
- `batch.py`: `outdated_rows` so file nguồn với hàng đợi. Không bao giờ xuất nội dung cũ; mục cũ bị mục mới thay thế thì bỏ qua khi xuất, duyệt và đếm.
- `app.py`: quét coi file đã đổi nội dung là chưa vào hàng đợi.

Kiểm chứng: `Ran 709 tests ... OK (skipped=1)`, mọi `test_ui_*.js` PASS, chạy lại cả bốn kịch bản trên giao diện (ảnh `playwright-screens-3/fx-*.png`). Vẫn dùng hàm xử lý trực tiếp thay cho bộ điều phối vì máy thiếu RAM.

Giới hạn:
- Chỉ phát hiện nguồn đã đổi khi mục đó còn trong hàng đợi. Nếu đã xóa mục khỏi hàng đợi, quét vẫn so theo tên và báo "đã có đủ".
- Mục cũ vẫn nằm trong danh sách hàng đợi (hai dòng cùng tên); xóa tay được.
- Lỗi 5-8 chưa sửa.

## Đã sửa lỗi 5-8 và lỗi 9 mới phát hiện (2026-12-12)
- 5: bước tạo sẵn thư mục (`delivery.py`) dùng lại thư mục cùng tên dù khác dạng Unicode/hoa thường; thư mục con vẫn giữ nguyên khi xuất.
- 6: chỉ báo những thư mục vừa tạo; ca không có PDF không còn bị tạo thư mục rỗng.
- 7: thêm file xong thì bộ lọc về "Tất cả".
- 8: đổi nhãn "Chờ/đang xử lý"; dòng chưa xuất được kèm tên thư mục bệnh án.
- 9 (lộ ra khi chạy dữ liệu thật): đọc `coordinator_status.json` đúng lúc bộ điều phối đang thay file bị Windows từ chối, `/batch/status` trả 400, giao diện coi là mất kết nối rồi tự nhảy về "Ca đang mở". Server nay đọc lại; kết nối lại thì giữ nguyên tab.

Kiểm chứng: `Ran 712 tests ... OK (skipped=1)`, mọi `test_ui_*.js` PASS.

## Test trên dữ liệu thật
Bản sao `QuangVu_dot18.1` (2 bệnh nhân, 117 PDF, 175 trang) trong Desktop giả, dùng bộ điều phối thật. Bản gốc chỉ được đọc: dấu vân tay 256 file trước và sau giống hệt. Các bản sao đã xóa.

| Bước | Kết quả |
|---|---|
| Quét | 0,3 giây, 117 file |
| Xử lý | khoảng 5 phút, 0 lỗi |
| Trạng thái QC | 90 sẵn sàng, 26 còn cảnh báo (chủ yếu tên nhân viên y tế/người chưa rõ vai trò), 1 có trang scan |
| Duyệt workspace | 116 file, 12 giây (26 file chấp nhận cảnh báo) |
| Xuất | 116 PDF, 5 giây, đúng cấu trúc, không `_Copy`; file scan không được xuất |
| Soát OCR độc lập 116 bản xuất | 0 file còn đọc được tên bệnh nhân, mã bệnh nhân, SĐT, số BHYT (đối chứng: bắt 12/12 file gốc) |
| Mã hồ sơ/bệnh phẩm | đọc được ở 7/12 file gốc, 0/116 bản xuất |
| Thay 1 file nguồn, thư mục NFD, thêm 1 file con | cảnh báo đúng, không ghi nội dung cũ, bản mới ghi đúng chỗ, không sinh thư mục trùng |
| Đổi workspace rồi xuất | không chép chéo |

Chưa kiểm được: tên/logo bệnh viện ở đầu trang (cách soát không phát hiện cả trên bản gốc), chữ ký, mã vạch/QR, chữ viết tay, tên nhân viên y tế. Chưa xem trang nào bằng mắt. 26 cảnh báo được chấp nhận chỉ để chạy thử; dùng thật phải xem trước khi duyệt.

Ghi nhận thêm, chưa sửa: bảng đếm workspace chỉ cập nhật khi hàng đợi dừng; khi chỉ còn file chờ xem trang scan, dialog quét vẫn bảo bấm "Chạy / tiếp tục".

## Thêm bệnh án vào workspace đã xử lý (2026-12-14, bản sao dữ liệu thật)
Lượt 1: 1 bệnh nhân, 52 PDF, xử lý, duyệt, xuất. Lượt 2: thêm nguyên 1 bệnh nhân mới (64 PDF) và 1 file vào bệnh nhân cũ.

| Kiểm tra | Kết quả |
|---|---|
| Quét lượt 2 | 65 file mới, 52 file đã có |
| Thêm vào hàng đợi | 65 mục mới, mục cũ không chạy lại, tạo 1 thư mục |
| Duyệt và xuất | chỉ phần mới: 64 file (1 file trang scan chờ che tay) |
| 52 bản xuất cũ | nội dung và thời gian sửa không đổi |
| Quét lại, xuất lại | không thêm mục trùng, không ghi file nào |
| Xóa hết hàng đợi rồi quét | 116 file báo đã có, chỉ thêm 1 file chưa xuất |

Cách chạy: đi qua đúng các API mà nút bấm gọi, không bấm trên giao diện. Máy chạy pin nên bộ điều phối không tự chạy (đúng thiết kế); file được xử lý bằng hàm worker của công cụ. Bản gốc không đổi, bản sao đã xóa.

## Thêm bệnh án mới, bấm trên giao diện bằng Playwright (2026-12-14)
Bản sao `QuangVu_dot18.1` đúng trạng thái hiện tại (117 nguồn, 117 đã xuất, hàng đợi trống) + 1 bệnh án mới 18 PDF (lấy từ bản sao dot17). Bộ điều phối thật, máy cắm sạc.

| Bước | Giao diện hiển thị |
|---|---|
| Quét trước khi thêm | "Không có ca mới", không có nút Thêm |
| Quét sau khi thêm | 1 mới, 2 đã có đủ; "Thêm 18 file vào hàng đợi" |
| Thêm | tạo 1 thư mục đích; 18 mục "Chờ xử lý" |
| Chạy / tiếp tục | khoảng 1 phút, tối đa 3 file song song, có lúc báo "Chờ đủ RAM" rồi tự chạy tiếp; không mất kết nối, không nhảy tab |
| Xử lý xong | 13 QC PASS, 5 NEEDS_REVIEW; bảng cảnh báo: "Bị chặn: 5 · Sẵn sàng duyệt: 13" |
| Duyệt workspace | 18 file, 5 chấp nhận cảnh báo (chỉ để thử); sinh file danh sách cảnh báo |
| Xuất | 18 PDF; "18 đã bàn giao" |
| Quét lại | "Không có ca mới: tất cả 3 thư mục" |

Trên đĩa: 117 bản xuất cũ giống hệt, tổng 135/135, không `_Copy`. Bản gốc không đổi, bản sao đã xóa. Chưa soát OCR 18 bản xuất mới.

## Sau khi sửa hàng đợi + nhận diện, Playwright với dữ liệu thật (2026-12-16)
14 PDF thật chọn từ `QuangVu_dot19` (có QR thanh toán, mã vạch, trang scan, tên nhân viên), chép vào workspace thử `PW19`, server 2.0 cổng 8790, bộ điều phối thật.

| Bước | Kết quả |
|---|---|
| Đợt 1: Quét Data_Root, thêm, chạy | 11 file, xử lý xong |
| Vùng che đợt 1 | 3 QR lớn (`deid_qr_image`) và 4 QR vector đỏ; mọi ảnh mã vạch/QR nhỏ đều nằm trong vùng đỏ; 4 ảnh nội soi màu giữ (vàng) |
| Duyệt workspace, xuất | 11/11 |
| Đợt 2: thêm 2 thư mục mới, bấm nút "Thêm vào hàng đợi" thường | "Đã thêm 3 file mới vào hàng đợi (bỏ qua 11 file đã có trong Data_Deidentified)" |
| Bấm lại lần nữa | "Không có file mới để thêm (bỏ qua 3 file đã nằm trong hàng đợi, 11 file đã có trong Data_Deidentified)" |
| Trang scan đợt 2 | 9 trang OCR_RULES (chỉ che định danh), 1 trang FULL_MASK (ít chữ); 2 tên được nối phần xuống dòng |
| Duyệt workspace | 1 file; 2 file có trang scan chưa xem bị giữ lại đúng thiết kế |
| Xuất | 1 PDF mới; 11 bản cũ giống hệt; không `_Copy` |
| Soát OCR độc lập 12 bản xuất | 0 file đọc được tên BN / SĐT / BHYT (đối chứng gốc: tên 12/12, SĐT 7/12) |
| Mã vạch vector | 39 trong bản gốc, 0 còn trong bản xuất |

Chưa kiểm: không mẫu nào có câu "Kính chuyển bệnh viện…" ở lớp chữ; trang scan OCR_RULES không tự che logo/tên bệnh viện trong ảnh (phải xem tay); chưa xem bằng mắt. Bản sao đã xóa, nguồn dot19 không đổi.

Ghi nhận, chưa sửa: bộ đếm workspace chỉ tính mục trong hàng đợi ("Đã xuất: 18", không tính 117 file cũ); 5 file cảnh báo bị gọi là "Bị chặn" dù vẫn duyệt được; sau khi duyệt, dòng hàng đợi ghi "chờ xử lý cảnh báo/bàn giao" dù đã chấp nhận.
