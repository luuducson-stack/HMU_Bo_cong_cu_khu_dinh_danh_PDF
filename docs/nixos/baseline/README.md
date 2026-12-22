# Mốc Windows cho bản NixOS

Tạo trên Windows 11, Python 3.12.10, `pymupdf==1.26.6`, commit `9a29cae` (dev-2.0). Chỉ có dữ liệu tổng hợp.

| File | Nội dung | Tạo lại |
|---|---|---|
| `windows_inputs.json` | Băm chữ và ảnh 72 dpi từng trang của file đầu vào tổng hợp | `python -X utf8 benchmarks/corpus_hashes.py record docs/nixos/baseline/windows_inputs.json` |
| `windows_parity.json` | Vùng đề xuất, băm ảnh trang đầu ra, băm báo cáo kiểm tra của từng case | `python -X utf8 benchmarks/parity.py snapshot docs/nixos/baseline/windows_parity.json` |
| `windows_func.json` | Bản ghi `window.__rec` của `tests/e2e/func.js` (một lượt qua giao diện: màn hình chính, lỗi, ca đơn, hàng đợi, phím tắt, cập nhật), chạy trên Windows với Chrome cài sẵn, dữ liệu ở `C:\hmu_e2e` | `node tests/e2e/run.mjs tests/e2e/func.js --old http://127.0.0.1:8803 --side old --out OUT --channel chrome` rồi chép `OUT/func_result_old.json`; server Windows chạy `app.py --root C:\hmu_e2e\jobs_old --port 8803 --no-browser`, dữ liệu dựng bằng `tests/e2e/make_data.py C:\hmu_e2e`, biến `HMU_E2E_DATA_DIR=C:\hmu_e2e` |

Trên máy khác (CI Linux, máy NixOS):

1. `python -X utf8 benchmarks/corpus_hashes.py check docs/nixos/baseline/windows_inputs.json` phải in `CORPUS OK`.
   Nếu không, dữ liệu đầu vào đã khác, và mọi so sánh phía sau đều vô nghĩa.
2. Chụp `parity.py snapshot` ở máy đó, rồi so với `windows_parity.json`:
   - trang chữ phải giống hệt;
   - trang scan được phép khác nhưng không được lộ thêm (xem `docs/nixos/plan.md`, Task 8).

Snapshot này chạy mất 225 giây trên máy Windows dùng để phát triển. Bộ scan tổng hợp hiện chỉ có tên bệnh nhân (`scan50`: 50 vùng
`PATIENT_NAME`); Task 8 sẽ thêm bộ scan có SĐT, BHYT, ngày sinh, địa chỉ, và mốc Windows của bộ đó cũng phải chụp trên Windows.
