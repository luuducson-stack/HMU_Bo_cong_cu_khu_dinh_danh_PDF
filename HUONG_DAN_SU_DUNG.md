# HMU - Bộ khử định danh PDF và kịch bản vận hành

Kết quả triển khai, checklist 15 vấn đề, kiểm thử và benchmark thực tế: [Báo cáo 28/10/2026](../BAO_CAO_TRIEN_KHAI_2026-10-28.md). Windows OCR trong môi trường kiểm thử chọn en-US; cần nghiệm thu riêng ảnh chữ Việt có dấu/chữ viết tay trên dữ liệu được phép xử lý.

**Một công cụ, một vòng duyệt trên trang, một lần xuất.** Không cần chuyển qua lại giữa PDF và CSV. Bộ này nhận PDF có text hoặc PDF scan; trang scan và ảnh scan trong trang hỗn hợp được OCR offline; chữ viết tay và nội dung chưa nhận diện cần khoanh vùng trực tiếp. Chạy trên máy HMU, không gửi bệnh án tới dịch vụ bên ngoài.

## Cài một lần

1. Giải nén thư mục `HMU_KhuDinhDanh` vào máy xử lý được HMU cho phép. Máy cần Python 3.10 trở lên.
2. Chạy `CAI_DAT_WINDOWS.bat`. Cài đặt hoàn tất khi các kiểm thử báo OK. Cài phụ thuộc cần kết nối nguồn phần mềm; việc xử lý bệnh án sau đó hoạt động offline.
3. Máy hoàn toàn offline: cán bộ CNTT chuẩn bị wheel của PyMuPDF 1.26.6 và pypdf 6.10.0 đúng Python/Windows, rồi cài bằng `pip install --no-index --find-links <thu_muc_wheel> -r requirements.txt` trong môi trường `.venv`.

## Chạy trên NixOS

Phần này dành cho máy NixOS (x86_64). Cách mở hồ sơ, duyệt và xuất giống bản Windows. Dưới đây là những chỗ khác. macOS không được hỗ trợ.

**Cài và chạy.** Chép cả thư mục công cụ sang máy, hoặc dùng `git clone` (lệnh ở `README.md`). Máy cần Nix, tức là có lệnh `nix-shell`. Không cần tự cài Python hay pip: `shell.nix` đã ghim sẵn Python 3.12, PyMuPDF 1.26.6, pypdf 6.10.0, Tesseract tiếng Việt và tiếng Anh, và zenity. Lần chạy đầu cần mạng để Nix tải các gói này; nếu thấy `[HMU LOI] Khong khoi tao duoc moi truong Nix`, kiểm tra mạng rồi chạy lại. Mở terminal ở thư mục công cụ và gõ:

```bash
bash mo_cong_cu.sh
```

Luôn gõ `bash` ở đầu, không gõ `./mo_cong_cu.sh`: nút Cập nhật ghi file mới đè lên và không giữ cờ chạy được của file. Trình duyệt mở `http://127.0.0.1:8765`; nếu không mở, tự gõ địa chỉ đó. Cổng bận thì gõ `bash mo_cong_cu.sh --port 8766`. Dữ liệu làm việc nằm ở `HMU_JOBS`, trong thư mục công cụ.

**Dừng công cụ.** Bấm Ctrl+C trong terminal. Giao diện chạy trong terminal đó, nên đừng đóng nó khi đang duyệt. Hàng đợi chạy bằng một tiến trình riêng, tách khỏi terminal. Mở lại công cụ và vào Hàng đợi; nếu hàng đợi không chạy thì bấm **Chạy / tiếp tục**.

**Cập nhật.** Nút **Phiên bản & Cập nhật** dùng được, chỉ khác là không chạy `pip`: các gói lấy từ `shell.nix`. Cập nhật xong, `mo_cong_cu.sh` tự bật lại công cụ trong một `nix-shell` mới (không mở thêm tab trình duyệt), nên gói đổi trong `shell.nix` có hiệu lực ngay lần bật lại đó. Gói mới chưa có trên máy thì Nix tải về, nên lần đó cần mạng. Nút này tải nhánh GitHub ghi trong biến `HMU_UPDATE_BRANCH`; không có biến thì Windows tải `dev-2.0`, còn Linux tải `nixos/port` (tạm thời, đến khi `nixos/port` được hợp vào `dev-2.0`). `shell.nix` cũng đặt biến là `nixos/port`, nên trong `nix-shell` (tức là khi chạy bằng `bash mo_cong_cu.sh`) nút tải nhánh `nixos/port`, có đủ phần NixOS. Khi `nixos/port` đã được hợp vào `dev-2.0`, đổi giá trị trong `shell.nix` và mặc định cho Linux trong `hmu/updater.py` thành `dev-2.0`. Biến chỉ nhận tên nhánh gồm chữ, số, `.`, `_`, `-`, `/` (tối đa 100 ký tự); giá trị khác bị bỏ qua và công cụ quay về nhánh mặc định ở trên, nên nếu bạn tự sửa `shell.nix` hãy giữ đúng dạng đó. Kể cả khi chạy `python app.py` ngoài `nix-shell`, nút Cập nhật chỉ tải `nixos/port`, không tải `dev-2.0`; vẫn nên chạy bằng `bash mo_cong_cu.sh`. Nếu bạn cài bằng `git clone`, nút Cập nhật ghi đè file ngay trong thư mục git: chọn một cách, nút Cập nhật hoặc `git pull`, đừng dùng lẫn.

**Thư mục Desktop.** Workspace nằm trên Desktop. Công cụ tìm Desktop theo thứ tự này:

1. biến `HMU_DESKTOP_PATH`, nếu bạn đặt, ví dụ `HMU_DESKTOP_PATH=/mnt/du_lieu/Desktop bash mo_cong_cu.sh`;
2. thư mục mà `xdg-user-dir DESKTOP` trả về (theo ngôn ngữ của người dùng); nếu lệnh này chỉ trả về thư mục nhà thì bỏ qua;
3. `~/Desktop`.

`bash kiem_tra_nixos.sh` in ra thư mục sẽ được dùng.

**Chọn thư mục và mở thư mục.** Nút **Chọn thư mục…** mở hộp thoại chọn thư mục của máy. Công cụ thử `tkinter` trước; nếu không mở được thì dùng `zenity`, rồi `kdialog`. Khi công cụ mở một thư mục (Workspace, `Data_Root`, `Data_Deidentified`), nó gọi `xdg-open`, nên trình quản lý file mặc định của máy sẽ mở thư mục đó. Nếu máy không có trình nào để mở, không có gì hiện ra và công cụ không báo lỗi. Giao diện bản này chưa có nút nào gọi việc mở thư mục.

**Giữ máy thức.** Khi hàng đợi có file đang chạy, công cụ gọi `systemd-inhibit` để máy không tự ngủ. Máy không có `systemd-inhibit` vẫn chạy được nhưng không được giữ thức và công cụ không báo gì: hãy tắt chế độ ngủ của máy trong lúc chạy. Nếu `systemd-inhibit` có nhưng bị từ chối (chạy ngoài phiên desktop), dòng trạng thái của hàng đợi báo "Không giữ được máy thức…".

**OCR là Tesseract.** Windows dùng bộ OCR của Windows, NixOS dùng Tesseract (tiếng Việt và tiếng Anh). Hai bộ đọc chữ khác nhau, nên cùng một trang scan có thể được che khác nhau: che thiếu hoặc che thừa so với Windows. Kiểm đầu ra (QC) cũng đọc lại bằng Tesseract, nên cảnh báo QC có thể khác. **Trang scan và ảnh chụp phải luôn được kiểm bằng mắt** trước khi bàn giao, như mục "Giới hạn: phải kiểm bằng mắt" ở dưới. Trang có lớp chữ không dùng OCR; `bash kiem_tra_nixos.sh` so kết quả che của các trang này với mốc Windows.

**Tên file và thư mục dài.** Linux cho mỗi tên file hoặc thư mục tối đa 255 byte, không tính theo ký tự và không tính cả đường dẫn như Windows. Chữ Việt có dấu chiếm 2 đến 3 byte, nên một tên toàn chữ có dấu có thể chỉ dài khoảng 85 chữ. Khi xuất, tên quá dài bị chặn trước khi tạo bất cứ thư mục nào, với thông báo dạng `Tên "..." dài N byte, Linux chỉ cho tối đa 255 byte mỗi tên`. Rút gọn tên file hoặc thư mục đó rồi xuất lại.

**Không chuyển `HMU_JOBS` hay workspace giữa Windows và NixOS.** `HMU_JOBS` lưu đường dẫn tuyệt đối của máy cũ (như `E:\HoSo\...`) cho từng file trong hàng đợi, cùng workspace đã kết nối (`workspace_config.json`) và dấu vân tay OCR của hệ đó. Chép sang máy khác hệ thì hồ sơ không mở được hoặc phải làm lại. Muốn chuyển việc: bàn giao xong ở máy cũ, chép PDF gốc sang máy mới, lập workspace mới và thêm lại vào hàng đợi.

**Kiểm tra máy NixOS.** `bash kiem_tra_nixos.sh` kiểm phiên bản (Python, PyMuPDF, pypdf, Tesseract có `vie` và `eng`), các lệnh `zenity`, `xdg-open`, `xdg-user-dir`, `systemd-inhibit`, Desktop, RAM và ổ đĩa, rồi chạy bộ test và so với mốc Windows. Thêm một thư mục hồ sơ: `bash kiem_tra_nixos.sh <thư mục hồ sơ>` xử lý thư mục đó như hàng đợi và chỉ in số đếm (số file, trang, trang scan, vùng theo loại, cảnh báo QC, thời gian), không in tên file hay nội dung. Thêm thư mục kết quả Windows của đúng hồ sơ đó (`bash kiem_tra_nixos.sh <thư mục hồ sơ> <thư mục kết quả Windows>`) thì có thêm số từ NixOS còn hiện mà Windows đã che. Chạy mất vài phút trở lên; dữ liệu tạm bị xóa khi xong.

## Kịch bản mỗi bệnh án — ba thao tác

**1. Mở:** chạy `MO_CONG_CU.bat`, nhập mã nghiên cứu (ví dụ HMU_CASE_0001), chọn PDF gốc và bấm “Mở và đánh dấu PDF”. Công cụ đề xuất vùng tên, ngày sinh, địa chỉ đầy đủ (kể cả tỉnh/thành), số điện thoại, CCCD/BHYT, email, thông tin truy cập kết quả, chữ ký và QR. Mã người bệnh, mã hồ sơ/bệnh phẩm, mã vạch, logo và tên bệnh viện cũng được che (xem “Dây chuyền workspace”); người duyệt phải kiểm tra nội dung liên kết còn lại. Watermark không bị bóc trước duyệt; chỉ xóa đối tượng đã xác nhận an toàn khi xuất. Không phủ trắng hộp lớn của watermark chéo vì có thể xóa chữ chuyên môn nằm dưới. Khi không tách an toàn được, công cụ từ chối cách xóa đó để xử lý lại nguồn.

**2. Duyệt trực tiếp:** vùng đỏ sẽ xóa; ảnh, ghi chú và trường biểu mẫu màu cam cần kiểm tra; trường chữ ký số được chọn sẵn. Bỏ chọn vùng không phải định danh hoặc thông tin chuyên môn. Chọn ảnh chữ ký, QR, logo bệnh viện và ảnh có tên; giữ ảnh chuyên môn và checkbox. Với ảnh chuyên môn có chữ định danh, giữ ảnh và dùng “Khoanh thêm vùng xóa” chỉ khoanh chữ. Kiểm tra cả phần chưa được đánh dấu. Bấm “Đã duyệt trang này” để chuyển sang trang tiếp. Việc duyệt chỉ thực hiện một vòng, trạng thái tự lưu và có thể mở lại.

**3. Xuất:** bấm “Xuất sau khi duyệt đủ trang”. Công cụ xóa trên text/pixel/đồ họa rồi dựng lại PDF từ các trang đã xử lý; không đưa đối tượng PDF gốc, metadata, file đính kèm, annotation hay lớp text cũ vào bản bàn giao. PDF và JSON QC được lưu theo thế hệ xuất bất biến trong `exports/<export_id>/`. Chỉ thế hệ được `last_export.json` trỏ tới mới là kết quả đã công bố; lỗi xuất không thay thế bản hợp lệ trước đó. Nút “Xuất PDF thử để kiểm tra” cho phép tạo bản thử trước khi hoàn tất duyệt và luôn gắn trạng thái DRAFT.

**Kiểm tra đầu ra trước bàn giao:** người duyệt mở PDF, xác nhận các vùng xóa đã đúng, ảnh chẩn đoán và thông tin chuyên môn vẫn đọc được. Nếu cần sửa, quay lại vùng tương ứng trong cùng công việc và xuất lại; không sửa recognizer hoặc chạy lại từ đầu.

## Đầu ra và bảo mật

- PDF mang mã nghiên cứu, giữ kích thước và số trang. Bản giao là PDF ảnh PNG ở 200 dpi, không có lớp text để copy/tìm kiếm; có thể tăng dpi trong cấu hình công việc khi cần chất lượng cao hơn. Nội dung y khoa hiển thị trên trang được giữ ngoài vùng xóa. OCR ở một công đoạn sau sẽ nhận các pixel đã khử, không có lớp text gốc để phục hồi.
- Báo cáo QC: mã nghiên cứu, số trang, số vùng xử lý, hash sản phẩm và trạng thái. Báo cáo bàn giao không chứa các giá trị PII đã xóa.
- `HMU_JOBS/` chứa dữ liệu nguồn, bản làm việc, ảnh xem trước và `review.json`, `analysis_private/`, `AUDIT_SUMMARY.md` và manifest có PII phục vụ duyệt nội bộ. Chỉ bản PDF đầu ra và báo cáo QC mới là sản phẩm bàn giao; không gửi nguyên thư mục công việc. Giới hạn quyền truy cập và xóa bản tạm theo quy trình nội bộ sau nghiệm thu.
- Đóng cửa sổ lệnh sẽ dừng công cụ. Để mở lại công việc cũ: `.venv\Scripts\python.exe app.py --job "<duong_dan_thu_muc_review>"`.

## Phạm vi đã chốt

Bộ này hoàn thành **khử định danh PDF**, gồm lớp text và vùng hình ảnh/scan được chọn. Không phải công cụ hoàn toàn tự động bảo đảm phát hiện mọi PII; một vòng duyệt là phần của kịch bản, giúp tránh xóa nhầm dữ liệu y khoa. Không có vòng riêng duyệt CSV hoặc bổ sung từng bản recognizer.

DICOM/JPEG độc lập cần quy trình riêng về header/metadata và pixel; không đưa vào thư mục PDF rồi coi chúng đã được xử lý. Chưa có DICOM/JPEG mẫu trong dữ liệu đính kèm lần này nên không chứng nhận phần đó. Metadata lâm sàng theo Data Dictionary cũng là công đoạn riêng; báo cáo QC của công cụ không thay thế metadata nghiên cứu.

## Dòng lệnh cho CNTT (tùy chọn)

Chạy từ thư mục công cụ (thư mục có `app.py`):

```bat
python -X utf8 -m hmu prepare "benh_an.pdf" --job "HMU_JOBS\CASE_001"
python app.py --job "HMU_JOBS\CASE_001"
python -X utf8 -m hmu export --job "HMU_JOBS\CASE_001"
```

Lệnh export từ chối bản chính thức nếu chưa duyệt đủ trang, PDF làm việc bị thay đổi, vùng ngoài trang hoặc vùng được đánh dấu chồng lên mã ICD. Tất cả thao tác giữ PDF gốc nguyên vẹn.

## Kiểm thử đã thực hiện

Kiểm thử phát hiện và offset; kiểm thử xuất/xóa bằng PDF giả lập; kiểm thử vùng trắng sau xóa và vùng chuyên môn còn hiển thị; từ chối vùng ngoài trang và tệp làm việc thay đổi; không mang metadata/file đính kèm gốc vào bản xuất; kiểm thử HTTP localhost cho mở giao diện, xem trang, lưu, xuất, tải và kiểm tra token. Bằng chứng mẫu 150 trang v1.0 được giữ riêng ở mục lịch sử, không thay thế nghiệm thu bản hiện tại. Test thiếu fixture riêng tư phải ghi SKIP có lý do, không báo đạt giả.


## Ca nhiều PDF, nhiều tab và công việc cũ

- Mở một thư mục ca chỉ chuẩn bị dữ liệu; không tự duyệt hoặc xuất bản chính thức. Dùng danh sách file để duyệt đủ từng PDF, lưu trước khi chuyển file, rồi xuất cả ca. Tên sản phẩm theo mã nghiên cứu và thứ tự file, không lấy tên nguồn.
- Lưu theo trang dùng job ID và revision. Nếu báo 409/xung đột, giữ thay đổi chưa lưu và nạp lại trạng thái đúng ca để đối chiếu; không retry ghi đè mù. Một server xử lý một tác vụ nặng tại một thời điểm.
- Không đóng cửa sổ khi còn thay đổi chưa lưu. Đang OCR/xuất thì đợi tác vụ xong trước khi mở ca khác.
- Nếu job cũ từng bị bóc stream watermark, cần PDF nguồn khớp SHA-256 để chuẩn bị lại. Không có nguồn đúng hash thì chỉ xem nội bộ, chưa được xuất chính thức với trạng thái SOURCE_RECHECK_REQUIRED.
- Cổng 8765 đang bận: launcher không dừng chương trình khác. Đóng đúng phiên HMU nếu không còn dùng hoặc chạy `.venv\Scripts\python.exe app.py --port 8766`.
- OCR, PNG và xuất vẫn 200 dpi mặc định; tối ưu không hạ chất lượng, không bỏ bước hash hoặc kiểm QC. Không cam kết tự động phát hiện 100% định danh hoặc đã loại mọi khả năng liên kết.


## Phục hồi job cũ từ nguồn đã xác minh

Job có `SOURCE_RECHECK_REQUIRED` không được dùng working PDF để chứng minh dữ liệu đã được bảo toàn. Dùng PDF nguồn có SHA-256 khớp bản ghi cũ, tạo job mới riêng:

```bat
.venv\Scripts\python.exe -X utf8 -m hmu recover --job "HMU_JOBS\job_cu" --source "PDF_nguon.pdf" --new-job "HMU_JOBS\job_phuc_hoi"
```

Nguồn sai hash bị từ chối. Job cũ không bị ghi đè; job mới cần duyệt lại. Audit là tài liệu nội bộ có PII, còn số stream watermark thực xóa được ghi trong QC của sản phẩm. OCR mặc định dùng 4 worker khi có ít nhất 64 trang cần OCR, và 1 worker với tải nhỏ hơn; cấu hình này được đo trên PDF mẫu 71 trang. Dựng ảnh trước OCR dùng tối đa 2 tiến trình ở tải từ 64 trang; hai pha chạy lần lượt. Không hạ DPI hoặc bỏ kiểm tra để tăng tốc.

Bản tối ưu ngày 30/10 giữ 200 dpi và nén lossless: ảnh giải mã giữ nguyên RGB, dung lượng có thể tăng so với nén chậm. Audit sau xuất tái dùng kết quả khử của đúng snapshot, không chạy khử lại. Khi đang xử lý, giao diện vẫn nhận tiến độ OCR thực nhưng không nhận chỉnh sửa hoặc tạo audit đồng thời. Tên tệp gốc hợp lệ được dùng làm dữ kiện nhận diện cho cả upload và mở đường dẫn; vẫn cần kiểm tra ngữ cảnh và hình học tên.

Nếu job cũ báo cấu hình OCR đã thay đổi, chuẩn bị job mới từ PDF gốc và đối chiếu lại lựa chọn khử. Không sửa fingerprint trong JSON để bỏ qua kiểm tra. Các mốc tốc độ chỉ áp dụng trong phạm vi phép đo ở báo cáo nghiệm thu ngày 30/10; thời gian người rà soát không nằm trong mốc thời gian máy.

Bản ngày 30/10 dùng policy `geometry_v6`: nhận diện thêm ngày sinh nằm cùng dòng với họ tên, nhãn “Ngày, tháng, năm sinh” và địa chỉ có lỗi OCR ở chữ “hiện tại”. Job `geometry_v5` bị từ chối xuất để tránh dùng lại các vùng khử thiếu; file và lựa chọn cũ vẫn được giữ để đối chiếu khi chuẩn bị job mới. Không tự sửa chuỗi policy trong JSON để mở khóa. Ca mẫu đã được rà soát lại có job mới trong báo cáo nghiệm thu; dùng job đó để giữ các lựa chọn đã xác minh.

Tên đứng riêng và tên được suy diễn từ trang khác nhưng thiếu ngữ cảnh trường họ tên/người ký được hiển thị dưới dạng đề xuất chưa chọn (`CONTEXT_REQUIRED`), kể cả tên đầy đủ. Cần kiểm tra rồi chọn vùng cần khử; các đề xuất này không tự trở thành tên đã biết để suy diễn tiếp. Cách này tránh khử nhầm thuật ngữ chuyên môn trùng với họ/tên, nhưng cần người duyệt bổ sung các tên thật chưa chắc chắn trước khi xuất chính thức.

Chính sách cập nhật: giữ nguyên toàn bộ trường Tuổi, kể cả số tuổi, đơn vị và đường ô; tiếp tục giữ giới tính và số chuyên môn. Vùng định danh đã xác nhận được tự tích đỏ khi quét; ảnh chuyên môn và vùng chưa chắc vẫn để chưa chọn (mã vạch nay được tự chọn). Công việc tạo theo chính sách cũ phải chuẩn bị lại từ PDF gốc; không dùng lại các lựa chọn cũ để xuất theo chính sách mới. Vùng ký điều dưỡng được tách theo ô bảng, cần kiểm tra cả chữ ký và tên dọc; ô thiếu đường bảng/neo có thể phải khoanh thủ công. Nguồn nhận diện được hiển thị cạnh mỗi đề xuất; trạng thái chọn không thay thế nghiệm thu bằng mắt. Trước khi cập nhật lên bản này, hãy làm xong và bàn giao mọi file đang làm dở: bản này đổi mã xử lý và mã OCR. Hệ quả với file làm dở bằng bản cũ: (1) file đã chuẩn bị mà không có trang OCR vẫn mở được, nhưng kết quả kiểm đầu ra đã cũ (bộ kiểm đổi), nên phải xuất lại và chạy lại QC trước khi bàn giao; (2) file còn trang OCR chưa phát hành không mở được, báo "OCR settings changed" và phải chuẩn bị lại từ PDF gốc; (3) dòng hàng đợi đã chuẩn bị xong nhưng chưa xuất hoặc kiểm xong báo lỗi "Processing version changed" và phải bấm nút thử lại (bắt đầu thế hệ mới), hàng đợi không tự chuẩn bị lại.


## Hai chế độ làm việc

- **Ca đang mở** dùng cho PDF đơn hoặc thư mục gồm nhiều PDF cùng một ca. Bấm **Mở PDF** hoặc **Xử lý đường dẫn**, rồi chọn file để duyệt. Khi có ca đã mở, khối **Xuất thư mục** xuất các file đủ trang đã duyệt và giữ tên gốc. Gói này có thể chứa thông tin định danh trong tên PDF, QC và manifest. Kiểm PDF và tên file trước bàn giao.
- **Hàng đợi** xử lý mỗi PDF thành một hồ sơ độc lập. Nhập mỗi đường dẫn trên một dòng, bấm **Thêm vào hàng đợi**, rồi **Chạy / tiếp tục**. Khối **Xuất thư mục** lấy phạm vi từ các đường dẫn này và yêu cầu đủ điều kiện QC.

Danh sách file chưa đủ điều kiện hiện ngay dưới nút xuất. Có thể mở file để duyệt tiếp rồi xuất lại. Mỗi chế độ giữ riêng ô đích trong phiên trình duyệt. Nếu phiên cũ báo lỗi tải giao diện hoặc `Not found`, lưu công việc và mở lại bằng tiến trình HMU mới. Dùng `--job` với thư mục công việc đã lưu để tiếp tục ca đang duyệt.

Máy yêu cầu tối đa hai file đồng thời, tự chờ nếu thiếu RAM/đĩa. File nào xong thì có bản DRAFT riêng và vào **Chờ duyệt**, không đợi hết lô. Các file chưa duyệt không ngăn xử lý file tiếp theo. Đóng tab không dừng coordinator; nếu máy/tiến trình dừng, mở lại công cụ và bấm **Chạy / tiếp tục**. **Tạm dừng** chỉ dừng nhận file mới, đợi file đang làm xong; **Hủy xử lý** dừng cây tiến trình của đúng file đó. **Thử lại** giữ chỉnh sửa khi checkpoint còn tương thích; phiên bản xử lý thay đổi sẽ chuẩn bị thế hệ mới và giữ bản cũ trong dữ liệu nội bộ.

Bấm **Mở / duyệt** để kiểm từng trang. **Xem PDF đã khử** hiển thị ảnh từ chính PDF đầu ra. Cảnh báo có nút **Đến trang**; nếu còn định danh, khoanh thêm/chọn vùng trên ảnh nguồn. Sau sửa, **Xuất PDF thử** xếp lại file để xuất và OCR kiểm PDF mới. Nếu cảnh báo là nội dung cần giữ, duyệt trang rồi nhập người duyệt và lý do trước **Xác nhận giữ**. Không dùng xác nhận này để bỏ qua tên còn sót.

**Xuất PDF chính thức** trong hàng đợi chỉ bàn giao khi đủ trang đã duyệt, QC khớp nội dung/PDF/phiên bản và mọi cảnh báo được xử lý. Gói `HMU_JOBS/batch/delivered/` chứa PDF mang tên file gốc, `qc.json` và `manifest.json`. `HMU_JOBS/batch/jobs/` chứa nguồn, tên, OCR và audit riêng tư: không gửi cả thư mục này cho bên nhận. Máy không tự duyệt; machine PASS không chứng nhận hết mọi định danh.

Có thể duyệt file A khi máy xử lý file B. Các thao tác OCR/xuất theo luồng một file cũ bị chặn khi queue đang chạy để tránh vượt budget; thêm file mới qua hàng đợi. Lưu sửa trước khi chuyển hồ sơ; giao diện chặn chuyển nếu lưu lỗi.

**Xóa và xóa hàng loạt (03/11/2026):** mỗi dòng có nút **Xóa**. Hoặc tích các ô chọn, dùng **Chọn tất cả đang hiển thị** (theo bộ lọc hiện tại), rồi **Xóa đã chọn**. Lựa chọn từ các bộ lọc trước vẫn được giữ; kiểm số “đã chọn”, dùng **Bỏ chọn** khi muốn chọn nhóm khác. Hộp xác nhận nêu số mục. Xóa dọn nguồn sao chép nội bộ, các thế hệ làm việc, ảnh xem, OCR, vùng duyệt và PDF thử của đúng mục đó; **giữ file nguồn ban đầu và các PDF đã bàn giao**. Không khôi phục được vùng duyệt sau xóa; thêm nguồn lại sẽ tạo công việc mới. File đang chạy/đang dừng được bỏ qua: bấm **Hủy xử lý**, đợi **Đã hủy**, rồi xóa. Nếu ổ đĩa/khóa file ngăn dọn, mục hiển thị **Xóa chưa xong**; đóng chương trình đang giữ file và bấm **Xóa** lại. Không chạy lại một mục đã dọn một phần. Khi xóa bản chính có bản trùng, bản trùng còn lại được xếp hàng xử lý độc lập.

**Xuất thư mục ở chế độ Hàng đợi.** giữ/nhập lại đường dẫn PDF hoặc thư mục của đợt ở ô đầu hàng đợi; phạm vi bao gồm thư mục con, không phụ thuộc bộ lọc trạng thái. Điền **Thư mục nhận kết quả** nằm ngoài thư mục nguồn/cache nội bộ rồi bấm **Xuất các PDF đã duyệt**. Hệ thống tạo thư mục `BAN_GIAO_<thời điểm>_<mã>` chứa các PDF mang tên gốc cùng `manifest.json` và `qc.json`. PDF trùng tên nằm trong các thư mục con riêng. Gói không chứa đường dẫn nguồn, OCR hay dữ liệu duyệt riêng tư. Tên PDF và manifest có thể chứa thông tin định danh. File đủ trang đã duyệt và mọi điều kiện QC hợp lệ được xuất ngay, kể cả chưa bấm xuất riêng từng file. File còn lại có thông báo tên và lý do, danh sách ở dưới cùng kèm **Mở / duyệt**. Duyệt nốt/xử lý cảnh báo hoặc xuất lại PDF thử nếu sửa vùng, rồi bấm xuất thư mục lần nữa. Mỗi lần xuất tạo thư mục mới gồm toàn bộ file hiện đủ điều kiện, giữ các lần trước; kiểm số lượng và thư mục mới trước bàn giao. Không tự duyệt hoặc bỏ qua cảnh báo QC. Bản trùng nội dung được liệt kê, chỉ bản chính có PDF riêng. Sau khi bàn giao từng hồ sơ hoặc xuất nhóm thành công ít nhất một PDF, giao diện cuộn về danh sách **Đã bàn giao**. File chưa đủ điều kiện vẫn có thể mở từ thông báo kết quả.

Vận hành: cắm nguồn; không đặt lịch sleep/shutdown trong khi chạy. Công cụ giữ máy thức khi có worker nhưng không ngăn tắt nguồn thủ công. Chạy từng đợt 100–200 file nếu ổ không đủ cho toàn bộ backlog; dự trù cả nguồn sao chép, ảnh xem và đầu ra. Công cụ không tự xóa cache/bệnh án; chỉ dọn khi người dùng xác nhận Xóa. Sau bàn giao, kiểm SHA/số lượng trước khi xóa công việc. Chưa nghiệm thu sleep/reboot thực hay 6 giờ chạy bền; không coi các kiểm thử ngắn là bằng chứng các bước này.

CLI (chạy từ thư mục công cụ):

```powershell
.venv\Scripts\python.exe -X utf8 -m hmu.batch enqueue --queue HMU_JOBS/batch/queue.sqlite3 --input-dir "E:\HoSo\Dot01"
.venv\Scripts\python.exe -X utf8 -m hmu.batch run --queue HMU_JOBS/batch/queue.sqlite3 --jobs 3 --ocr-workers 1 --render-workers 1
.venv\Scripts\python.exe -X utf8 -m hmu.batch status --queue HMU_JOBS/batch/queue.sqlite3
```

## Dây chuyền workspace

**Trước khi cập nhật bản này:** bàn giao xong mọi đợt. Job chưa bàn giao có trang scan/ảnh sẽ không mở lại được sau cập nhật; job chưa xong khác phải xuất và kiểm QC lại.

**Trước khi cập nhật:** công việc tạo bằng bản cũ không mở lại được (chính sách `v21`). Hoàn tất bàn giao và sao lưu `HMU_JOBS` trước; hồ sơ cần làm lại thì **Xóa** khỏi hàng đợi rồi thêm lại từ PDF gốc.

### 5 bước

1. **Lập workspace:** bấm **Tạo / Kết nối Workspace trên Desktop**, rồi chép PDF vào `Data_Root\<mã>_<TÊN>\` (mã từ 6 chữ số, có thể có `BA` phía trước). Tên folder đúng mẫu này giúp công cụ nhận tên bệnh nhân và che mã lặp lại giữa các file cùng folder.
2. **Quét:** bấm **Quét toàn bộ Data_Root** (chỉ điền đường dẫn), rồi **Thêm vào hàng đợi**.
3. **Nhận diện:** bấm **Chạy / tiếp tục** và đợi hết file đang xử lý.
4. **Duyệt workspace:** xem **Cảnh báo trong workspace**, mở file cần sửa, rồi bấm **Duyệt workspace** (nút này tự làm mới danh sách trước khi mở hộp xác nhận). Danh sách trên màn hình không tự cập nhật sau khi bạn duyệt tay, xóa hoặc xác nhận cảnh báo: bấm **Làm mới** để xem lại.
5. **Xuất:** giữ đường dẫn `Data_Root` ở ô đầu hàng đợi, thư mục nhận là `Data_Deidentified`, bấm **Xuất các PDF đã duyệt**. Nếu folder đích đã có bản xuất, bản mới nằm ở `<folder>_Copy1`, `_Copy2`… Thư mục con trong folder bệnh nhân được giữ nguyên (`<mã>_<TÊN>\Phiếu\x.pdf`). PDF nằm thẳng trong `Data_Root` được xuất thẳng vào `Data_Deidentified`. Nếu báo đường dẫn quá dài (Windows giới hạn 260 ký tự), chọn thư mục nhận có đường dẫn ngắn hơn.

### Tiêu chí che

- **Che thêm:** mã người bệnh; mã hồ sơ, mã bệnh phẩm/mẫu; số thẻ BHYT; logo, tên bệnh viện, khoa/phòng, mã biểu mẫu ở đầu trang; mã vạch, QR; tên nhân viên viết tắt; tên sau “Người in”, “Chủ tọa”, “Thư ký”, “Điều dưỡng đánh máy”, “Bác sĩ phẫu thuật”, “BS chỉ định”, “CN.”; số di động nằm trong câu, kể cả trong ngoặc, có dấu cách hoặc dạng `+84`; tên bệnh nhân theo tên folder (từ 3 chữ, phải có họ trong cụm) ở mọi chỗ, kể cả trên ảnh chụp; mực chữ ký dưới chú thích ký tên. Tên, ngày sinh, địa chỉ, SĐT, CCCD vẫn che như trước.
- **Giữ:** giới tính, tuổi, kết quả, chẩn đoán, thuốc, ngày giờ khám/lấy mẫu/ký, ảnh chuyên môn cỡ lớn.

### Nhóm cảnh báo

| Nhóm | Ý nghĩa và việc cần làm |
|---|---|
| Bị chặn | Còn cảnh báo chưa xử lý. Mở từng trang, che thêm hoặc xác nhận giữ. |
| Không xuất được | File lỗi, bản trùng hoặc QC không còn hợp lệ. Xem lý do; duyệt workspace **bỏ qua** các file này. |
| Cần xem trang scan | Có trang không có lớp chữ, trang xoay, hoặc ảnh phủ từ 75% chiều rộng và chiều cao trang. **Duyệt workspace bỏ qua file này** (kể cả khi nó cũng Bị chặn): mở file, che tay chữ viết tay/ảnh chụp, duyệt từng trang đó, rồi bấm Làm mới. |
| Đang xử lý | Đang chạy hoặc chờ chạy; chưa duyệt workspace được. |
| Sẵn sàng duyệt | Máy không còn cảnh báo. Đây không phải bảo đảm đã che sạch. |
| Đã duyệt, chờ xuất | Mọi trang đã được duyệt (tay hoặc duyệt workspace). Bấm **Xuất các PDF đã duyệt**; duyệt workspace không xử lý lại các file này. |
| Đã xuất | Đã bàn giao. Sửa file đã bàn giao sẽ có cảnh báo: bản đã giao thành cũ, cần duyệt và xuất lại. |

File “Bị chặn” cũng có thể có nhãn “trang scan”. Ghi chú “nhiều file cùng mẫu” nghĩa là có thể công cụ nhận diện sai: báo người phụ trách thay vì che tay từng file.

### Tích đồng ý nghĩa là gì

**Duyệt workspace** là tất cả hoặc không. Khi tích đồng ý và ghi tên, bạn:

- đánh dấu đã duyệt **mọi trang** của các file Bị chặn và Sẵn sàng duyệt không còn trang scan chưa xem, kể cả trang bạn chưa mở;
- chấp nhận **toàn bộ cảnh báo còn lại**: các file đó vẫn được xuất dù chưa chắc đã che sạch;
- chỉ đồng ý với đúng danh sách đang hiển thị. Danh sách thay đổi thì phải xem lại và tích lại.

Tên người duyệt, thời gian và cảnh báo đã chấp nhận được ghi vào file `DANH_SACH_CANH_BAO_DA_DONG_Y_<thời gian>.md` trong thư mục workspace. Giữ file này để đối chiếu; không gửi kèm bản bàn giao vì có tên file nguồn.

### Nhãn bàn giao (`qc_status` trong `manifest.json`)

| Nhãn | Ý nghĩa |
|---|---|
| `HUMAN_REVIEWED` | Duyệt tay từng file, không qua duyệt hàng loạt. |
| `WORKSPACE_APPROVED` | Duyệt hàng loạt, file không có cảnh báo và không có trang scan. Không có nghĩa là đã có người xem từng trang. |
| `ACCEPTED_WARNINGS` | Duyệt hàng loạt, có cảnh báo được chấp nhận. |
| `BULK_THEN_EDITED` | Đã duyệt hàng loạt rồi nội dung bị sửa. File này không bao giờ được gắn `HUMAN_REVIEWED`; kiểm lại bằng mắt trước khi bàn giao. |

### Giới hạn: phải kiểm bằng mắt

- Trang scan và ảnh chụp: rule che đọc chữ qua OCR, nên chữ mờ, nghiêng hoặc nhận sai vẫn có thể lọt; mã QR, chữ ký và chữ viết tay trong ảnh không tự che được. Vì vậy các trang này bắt buộc người xem và che tay trước khi duyệt. Trang xoay được xử lý nhưng vẫn nên xem lại. Ảnh chụp nhỏ hơn mức 75% nói trên, chèn trong trang có chữ, **không** được liệt kê ở “Cần xem trang scan”.
- Chữ viết tay; chữ ký nằm sẵn trong ảnh quét.
- Tên nhân viên viết tắt chỉ có một chữ cái đầu (giữ lại để không che nhầm `E.Coli`, `H.Pylori`).
- Số đứng sau nhãn BHYT có dưới 8 chữ số.
- Giữ nguyên theo quyết định: mã kết nối, mã ghép nối, mã đơn thuốc, số giấy ra viện, số phiếu, mã phiếu ăn (riêng trên trang scan, mã sau nhãn `Mã …:` từ 8 chữ số vẫn bị che, trừ ba loại “Mã” kể trên).

`HMU_JOBS\batch\folder_values_private\` lưu mã người bệnh, mã hồ sơ để chạy nhanh hơn; **Xóa** công việc không dọn thư mục này. Xóa tay sau nghiệm thu, khi hàng đợi đã dừng.

## Cấu trúc mã và kiểm thử

Mã nguồn nằm trong gói `hmu/`; bản đồ đầy đủ, quy tắc cho người sửa mã và bảng "muốn sửa gì thì sửa file nào" ở `ARCHITECTURE.md`. Tóm tắt:

- `app.py` ở thư mục gốc là lối vào (`MO_CONG_CU.bat` chạy file này). Máy chủ localhost, quản lý phiên duyệt và các API nằm trong `hmu/web/` (các API gom ở `hmu/web/routes/`).
- `hmu/detect/` nhận diện định danh và chuẩn bị công việc (`recognizers.py` là bộ nhận diện chữ tiếng Việt); `hmu/pdf/` bóc text, dựng ảnh, che và xuất PDF; `hmu/ocr/` đọc trang scan; `hmu/qc.py` kiểm PDF đầu ra; `hmu/jobs/` đọc, ghi và kiểm `review.json`.
- `hmu/batch/` quản lý hàng đợi và kiểm điều kiện QC của từng hồ sơ trước bàn giao; `hmu/delivery.py` xuất ca đã duyệt và công bố thư mục dùng chung; `hmu/system/` giữ phần phụ thuộc Windows.
- Giao diện: `ui/review.html`, `ui/review.css` và các tệp `ui/js/00-core.js` … `ui/js/90-boot.js` (mỗi tệp một màn hình, nối theo thứ tự tên) là nguồn. Sau khi sửa, chạy `.venv\Scripts\python.exe ui/build_review.py` để tạo lại `review.html` tự chứa mà HMU phục vụ ở trang chính. Kiểm thử API kiểm tra trang đã được tạo từ đúng mã nguồn hiện tại.
- Các tệp cũ ở thư mục gốc (`engine.py`, `batch.py`, `batch_worker.py`, `batch_runtime.py`, `ocr_helper.py`, `output_qc.py`, `deid_rules.py`, `hmu_recognizers.py`, `delivery.py`, `case_approval.py`, `error_pipeline.py`, `updater.py`) nay chỉ còn một dòng báo lỗi chỉ đường tới `hmu/`. Script hoặc lệnh cũ (`python batch.py …`, `import engine`) phải đổi sang `python -X utf8 -m hmu.batch …`, `python -X utf8 -m hmu …`.
- Sửa mã nhận diện hoặc xuất (`hmu/detect`, `hmu/pdf`, `hmu/ocr`, `hmu/jobs`, `hmu/qc.py`, `hmu/batch/worker.py`, `hmu/__init__.py`) làm mọi công việc phải xử lý lại; xem mục fingerprint trong `ARCHITECTURE.md` trước khi sửa.

Mọi kiểm thử nằm trong thư mục `tests/`. Chạy `.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -q` từ thư mục công cụ. Các kiểm thử giao diện chạy bằng Node, từng tệp một: `node tests/test_ui_local_folder.js`, `node tests/test_ui_batch.js`, `node tests/test_ui_save.js` và các tệp `tests/test_ui_*.js` còn lại. Để kiểm kết quả che không đổi sau khi sửa mã: `.venv\Scripts\python.exe -X utf8 benchmarks/parity.py snapshot <file.json>` (bộ PDF tổng hợp) rồi `parity.py compare <mốc.json> <file.json>`, phải in `PARITY OK`.
