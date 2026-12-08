# Thiết kế: Cập nhật & Rollback trong công cụ, không cần cài Git

Ngày: 2026-11-12 (bản 2, thay bản dựa trên Git)

## Ý định

Người dùng **không cài thêm gì** (không Git, không tài khoản GitHub), không mở terminal hay trình duyệt. Trong hộp thoại **"🔄 Phiên bản & Cập nhật"**:

1. Bấm **"Kiểm tra & cập nhật"**. Công cụ so phiên bản đang dùng với commit mới nhất của nhánh `dev`:
   - Có bản mới → hỏi xác nhận → tải, cài, tự khởi động lại.
   - Không có → thông báo **"Bạn đang dùng bản mới nhất"**.
2. Bấm **"Quay lại bản trước"** để trở về phiên bản trước lần cập nhật gần nhất.

Kho: `https://github.com/luuducson-stack/HMU_Bo_cong_cu_khu_dinh_danh_PDF` (public), nhánh `dev`. Máy có Internet.

## Kết quả kiểm tra khả thi (2026-11-12, chỉ dùng Python stdlib)

| Việc | Cách | Đo được |
|---|---|---|
| Lấy commit mới nhất của `dev` | `GET https://github.com/<repo>.git/info/refs?service=git-upload-pack`, tìm `([0-9a-f]{40}) refs/heads/dev` | 0,6 s, 628 byte, không qua REST API (không bị giới hạn 60 lượt/giờ/IP) |
| Tải mã nguồn | `GET https://codeload.github.com/<repo>/zip/refs/heads/dev` | 534 KB, 0,7 s, 144 mục, thư mục gốc `HMU_Bo_cong_cu_khu_dinh_danh_PDF-dev/` |
| Xác minh đúng bản | **Ghi chú (comment) của zip = mã commit** | `f18a129…` khớp với bước 1 |
| Dữ liệu | Zip không chứa `HMU_JOBS`. `.bat` có CRLF, `.py` có LF đúng `.gitattributes` | ✅ |

Kết luận: khả thi hoàn toàn bằng `urllib` + `zipfile`. **Bỏ toàn bộ phụ thuộc vào lệnh `git`.**

## Mục tiêu

- Kiểm tra và cập nhật bằng một nút. Rollback một bước bằng một nút.
- Cập nhật an toàn:
  - sao lưu file sắp bị ghi đè;
  - cài lại thư viện nếu `requirements.txt` đổi;
  - smoke-test (`compile` mọi `.py` + `import app`);
  - lỗi ở bất kỳ bước nào thì tự khôi phục.
- Phiên bản hiện tại ghi trong `HMU_JOBS/updater_state.json`.
- Bản chưa từng cập nhật qua công cụ (cài bằng clone/zip) coi là **"chưa xác định"**: lần kiểm tra đầu báo có bản mới, cập nhật để đồng bộ.

## Không làm (non-goals)

- Chọn một phiên bản/commit bất kỳ trong danh sách: bạn chỉ cần cập nhật mới nhất + quay lại. **Xoá** dropdown phiên bản hiện có.
- Rollback nhiều bước: chỉ giữ một bản sao lưu (bản ngay trước).
- Nút "Kết nối kho Git", tag phát hành, danh sách commit sắp nhận.
- Tự kiểm tra lúc khởi động (chấm đỏ): chỉ kiểm tra khi bấm nút.
- Xoá file đã bị xoá trên `dev`: file cũ còn lại vô hại (*quyết định của Claude*, ghi `shortcut:` trong code).
- Cài lần đầu cho máy mới (vẫn qua `CAI_DAT_WINDOWS.bat` như hiện nay).

## Điều không được xảy ra (anti-goals)

- Ghi đè hoặc xoá bất cứ gì trong `HMU_JOBS*/`, `.venv/`, `KET_QUA_TEST*/`.
- Zip chứa đường dẫn thoát ra ngoài thư mục công cụ (`..`, đường dẫn tuyệt đối) mà vẫn được giải nén.
- Cập nhật dở dang để lại công cụ không chạy được.
- Ghi đè `MO_CONG_CU.bat` trong lúc nó đang chạy (cmd đọc file .bat theo vị trí byte nên sẽ chạy lệnh rác).
- Cập nhật khi hàng đợi hoặc tác vụ đang chạy (giữ guard 409 hiện có).

## Ràng buộc

- Python stdlib (`urllib.request`, `zipfile`, `shutil`, `hashlib`). Không thêm thư viện.
- Giữ endpoint `/update/status`, `/update/check`, `/update/apply`, `/update/rollback` và cơ chế khởi động lại (exit 42 + `MO_CONG_CU.bat`).
- Chuỗi giao diện tiếng Việt.
- Công cụ vẫn cần Python + `.venv` như hiện nay (do `CAI_DAT_WINDOWS.bat` tạo). Phần cập nhật không cần thêm gì.
