# Dây chuyền workspace: nhận diện theo /deid, danh sách cảnh báo, duyệt workspace (thiết kế)

Ngày: 2026-11-30. Phạm vi: bước 3 và 4 của chuỗi 1 lập workspace → 2 quét root → 3 nhận diện → 4 duyệt workspace → 5 xuất.
Bước 1 (`/workspace/init`), 2 (`/batch/enqueue` + coordinator), 5 (`/batch/release_folder`, nút "Xuất các PDF đã duyệt") đã có, không đổi.

## Vì sao phải làm lại bước 3

- Engine đang giữ có chủ đích mã người bệnh, mã hồ sơ/bệnh phẩm, mã vạch, logo, tên bệnh viện (`POLICY = ..._keep_age_clinical_and_record_ids...`). Tiêu chí /deid yêu cầu che các thứ đó.
- Skill /deid bù bằng script 7–12 ghi đè lên PDF **sau khi xuất**: manifest/qc.json không còn khớp hash, QC công cụ không kiểm vùng che thêm, xuất lại từ công cụ là lộ lại.
- Kết luận: rule /deid phải chạy **trong engine, trước QC**, như đề xuất trong `review.json`.

## Quyết định

**D1. Tiêu chí che = tiêu chí /deid** (`~/.claude/skills/deid/SKILL.md`, mục "Tiêu chí khử").

| Phải che | Nguồn rule | Kind đề xuất |
|---|---|---|
| Tên BN/người nhà/NV y tế/người chưa phân loại, ngày/năm sinh, địa chỉ, SĐT, CCCD | engine hiện có + hạt giống tên folder | hiện có |
| Mã người bệnh (sau "Mã NB/BN/người bệnh/bệnh nhân/khách hàng", ≥6 số), mọi chỗ lặp trong folder | script 12 | `PATIENT_ID` |
| Mã số bệnh phẩm / mã số hồ sơ / mã HS / số hồ sơ / mã số mẫu / mã kết nối (chỉ giá trị, có chữ số), mọi chỗ lặp trong folder | script 9, 10 | `MEDICAL_RECORD_ID` |
| Số thẻ BHYT (2 chữ + 10–15 số; các mã sau nhãn "BHYT") | script 10 | `HEALTH_INSURANCE_ID` |
| Logo + tên bệnh viện, khoa/phòng, mã BM, logo kiểm định ở đầu trang | script 9, 10 | `HOSPITAL_LOGO`, `HOSPITAL_HEADER` |
| Mã vạch, QR nhỏ, tem (ảnh nhúng: rộng ≥2,5×cao và cao ≤70pt, hoặc hai cạnh <80pt, hoặc một cạnh <80pt và cạnh kia <240pt; trừ ảnh engine đánh dấu là ảnh chuyên môn) | script 11 | `CODE_IMAGE` |
| Mã vạch vẽ vector | engine hiện có (đổi sang tự chọn) | `BARCODE_CANDIDATE` |
| Tên NV viết tắt "(VC.Mau)", "NV.Thu"; "Người in: <tên>" | script 12 | `HEALTHCARE_STAFF_NAME` |
| Mực chữ ký dưới chú thích "ghi rõ họ tên / Chữ ký / ký tên / Ký và ghi" | script 8 | `SIGNATURE_IMAGE` (rule `deid_caption_ink`) |
| Tên BN còn đọc được trên PDF xuất (2 từ liền nhau thuộc tên folder) | script 6/7 | QC `qc_folder_name_pair` → tự che |

**Phải giữ:** giới tính Nam/Nữ; kết quả, chẩn đoán, thuốc, chỉ số, kết luận; giờ/ngày khám, lấy mẫu, ký; ảnh chuyên môn (hai cạnh ≥80pt); nhãn trường (chỉ che giá trị).

**D2. Vị trí:** module mới `deid_rules.py` (hàm theo trang, đọc lớp chữ + ảnh nhúng của PDF làm việc), gọi trong `engine.prepare`. Giá trị lặp trong folder lấy từ lớp chữ các PDF cùng folder bệnh nhân (`batch_worker`), chỉ khi tên folder đúng mẫu `<mã>_<TÊN>`.

**D3. `POLICY` đổi sang `..._v21`.** Job cũ không mở lại được (engine từ chối) → trước khi triển khai phải xong và sao lưu hàng đợi hiện tại.

**D4. Bước 3b – file bị chặn QC, máy tự xử lý trước khi đưa người xem** (trong vòng phản hồi QC sẵn có của worker, tối đa 2 lượt):
- Che bổ sung vùng QC còn đọc được: các rule có nhãn sẵn có + `qc_leaked_value` + `qc_folder_name_pair` + các loại định dạng chặt (BHYT, CCCD, SĐT, email) không ở trạng thái thiếu ngữ cảnh.
- Tự chọn đề xuất chưa chọn thuộc loại an toàn (BHYT, CCCD, SĐT, email, ngày/năm sinh, địa chỉ), trừ khi xung đột (`CONFLICT`) hoặc chạm chữ lâm sàng.
- "Nam"/"Nữ" không bao giờ là địa chỉ (dương tính giả đã gặp).
- Còn lại cho người: tên người thiếu ngữ cảnh, nhân viên y tế, ảnh, trang OCR không đọc được, vùng chạm chữ lâm sàng.

**D5. Bước 3c – danh sách cảnh báo workspace** (để tìm file nhanh):
- Nhóm và thứ tự: Bị chặn (nhiều cảnh báo lên đầu) → Không xuất được (lỗi/trùng/QC cũ) → Cần xem trang scan → Đang xử lý → Sẵn sàng duyệt → Đã xuất.
- Mỗi cảnh báo: trang, loại, lý do; nút "Mở" nhảy thẳng tới trang; nút "Xem vùng" hiện ảnh cắt vùng trên PDF gốc (khung đỏ).
- Gom mẫu: cùng loại + lý do trên ≥3 file → ghi chú "có thể là lỗi nhận diện" (theo bài học /deid: sửa gốc, đừng che tay từng file).
- Không trả chữ của cảnh báo qua API (giữ quy ước hiện có: API danh sách chỉ có trang/loại/lý do).
- Tải khi mở bảng, sau khi hàng đợi chạy xong, sau khi duyệt, hoặc bấm "Làm mới". Không tải theo nhịp poll (mỗi lần đọc phải băm PDF của từng job).

**D6. "Đã nhấn duyệt thì bắt buộc phải đồng ý" được hiểu như sau:**
1. Danh sách chỉ để tìm và sửa; xem hay sửa là tuỳ người dùng.
2. Bấm "Duyệt workspace" mở hộp xác nhận **tất cả hoặc không**: muốn duyệt thì phải tích "Tôi đã xem danh sách… và đồng ý chấp nhận toàn bộ cảnh báo còn lại" và ghi tên người duyệt; không thì bấm Hủy. Không có đường nào duyệt mà lặng lẽ bỏ qua cảnh báo, và không duyệt từng phần.
3. Sự đồng ý gắn với **đúng danh sách đã xem** (mã băm `digest`). Danh sách đổi (file chạy xong, ai đó sửa file) → máy chủ từ chối, giao diện tải lại danh sách và bỏ tích đồng ý.
4. Còn file đang xử lý/chờ xử lý → nút Duyệt bị khoá, ghi rõ lý do.
5. Khi đồng ý: duyệt toàn bộ trang của mọi file "Bị chặn / Cần xem trang scan / Sẵn sàng duyệt"; mỗi cảnh báo còn lại được ghi "đã chấp nhận" kèm tên người duyệt + thời gian; file "Không xuất được" bị bỏ qua và nêu tên.
6. Ghi danh sách `DANH_SACH_CANH_BAO_DA_DONG_Y_<thời gian>.md` vào thư mục workspace (không chứa chữ của cảnh báo).
7. Nhãn bàn giao trung thực trong `manifest.json`: `WORKSPACE_APPROVED` (duyệt hàng loạt, không cảnh báo), `ACCEPTED_WARNINGS` (duyệt hàng loạt, có cảnh báo được chấp nhận), `HUMAN_REVIEWED` (giữ nguyên cho duyệt tay từng file).

**D7. Bước 4 → 5:** sau khi duyệt, người dùng chọn thư mục và bấm nút "Xuất các PDF đã duyệt" như hiện nay.

**D8. Giới hạn biết trước** (nêu trong danh sách cảnh báo hoặc hướng dẫn, không tự động hoá): chữ viết tay và trang scan; logo/mã vạch nằm trong ảnh quét; trang xoay (rule /deid bỏ qua trang xoay); tên OCR sai nặng; số không đúng mẫu.

## Điểm chạm vào code hiện có (cần người dùng cho phép, kèm plan)

`engine.py` (POLICY, nhánh logo, mã vạch, `prepare`, hàm mới `select_proposals`), `batch_worker.py` (dấu phiên bản, giá trị folder, vòng phản hồi), `output_qc.py` (dấu phiên bản, kiểm lộ giá trị, tên folder, loại /deid trong kiểm đề xuất chưa chọn), `hmu_recognizers.py` (`_valid` địa chỉ "Nam/Nữ", chú thích), `batch.py` (nhãn bàn giao trong `_approved_output`, tách hằng lý do trạng thái, hàm mới), `app.py` (3 route mới), `ui/review.html|js|css` (bảng cảnh báo, hộp xác nhận, chữ hướng dẫn), `review.html` (build lại), `test_workflow.py` (test logo theo chính sách cũ), `HUONG_DAN_SU_DUNG.md`.

## Nghiệm thu

1. Toàn bộ test cũ (trừ 3 test đang lỗi sẵn, không liên quan) và test mới đều đạt.
2. Chạy lại chuỗi trên bản sao 43 file của dot10 (workspace mới): kiểm tra tương đương /deid (`benchmarks/deid_parity_check.py`) báo 0 vùng còn mực ở các rule /deid; số file bị chặn ≤ 18 (lần đầu dot10); xem bằng mắt các trang theo danh sách skill (khối chữ ký, nội soi/siêu âm, phiếu xét nghiệm, đầu trang).
3. Duyệt workspace có đồng ý → xuất → `manifest.json` mang đúng nhãn; file danh sách đồng ý có trong workspace.
