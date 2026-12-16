# Plan 2026-12-16: chỉ thêm file chưa xử lý vào hàng đợi (Task 1) + sửa bỏ sót nhận diện (Task 2.1–2.4)

Lập bởi Opus 5.5 (high). Thực hiện: Agent A (Sonnet 5.5 xhigh) = Task 1; Agent B (Sonnet 5.5 xhigh) = Task 2 + skill. Review: Opus 5.5 (high).

ROOT = `C:\Users\Admin\Downloads\HMU_Bo_cong_cu_khu_dinh_danh_PDF-dev-2.0 (1)\HMU_Bo_cong_cu_khu_dinh_danh_PDF-dev-2.0`
Test (Git Bash, ở ROOT): `PYTHONIOENCODING=utf-8 "/c/Users/Admin/Desktop/HMU_Bo_cong_cu_khu_dinh_danh_PDF-dev/.venv/Scripts/python.exe" -X utf8 -m unittest <module> -v`
Nền: 712 OK, skipped=1. UI: `node test_ui_*.js`.

## Đã tái hiện trên code 2.0 (planner, trong bộ nhớ)
- 2.2: một nửa vạch chung một path (drawing nhiều mục `re`) → `engine.barcode_rects` chỉ trả nửa trái `[[250,30,308.3,70]]` (mã vạch dài tới x=355). Code128 vạch rộng ≥5pt → `[]`.
- 2.3 (tiêu đề): dòng thân bài ở y=100 ("…Kinh chuyen benh vien Bach Mai xet lam", 16 từ) bị nhận `HOSPITAL_HEADER` vì dải 14% chiều cao (118pt). Trang cao 2000pt: y=250 cũng bị.
- 2.1 (theo code): QR ảnh `min(w,h) ≥ 80` không lọt `small` của `code_image_proposals` (deid_rules.py:108) → nhánh 4 `build_image_and_signature_proposals` (engine.py:1245–1252) → `IMAGE_REVIEW`, `selected=False` (vàng).
- 2.4 (theo code): `signature_heading_confirms` (engine.py:324) thiếu "Bác sĩ đọc (và kiểm tra)", "Người thử", "Người lấy/nhận mẫu", "Người thực hiện". Quy tắc tên xuống dòng (hmu_recognizers.py:433–439) chỉ chạy khi luồng chữ có "…Khánh\nHòa" liền nhau; trong bảng chữ xen ô → cần bước hình học.
- 2.3 (scan): `scan_mode` (deid_rules.py:650–655) cho `FULL_MASK` khi OCR < 150 ký tự, giấy tờ tùy thân, **hoặc tỉ lệ giấy trắng < 0.6** → mọi scan xám/ảnh chụp bị tô đỏ toàn trang.

## Ranh giới file (chạy song song, không chồng)
- **Agent A chỉ sửa:** `app.py`, `ui/review.js`, `review.html` (sinh lại bằng `ui/build_review.py`), `test_deid_skip_existing.py`, `test_ui_root_scan.js`. Không sửa `batch.py`, `delivery.py`, `case_approval.py`.
- **Agent B chỉ sửa:** `deid_rules.py`, `engine.py`, `test_deid_chain.py`, `test_engine_safety.py`, `test_scan_pages.py`, `C:\Users\Admin\.claude\skills\deid\SKILL.md`. Chỉ sửa `hmu_recognizers.py`/`output_qc.py` khi tái hiện chứng minh cần. **Không sửa `batch.py`, `case_approval.py`** (quyết định của điều phối, xem 2.3).
- Mỗi agent chỉ chạy test của mình; bộ đầy đủ chạy ở Review gate.
- Hệ quả đã chấp nhận: sửa engine/deid_rules/hmu_recognizers/ocr_helper/output_qc/batch_worker đổi fingerprint → mọi job đang có báo "Processing version changed", phải xuất + QC lại. Không test nào gắn hash cũ.
- Không đụng server người dùng (cổng 8765, pid 17736). Test dùng cổng 0.
- Workspace thật trên Desktop chỉ đọc. Dữ liệu thật chỉ trên bản sao trong scratchpad `C:\Users\Admin\AppData\Local\Temp\claude\s\087280338707\scratchpad`, chỉ in số đếm, xóa sau.

---

## Task 1 (Agent A): mọi đường thêm vào hàng đợi chỉ thêm file chưa xử lý

Hiện trạng: `batch.enqueue` (batch.py:186–260) đã chống trùng `(source_path, sha)` (UNIQUE batch.py:75, trả id cũ). Đường thêm thường (app.py:306–331) không so Data_Deidentified, trả `ids` gồm cả id cũ, UI (review.js:1337) không báo thêm/bỏ qua → người dùng thấy file đã xử lý bị thêm lại; file đã xuất mà dòng hàng đợi đã xóa thì bị thêm lại thật. Đường `skip_existing` (app.py:299–304) giữ nguyên.

- [ ] **A1. Test đỏ** trong `test_deid_skip_existing.py` (class có `post()`/`workspace()`/`process_all()`, ~dòng 390–562):
  - `test_plain_enqueue_skips_files_already_in_data_deidentified_and_reports_counts`: BN_01/a.pdf, BN_02/a.pdf, `touch(dd/BN_01/a.pdf)`; `post('/batch/enqueue',{'paths':[str(data_root)]})` → `len(ids)==1`, `added==1`, `already_exported==1`, `already_queued==0`; `list_jobs` chỉ BN_02/a.pdf.
  - `test_plain_enqueue_twice_adds_no_second_row_and_counts_queued`: lần hai `added==0`, `already_queued==1`, bảng `jobs` 1 dòng.
  - `test_plain_enqueue_takes_a_replaced_source_again_even_when_exported`: enqueue, `process_all`, `release_folder` vào dd; thêm lại → `added==0`, `already_exported==1`; `make_pdf(source,'Phieu BAN MOI')`; thêm lại → `added==1`, 2 dòng, dòng mới QUEUED.
  - `test_plain_enqueue_to_another_destination_does_not_skip_exported_files`: `destination=str(root/'other')` → `added==1`.
  - `test_plain_enqueue_lists_a_folder_and_its_parent_once`: `paths=[data_root, data_root/'BN_01']` → `added==1`, 1 dòng.
  - Xóa/đổi `test_enqueue_without_the_flag_is_unchanged` (538–543): nó khẳng định đúng hành vi người dùng muốn bỏ.
  - Xác nhận các test mới đỏ.
- [ ] **A2. Sửa `app.py` `batch_post`:**
  - Hàm cục bộ `is_workspace_dest(d)`: True khi `d` (strip khoảng trắng/nháy) là `data_deidentified` của workspace (normcase + resolve). Đưa logic app.py:346–347 vào đây, dùng lại ở `/batch/release_folder`.
  - Nhánh thêm thường, sau khi gom `sources`: `sources=list(dict.fromkeys(sources))`; nếu có `dest_root`, `ws_cfg.get('data_root')` và `is_workspace_dest(dest_root)`: `top=Path(ws_cfg['data_root']).resolve()`, `inside=[s for s in sources if s.is_relative_to(top)]`, `fresh={str(s) for s in plan_root_sources(top,dest_root,inside)['new_sources']}`, `rows=batch.list_jobs(batch_db,details=False)`, `outdated=batch.outdated_rows([r for r in rows if r['source_path'] in {str(s) for s in inside}])`, `changed={r['source_path'] for r in rows if r['id'] in outdated}`; giữ `s` nếu ngoài top, hoặc trong `fresh`, hoặc trong `changed`; `already_exported` = số bị loại. Comment `# shortcut: a source replaced after export whose queue row was deleted is skipped as exported; compare the export's qc.json source hash if users hit it`.
  - `known={r['id'] for r in batch.list_jobs(batch_db,details=False)}` trước `batch.enqueue`. Trả `{'ids','cloned_folders','added':len(set(ids)-known),'already_queued':len(set(ids))-added,'already_exported'}`.
  - Giữ `preclone_patient_folders(raw_input_paths,…)`. Không đổi `batch.py`/`delivery.py`.
- [ ] **A3. Test UI đỏ** trong `test_ui_root_scan.js` (trước `console.log('OK …')`): `$('batchPaths').value='C:/WS/Data_Root'`; route trả `{ids:['a','b'],added:1,already_queued:1,already_exported:3,cloned_folders:[]}`; `await $('batchAdd').onclick()` → toast `success`: `'Đã thêm 1 file mới vào hàng đợi (bỏ qua 1 file đã nằm trong hàng đợi, 3 file đã có trong Data_Deidentified). Bấm "Chạy / tiếp tục" để xử lý.'`; `added:0, already_exported:2` → toast `info`: `'Không có file mới để thêm (bỏ qua 2 file đã có trong Data_Deidentified).'`; server cũ không có `added` → dùng `ids.length`.
- [ ] **A4. Sửa `ui/review.js`:** `function enqueueMessage(r)` trước dòng 1337 (phần "bỏ qua" chỉ hiện khi khác 0, nối ", "); `$('batchAdd').onclick` thành `async`: `const r=await batchAction(...)`; `if(r){const m=enqueueMessage(r);status(m);notify(m,(r.added??r.ids.length)?'success':'info')}`; `return r`. Không đổi luồng Quét Data_Root (1307–1335).
- [ ] **A5.** `python -X utf8 ui/build_review.py` (test_app.py:21 so review.html với `render_review()`).
- [ ] **A6. Xanh:** `-m unittest test_deid_skip_existing test_app test_batch test_batch_manage test_workflow test_real_workspace_e2e`; `node test_ui_root_scan.js`, `node test_ui_batch.js`, `node test_ui_shortcuts.js`.

Chấp nhận: thêm thường sau khi đã xử lý/xuất chỉ thêm file mới, phản hồi có số đếm, UI báo thêm/bỏ qua; không bao giờ có dòng thứ hai cho cùng `(path, sha)`; nguồn bị thay nội dung vẫn được thêm; test `skip_existing` không sửa.

---

## Task 2 (Agent B): sửa bỏ sót + cập nhật skill

- [ ] **B0. Đo nền dữ liệu thật trước khi sửa.** `…\scratchpad\spot\spot.py` (`sys.path.insert(0, ROOT)`):
  - `pick`: đọc `C:\Users\Admin\Desktop\QuangVu_dot18\Data_Root` (chỉ đọc; thêm `QuangVu_dot19` nếu cần) bằng fitz; mỗi nhóm ≤3 PDF: (a) ảnh gần vuông cạnh 80–320pt; (b) ≥15 hình chữ nhật mảnh tô đặc cùng dải ngang; (c) `deid_rules.is_scan_page`; (d) chữ bỏ dấu chứa `bac si doc|nguoi thu|bs chi dinh`; (e) chữ chứa `kinh chuyen` hoặc `benh vien` dưới 14% đầu trang. Chép sang `spot\src\f001.pdf…` tên trung tính. Chỉ in số lượng.
  - `run <tag>`: `engine.prepare(src, spot/jobs/<tag>/fNNN, ocr_workers=1)`; ghi `spot/<tag>.json` đếm `(kind, selected)` và `scan_mode`, không ghi chữ.
  - Chạy `run before`.

### 2.1 QR thanh toán/ngân hàng/tra cứu HĐĐT phải đỏ
- [ ] Test đỏ `test_deid_chain.py` `CodeImageTests` (pixmap tự sinh): `test_large_qr_image_is_masked` (ma trận 29×29 có seed, 3 finder, module 6px, ở (60,500,210,650) và (300,500,520,720) → hai `CODE_IMAGE` `rule=='deid_qr_image'` selected); `test_large_clinical_pictures_are_not_qr` (ảnh màu ngẫu nhiên 200×200, dải xám mượt 200×200, chữ thưa đen/trắng 200×200 ~8% mực, ô đen đặc 150×150 → không proposal). `test_barcode_and_qr_images_masked_big_medical_image_kept` vẫn xanh.
- [ ] Test đỏ `test_engine_marks_large_qr_red_without_a_yellow_duplicate` (dùng `self.prepare`, ~660–680): QR 150pt + "Quet QR Code de thanh toan" + "Glucose 5.2 mmol/L" → một `CODE_IMAGE` chọn, không `IMAGE_REVIEW` trùng khung (±0.5pt), `self.export()` chạy, vùng QR trong file xuất không còn điểm tối.
- [ ] `deid_rules._qr_like(page,bbox)`: pixmap `clip=bbox, dpi=100, csRGB, alpha=False`; tối `max<100`, sáng `min>180`, màu `max-min>60`; True khi tối+sáng ≥0.85N, tối/N ∈[0.25,0.70], màu ≤0.10N, số lần đổi sáng↔tối trung bình mỗi hàng (mẫu cách 3 hàng) ≥8. Trong `code_image_proposals` (103–111): không barcode, không small, `0.8<=w/h<=1.25`, `min>=80`, `max<=320`, `_qr_like` → `proposal('CODE_IMAGE',[bbox],'Ảnh mã QR','deid_qr_image','Tiêu chí /deid: mã QR (thanh toán/ngân hàng/tra cứu) che dù lớn')`.
- [ ] `engine.py` dòng ~1818: `q.get('rule') in {'deid_code_image','deid_qr_image'}`; sau vòng lặp bỏ `IMAGE_REVIEW` không có `provenance=='clinical_heading_band'` trùng khung (±0.5) với `deid_qr_image` đang chọn.
- Ngoài phạm vi (ghi chú): QR vector bằng đoạn module gộp — chỉ xử lý nếu B0 thấy.

### 2.2 Che trọn mã vạch
- [ ] Test đỏ `test_engine_safety.py` `EngineSafetyTests`: `test_barcode_with_merged_bar_path_is_masked_whole` (20 vạch rời + 15 vạch gộp một `new_shape().finish(fill=…)` → 1 rect từ x=250 tới ≥355, lề 1pt); `test_barcode_with_wide_bars_is_masked_whole` (40 vạch, rộng/khe ∈{1.3,2.6,3.9,5.2}, seed=1 → 1 rect); `test_barcode_bars_with_float_jitter_in_height_stay_one_barcode` (y1 70.49/70.51 → 1 rect); `test_table_borders_and_text_are_not_barcodes` (6 viền dọc cách 80pt + chữ → `[]`).
- [ ] `engine.barcode_rects` (827–847): vạch theo từng mục `[fitz.Rect(it[1]) for it in d.get('items',()) if it[0]=='re'] or [fitz.Rect(d['rect'])]` chỉ drawing có `fill`; giữ `height>=10` và `width<max(5,height/4)`; gom hàng theo chồng lấn dọc ≥0.7×chiều cao ngắn hơn (bỏ khóa `round(y)`); cụm theo x khe ≤8pt, ≥15 vạch; hợp + nới 1pt rồi nhân `rotation_matrix`. `test_speed.test_compact_drawings_same_candidates` vẫn bằng nhau (it[1] là Rect ở drawings, tuple ở cdrawings).
- [ ] Hồi quy ảnh: `test_top_center_barcode_image_is_masked_whole` (`CodeImageTests`, ảnh 160×40 ở (220,20) → một `CODE_IMAGE` đúng bbox).
- [ ] Chạy lại `test_deid_chain` (bars/BARCODE_CANDIDATE ~658–680, 898) và `test_speed`.

### 2.3 Trang scan: OCR rồi che theo tiêu chí; toàn trang là phương án cuối; tiêu đề bệnh viện chỉ ở dải đầu trang
- [ ] Test đỏ `test_scan_pages.py`: đổi `test_photo_is_masked_whole_even_with_text` → `test_photo_with_readable_text_uses_the_ocr_rules` (xám 90 + PRINTED → `'OCR_RULES'`); thêm `test_grey_scan_with_text_uses_the_ocr_rules` (xám 170 → `'OCR_RULES'`); giữ test chữ ít và giấy tờ tùy thân (`FULL_MASK`); `PrepareScanTests.test_grey_scan_redacts_only_identifiers` (`prepare(170, PRINTED+' Ho ten: NGUYEN VAN AN Gioi tinh: Nam Tuoi: 67 Glucose 5.2')` → `scan_mode=='OCR_RULES'`, không `SCAN_PAGE`, ≥1 tên người chọn, không proposal chọn nào phủ 'Nam','67','5.2'); `ScanWorkspaceTests.test_grey_photo_scan_with_text_needs_an_eye` → `('NEEDS_EYE',[1])`.
- [ ] `deid_rules.scan_mode`: `FULL_MASK` chỉ khi chữ < `SCAN_MIN_TEXT` (150) hoặc khớp `_ID_DOCUMENT`; còn lại `'OCR_RULES'`. Xóa `SCAN_MIN_PAPER`, `_paper_share` (không còn dùng). Sửa docstring.
- **Quyết định điều phối (thay bước batch.py:1384/case_approval.py:21 của planner): KHÔNG đổi.** Trang `FULL_MASK` đã bị che toàn bộ nên không lộ gì; giữ cho nó được duyệt hàng loạt như hiện tại. Trang scan OCR_RULES vẫn là NEEDS_EYE (logic hiện có). `test_masked_scan_joins_the_workspace_approval` giữ nguyên.
- [ ] Test đỏ `test_deid_chain.py` `HeaderTests`: `test_body_sentence_mentioning_another_hospital_is_not_a_header` (A4: (40,40) 'BENH VIEN DAI HOC Y HA NOI' vẫn che; (40,100) 'sinh, corticoid, loi tieu, chong dong >> Giai thich cho gia dinh tinh trang benh >> Kinh chuyen benh vien Bach Mai xet lam' không che; (40,70) 'Kinh chuyen Benh vien Bach Mai' không che); `test_header_band_is_capped_on_tall_pages` (595×2000: y=40 che, y=250 không). HeaderTests cũ xanh (dòng dài nhất đang che có 11 từ).
- [ ] `deid_rules.header_proposals_text` (~94): `box[1] < min(.14*height, 120)`; thêm `and len(words) <= 12`; `_NARRATIVE_LEAD` (~16) thêm `kinh chuyen|kinh gui|chuyen|gioi thieu den` (từ trọn, cuối phần đứng trước, theo mẫu hiện có). Quy tắc OCR dùng chung hàm (`ocr=True`).
- Giới hạn (ghi skill): logo, mã vạch/QR, chữ ký trong ảnh scan không tự phát hiện → trang scan luôn cần người xem.

### 2.4 Tên nhân viên xuống dòng; tên vàng trong cột/trường nhân viên phải đỏ
Fixture chữ không dấu (helv).
- [ ] Test đỏ `test_engine_safety.py`:
  - `test_staff_name_wrapped_in_table_cell_is_extended`: trang 600×400, `char_map`; (300,60) 'Bac si doc va kiem tra'; (300,90) 'Duong Thi Thuy', (300,101) 'Linh'; (40,90) 'Lidocain 40mg/2ml', (480,90) 'Am tinh'; proposal `HEALTHCARE_STAFF_NAME` chọn cho 'Duong Thi Thuy' (rects từ `span_rects`) + proposal không chọn cho 'Linh'; `e.extend_wrapped_name_tails(proposals,text,chars)` → text 'Duong Thi Thuy Linh', rects phủ 'Linh', proposal 'Linh' không chọn bị loại.
  - `test_titled_field_name_wrapped_under_its_title_is_extended`: 'BS Chi dinh:' (40,90), 'Ths.BSNT Tong Thi Khanh' (110,90), 'Hoa' (110,101) → phủ 'Hoa'.
  - `test_wrap_extension_never_takes_gender_clinical_labels_or_other_columns`: KHÔNG nối 'Nam' cùng lề; 'Am tinh'; 'Ngay: 16/04'; từ viết hoa lệch phải >1 chiều cao chữ; họ tên đủ 3 từ ở hàng sau ('Nguyen Van An'); từ cùng lề thấp hơn 2h.
  - `test_centered_wrapped_name_under_signature_is_extended`: 'ThS.BSNT Duong Thi Thuy' căn giữa x≈400, dưới là 'Linh' căn giữa.
  - `test_staff_column_headers_confirm_context_required_names`: `signature_heading_confirms` với Finding `CONTEXT_REQUIRED` 'Duong Thi Thuy' dưới 'Bac si doc va kiem tra', 'Nguoi thu', 'Nguoi lay mau', 'Nguoi nhan mau', 'Nguoi thuc hien' → True; dưới 'Ket qua' → False.
  - Mức prepare `test_drug_test_table_wrapped_staff_names_are_red`: bảng kiểu ảnh 3 (ASCII, không ảnh) → tên chọn phủ 'Hoa' và 'Linh'; không proposal chọn nào phủ ô tiêu đề 'Nguoi thu' hay 'Am tinh'. Nếu ô 'Nguoi thu' bị che đỏ, in `rule` và sửa rule đó; không tái hiện được thì ghi chú.
- [ ] `engine.signature_heading_confirms` (~324): thêm `|b[ai]c\s*s[iyj]\s*doc|b[ai]c\s*s[iyj]\s*kiem\s*tra|nguoi\s*thu\b|nguoi\s*lay\s*mau|nguoi\s*nhan\s*mau|nguoi\s*thuc\s*hien`.
- [ ] `engine.extend_wrapped_name_tails(proposals, text, chars)` (~35 dòng, cạnh `staff_name_rects`):
  - Từ: `[(m.group(), fitz.Rect(r)) for m in re.finditer(r'\S+',text) for r in span_rects(chars,*m.span())]`.
  - Proposal **được chọn** loại `HEALTHCARE_STAFF_NAME`/`PERSON_NAME`/`PERSON_NAME_UNCLASSIFIED`/`PATIENT_NAME`, ≥2 từ: dòng đầu (y0 nhỏ nhất) và dòng cuối; `h` = chiều cao dòng cuối.
  - Đuôi: `0.5h < w.y0-last.y0 <= 1.5h`; từ đầu thẳng lề trái (`|w.x0-first.x0| <= max(4,.6h)`) hoặc thẳng tâm (`|cx(w)-cx(first)| <= max(4,.6h)`); 1–2 từ liền (khe ≤0.6h); từ thứ ba trên dòng (nếu có) phải cách ≥2h.
  - Mỗi từ khớp `^[A-ZÀ-ỸĐ][a-zà-ỹđ]{0,7}$` (hoặc toàn hoa nếu tên viết hoa); không ':'/chữ số; không thuộc {nam, nu, nữ} sau bỏ dấu; `not _HEADING.match`; `not protected_hits(word)`; tên ghép ≤5 từ và `_valid(kind, merged)`.
  - Nối rect + chữ, `rule += ':wrapped_tail'`. Xóa proposal tên người không chọn có mọi rect nằm trong rect đuôi ±2pt (để lại QC sẽ chặn).
  - Gọi trong `prepare` ngay trước `ink_display_list = p.get_displaylist(...)` (~1787): sau `signature_column_proposals`, `footer_signature_fields`, proposal ảnh; trước đệm/nới mực (1795–1805) và `merge_and_subsume_proposals` (1834).
  - Không sửa `hmu_recognizers.py` trừ khi test prepare chứng minh tên không thành proposal.

### Skill + kiểm cuối của Agent B
- [ ] `C:\Users\Admin\.claude\skills\deid\SKILL.md` (tiếng Việt, đúng giọng):
  - Phải che: QR thanh toán/ngân hàng/VietQR/"Quét QR Code để thanh toán"/tra cứu HĐĐT **dù lớn** (vuông, đen trắng, tới ~300 điểm); mã vạch **trọn dải**; tên nhân viên xuống dòng trong ô bảng/dưới chữ ký (vd "Tổng Thị Khánh / Hòa") che cả phần xuống dòng; tên trong cột/trường "Bác sĩ chỉ định", "Bác sĩ đọc và kiểm tra", "Người thử", "Người lấy mẫu", "Người nhận mẫu", "Người thực hiện" là tên nhân viên, phải đỏ.
  - Phải giữ: câu thân bài nhắc bệnh viện khác ("Kính chuyển bệnh viện Bạch Mai…"); tên bệnh viện chỉ che ở dải đầu trang (≤14% chiều cao, tối đa 120 điểm, dòng ≤12 từ).
  - Trang scan: OCR rồi che đúng định danh; che toàn trang chỉ khi OCR gần như không đọc được (<150 ký tự: viết tay, dải ECG) hoặc giấy tờ tùy thân; trang scan đọc được phải có người xem trước khi duyệt; logo/mã vạch/QR/chữ ký trong ảnh scan không tự phát hiện, phải khoanh tay.
  - Bẫy đã gặp (5 dòng, nguyên nhân + chỗ sửa): QR VietinBank ~95–230 điểm thành `IMAGE_REVIEW` vàng (`deid_rules._qr_like`); mã vạch vector gộp path/vạch ≥5 điểm chỉ che nửa (`engine.barcode_rects`); scan xám/ảnh chụp bị che toàn trang vì ngưỡng giấy trắng 0.6 (đã bỏ); dòng thân bài trong 14% đầu trang bị nhận tiêu đề bệnh viện; đuôi tên xuống dòng ("Hòa","Linh") vàng/bỏ sót (`engine.extend_wrapped_name_tails` + mẫu `signature_heading_confirms`).
  - Sửa dòng ~60: danh sách file đổi dấu QC thêm `deid_rules.py`, `batch_worker.py`. Ghi `11_redact_qr_barcode.py` vẫn chỉ che QR <80 điểm.
- [ ] `-m unittest test_deid_chain test_engine_safety test_scan_pages test_round2 test_hmu_recognizers test_ocr_safety test_output_qc test_case_approval test_workspace_approval test_speed test_benchmark_accuracy` xanh.
- [ ] **B-after:** `spot.py run after`, bảng chênh `(kind, selected)`: `CODE_IMAGE` chọn tăng, `IMAGE_REVIEW` không chọn giảm tương ứng; diện tích `BARCODE_CANDIDATE` ≥ trước; `SCAN_PAGE` giảm, `OCR_RULES` tăng; tên nhân viên chọn tăng, `CONTEXT_REQUIRED` giảm; `HOSPITAL_HEADER` không tăng; không giới tính/tuổi/kết quả/thuốc mới bị chọn (`protected_hits` trên chữ bị che, chỉ in số). Xóa `spot\`.

---

## Kết quả (2026-12-16)
- Task 1 xong (Agent A). Task 2.1–2.4 + SKILL.md xong (Agent B). Opus review: 5 lỗi (header 1 dòng >12 từ bị bỏ che; `name_head` cho lặp tên nhiều trang; đuôi tên nuốt giá trị "nhãn: giá trị"; biểu đồ cột thành mã vạch; chữ thường có dấu coi là hoa) đã sửa có test.
- Toàn bộ: 744 test OK (skipped=1), 11/11 test UI PASS.
- Chưa làm: `/approve_all` một file vẫn duyệt trang scan OCR_RULES; ảnh dither đen trắng có thể bị nhận là QR; tên trang 2 được xác nhận sau không được nối đuôi.

## Playwright lần cuối trước commit (2026-12-16, dữ liệu giả, cổng 8791)
PASS: tên workspace sai/đúng; hộp Phiên bản & Cập nhật (kiểm tra thấy `96ec7c6` nhánh dev-2.0, từ chối cài; Esc đóng); quét Data_Root, thêm 8 file, chạy 15 giây; PDF hỏng báo lỗi + Thử lại/Xóa (file gốc giữ); 7 bộ lọc, chọn/bỏ chọn; mở file từ hàng đợi, tick vùng, khoanh tay, báo cáo Markdown (Z/Esc), duyệt trang (Space/F), lưu (W), xuất lại và kiểm (X), xuất chính thức bị chặn khi vùng đổi; duyệt workspace (nút chỉ bật khi tick + tên), xuất 6; thêm ca mới bằng nút thường: "Đã thêm 4 … bỏ qua 1 … 6", bấm lại "Không có file mới"; trang scan đọc được → OCR_RULES che tên/địa chỉ/SĐT/bác sĩ, bị giữ lại chờ xem; xuất thêm 2, 6 bản cũ giống hệt, không `_Copy`; Ca đang mở: xuất chính thức bị chặn khi chưa duyệt, F rồi C xuất được, link tải `application/pdf`; 1440→375px không tràn; a11y; phím \`; 5 API không token/sai token → 403; server không traceback.
Nhận diện: 2 QR lớn đỏ; mã vạch 0 còn trong bản xuất; dòng tiêu đề 15 từ che, "Kính chuyển bệnh viện Bạch Mai" giữ; ảnh nội soi giữ; đuôi tên Hoa/Thuy/Linh nối, "Di ung: Khong" không nối.
Lỗ hổng có từ trước (không do đợt này): nhãn "Người bệnh: TÊN" chỉ ra PERSON_NAME_UNCLASSIFIED (vàng); tiêu đề + "Họ tên BN: TÊN" chung một dòng chữ thì không nhận tên. QC báo cảnh báo, nhưng "Duyệt workspace" chấp nhận cảnh báo → 3/8 bản xuất thử còn tên BN.
Đã sửa (cùng ngày, `hmu_recognizers.py`): nhãn có ":" thử trước nhãn không ":" trong `_INLINE_PATIENT_LABEL`; thêm nhãn "Người bệnh:", "Bệnh nhân:", "Tên BN:" (chữ đầu viết hoa); tên lấy từ tên file phải bắt đầu bằng họ trong `SURNAMES` (trước đó "3_thu_phan_ung.pdf" thành tên BN giả làm QC PASS). 3 test mới trong `test_hmu_recognizers.py`. Chạy lại kịch bản minh chứng: 4/4 file đỏ đúng tên, QC PASS, OCR 0/4 bản xuất còn tên. Toàn bộ: 748 test OK (skipped=1), 11/11 UI PASS.

## Review gate (Opus)
- [ ] File set không chồng; không file ngoài danh sách bị đổi (so mtime).
- [ ] Toàn bộ `-m unittest discover -s . -p "test_*.py"` OK, >712, skipped=1.
- [ ] Mọi `node test_ui_*.js` OK; `review.html == render_review()`.
- [ ] Task 1: như "Chấp nhận" ở trên; chỉ so Data_Deidentified khi đích là Data_Deidentified của workspace; đường dẫn client vẫn qua `discover_sources`/`enqueue`.
- [ ] 2.1: QR lớn đỏ, không khung vàng trùng; nội soi/siêu âm/ảnh chữ/ô đen giữ; `_qr_like` chỉ chạy với ảnh gần vuông 80–320pt.
- [ ] 2.2: ba biến thể ra 1 rect trọn; viền bảng không thành mã vạch; drawings == cdrawings.
- [ ] 2.3: `scan_mode` chỉ còn 2 lý do FULL_MASK; OCR_RULES là NEEDS_EYE; câu thân bài nhắc bệnh viện không bị che; HeaderTests cũ xanh.
- [ ] 2.4: đuôi tên chỉ nối khi qua mọi chặn; test âm xanh; không còn proposal tên không chọn trong đuôi.
- [ ] Hệ quả fingerprint ghi rõ; không test gắn hash.
- [ ] SKILL.md đủ tiêu chí/bẫy mới, danh sách fingerprint sửa.
- [ ] Bảng before/after chỉ số đếm, đúng hướng; `spot\` đã xóa; Desktop không đổi; server 8765 không bị đụng.
