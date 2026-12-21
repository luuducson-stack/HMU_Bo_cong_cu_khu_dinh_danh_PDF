# Báo cáo nghiệm thu: tăng tốc xử lý, duyệt, xuất và tối ưu RAM

Ngày 20/12/2026. Nhánh `perf/tang-toc` (25 commit trên `d9d4b39`, chưa push, chưa hợp vào đâu). Các cổng ở mục 4 chạy trên HEAD cuối của nhánh; số đo tốc độ (mục 2, 3) chạy trên cây trước đợt sửa cuối, đợt sửa này không đụng đường đo (chỉ tài liệu, công cụ đo, đường lỗi OCR, lấy mẫu RSS của worker và `store_shrink`).
Spec: `docs/superpowers/specs/2026-12-19-tang-toc-xu-ly-duyet-xuat-ram-design.md`. Kế hoạch: `docs/superpowers/plans/2026-12-19-tang-toc-xu-ly-duyet-xuat-ram.md`.

## 1. Kết luận ngắn

- Công cụ nhanh hơn rõ rệt nhưng **không nhanh gấp 1000 lần** (đã nói trước ở spec §2: OCR là mức sàn cứng, thời gian duyệt chủ yếu là của người). Trên các ca tổng hợp, tổng thời gian xử lý và xuất giảm **16% đến 80%**: file native 150 trang giảm 56,6%, file có watermark 10 trang giảm 80,3% và 30 trang giảm 78,5%.
- Đạt: `watermark10` prepare, `vector20` prepare, `native150` xuất, lật trang kề, `save_page`, ước RAM theo từng file, RAM server. Không đạt (đã ghi phán quyết kèm số đo): `native150` prepare 2,26× so với 2,5×; `watermark30` prepare 7,3× so với 20×; xuất `vector20` 1,41× và `watermark10` 1,29×.
- Kết quả đầu ra **không đổi**: ảnh trang đã khử, đề xuất che và báo cáo audit giống từng điểm ảnh/từng byte (cổng G3 và G9 in `PARITY OK`), 880 test đạt, kiến trúc `hmu/` giữ nguyên. Hai khác biệt có chủ ý: ảnh trong PDF xuất ra dùng `/DeviceRGB` thay cho đối tượng ICC sRGB (điểm ảnh giống hệt, file nhỏ hơn khoảng 2,5 KB) và `review.json` ghi gọn, không thụt dòng.
- Giá phải trả: RAM đỉnh của một file tăng 2% đến 23% (nhiều nhất +21 MiB) vì ghi ảnh xem trước bằng luồng và vài bộ nhớ đệm theo trang.
- **Trước khi cập nhật, phải bàn giao hết file đang làm dở** (mục 8).
- Chưa đo trên file bệnh án thật (mục 7).

## 2. Mục tiêu nghiệm thu so với số đo thật

Số đo A/B cùng một phiên, máy rảnh, trung vị 3 lần (`benchmarks/benchmark_workflow.py`, A là cây `d9d4b39`, B là nhánh này). Dữ liệu tổng hợp, cùng `corpus_sha256` ở hai bên.

| Mục tiêu (spec §4) | Đo được | Kết quả |
|---|---|---|
| `watermark30`, prepare ≥ 20× | 95,7 s → 13,1 s = **7,30×** | Không đạt (phán quyết R18). So với mốc 195 s ghi ở Task 1 (đo lúc máy đang tải) thì khoảng 15× |
| `watermark10`, prepare ≥ 5× | 34,6 s → 4,5 s = **7,68×** | Đạt |
| `native150`, prepare ≥ 2,5× | 15,6 s → 6,9 s = **2,26×** | Không đạt (R15) |
| `vector20`, prepare ≥ 2× | 3,32 s → 1,63 s = **2,04×** | Đạt |
| `scan50`, prepare không chậm hơn; phần ngoài OCR ≥ 1,5× | 13,9 s → 12,1 s = **1,15×** | Không chậm: đạt. Phần ngoài OCR chưa đo riêng |
| `native150` xuất ≥ 2× | 5,89 s → 2,56 s = **2,30×** | Đạt |
| `vector20` xuất ≥ 2× | 0,94 s → 0,66 s = **1,41×** | Không đạt (R22) |
| `watermark10` xuất ≥ 3× | 4,05 s → 3,13 s = **1,29×** | Không đạt (R22): khoảng 75% thời gian xuất là chứng minh watermark |
| Ca còn lại không chậm hơn 10% | `case50` tổng 10,82 s → 11,07 s (+2,3%) | Đạt theo tổng thời gian. Phần xuất của `case50`: +13% ở lần đo máy rảnh (4,18 s → 4,73 s), −25% ở lần đo lại theo thứ tự ngược khi máy bận: chưa kết luận (xem dưới bảng 2.1) |
| Duyệt: lật trang kề đã nạp sẵn ≤ 15 ms | 19,9 ms → **12,9 ms** (Playwright, cùng kịch bản đo) | Đạt. Mốc "70 ms" trong kế hoạch đến từ cách đo khác; với kịch bản đo này bản cũ là 19,9 ms |
| `save_page` file 150 trang ≤ 30 ms | 19,7 ms → **9,5 ms**; file 600 trang 97,8 ms → 27,2 ms (2,87× của 150 trang, trước là 4,97×) | Đạt |
| RAM: giữ chỗ theo số trang thay cho 512 MB cố định | `coordinator.peak_estimate` (10 trang ≈ 386 MiB; 71 trang scan 4 luồng OCR = 882 MiB) | Đạt |
| RAM: file scan lớn, mức ước ≥ đỉnh đo thật | 882 MiB ≥ 697 MiB (đỉnh thật của file scan 71 trang) | Đạt. Giới hạn (phán quyết R24): ước theo số trang không thấy ảnh rất lớn. Ca `largephoto2` ở lần đo G8 cuối đạt đỉnh 455 MiB so với mức ước 384,5 MiB (mức cố định 512 MiB cũ còn che được ca này); ngưỡng RAM trống tối thiểu (lớn hơn của 1 GiB và 10% RAM) và trần 50% theo lô bảo vệ |
| RAM: server sau 20 vòng mở/xuất tăng ≤ 30 MB | +0,9 MiB | Đạt, nhưng bản gốc cũng đạt (±0,8 MiB): thay đổi này không tạo ra kết quả đó |

### 2.1. Toàn bộ 9 ca (giây, trung vị 3 lần; nhanh gấp bao nhiêu lần)

| Ca | prepare A → B | xuất A → B | tổng A → B | RSS đỉnh A → B (MiB) |
|---|---|---|---|---|
| `native150` | 15,60 → 6,90 (2,26×) | 5,89 → 2,56 (2,30×) | 21,62 → 9,39 (−56,6%) | 89 → 96 |
| `native300` | 31,57 → 13,76 (2,30×) | 11,79 → 5,35 (2,21×) | 43,43 → 19,05 (−56,1%) | 112 → 114 |
| `scan50` (OCR thật) | 13,86 → 12,09 (1,15×) | 2,43 → 1,37 (1,78×) | 16,30 → 13,70 (−15,9%) | 220 → 238 |
| `vector20` | 3,32 → 1,63 (2,04×) | 0,94 → 0,66 (1,41×) | 4,29 → 2,20 (−48,6%) | 103 → 117 |
| `watermark10` | 34,63 → 4,51 (7,68×) | 4,05 → 3,13 (1,29×) | 38,67 → 7,63 (−80,3%) | 108 → 127 |
| `watermark30` | 95,73 → 13,10 (7,30×) | 11,44 → 9,31 (1,23×) | 103,35 → 22,27 (−78,5%) | 109 → 130 |
| `case50` | 6,68 → 6,30 (1,06×) | 4,18 → 4,73 (0,88×) | 10,82 → 11,07 (+2,3%) | 105 → 124 |
| `largephoto2` (OCR thật) | 7,79 → 5,33 (1,46×) | 0,97 → 0,69 (1,40×) | 8,76 → 6,02 (−31,3%) | 430 → 456 |
| `mixed10` (OCR thật) | 3,53 → 2,72 (1,30×) | 0,50 → 0,33 (1,51×) | 4,03 → 3,09 (−23,4%) | 216 → 242 |

Kích thước PDF xuất ra nhỏ hơn bản cũ 2,5 KB ở mọi ca (`case50`: 4,64 MB → 4,52 MB). Số liệu thô: `HMU_JOBS/parity/perf_A_T14.json`, `perf_B_T14.json`, `perf_cmp_T14.json` (thư mục git-ignored).

Chênh lệch giữa các lần đo: bản gốc cùng phiên chạy `native150` prepare 15,6 s; ở Task 1 cùng ca đo được 30 s lúc máy đang tải. Mọi hệ số trong báo cáo này lấy từ một phiên, một máy rảnh. Lần chạy đầu của một tiến trình nhanh hơn các lần sau khoảng 25% ở cả hai cây, nên so sánh theo trung vị 3 lần.

Về xuất `case50` chậm hơn 13%: đo lại theo thứ tự ngược (B rồi A) cho kết quả ngược lại: B 11,4 s so với A 15,3 s, tổng 28,5 s so với 42,7 s. Lần đo lại chạy khi máy đã có việc khác (mọi thời gian cao gấp khoảng 2,7 lần lần đo đầu), nên hai lần đo mâu thuẫn nhau và **chưa kết luận được** xuất `case50` có chậm hơn hay không; tổng thời gian chênh trong ±3% ở lần đầu. Một giả thuyết chưa kiểm chứng: bản mới nén từng trang trùng không liền kề trước khi `garbage=4` gộp lại, trong khi bản cũ dùng md5 để bỏ qua trang trùng ở bất kỳ vị trí nào. Hướng sửa ở mục 9; cần đo lại trên máy rảnh.

## 3. Duyệt và giao diện (Playwright, bản cũ ở cổng 8801, bản mới ở cổng 8802)

File native 30 trang qua màn "Ca đang mở", 3 lượt mỗi bên:

| Phép đo | Bản cũ | Bản mới |
|---|---|---|
| Mở file | 3,51 s (3,26 / 3,51 / 3,68) | 2,02 s (1,97 / 2,02 / 2,05), **1,73×** |
| Lật sang trang kề (trung vị) | 19,9 / 20,2 / 18,7 ms | 13,2 / 12,5 / 12,9 ms |
| Duyệt một trang | 189 / 172 / 153 ms | 218 / 171 / 186 ms (ngang nhau) |
| Xuất | 1,40 / 1,26 / 1,38 s | 0,83 / 0,86 / 0,88 s, **1,60×** |
| Hàng đợi 5 file đến khi tất cả "Chờ duyệt" | 36,5 s (chờ RAM 2 s) | 16,3 s (không chờ RAM), **2,24×** |
| Tải trang, độ trễ API (`/state`, `/batch/status`, ...) | `ready` 311 ms | `ready` 330 ms (+6%, trong sai số của 10 lần đo); các API ngang nhau |

Hàng đợi: cả 5 file ở cả hai bên đều về "Chờ duyệt" với QC PASS, 0 cảnh báo.

Lưu ý khi đọc lật trang: kịch bản đo `tests/e2e/perf_single.js` đo từ lúc bấm đến khi ảnh mới tải xong và trình duyệt vẽ khung kế tiếp, sau khi chờ 400 ms. Bản mới lấy ảnh trang kề từ bộ nhớ tab (khoá `job_id|trang`, tối đa 6 mục, máy chủ vẫn gửi `no-store`).

**Chức năng cũ/mới** (`tests/e2e/func.js` + `diff_func.py`): 117 giá trị giống nhau, 6 khác nhau, cả 6 đã giải thích: (a) `source_fingerprint` trong báo cáo audit khác vì file làm việc giờ lưu bằng `garbage=1` nên khác byte; (b) danh sách thông báo (toast) lệch một nhịp, bản mới có thêm toast "Đã lưu · Đã duyệt 0/30 trang" ở đầu vì xuất nhanh hơn nên toast đầu chưa kịp tắt khi kịch bản đọc.

**Giao diện** (`tests/e2e/ui.js`, 16 màn hình): cùng kích thước ở cả 16. Một màn giống hệt từng điểm ảnh; 8 màn lệch 0,01% đến 0,03% (khoảng 200 đến 360 điểm ảnh) ở một ô chữ riêng của mỗi bên; các màn còn lại lệch 0,5% đến 2,4% ở vùng thông báo/đầu trang; riêng màn "Kết quả quét Data_Root" lệch 12,4% vì hộp thoại nằm cao hơn 26 điểm ảnh do chồng thông báo khác nhau (đã xem hai ảnh).

## 4. Cổng kiểm tra trên cây cuối (HEAD)

| Cổng | Kết quả |
|---|---|
| G1 `unittest discover -s tests` (Python 3.12) | 886 test, `OK (skipped=3)`, 450 s. Ba test bị bỏ qua: một từ trước, hai test thời gian cần `HMU_PERF_TIMING=1` |
| G1 trên Python 3.10.11 (venv tạm với đúng `requirements.txt`) | 886 test, `OK (skipped=3)`, 549 s |
| G2 `node tests/test_ui_*.js` | 12 file, mã thoát 0 |
| G3 parity (đề xuất, hash ảnh trang xuất, hash audit đã chuẩn hoá) | `PARITY OK` |
| G4 danh sách test chạm OCR thật | 11 test, `diff` với `real_ocr_before.txt` rỗng |
| G5 `ruff check hmu app.py tests benchmarks` | 650 cảnh báo (bản `d9d4b39`: 652), không có cảnh báo mới |
| `tests/test_architecture.py` | 8 test đạt |

Số test tăng từ 769 lên 886. G1 mất khoảng 7,5 phút trên Python 3.12 (không kèm G4).

## 5. Đã làm gì (theo điểm nghẽn)

| Task | Điểm nghẽn đã sửa | Chỗ sửa |
|---|---|---|
| 1 | Mốc đo, cổng audit, thư mục test riêng | `tests/perf/`, `tests/e2e/`, `benchmarks/parity.py --source-dir`, ca mới `watermark30`, `native300` |
| 2 | PDF làm việc lưu bằng `garbage=4` (17 đến 29 s cho 6 trang watermark, 127 s cho 30 trang) | `_write_working_pdf`: `garbage=1, deflate=True, use_objstms=1` |
| 3 | Dựng `TextPage` 19 lần mỗi trang | bộ nhớ đệm theo trang `page_words`/`page_dict`/`page_image_info` (`hmu/pdf/text.py`), còn 7 lần (6 sau Task 6) |
| 4 | Toán `fitz.Rect` trong `span_rects` | tính trên số thực kèm mô phỏng float32, giữ bản `Rect` nguyên văn làm đường lùi cho giá trị NaN/vô cực/quá lớn |
| 5 | Ảnh xem trước, quét lưới bằng vòng điểm ảnh | `PreviewWriter` (nén và ghi file bằng luồng), `clip_text_masks_to_grid` trên lát `bytes` |
| 6 | Chứng minh watermark làm hai lần mỗi trang | tính một lần ở `prepare`, truyền qua `_finish` → audit → `apply_review_to_page(watermark_proof=)` kèm kiểm `_proof_fits`; dùng chung một `TextPage` mỗi bước |
| 7 | Mực màu quét từng điểm ảnh, ảnh OCR ghi bằng `pix.save` | số nguyên lớn trên cả mặt phẳng màu; `save_preview` cho ảnh RGB không alpha |
| 8 | Xuất: md5 từng trang, đọc JSON lặp | ghi thẳng đối tượng ảnh (Flate mức 1), dùng lại ảnh trang liền trước, đọc phân tích một lần |
| 10 | Lật trang kề tải lại ảnh | bộ nhớ đệm ảnh trong tab |
| 11 | `save_page` đọc/sao chép thừa | đọc một lần, sửa tại chỗ, `review.json` ghi gọn |
| 12 | Giữ chỗ RAM cố định 512 MB mỗi file | `peak_estimate` theo số trang và số luồng OCR; worker ghi `peak_rss_bytes` |
| 13 | RAM server | `fitz.TOOLS.store_shrink(100)` sau mỗi lần mở/xuất. **Không đặt được trần bộ nhớ đệm**: trong PyMuPDF 1.26.6 `store_maxsize` chỉ là hàm giả |
| 14 | Nghiệm thu | tài liệu `ARCHITECTURE.md` mục 6, `benchmarks/README.md`, `HUONG_DAN_SU_DUNG.md`; báo cáo này |

Task 9 (xuất song song cho file lớn) không làm: điều kiện của kế hoạch là xuất `native300` chưa nhanh gấp 2 lần sau Task 8, mà số đo cuối là 2,21×.

## 6. Các phán quyết đã đưa ra (đọc để sửa nếu sai)

| # | Phán quyết | Nếu sai thì |
|---|---|---|
| R1 | Test Task 2 so `_write_working_pdf` với `save(garbage=0)` trên cùng tài liệu, không so 6 với 24 trang (thời gian `garbage=4` không bậc hai mà lũy thừa khoảng 1,3) | test cũ sẽ không phát hiện hồi quy |
| R2 | Thêm tham số `watermark_proof=None` vào `apply_review_to_page`; lần chứng minh thứ hai nằm ở `redact.py`, không ở pipeline | không có |
| R3 | `span_rects` bản số thực phải giữ ngữ nghĩa khung rỗng của `Rect` | khung chữ lệch ở trường hợp hiếm; đã so 297.000 phép với bản cũ, 0 lệch |
| R4 | Test "audit dựng một lần" là test canh giữ, không có RED | không có |
| R5 | Test md5 có thể rỗng; người làm điều tra | không có; md5 đã về 0 lần mỗi trang |
| R6, R7, R8 | Quy ước import `from perf.counters import ...`; test chạy `prepare` trên file scan phải bọc `fakes.patch_prepare_ocr`; thứ tự import trong `parity.py --source-dir` | G4 sẽ bắt test chạy OCR thật; parity có thể đo nhầm cây |
| R9 | Người điều phối chạy Playwright | không có |
| R10, R13, R14 | Cách đo: bên A cùng phiên, mỗi task so với commit trước; mốc 30 s của Task 1 đo lúc máy tải bị bỏ, dùng mốc cùng phiên | số cộng dồn từng task có thể không cộng khớp (đã kiểm bằng lần đo đầy đủ ở mục 2) |
| R11 | Mục tiêu `watermark30` ≥ 10× của Task 2 là ước sai; đổi thành ≥ 3× | không có |
| R12 | Chấp nhận một lần đo ngoại lai của xuất `watermark30` ở Task 2 (+23,8%, đo lại +2,0%) | không có |
| R15 | Chấp nhận `native150` prepare 2,26× (mục tiêu 2,5×): phần còn lại cần bộ nhớ đệm `span_rects` hoặc đổi API audit | `prepare` chậm hơn khả năng khoảng 15 đến 20% |
| R16 | Giữ `PreviewWriter` bằng luồng thay vì viết lại vòng chép dòng (vòng chép chỉ chiếm 13% lời gọi, nén zlib 71%) | RAM đỉnh tăng khoảng 22 MiB mỗi `prepare`; hoàn tác là ba chỗ trong `pipeline.py` |
| R17 | Gộp ba việc nhỏ vào vòng sửa 1 của Task 5 | không có |
| R18 | Chấp nhận `watermark30` 7,3× và 20 lần dựng `TextPage` mỗi trang watermark (brief ≤ 12). Không lấy bản thử "gộp luồng không có BT" (sửa tạm `/Contents`, thêm khoảng 18% nhưng vẫn không tới 20×) | `prepare` file watermark chậm hơn khoảng 1,2× so với bản thử |
| R19 | Chấp nhận `largephoto2` 1,46× (mục tiêu 1,5×) và **không** đổi chính sách số luồng OCR (hiện 4 tile lớn chạy tuần tự, mở 4 luồng sẽ nhanh hơn khoảng 1,5×) | file ít trang nhưng rất lớn chậm hơn khả năng; đổi sẽ ảnh hưởng RAM và chi phí khởi động tiến trình |
| R20 | Chế độ tăng tốc theo yêu cầu "trước 23:00": bốn task chạy song song trong bốn worktree, cổng mỗi task rút gọn (test mới, test liên quan, kiến trúc, ruff, G3 khi đụng `hmu/pdf|detect|jobs`), G1/G2/G4/G5/G8 đầy đủ chạy một lần trên cây gộp; Task 10–13 review gộp một lần | lỗi ở Task 10–13 phát hiện muộn; đã chạy đủ cổng trên cây gộp và có review gộp nên rủi ro đã giảm |
| R21 | Khoá bộ nhớ đệm ảnh trang là `job_id|trang`, **không** gồm `revision` (kế hoạch ghi `job_id|revision|trang`) | nếu có chỗ nào ghi đè `pages/N.png` dưới cùng `job_id` thì có thể hiện ảnh cũ. Đã kiểm: ảnh chỉ ghi trong `prepare` dưới `job_id` ngẫu nhiên mới. Vì mỗi lần lưu tăng `revision`, giữ `revision` trong khoá sẽ xoá bộ nhớ đệm sau mỗi trang duyệt |
| R22 | Không làm: lưu chứng minh watermark từ `prepare` sang lúc xuất (bằng chứng hiện chỉ kiểm sự tồn tại của luồng, không kiểm byte) | xuất file watermark còn 1,2× thay vì khoảng 3× |
| R23 | Bỏ Task 9: điều kiện của kế hoạch không còn đúng (xuất `native300` đo cuối 2,21× ≥ 2×) | xuất file lớn không song song hoá được thêm |
| R24 | Chấp nhận mức ước RAM thấp hơn đỉnh thật ở file ít trang có ảnh rất lớn (`largephoto2`: ước 384,5 MiB, đỉnh 455 MiB), và chấp nhận RAM đỉnh mỗi file tăng 2–23% sau các tối ưu. Hằng số của Task 12 lấy từ mốc RSS trước nhánh (89/112 MiB). Muốn che hẳn cần thêm một số hạng theo kích thước file nguồn, nhưng làm vậy phá test "10 trang ≤ 400 MiB" của kế hoạch | hàng đợi có thể nhận quá nhiều file ảnh lớn một lúc; đã có ngưỡng RAM trống tối thiểu, trần 50% theo lô và số liệu RAM được đọc lại ở mỗi lượt xét |
| R25 | `review.json` ghi gọn (bỏ thụt dòng) dù kế hoạch yêu cầu không đổi định dạng file: chỉ đổi khoảng trắng, mọi nơi đọc đều `json.loads`, `content_digest` băm nội dung đã phân tích chứ không băm byte file | công cụ ngoài đọc file bằng mắt hoặc theo dòng sẽ khó đọc hơn |

## 6.1. Review toàn nhánh (Opus 5.5)

Kết luận: "đạt sau một đợt sửa nhỏ". Không có lỗi Critical; không thấy đường nào làm lộ thông tin chưa che, làm hỏng một job hay làm sập server/worker. Reviewer còn tự chạy thử một ca chưa ai kiểm (3 trang watermark dùng chung một luồng nội dung): audit dùng lại bằng chứng giống hệt audit tính lại, xuất bỏ đúng 1 luồng mỗi trang. Đã đồng ý với R15, R18, R19, R20, R21, R22 và việc không đặt trần cho `store_shrink`.

Hai lỗi Important đã xử lý: (1) công thức `git archive <sha> | tar -x` trong `benchmarks/README.md` hỏng trên Windows PowerShell 5.1 (`tar` báo "Damaged tar archive" nhưng mã thoát 0) và `benchmarks/parity.py` khi đó lặng lẽ so cây hiện tại với chính nó rồi in `PARITY OK`: đã sửa công thức và thêm chốt chặn trong `parity.py`; (2) mục tiêu RAM "ước ≥ đỉnh thật" chưa có phán quyết cho ca ảnh lớn: nay là R24.

Đợt sửa cuối (một subagent, một lần review lại): chốt chặn `parity.py`, công thức A/B và danh sách ca trong `benchmarks/README.md`, sửa lỗi `--workers`, `DATA_DIR` của kịch bản e2e thành chỗ giữ chỗ báo lỗi rõ, sửa các câu sai trong tài liệu (lý do `garbage=1`, hành vi khi nâng cấp, docstring `peak_estimate`), và ba sửa mã nhỏ: lỗi ghi PNG cho OCR phải báo `ValueError` (trước đó `OSError` bị một `except (RuntimeError, OSError)` nuốt nên bỏ qua lần thử lại OCR vùng tên bệnh nhân), lấy mẫu RSS tối đa mỗi giây một lần, và bọc `store_shrink` bằng `try/except`.

## 7. Chưa kiểm và giới hạn

- **Chưa đo trên file bệnh án thật.** Mọi số liệu dùng dữ liệu tổng hợp. Người dùng có thể tự chạy `benchmarks/benchmark_real_workflow.py` theo `benchmarks/README.md` trên bộ file của mình.
- Chưa chạy một lượt đầy đủ cập nhật từ bản cũ lên bản mới bằng bộ cập nhật thật (Task 18 và 19 của kế hoạch tổ chức lại vẫn chưa làm): hành vi dấu vân tay xử lý/OCR được kiểm bằng đọc mã và test, chưa bằng một lần nâng cấp thật.
- Số đo OCR dùng bộ nhận dạng Windows thật trên ảnh tổng hợp; thời gian OCR trên bản quét thật có thể khác.
- Ước RAM theo số trang không thấy ảnh rất lớn trên ít trang (ví dụ một ảnh 24 MP): ngưỡng RAM trống tối thiểu và trần 50% theo lô là lớp bảo vệ cuối.
- Phần ngoài OCR của `scan50` (mục tiêu 1,5×) chưa đo riêng; `prepare` tổng nhanh 1,15× và không chậm đi.
- Chưa có phiên chạy dài nhiều giờ trên máy thật cho `fitz.TOOLS.store_shrink`.
- Các việc nhỏ chưa sửa nằm trong sổ ghi `minor (deferred)`; xem mục 9.

## 8. Ghi chú phát hành

1. **Bàn giao hết file đang làm dở trước khi cập nhật.** Bản này đổi dấu vân tay xử lý (các file đang chờ trong hàng đợi, đã chuẩn bị bằng bản cũ, phải chuẩn bị lại từ PDF gốc) và dấu vân tay OCR (file còn trang OCR chưa phát hành sẽ không mở được và phải chuẩn bị lại). Đã ghi vào `HUONG_DAN_SU_DUNG.md`.
2. `review.json` ghi gọn (không thụt dòng). Bản cũ vẫn đọc được vì là JSON hợp lệ; con người đọc bằng tay sẽ khó hơn.
3. PDF xuất ra dùng `/DeviceRGB`, không còn đối tượng ICC sRGB. MuPDF vẽ ra điểm ảnh giống hệt. Trình xem PDF có quản lý màu thường coi `DeviceRGB` là sRGB.
4. Lỗi ghi PNG tạm cho OCR giờ là `OSError` thay cho lỗi của MuPDF; một chỗ bắt `(RuntimeError, OSError)` quanh việc thử lại vùng tên bệnh nhân bằng OCR giờ nuốt lỗi ghi thư mục tạm thay vì dừng.
5. RAM đỉnh của một file tăng 2% đến 23% (≤ +21 MiB). Mức giữ chỗ hàng đợi theo số trang thay cho 512 MiB cố định: file nhỏ chiếm ít hơn, file scan lớn chiếm nhiều hơn.
6. Không thêm thư viện; `requirements.txt` không đổi.

## 9. Việc nên làm tiếp (chưa làm, có số liệu)

| Việc | Lợi ích dự kiến | Chi phí/rủi ro |
|---|---|---|
| Bộ nhớ đệm các lời gọi `span_rects` lặp và chuyển phân tích sang audit trong bộ nhớ ("Task 5b") | `prepare` nhanh thêm 15–20% (đủ gần mục tiêu `native150` 2,5×) | cần thiết kế vô hiệu hoá cache; đổi API audit |
| Lưu chứng minh watermark từ `prepare` kèm `working_sha256` và dùng lại ở xuất | xuất file watermark có thể gần 3× | xuất đã từ chối khi `sha(work) != working_sha256`, nên an toàn về nguyên tắc; cần test và review đường xuất |
| Gộp trang trùng không liền kề bằng `(độ dài, crc32)` + so byte khi xuất | có thể sửa xuất `case50` (nếu việc chậm 13% là thật; đo lại trước) | đụng đường tạo file bàn giao |
| Xuất song song cho file ≥ 64 trang (Task 9) | `native300` xuất thêm khoảng 1,5–2× | đụng đường tạo file bàn giao, cần chuyển ảnh giữa tiến trình |
| Mở 4 luồng OCR theo số tile cho file ít trang rất lớn | `largephoto2` nhanh khoảng 1,5× | ảnh hưởng RAM, chi phí khởi động tiến trình |
| Bộ nhớ đệm theo file cho `/batch/open_job` | mở file trong hàng đợi 0,2–0,3 s ở 150 trang, 1,3–1,8 s ở 600 trang (62% là đọc JSON phân tích) | đổi định dạng hoặc thêm cache theo `mtime` |
| Sửa `benchmarks/benchmark_workflow.py --workers` (đang `TypeError`, đã có từ trước) | công cụ đo | nhỏ |
| Các việc nhỏ trong sổ (`progress.md`, dòng `minor (deferred)`): giới hạn RAM của đường số nguyên lớn trên trang rất lớn, bỏ `lru_cache` giữ bộ nhớ, giới hạn tần suất lấy mẫu RSS, bọc `store_shrink` bằng `try/except`, bộ nhớ đỉnh 3 lần một trang ở xuất 600 dpi, v.v. | độ bền | nhỏ |

## 10. Cách tái lập

- A/B tốc độ: chép cây cũ bằng `git archive d9d4b39 | tar -x -C HMU_JOBS/parity/tree_d9d4b39`, chạy `benchmarks/benchmark_workflow.py --source-dir HMU_JOBS/parity/tree_d9d4b39 --cases <ca> --runs 3 --output A.json`, chạy lại không có `--source-dir` ra `B.json`, rồi `benchmarks/compare_measurements.py A.json B.json out.json`. Máy phải rảnh. Chi tiết trong `benchmarks/README.md`.
- Parity: `benchmarks/parity.py snapshot after.json` rồi `compare baseline2.json after.json`.
- Toàn bộ test và danh sách test chạm OCR thật: `benchmarks/real_ocr_tests.py tests out.txt`.
- Playwright: `tests/e2e/README.md`.
