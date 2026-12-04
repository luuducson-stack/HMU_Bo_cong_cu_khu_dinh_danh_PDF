# Dây chuyền workspace: kết quả nghiệm thu và các quyết định (2026-12-04)

Nhánh `feature/workspace-deid-chain`, commit cuối trước báo cáo: `e63ee87`. Chưa push, chưa gộp vào `dev`.

## Kết quả trên bản sao 43 file của dot10

| Chỉ số | Kết quả | So sánh |
|---|---|---|
| Xử lý | 43/43, khoảng 220 s | |
| File bị chặn QC | 10 | lần làm tay dot10: 18 |
| Danh sách cảnh báo | 6,4 s | ngưỡng đạt < 15 s |
| Duyệt workspace | 43 file, 14 s, ghi được file đồng ý | thư mục thử, người duyệt "KIEM THU tu dong" |
| Xuất | 43/43; 32 `WORKSPACE_APPROVED`, 11 `ACCEPTED_WARNINGS` | |
| Đối chiếu rule /deid | còn mực: đuôi dấu phẩy ≤ 0,5 pt và nhãn chức danh dưới con dấu đã gỡ | đo trước đợt sửa cuối |
| OCR độc lập | 0 tên bệnh nhân, 0 BHYT, 0 khối chữ ký; 3 chuỗi dạng số điện thoại | đo trước đợt sửa cuối |

Test: 534 Python, 6 lỗi có sẵn từ trước và 1 test chập chờn (`test_batch_runtime`, chạy riêng đạt); giao diện chỉ còn lỗi huy hiệu phiên bản có sẵn.

## Đợt sửa 2026-12-04 (rule mới `labelled_pii_proposals`) và nghiệm thu lại

Chạy lại trên bản sao mới: 43/43 xử lý (khoảng 260 s), duyệt 43, xuất 43/43, nhãn 32 `WORKSPACE_APPROVED` + 11 `ACCEPTED_WARNINGS`. 537 test, còn đúng 6 lỗi có sẵn.

Đã xem lại 70 trang bằng ảnh ghép (độ phân giải thấp, chi tiết rất nhỏ có thể không thấy):

- Đã hết lộ ở các file 4, 5, 7, 8, 9, 22, 23, 25, 32, 33, 34, 41 (bảng bên dưới là kết quả TRƯỚC đợt sửa).
- Rule mới chỉ trúng đúng các chỗ này (18 đề xuất), không thấy che lẹm mới.
- **Vẫn lộ:** file 26 (trang chụp giấy ủy quyền viết tay). Phải che tay.
- Còn nhìn thấy, cần bạn quyết có che không: "Mã kết nối" trong bảng dịch vụ (file 2, 3), "Mã ghép nối" (file 4), "Mã đơn thuốc" (file 14), số giấy ra viện (file 15), số phiếu (file 24), một mã trên phiếu ăn (file 32).

Kết luận mới: các chỗ lộ đã biết trên lớp chữ đã được sửa; hồ sơ có trang chụp/scan vẫn phải xem và che tay trước khi bàn giao.

## Đợt sửa 2026-12-05: trang scan, trang xoay, họ "Kim"

- Rule /deid đọc thêm chữ OCR (chỉ phần lớp chữ không có), xử lý trang xoay, nhận họ "Kim" (trừ cụm vật tư như "kim luồn", "kim tiêm").
- Người dùng quyết định: giữ nguyên 6 loại mã còn hiện; không khóa duyệt file có trang scan.
- Dữ liệu giả 3 file: trang scan chữ in được che hết các mục thử. Trang chữ và trang xoay còn 2 tên do lớp chữ của file giả dính chữ ("thụhưởng"), nghĩa là rule nhãn sẽ trượt nếu lớp chữ thật dính như vậy.
- dot10: 43/43, nhãn không đổi, ảnh xuất **không khác** đợt 2026-12-04 (70 trang). File 26 (chữ viết tay) vẫn lộ.
- Lần chạy đầu của đợt này che lẹm tiêu đề và nhãn trên 13 trang (OCR đọc đè lên lớp chữ); đã sửa.
- 544 test, còn đúng 6 lỗi có sẵn.
- Chưa thử trên trang scan chữ in thật, chỉ trên dữ liệu giả.
- Các dòng "Còn sót" bên dưới về họ "Kim" và trang xoay đã cũ.

## Xem bằng mắt trước đợt sửa 2026-12-04: CHƯA ĐẠT

Số thứ tự file theo `13_contact_sheet.py`. Không ghi giá trị ở đây.

**Lộ mà công cụ KHÔNG cảnh báo (nhãn `WORKSPACE_APPROVED`):**

| File | Còn thấy |
|---|---|
| 22, 23 | số điện thoại sau "SĐT liên hệ:" |
| 5, 9 | một phần năm sinh (hai số cuối) |
| 41 | tên nhân viên sau "KS." |

**Lộ nhưng có cảnh báo (nhãn `ACCEPTED_WARNINGS` khi người duyệt đồng ý):**

| File | Còn thấy |
|---|---|
| 26 | trang chụp "giấy ủy quyền": tên, ngày sinh, CCCD, chữ ký viết tay, không che gì (chỉ được đánh dấu là trang scan) |
| 4, 7, 8 | tên nhân viên sau "Digital signed by" / "Printed by" |
| 32, 33, 34 | tên kế toán dưới khối ký |
| 25 | tên người thụ hưởng viết không dấu |

Kết luận: **chưa nên bàn giao hồ sơ chỉ dựa vào nút "Duyệt workspace"**. Phải xem tay các file bị chặn và trang scan, và sửa các rule trên trước.

## Còn sót hoặc chưa làm (cần bạn biết trước khi dùng)

- Một số điện thoại sau "SĐT liên hệ:" trong 1 file không được engine nhận ra (engine cũ, chưa sửa).
- Engine không nhận ra họ "Kim" (ghi chú đợt dot16, chưa sửa).
- Rule /deid chỉ đọc lớp chữ: trang scan, ảnh chụp, trang xoay phải xem bằng mắt.
- Ảnh chuyên môn nằm trong dải đầu trang (15% trên cùng) vẫn có thể bị rule logo xóa.
- Trang scan lưu thành nhiều dải dưới một lớp chữ mỏng không được xếp vào nhóm "cần xem trang scan".
- Thông báo sau khi duyệt không đếm các file chỉ mang cảnh báo trang scan.
- Danh sách cảnh báo không tự tải lại sau khi xuất; bấm "Làm mới".
- `benchmarks/deid_parity_check.py` sẽ báo cả ảnh chuyên môn được cố ý giữ.
- Job tạo bởi phiên bản cũ không mở được nữa (đổi chính sách): hoàn tất và sao lưu `HMU_JOBS` trước khi dùng bản mới.
- Bộ đệm mã theo thư mục (`folder_values_private`) chứa mã hồ sơ và không bị xóa khi xóa job.
- File `qc.json` bàn giao có tên người duyệt (`approved_by`).
- Chưa cập nhật skill `/deid` (ngoài repo).

## Quyết định tôi tự đưa ra (sai thì tốn gì)

### Lệch so với thiết kế hoặc ảnh hưởng quyền riêng tư

| Mã | Quyết định | Nếu sai |
|---|---|---|
| R34 | Bỏ bước "máy tự chọn che đề xuất loại an toàn" (spec D4 phần 2): đo 487 job không có trường hợp nào, và nó đảo ngược thao tác bỏ chọn | khôi phục bằng git revert |
| R36 | File đã duyệt hàng loạt không bao giờ mang nhãn `HUMAN_REVIEWED`; sửa nội dung sau đó thành `BULK_THEN_EDITED` | file được xem lại thật vẫn mang nhãn này |
| R38 | Che ảnh có cạnh ngắn < 80 pt và cạnh dài < 240 pt (theo script 7 của /deid); ảnh trong khối "Hình ảnh" được giữ | ảnh chuyên môn nhỏ ngoài khối đó bị che |
| R3, R3b | Tên viết tắt: tiền tố 2–3 chữ hoa, trừ TP, TX, CT, MRI, XQ, SA, XN… | tên có 1 chữ tiền tố không bị che |
| R4 | Số sau nhãn BHYT chỉ che khi đủ 8 chữ số | số thẻ ngắn hơn không bị che bởi rule này |
| R5 | Tên theo thư mục chỉ tự che khi viết hoa và đúng thứ tự | tên viết thường hoặc đảo thứ tự không tự che |
| R14b, R17 | Dòng đầu trang: bỏ qua câu tường thuật "điều trị tại…"; chữ có dấu khớp đúng mẫu gốc | header viết sai dấu bị sót |
| R16 | Dòng tiêu đề ngắn được che ở cả nửa phải (772 mã BM và 145 dòng khoa từng bị sót) | dòng ngắn trong thân bài ở đầu trang bị che |
| R18, R22–R24 | "Mã" phải đủ 6 chữ số, không giống ngày, giờ, số đo; quét cả dòng nhãn | mã ngắn không bị che |
| R19, R20 | Che mã cả khi viết dính (đo 307 chỗ từng lọt) | nhãn dính liền bị che một phần |
| R25, R25b | Mực chữ ký bỏ qua ảnh lớn ≥ 200 pt, trừ ảnh nhỏ đặt trên | hình chèn nhỏ bị cắt |
| R31 | Ảnh logo/mã chỉ được gỡ khi không đè ảnh khác, nếu đè thì tô trắng như cũ | chữ dưới khung bị tô trắng |
| R29 | Lưu đệm mã theo thư mục (nếu không, thư mục 259 file chậm thêm 33 phút) | đệm chứa mã hồ sơ |

Ngoài ra bạn đã cho phép trong chat: gỡ ảnh logo/mã vạch khi xuất thay vì tô trắng.

### Quyết định kỹ thuật khác

| Mã | Quyết định |
|---|---|
| R1, R7 | Sửa dữ liệu mẫu của test (ảnh giữ đúng tỉ lệ khung; PDF mẫu phải khác nhau) |
| R2 | Gộp hai chú thích chữ ký trùng nhau thành một |
| R6 | QC báo cả mã vạch vector và đề xuất `deid_*` bị bỏ chọn |
| R8 | Hai API đọc danh sách cảnh báo chạy ngoài khóa chung của máy chủ |
| R9, R37 | Nhãn duyệt gắn với nội dung; ghi file đồng ý trước khi duyệt; lỗi file nào hoàn tác file đó |
| R10 | Hộp xác nhận khóa phím tắt, Esc là Hủy |
| R11 | Nghiệm thu trên thư mục thử, không đụng `HMU_JOBS` của bạn |
| R12, R12b, R13 | Giới hạn kích thước cho mã vạch dạng dải và logo (theo số đo trên file thật) |
| R15 | Trang xoay vào nhóm cần xem |
| R21 | Mã ở dòng dưới phải nằm trong 200 pt từ nhãn |
| R28 | Đề xuất /deid chạm chữ ICD10 để bỏ chọn, QC báo cho người xem |
| R30 | Sửa giao diện thì dựng lại `review.html` |
| R32 | Không còn hiệu lực (thuộc bước tự chọn đã bỏ ở R34) |
| I-2 | Không thêm rule cho banner đầu trang: không có trường hợp nào trong 4.815 file |

## Thư mục thử trên Desktop

`KiemThu_Chuoi_dot10` và `KiemThu_Chuoi_dot10_duyet` chứa bản sao dữ liệu bệnh nhân dùng để nghiệm thu. Xem xong nên xóa.
