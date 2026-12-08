# So sánh trên dot16 và kế hoạch cải tiến công cụ (2026-12-08)

Không ghi tên, số hay mã thật. Số thứ tự file theo thứ tự `sorted(Data_Root.rglob('*.pdf'))`.

## Cách chạy

| Bản | Cách làm | Thư mục |
|---|---|---|
| Công cụ | Sonnet medium chỉ bấm nút: tạo workspace, quét, chạy, mở danh sách cảnh báo, Duyệt workspace (đồng ý), xuất | `Desktop\SoSanh16_CongCu` |
| Claude tự duyệt | Sonnet high theo skill /deid: xem crop file bị chặn, chọn che, chạy lại, script 0 và 6–13, lan truyền tên, sửa tay | `Desktop\SoSanh16_Claude` |

Cả hai dùng code nhánh `feature/workspace-deid-chain` tại `5e9f652`, 487 file, 728 trang.

Thước đo chung: với mỗi chữ trên lớp chữ PDF gốc, xem ở bản xuất chữ đó còn hiện hay đã bị che (so ảnh điểm). Trang scan đo phần diện tích bị thay đổi.

## Kết quả

| Chỉ số | Công cụ | Claude tự duyệt |
|---|---|---|
| Thời gian | khoảng 1 giờ, người bấm 5 lần | khoảng 6 giờ máy và Claude |
| Chữ thuộc tên bệnh nhân (theo tên thư mục) còn hiện | 200/1.633, ở 80 file | 44/1.633 |
| Dòng "Họ tên…: <tên BN>" lộ nguyên | 49 dòng, 37 file | 0 |
| Tên nhân viên sau nhãn (Chủ tọa, Thư ký, ĐD đánh máy, BS phẫu thuật, BS chỉ định, CN.) | lộ 25 dòng, 19 file | che |
| Số điện thoại | lộ 4 | 0 |
| 24 trang scan/ảnh chụp | gần như không che (≤ 0,6 % diện tích) | che 2–12 % diện tích |
| Che lẹm: nhãn ký tên, chức danh ("NGƯỜI CẤP THUỐC KÝ TÊN", "TRƯỞNG KHOA"…) | không | 104 dòng, 94 file |
| Che lẹm: giới tính Nam/Nữ (tiêu chí bắt giữ) | không | 160 dòng, 116 file |
| Che lẹm: chế độ ăn, cấp chăm sóc, thuốc/liều, mã ICD | không | 47 dòng, 35 file |
| Chỗ công cụ che mà Claude để hiện | 13 chữ | |

Kết luận: công cụ kém hơn ở phần **lộ** (tên bệnh nhân, tên nhân viên, trang scan). Claude tự duyệt kém hơn ở phần **che lẹm** (giới tính, nhãn, nội dung lâm sàng) và tốn khoảng 6 lần thời gian.

## Nguyên nhân chính của công cụ

1. **Tên trùng từ chuyên môn bị loại** (`hmu_recognizers._BAD_NAME_TOKENS_FOLDED`): so ở dạng bỏ dấu nên tên riêng như "Nghiêm" (≈ "nghiệm"), "Trang", "Trường", "Lương" bị coi là từ cấm, kể cả ngay sau nhãn "Họ tên người bệnh:". Một bệnh nhân lộ tên ở khoảng 40 file. Không liên quan họ "Kim" (đã sửa).
2. **Duyệt workspace giữ nguyên đề xuất chưa chọn**: tên nhân viên được phát hiện nhưng gắn `CONTEXT_REQUIRED_REVIEW` / `PERSON_NAME_UNCLASSIFIED` / `GEOMETRY_REQUIRED_REVIEW` nên `selected=False`; bấm duyệt là xuất luôn không che.
3. **Trang ảnh chụp/scan**: rule OCR mới không bắt được ảnh chụp nghiêng bằng điện thoại; header, QR, chữ ký, tên BN trên ảnh và chữ viết tay còn nguyên.
4. Số điện thoại trong câu tự do ("SĐT BS …", dạng có dấu chấm) không được nhận.

## Kế hoạch cải tiến (theo thứ tự tác động)

| # | Việc | Cách làm | Kiểm tra |
|---|---|---|---|
| 1 | Tên trùng từ chuyên môn | Sau nhãn tên mạnh ("Họ tên người bệnh", "Họ và tên", "Người bệnh") và khi khớp token tên thư mục: so từ cấm theo dạng **có dấu**, không theo dạng bỏ dấu | test tên giả "TRẦN VĂN NGHIÊM", "LÊ THỊ TRANG"; chạy lại dot16, đếm lại 49 dòng |
| 2 | Lan truyền tên bệnh nhân theo tên thư mục | Mọi cụm ≥ 2 token liền nhau của tên thư mục trong lớp chữ/OCR → đề xuất che, đã chọn | đếm chữ NAME còn hiện về gần 0 |
| 3 | Nhãn nhân viên | Thêm vào rule nhãn: "Chủ tọa:", "Thư ký:", "Điều dưỡng đánh máy:", "Bác sĩ phẫu thuật:", "BS Chỉ định:", "Bác sĩ tiến hành thủ thuật:", "<giờ> <ngày>, CN./BS./ĐD. <tên>", "Người in:" | 25 dòng ở 19 file |
| 4 | Tên nhân viên đã xác nhận ở chỗ khác | Một tên đã được chọn che (confirmed) ở file khác trong cùng workspace → tự chọn mọi lần xuất hiện khác (ngược với quyết định R34, cần bạn đồng ý) | không tăng che lẹm |
| 5 | Số điện thoại trong câu | Mẫu 10 số bắt đầu bằng 0, cả dạng `xxxx.xxx.xxx`, không cần nhãn; loại trừ khi nằm trong bảng mã/số lượng | 4 chỗ |
| 6 | Trang ảnh chụp | Nắn thẳng ảnh trước khi OCR; tìm QR/mã vạch trong ảnh điểm; dải đầu trang của ảnh; khối chữ ký theo chú thích ký tên | 24 trang |
| 7 | Chữ viết tay | Không tự động được: trang scan có chữ viết tay **bắt buộc che tay** trước khi duyệt (trước đây bạn chọn không khóa, cần quyết lại) | file giấy ủy quyền |
| 8 | Giữ ưu điểm hiện có | Không che giới tính, nhãn ký tên, chế độ ăn, cấp chăm sóc, thuốc, ICD (các lỗi che lẹm của cách Claude tự duyệt); thêm các trường hợp này vào test hồi quy | thước đo che lẹm giữ 0 |

Sau mỗi việc: chạy bộ test, chạy lại dot16 bằng cách bấm nút, đo bằng cùng thước đo và so với bảng trên.

## Kết quả sau khi sửa (2026-12-09)

Chạy lại dot16 bằng bản mới, các bước như bấm nút (`Desktop\SoSanh16_CongCu_v2`): xử lý 50 phút; danh sách cảnh báo: 69 bị chặn, 9 cần xem trang scan, 409 sẵn sàng; duyệt 466 file, **21 file có trang scan/ảnh chụp bị bỏ qua** (phải che tay); xuất 466.

| Chỉ số | Công cụ cũ | Công cụ mới | Claude tự duyệt |
|---|---|---|---|
| Chữ tên BN (theo tên thư mục) còn hiện | 200 | 37, toàn bộ là nhãn "Tuổi:" bị thước đo đếm nhầm (tên có chữ "Tươi") | 44 |
| Số điện thoại còn hiện | 4 | 0 | 0 |
| Tên NV sau nhãn vai trò | lộ 25 dòng | che | che |
| Trang scan/ảnh chụp | xuất không che | không cho duyệt hàng loạt | che tay |
| Chữ công cụ mới che thêm so với bản cũ | | 107 chữ, đều là tên/SĐT (1 nhãn "Ký tên(1)" bị che) | |
| Che lẹm giới tính, nhãn, chế độ ăn | 0 | 0 | 200+ chữ |

Còn lộ so với Claude tự duyệt (khoảng 45 dòng, 25 file): tên không có nhãn trong bảng kíp mổ/hội chẩn, tên gọi một chữ dưới chữ ký, tên người nhà trong câu ("vợ …, con …"), nơi đăng ký KCB ban đầu (xã), tên viết thường. Hai mẫu có quy luật (chức danh dính "Ths.BS …", tên sau mốc giờ-ngày ký) đã thêm rule sau lần đo này, chưa đo lại trên dot16.

Chưa làm ở việc 6: nắn thẳng ảnh, tìm QR và chữ ký trong ảnh chụp (việc 7 buộc người xem các trang này).

## Công cụ đo

Script ở scratchpad phiên làm việc: `compare16.py` (đo từng chữ), `analyze16.py` (tổng hợp, ghi dòng khác nhau ra file cục bộ chứa dữ liệu thật), `side16.py` (ảnh đặt cạnh). Nên đưa `compare16.py` vào `benchmarks/` nếu dùng lâu dài.
