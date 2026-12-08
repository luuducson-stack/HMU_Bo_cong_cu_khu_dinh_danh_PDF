# Dây chuyền workspace (bước 3 + 4) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Đưa tiêu chí /deid vào engine trước QC (3a), để worker tự xử lý file bị chặn QC loại an toàn (3b), thêm danh sách cảnh báo workspace (3c) và nút "Duyệt workspace" bắt buộc đồng ý gắn với đúng danh sách đã xem (4).

**Architecture:** Module mới `deid_rules.py` sinh đề xuất theo trang (port script 8–12 của skill), `engine.prepare` gọi nó nên vùng che nằm trong `review.json` và được QC kiểm. Worker mở rộng vòng phản hồi QC sẵn có. `batch.py` thêm `workspace_issues` (danh sách + `digest`) và `approve_workspace` (đồng ý → duyệt trang → ghi cảnh báo đã chấp nhận → nhãn bàn giao trung thực). UI thêm một bảng và một hộp xác nhận trong bảng Hàng đợi.

**Tech Stack:** Python 3.12 + PyMuPDF (`fitz`) + unittest; HTTP server sẵn có trong `app.py`; JS thuần trong `ui/review.js`, test bằng `node` + `vm`.

**Spec:** `docs/superpowers/specs/2026-11-30-workspace-deid-chain-design.md`

## Global Constraints

- Chỉ sửa code hiện có ở các điểm liệt kê trong spec, mục "Điểm chạm vào code hiện có". Mọi điểm khác giữ nguyên hành vi.
- Python: `.venv/Scripts/python.exe -X utf8` (python hệ thống thiếu pypdf/fitz). Không thêm thư viện mới.
- API danh sách, kết quả duyệt và file Markdown không chứa chữ của cảnh báo, chỉ có trang, loại và lý do. Mọi test dùng chuỗi `SECRET` và khẳng định nó không xuất hiện.
- Rule trong `deid_rules.py` phải khớp cả chữ có dấu lẫn không dấu (fixture test dùng ASCII vì font `helv` không vẽ được dấu). Gấp dấu bằng `hmu_recognizers._strip_accents`.
- `POLICY` mới: `remove_names_dob_phone_address_staff_signatures_ids_codes_header_keep_age_gender_clinical_geometry_v21`.
- Chuỗi giao diện đúng như trong Task 9; chuỗi lỗi phía máy chủ đúng như trong Task 8.
- Trước khi chạy code mới với dữ liệu thật: sao lưu `HMU_JOBS` (đổi POLICY làm job cũ không mở lại được).
- Chỉ commit khi người dùng đồng ý. Làm trên nhánh `feature/workspace-deid-chain` tách từ `dev`, sau khi người dùng chốt 9 file đang sửa dở (các sửa của đợt dot10).
- 3 test đang lỗi sẵn và không thuộc phạm vi này: `test_batch.test_enqueue_failed_files_preserve_distinct_root_causes_and_error_detail`, `test_batch.test_preclone_folders_on_enqueue_and_schema_migration`, `test_ui_shortcuts.js` (versionBadge). Không sửa, không tính là hỏng.

## Review Focus

1. Giá trị lặp trong folder ngắn hoặc trùng số xét nghiệm (`123456` so với `1234567`): chỉ được che khi khớp **trọn từ**. Test `test_value_match_is_whole_word_only` (Task 2).
2. Đề xuất /deid bị van "chạm chữ lâm sàng" tự bỏ chọn sẽ biến mất không báo (header/logo không thuộc loại PII). Phải hiện thành cảnh báo QC. Test `test_deselected_deid_proposal_blocks_qc` (Task 5).
3. Chưa có cấu hình workspace hoặc `Data_Root` đã bị xoá: route phải trả 400 với câu dễ hiểu, không trả 500. Test `test_endpoints_without_workspace_return_400` (Task 7).
4. Bấm duyệt hai lần, hoặc gửi lại `digest` cũ: lần hai phải bị từ chối, không ghi chấp nhận lần nữa. Test `test_second_approval_with_old_digest_is_refused` (Task 8).
5. Folder không đúng mẫu bệnh nhân (`input`, `Hồ sơ`): không đọc PDF anh em để lấy giá trị lặp. Test `test_non_patient_folder_gets_no_folder_values` (Task 4).

---

### Task 0: Mốc gốc (cần người dùng)

**Files:** không sửa.

- [ ] **Step 1:** Người dùng chốt (commit) 9 file đang sửa dở trên `dev`, hoặc cho phép làm tiếp từ trạng thái hiện tại.
- [ ] **Step 2:** `git checkout -b feature/workspace-deid-chain`
- [ ] **Step 3: Ghi lại mốc test**

Run: `.venv/Scripts/python.exe -X utf8 -m unittest test_hmu_recognizers test_engine_safety test_round2 test_ocr_safety test_output_qc test_batch test_name_gender_column test_queue_qc_improvements test_workflow test_app`
Expected: chỉ 2 lỗi đã biết của `test_batch` (xem Global Constraints).

---

### Task 1: `deid_rules.py`: đầu trang, logo, mã vạch/QR ảnh nhúng

**Files:**
- Create: `deid_rules.py`
- Test: `test_deid_chain.py`

**Interfaces:**
- Produces:
  - `proposal(kind: str, rects: list, text: str, rule: str, provenance: str) -> dict`: dict đề xuất **không có `id`** (engine gán sau). Các khoá: `kind, text, rule, review_status='PENDING_REVIEW', score=.99, rects, selected=True, clinical_overlap=False, provenance`; `rect` làm tròn 3 chữ số.
  - `lines_of(page) -> Iterator[list[tuple]]`: các từ `get_text('words')` gom theo `(block, line)`, xếp theo x.
  - `header_proposals(page: fitz.Page) -> list[dict]`: `HOSPITAL_HEADER`, `HOSPITAL_LOGO`.
  - `code_image_proposals(page: fitz.Page) -> list[dict]`: `CODE_IMAGE`.

Hằng số chép nguyên văn từ script của skill (spec cố định):

```python
HOSP = re.compile(r'(?i)b[ệe]nh\s*vi[ệe]n|hanoi medical|university hospital|n[ơo]i tri th[ứu]c|s[ởo] y t[ếe]|tr[ưu][ờo]ng đ[ạa]i h[ọo]c|^bm\.\d|m[ẫa]u th[ưu][ờo]ng|^khoa\s+(?!/)[^:]*$|vilas|accreditation')
# header line: y0 < 0.14*H, x0 of first word < 0.5*W, HOSP.search(line), first word not 'phiếu'/'phieu'
# logo: embedded image bbox with y1 < 0.15*H, height <= 120, width < 0.5*W
# code image (script 11): not (w >= .9*W and h >= .9*H) and ((w >= 2.5*h and h <= 70 and w >= 25) or (12 < w < 80 and 12 < h < 80))
```

- [ ] **Step 1: Viết test lỗi**

```python
import json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import fitz
import deid_rules as d

GRAY = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 8, 8), 0); GRAY.clear_with(90)

def page_with(lines=(), images=(), size=(595, 842)):
    doc = fitz.open(); p = doc.new_page(width=size[0], height=size[1])
    for x, y, t in lines: p.insert_text((x, y), t, fontsize=9)
    for r in images: p.insert_image(fitz.Rect(r), pixmap=GRAY)
    return doc, p

def boxed_text(p, qs):
    return [p.get_textbox(fitz.Rect(r)).strip() for q in qs for r in q['rects']]

class HeaderTests(unittest.TestCase):
    def test_header_lines_and_logo_selected_title_and_body_kept(self):
        doc, p = page_with([(80, 40, 'BENH VIEN DAI HOC Y HA NOI'), (80, 55, 'Khoa Noi tong hop'), (40, 70, 'BM.01/XN'),
                            (330, 100, 'PHIEU KET QUA XET NGHIEM'), (40, 400, 'Glucose 5.2 mmol/L')], images=[(30, 25, 75, 70)])
        qs = d.header_proposals(p)
        self.assertEqual([q['kind'] for q in qs].count('HOSPITAL_LOGO'), 1)
        text = ' '.join(boxed_text(p, [q for q in qs if q['kind'] == 'HOSPITAL_HEADER']))
        for v in ('BENH VIEN', 'Khoa Noi', 'BM.01'): self.assertIn(v, text)
        for v in ('PHIEU', 'Glucose'): self.assertNotIn(v, text)
        self.assertTrue(all(q['selected'] and q['rule'].startswith('deid_') and 'id' not in q for q in qs))

    def test_wide_banner_and_body_images_are_not_logos(self):
        doc, p = page_with(images=[(20, 20, 400, 90), (30, 300, 75, 345)])
        self.assertEqual([q for q in d.header_proposals(p) if q['kind'] == 'HOSPITAL_LOGO'], [])

class CodeImageTests(unittest.TestCase):
    def test_barcode_and_qr_images_masked_big_medical_image_kept(self):
        doc, p = page_with(images=[(400, 300, 560, 340), (500, 700, 560, 760), (60, 400, 400, 700)])
        rects = [fitz.Rect(q['rects'][0]) for q in d.code_image_proposals(p)]
        self.assertEqual(len(rects), 2)
        self.assertFalse(any(r.intersects(fitz.Rect(60, 400, 400, 700)) for r in rects))
```

- [ ] **Step 2: Chạy test, phải lỗi**

Run: `.venv/Scripts/python.exe -X utf8 -m unittest test_deid_chain -v`
Expected: FAIL `ModuleNotFoundError: No module named 'deid_rules'`

- [ ] **Step 3: Viết `proposal`, `lines_of`, `header_proposals`, `code_image_proposals` trong `deid_rules.py`**

Docstring đầu module: "Port of /deid skill scripts 8–12 as page-level proposals; run inside engine.prepare so QC verifies them." Ảnh lấy từ `page.get_image_info()` (`bbox`). Kiểm tra "chữ đầu dòng không phải 'phiếu'" phải so trên chữ đã gấp dấu.

- [ ] **Step 4: Chạy test, phải đạt**

Run: `.venv/Scripts/python.exe -X utf8 -m unittest test_deid_chain -v`
Expected: PASS (3 test)

- [ ] **Step 5: Commit**

```bash
git add deid_rules.py test_deid_chain.py
git commit -m "feat(deid): header, logo and code-image proposals from /deid criteria"
```

---

### Task 2: `deid_rules.py`: mã NB, mã hồ sơ/bệnh phẩm, giá trị lặp trong folder

**Files:**
- Modify: `deid_rules.py`
- Test: `test_deid_chain.py`

**Interfaces:**
- Consumes: `proposal`, `lines_of` (Task 1).
- Produces:
  - `code_values(page) -> set[str]`: giá trị `MEDICAL_RECORD_ID` (theo `codes()` của script 10).
  - `patient_id_values(page) -> set[str]`: giá trị `PATIENT_ID` (theo `ids()` của script 12).
  - `folder_values(folder: Path) -> dict[str, list[str]]`: `{'MEDICAL_RECORD_ID': sorted, 'PATIENT_ID': sorted}`, đọc lớp chữ của mọi `*.pdf` trực tiếp trong folder. Bỏ qua file hỏng hoặc có mật khẩu.
  - `value_proposals(page, values: dict[str, list[str]]) -> list[dict]`: mỗi **từ** của trang có chữ trùng đúng một giá trị (bỏ dấu câu `,.;:()` ở hai đầu) thành một đề xuất có `kind` theo khoá, `text=value`, `rule='deid_repeated_value'`.

Hằng số chép nguyên văn:

```python
LABEL = re.compile(r'(?i)(m[ãa]\s*s[ốo]\s*m[ẫa]u|m[ãa]\s*k[ếe]t\s*n[ốo]i|s[ốo]\s*h[ồo]\s*s[ơo]\s*/\s*s[ốo]\s*ba|(m[ãa]|s[ốo])\s*(s[ốo]\s*)?(b[ệe]nh\s*ph[ẩa]m|h[ồo]\s*s[ơo]|hs|bp))\s*[:/]?$')
KEY = re.compile(r'(?i)(ph[ẩa]m|s[ơo]|^hs|^bp):?$')
VAL = re.compile(r'^(?=.*\d)[A-Za-z0-9][A-Za-z0-9\-/.]{3,}$')
ID_LABEL = re.compile(r'(?i)m[ãa]\s*(nb|bn|ng[ưu][ờo]i\s*b[ệe]nh|b[ệe]nh\s*nh[âa]n|kh[áa]ch\s*h[àa]ng)\s*:?$')
ID_VAL = re.compile(r'^\d{6,}$')
```

- [ ] **Step 1: Viết test lỗi**

```python
class ValueTests(unittest.TestCase):
    def test_label_values_found_labels_and_drug_names_kept(self):
        doc, p = page_with([(40, 200, 'Ma so benh pham: XN2603-0815'), (40, 215, 'Ma NB: 9900000001'), (40, 230, 'Ma ho so: Clariscan')])
        self.assertEqual(d.code_values(p), {'XN2603-0815'})
        self.assertEqual(d.patient_id_values(p), {'9900000001'})
        qs = d.value_proposals(p, {'MEDICAL_RECORD_ID': ['XN2603-0815'], 'PATIENT_ID': ['9900000001']})
        self.assertEqual(sorted(boxed_text(p, qs)), ['9900000001', 'XN2603-0815'])
        self.assertEqual({q['kind'] for q in qs}, {'MEDICAL_RECORD_ID', 'PATIENT_ID'})

    def test_folder_values_reach_unlabelled_repeats(self):
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td) / '9900000001_NGUYEN_VAN_A'; folder.mkdir()
            for name, text in (('a.pdf', 'Ma NB: 9900000001'), ('b.pdf', 'Ma so ho so: HS-2026-77')):
                doc, _ = page_with([(40, 200, text)]); doc.save(folder / name)
            (folder / 'broken.pdf').write_bytes(b'not a pdf')
            values = d.folder_values(folder)
            self.assertEqual(values, {'MEDICAL_RECORD_ID': ['HS-2026-77'], 'PATIENT_ID': ['9900000001']})
            doc, p = page_with([(300, 760, '9900000001'), (300, 775, 'HS-2026-77')])
            self.assertEqual(len(d.value_proposals(p, values)), 2)

    def test_value_match_is_whole_word_only(self):
        doc, p = page_with([(40, 200, 'PLT 1234567 x123456 (123456),')])
        self.assertEqual(boxed_text(p, d.value_proposals(p, {'PATIENT_ID': ['123456']})), ['(123456),'])
```

- [ ] **Step 2: Chạy test, phải lỗi**

Run: `.venv/Scripts/python.exe -X utf8 -m unittest test_deid_chain.ValueTests -v`
Expected: FAIL `AttributeError: module 'deid_rules' has no attribute 'code_values'`

- [ ] **Step 3: Viết bốn hàm trong `deid_rules.py`**

`code_values` và `patient_id_values`: ghép cửa sổ tối đa 4 từ đứng trước làm nhãn, rồi lấy giá trị cùng dòng. Nếu không có, `code_values` lấy giá trị ở dòng ngay dưới (cách 0–25pt, x ≥ x nhãn − 60) hoặc cùng hàng khác block (|Δy| < 4, nằm bên phải); `patient_id_values` lấy cùng hàng (|Δy| < 4, cách 0–90pt). Rect lấy từ `get_text('words')`, không dùng `search_for` (vì `search_for` khớp cả chuỗi con).

- [ ] **Step 4: Chạy test, phải đạt**

Run: `.venv/Scripts/python.exe -X utf8 -m unittest test_deid_chain -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add deid_rules.py test_deid_chain.py
git commit -m "feat(deid): patient id and record/specimen code values with folder repeats"
```

---

### Task 3: `deid_rules.py`: BHYT, tên NV viết tắt, "Người in", mực chữ ký, gộp theo trang

**Files:**
- Modify: `deid_rules.py`
- Test: `test_deid_chain.py`

**Interfaces:**
- Consumes: Task 1, Task 2.
- Produces:
  - `bhyt_proposals(page) -> list[dict]`: kind `HEALTH_INSURANCE_ID`.
  - `staff_short_proposals(page) -> list[dict]`: kind `HEALTHCARE_STAFF_NAME`.
  - `caption_ink_proposals(page) -> list[dict]`: kind `SIGNATURE_IMAGE`, rule `deid_caption_ink`.
  - `page_proposals(page, values: dict[str, list[str]] | None = None) -> list[dict]`: trả `[]` khi `page.rotation` khác 0 (`# shortcut: rotated pages skipped (word coords vs display coords); handle when real samples need it`). Nối `values` với `code_values`/`patient_id_values` của chính trang, gọi mọi hàm `*_proposals`, bỏ đề xuất có `rects` trùng hệt đề xuất đứng trước.

Quy tắc (spec cố định):
- BHYT: một từ khớp `^[A-Za-z]{2}\d{10,15}$`; hoặc sau từ nhãn khớp `(?i)b\.?h\.?y\.?t:?$` thì lấy liên tiếp các từ cùng dòng khớp `^(?:[A-Za-z]{2}\d*|\d+)$` và dừng ở từ đầu tiên không khớp (nhờ vậy "BHYT chi trả" không bị che).
- Viết tắt: `SHORT = re.compile(r'^\(?([A-ZĐ]{1,3}\.[A-ZÀ-ỸĐ][a-zà-ỹđ]+)\)?[.,;]?$')`.
- Người in: từ đã gấp dấu là `in:` và từ đứng trước kết thúc bằng `nguoi`. Lấy các từ phía sau, dừng **trước** từ bắt đầu bằng `ngay` (đã gấp dấu), và dừng **sau** từ kết thúc bằng `,`.
- Mực chữ ký (script 8):
  - Chú thích là chuỗi từ liền nhau trên một dòng, gấp dấu và viết thường, bằng một trong `('ghi ro ho ten', 'chu ky', 'ky ten', 'ky va ghi')`.
  - Vùng `R = (cap.x0-45, cap.y1, cap.x1+45, cap.y1+95) & page.rect`.
  - Render xám 150 dpi. Điểm mực là pixel `< 250` không nằm trong hộp từ (nới ±2/±1pt) và không nằm trên đường vẽ mảnh (cạnh `< 3pt`, nới 2pt) hay cạnh khung (dải 4pt quanh bốn cạnh của hình vẽ lớn).
  - Có ít nhất 25 điểm thì rect = bbox các điểm ± 3px, quy về pt, `& R`.

- [ ] **Step 1: Viết test lỗi**

```python
class TextRuleTests(unittest.TestCase):
    def test_bhyt_staff_short_and_printed_by(self):
        doc, p = page_with([(40, 200, 'The BHYT: DN4010123456789'), (40, 215, 'So the BHYT GD 4 01 0123456789'),
                            (40, 300, 'Paracetamol 500mg (VC.Minh) NV.Hoan'), (40, 800, 'Nguoi in: Tran Van Binh, ngay 01/02/2026'),
                            (40, 330, 'BHYT chi tra 80%')])
        qs = d.bhyt_proposals(p) + d.staff_short_proposals(p)
        masked = boxed_text(p, qs)
        for v in ('DN4010123456789', 'GD', '4', '01', '0123456789', '(VC.Minh)', 'NV.Hoan', 'Tran', 'Van', 'Binh,'):
            self.assertIn(v, masked)
        for v in ('Paracetamol', '500mg', 'chi', '80%', 'ngay', '01/02/2026'): self.assertNotIn(v, masked)

    def test_signature_ink_under_caption_masked_caption_and_date_kept(self):
        doc, p = page_with([(380, 600, 'Ngay 01 thang 02 nam 2026'), (390, 615, '(Ky va ghi ro ho ten)')])
        p.draw_bezier((400, 650), (430, 620), (450, 680), (480, 640), color=(0, 0, .6), width=1.5)
        qs = d.caption_ink_proposals(p)
        self.assertEqual(len(qs), 1); r = fitz.Rect(qs[0]['rects'][0])
        self.assertTrue(r.contains(fitz.Point(440, 650)))
        caption = p.search_for('(Ky va ghi ro ho ten)')[0]
        self.assertGreaterEqual(r.y0, caption.y1 - .5)

    def test_page_proposals_dedupe_and_skip_rotated_pages(self):
        doc, p = page_with([(80, 40, 'BENH VIEN DAI HOC Y HA NOI'), (40, 200, 'Ma NB: 9900000001')], images=[(400, 40, 560, 80)])
        qs = d.page_proposals(p)
        rect_lists = [json.dumps(q['rects']) for q in qs]
        self.assertEqual(len(rect_lists), len(set(rect_lists)))
        self.assertIn('9900000001', boxed_text(p, qs))
        p.set_rotation(90); self.assertEqual(d.page_proposals(p), [])
```

- [ ] **Step 2: Chạy test, phải lỗi**

Run: `.venv/Scripts/python.exe -X utf8 -m unittest test_deid_chain.TextRuleTests -v`
Expected: FAIL `AttributeError: ... 'bhyt_proposals'`

- [ ] **Step 3: Viết bốn hàm theo quy tắc ở trên**

- [ ] **Step 4: Chạy test, phải đạt**

Run: `.venv/Scripts/python.exe -X utf8 -m unittest test_deid_chain -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add deid_rules.py test_deid_chain.py
git commit -m "feat(deid): BHYT, staff short names, printed-by, caption signature ink"
```

---

### Task 4: Nối vào engine + worker, đổi POLICY (3a)

**Files:**
- Modify: `engine.py:20` (POLICY); `engine.py:1177-1189` (nhánh logo thành `HOSPITAL_LOGO`, tự chọn, chữ "Logo đầu trang - tự động xóa (tiêu chí /deid)"); `engine.py:1449` (tham số `deid_values`); `engine.py:1580-1593` (thêm `'case_seeds'`); `engine.py:1702-1712` (mã vạch `selected=True`, chữ "Mã vạch - tự động xóa (tiêu chí /deid)"); chèn lời gọi `deid_rules` ngay trước `engine.py:1768` (`blocked_cells`).
- Modify: `batch_worker.py:13-17` (thêm `'deid_rules.py'` vào `code_hashes`); `batch_worker.py:75` (truyền `deid_values`); thêm `folder_deid_values(row)` cạnh `folder_seeds`.
- Modify: `output_qc.py:23` (thêm `'deid_rules.py'` vào danh sách tính `verifier_fingerprint`).
- Modify: `test_workflow.py:158-165` (test logo theo chính sách cũ: lọc thêm `HOSPITAL_LOGO`, khẳng định logo **được chọn**).
- Modify: `ui/review.html:111` chữ hướng dẫn: vùng đỏ thêm "Mã NB, mã hồ sơ/bệnh phẩm, BHYT, logo/tên bệnh viện, mã vạch/QR"; vùng cam đổi thành "(Ảnh chuyên môn, giới tính, kết quả)". Comment `hmu_recognizers.py:23,41`: mã NB/hồ sơ nay do `deid_rules` che.
- Test: `test_deid_chain.py`

**Interfaces:**
- Consumes: `deid_rules.page_proposals(page, values)`, `deid_rules.folder_values(folder)`.
- Produces:
  - `engine.prepare(..., deid_values: dict[str, list[str]] | None = None)`. Mỗi đề xuất /deid nhận `id=f'p{pn}-deid{len(proposals)}'`.
  - `review['case_seeds'] = {'PATIENT_NAME': sorted((external_seeds or {}).get('PATIENT_NAME', []))}` (Task 5 dùng).
  - `batch_worker.folder_deid_values(row) -> dict | None`: dùng đúng regex chặn của `folder_seeds` (`(?:BA)?\d{6,}[\s_\-]`); `None` khi folder không phải folder bệnh nhân.

- [ ] **Step 1: Viết test lỗi**

```python
import engine, batch_worker

def save_source(path, lines, images=()):
    doc, _ = page_with(lines, images); path.parent.mkdir(parents=True, exist_ok=True); doc.save(path); return path

def selected_rects(data, pn=1):
    return [fitz.Rect(r) for q in data['pages'][pn - 1]['proposals'] if q['selected'] for r in q['rects']]

class EngineIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup); self.root = Path(self.temp.name)

    def prepare(self, src, **kw):
        with patch.object(engine, 'ocr_pdf_pages', return_value={1: ('', [])}):
            return engine.prepare(src, self.root / 'job', case_xml_index=[], **kw)

    def test_prepare_masks_deid_criteria_and_keeps_clinical_and_gender(self):
        src = save_source(self.root / 'a.pdf', [(80, 40, 'BENH VIEN DAI HOC Y HA NOI'), (40, 150, 'Ho ten: NGUYEN VAN AN'),
            (300, 150, 'Gioi tinh: Nam'), (40, 170, 'Ma NB: 9900000001'), (40, 190, 'The BHYT: DN4010123456789'),
            (40, 400, 'Glucose 5.2 mmol/L')], images=[(30, 25, 75, 70), (500, 700, 560, 760), (60, 450, 400, 690)])
        data = self.prepare(src); sel = selected_rects(data)
        with fitz.open(src) as doc:
            p = doc[0]
            for v in ('9900000001', 'DN4010123456789', 'BENH'):
                self.assertTrue(any(r.intersects(p.search_for(v)[0]) for r in sel), v)
            gender = next(fitz.Rect(w[:4]) for w in p.get_text('words') if w[4] == 'Nam')
            for keep in (gender, p.search_for('Glucose 5.2')[0], fitz.Rect(60, 450, 400, 690)):
                self.assertFalse(any(r.intersects(keep) for r in sel), keep)
        self.assertTrue(any(r.intersects(fitz.Rect(30, 25, 75, 70)) for r in sel))
        self.assertTrue(any(r.intersects(fitz.Rect(500, 700, 560, 760)) for r in sel))
        with patch.object(engine, 'ocr_pdf_pages', return_value={1: ('', [])}):
            engine.export(self.root / 'job', draft=True)

    def test_policy_is_v21(self):
        self.assertTrue(engine.POLICY.endswith('_v21'))

    def test_folder_deid_values_read_sibling_files(self):
        folder = self.root / 'Data_Root' / '9900000001_NGUYEN_VAN_A'
        save_source(folder / 'b.pdf', [(40, 200, 'Ma so benh pham: XN2603-0815')])
        row = {'source_path': str(save_source(folder / 'a.pdf', [(40, 200, 'Phieu')]))}
        self.assertIn('XN2603-0815', batch_worker.folder_deid_values(row)['MEDICAL_RECORD_ID'])

    def test_non_patient_folder_gets_no_folder_values(self):
        row = {'source_path': str(save_source(self.root / 'input' / 'a.pdf', [(40, 200, 'Ma NB: 9900000001')]))}
        self.assertIsNone(batch_worker.folder_deid_values(row))
```

- [ ] **Step 2: Chạy test, phải lỗi**

Run: `.venv/Scripts/python.exe -X utf8 -m unittest test_deid_chain.EngineIntegrationTests -v`
Expected: FAIL (`BENH`/`9900000001` không bị che; `POLICY` không kết thúc bằng `_v21`; thiếu `folder_deid_values`).

- [ ] **Step 3: Sửa các điểm liệt kê ở mục Files**

Lời gọi trong `prepare` dùng `p` là trang của PDF làm việc (cùng toạ độ với các đề xuất khác). Worker gọi `prepare(..., deid_values=folder_deid_values(row))`.

- [ ] **Step 4: Chạy test**

Run: `.venv/Scripts/python.exe -X utf8 -m unittest test_deid_chain -v`
Expected: PASS. **Nếu riêng phần giới tính lỗi**, thêm `deid_rules.keep_gender(page, proposals) -> None` và gọi ngay sau `merge_and_subsume_proposals`:
- Rect giới tính = nhãn (`(?i)(nam/n[ữu]|gi[ớo]i\s*t[íi]nh|ph[áa]i)\s*:?$`) + giá trị `(?i)^(nam|n[ữu])$` (theo `gender_rects()` của script 10).
- Với mỗi rect của đề xuất đã chọn (trừ loại ảnh) cắt vào rect giới tính `g`:
  - nằm trọn trong `g` thì bỏ;
  - `g` ở bên phải thì đặt `x1 = g.x0 - .5`;
  - `g` ở bên trái thì đặt `x0 = g.x1 + .5`;
  - `g` ở giữa thì tách làm hai.
- Đề xuất còn 0 rect thì bỏ.

Nếu test đạt ngay thì không viết hàm này.

- [ ] **Step 5: Chạy lại các bộ test cũ bị ảnh hưởng**

Run: `.venv/Scripts/python.exe -X utf8 -m unittest test_workflow test_round2 test_engine_safety test_queue_qc_improvements test_hmu_recognizers -v`
Expected: PASS (chỉ `test_workflow` đã sửa theo mục Files). Test khác hỏng vì chính sách mới thì dừng lại và báo người dùng, không tự sửa test đó.

- [ ] **Step 6: Commit**

```bash
git add engine.py batch_worker.py output_qc.py hmu_recognizers.py test_workflow.py ui/review.html test_deid_chain.py
git commit -m "feat(engine): apply /deid criteria inside prepare (policy v21)"
```

---

### Task 5: QC kiểm lộ giá trị, tên folder và đề xuất /deid bị bỏ chọn; worker tự che (3a + 3b)

**Files:**
- Modify: `output_qc.py`:
  - thêm `DEID_KINDS = {'HOSPITAL_HEADER','HOSPITAL_LOGO','PATIENT_ID','MEDICAL_RECORD_ID','CODE_IMAGE'}`;
  - dòng 155: điều kiện `q['kind'] in PII_TYPES` thành `q['kind'] in PII_TYPES | DEID_KINDS`;
  - gọi hai hàm mới trong `verify_output` ngay sau vòng `for pn,fs in enumerate(found,1)`.
- Modify: `batch_worker.py:37-49` (`FEEDBACK_RULES` thêm `'qc_leaked_value'`, `'qc_folder_name_pair'`; `feedback_candidates` nhận thêm `visible_output_candidate` có kind thuộc `{'HEALTH_INSURANCE_ID','NATIONAL_ID','PHONE_NUMBER_VN','CONTACT_PHONE','EMAIL'}`, có `rects`, và `review_status != 'CONTEXT_REQUIRED'`).
- Test: `test_deid_chain.py`

**Interfaces:**
- Consumes: `review['case_seeds']` (Task 4).
- Produces:
  - `output_qc.leaked_value_findings(review: dict, maps: dict[int, tuple[str, list]]) -> list[dict]`. Với mỗi đề xuất **đã chọn** có kind `PATIENT_ID | MEDICAL_RECORD_ID | HEALTH_INSURANCE_ID` và `text` khớp `VAL` của `deid_rules`, tìm chuỗi đó (trọn từ) trong chữ OCR của từng trang. Mỗi lần thấy tạo một finding `dict(page, kind, text=value, rects=engine.span_rects(...), score=1, rule='qc_leaked_value', reason='visible_output_candidate', review_status='PENDING_REVIEW')`.
  - `output_qc.folder_name_findings(pn: int, text: str, chars: list, names: list[str]) -> list[dict]`. Tách các tên thành token đã gấp dấu, viết thường, dài ≥2 ký tự. Duyệt các từ `\S+` của `text`: hai từ liền nhau đều thuộc tập token thì mỗi từ thành một finding (cả từ thứ ba liền sau nếu cũng thuộc). `kind='PATIENT_NAME'`, `rule='qc_folder_name_pair'`, `reason='visible_output_candidate'`, rect = `span_rects` của từ.

- [ ] **Step 1: Viết test lỗi**

```python
import output_qc

class QcTests(unittest.TestCase):
    def review(self, kind='PATIENT_ID', value='9900000001', selected=True):
        return {'case_seeds': {'PATIENT_NAME': ['TRẦN VĂN MẪU']},
                'pages': [{'page': 1, 'manual_rects': [], 'proposals': [
                    {'id': 'p1-deid0', 'kind': kind, 'text': value, 'selected': selected, 'rects': [[40, 690, 120, 702]], 'rule': 'deid_label_value'}]}]}

    def test_leaked_value_reported_with_rects(self):
        doc, p = page_with([(40, 700, 'Ma NB 9900000001')])
        fs = output_qc.leaked_value_findings(self.review(), {1: engine.char_map(p)})
        self.assertEqual([(f['page'], f['kind'], f['rule'], f['reason']) for f in fs], [(1, 'PATIENT_ID', 'qc_leaked_value', 'visible_output_candidate')])
        self.assertTrue(fs[0]['rects'])

    def test_masked_value_gives_no_finding(self):
        doc, p = page_with([(40, 700, 'Ma NB')])
        self.assertEqual(output_qc.leaked_value_findings(self.review(), {1: engine.char_map(p)}), [])

    def test_folder_name_pair_found_single_token_ignored(self):
        doc, p = page_with([(40, 100, 'Nguoi benh: Van Mau da kham. Van ban')])
        text, chars = engine.char_map(p)
        fs = output_qc.folder_name_findings(1, text, chars, ['TRẦN VĂN MẪU'])
        self.assertEqual(sorted(f['text'] for f in fs), ['Mau', 'Van'])
        self.assertTrue(all(f['rule'] == 'qc_folder_name_pair' and f['rects'] for f in fs))

    def test_feedback_masks_leaks_folder_pairs_and_strict_formats_only(self):
        f = lambda kind, rule, status='PENDING_REVIEW': dict(page=1, kind=kind, rule=rule, reason='visible_output_candidate', rects=[[1, 1, 5, 5]], review_status=status)
        got = batch_worker.feedback_candidates([f('PATIENT_ID', 'qc_leaked_value'), f('PATIENT_NAME', 'qc_folder_name_pair'),
            f('HEALTH_INSURANCE_ID', 'bhyt_pattern'), f('PHONE_NUMBER_VN', 'phone', 'CONTEXT_REQUIRED'), f('HEALTHCARE_STAFF_NAME', 'title_name')])
        self.assertEqual([g['kind'] for g in got], ['PATIENT_ID', 'PATIENT_NAME', 'HEALTH_INSURANCE_ID'])

    def test_deselected_deid_proposal_blocks_qc(self):
        src = save_source(Path(self.enterContext(tempfile.TemporaryDirectory())) / 'a.pdf', [(80, 40, 'BENH VIEN DAI HOC Y HA NOI')])
        job = src.parent / 'job'
        with patch.object(engine, 'ocr_pdf_pages', return_value={1: ('', [])}):
            data = engine.prepare(src, job, case_xml_index=[])
        for q in data['pages'][0]['proposals']:
            if q['kind'] == 'HOSPITAL_HEADER': q['selected'] = False
        engine.save_json(job / 'review.json', data)
        with patch.object(engine, 'ocr_pdf_pages', return_value={1: ('', [])}):
            pdf, _ = engine.export(job, draft=True)
        with patch('output_qc.ocr_pdf_pages', return_value={1: ('', [])}):
            qc = output_qc.verify_output(job, pdf, expected_revision=data['revision'], ocr_workers=1)
        self.assertIn(('HOSPITAL_HEADER', 'unselected_source_candidate'), {(f['kind'], f['reason']) for f in qc['findings']})
```

- [ ] **Step 2: Chạy test, phải lỗi**

Run: `.venv/Scripts/python.exe -X utf8 -m unittest test_deid_chain.QcTests -v`
Expected: FAIL `AttributeError: module 'output_qc' has no attribute 'leaked_value_findings'`

- [ ] **Step 3: Viết hai hàm, sửa `verify_output`, `FEEDBACK_RULES`, `feedback_candidates`**

Lấy tên folder từ `review.get('case_seeds', {}).get('PATIENT_NAME', [])`.

- [ ] **Step 4: Chạy test**

Run: `.venv/Scripts/python.exe -X utf8 -m unittest test_deid_chain test_queue_qc_improvements test_output_qc -v`
Expected: PASS (gồm cả `test_unlabelled_candidates_are_left_for_a_human` cũ).

- [ ] **Step 5: Commit**

```bash
git add output_qc.py batch_worker.py test_deid_chain.py
git commit -m "feat(qc): detect leaked id values and folder-name pairs; feed them back"
```

---

### Task 6: Worker tự chọn đề xuất loại an toàn; "Nam/Nữ" không phải địa chỉ (3b)

**Files:**
- Modify: `engine.py`: thêm `select_proposals` ngay sau `apply_qc_feedback` (dòng 2067).
- Modify: `batch_worker.py:108-118`: vòng phản hồi gọi thêm `select_proposals`. Dừng vòng khi cả hai đều không thêm gì; nối kết quả của cả hai vào `qc_feedback`.
- Modify: `hmu_recognizers.py:_valid`: `ADDRESS_VN` trả `False` khi giá trị đã gấp dấu và viết thường là `nam` hoặc `nu`.
- Test: `test_deid_chain.py`

**Interfaces:**
- Produces:
  - `batch_worker.AUTO_SELECT_KINDS = frozenset({'HEALTH_INSURANCE_ID','NATIONAL_ID','PHONE_NUMBER_VN','CONTACT_PHONE','EMAIL','DATE_OF_BIRTH','YEAR_OF_BIRTH','ADDRESS_VN'})`
  - `batch_worker.select_candidates(findings: list[dict]) -> list[str]`: `proposal_id` của finding `unselected_source_candidate` có kind thuộc `AUTO_SELECT_KINDS` và `rule` không chứa `CONFLICT` hay `auto_deselected_clinical_overlap`, theo thứ tự gặp, không trùng.
  - `engine.select_proposals(job: Path, ids: list[str]) -> list[dict]`: chọn các đề xuất đó trừ khi chạm `protected_rects`. Nối `rule += ':auto_selected_qc'`, tăng `revision`, `validate_review`, lưu. Trả `[dict(page, id, kind, rule='auto_selected_qc')]`.

- [ ] **Step 1: Viết test lỗi**

```python
from test_queue_qc_improvements import Fixture, make_pdf, protect
import hmu_recognizers

class AutoSelectTests(Fixture):
    def test_select_candidates_picks_safe_kinds_only(self):
        u = lambda kind, rule, pid: dict(page=1, kind=kind, rule=rule, reason='unselected_source_candidate', proposal_id=pid, rects=[[1, 1, 5, 5]])
        fs = [u('HEALTH_INSURANCE_ID', 'bhyt_anchor:CONTEXT_REQUIRED_REVIEW', 'a'), u('ADDRESS_VN', 'v20_strict_field', 'b'),
              u('PATIENT_NAME', 'v20_strict_field', 'c'), u('HEALTHCARE_STAFF_NAME', 'title', 'd'),
              u('DATE_OF_BIRTH', 'dob:CONFLICT', 'e'), u('ADDRESS_VN', 'x:auto_deselected_clinical_overlap', 'f'), u('ADDRESS_VN', 'v20_strict_field', 'b')]
        self.assertEqual(batch_worker.select_candidates(fs), ['a', 'b'])

    def test_select_proposals_selects_bumps_revision_and_respects_clinical_text(self):
        job = self.root / 'job'
        data = engine.prepare(make_pdf(self.root / 'src.pdf'), job, case_xml_index=[])
        data['pages'][0]['proposals'].append(dict(id='p1-test', kind='ADDRESS_VN', text='Xa Phu', rule='v20_strict_field',
            rects=[[300, 200, 380, 215]], selected=False, clinical_overlap=False))
        engine.save_json(job / 'review.json', data)
        self.assertEqual([a['id'] for a in engine.select_proposals(job, ['p1-test'])], ['p1-test'])
        after = engine.ensure_job(job)
        pick = lambda review: next(x for x in review['pages'][0]['proposals'] if x['id'] == 'p1-test')
        self.assertTrue(pick(after)['selected'])
        self.assertEqual(after['revision'], data['revision'] + 1)
        pick(after)['selected'] = False; engine.save_json(job / 'review.json', after)
        protect(job, 1, [310, 205, 320, 210])
        self.assertEqual(engine.select_proposals(job, ['p1-test']), [])

    def test_gender_word_is_never_an_address(self):
        for v in ('Nam', 'Nữ', 'NU'): self.assertFalse(hmu_recognizers._valid('ADDRESS_VN', v), v)
        self.assertTrue(hmu_recognizers._valid('ADDRESS_VN', 'Xã Quảng Ninh'))
```

- [ ] **Step 2: Chạy test, phải lỗi**

Run: `.venv/Scripts/python.exe -X utf8 -m unittest test_deid_chain.AutoSelectTests -v`
Expected: FAIL `AttributeError: ... 'select_candidates'`

- [ ] **Step 3: Viết `select_candidates`, `select_proposals`, sửa vòng worker và `_valid`**

- [ ] **Step 4: Chạy test**

Run: `.venv/Scripts/python.exe -X utf8 -m unittest test_deid_chain test_queue_qc_improvements test_hmu_recognizers test_batch_worker -v`
Expected: PASS (`test_worker_stops_after_two_passes...` vẫn đúng 3 lần OCR).

- [ ] **Step 5: Commit**

```bash
git add engine.py batch_worker.py hmu_recognizers.py test_deid_chain.py
git commit -m "feat(worker): auto-select blocked safe-kind proposals; gender is not an address"
```

---

### Task 7: Danh sách cảnh báo workspace (3c, phía máy chủ)

**Files:**
- Modify: `batch.py`: thêm các hàm bên dưới, đặt sau `release_folder`. Tách bảng lý do trạng thái ở `batch.py:1026-1032` thành hằng `STATE_REASONS` và cho `release_folder` dùng chung (không đổi hành vi).
- Modify: `app.py:533` (sau `/batch/status`): GET `/batch/workspace_issues`, GET `/batch/issue_crop`.
- Test: `test_workspace_approval.py` (Create)

**Interfaces:**
- Produces:
  - `batch.CATEGORY_ORDER = ('BLOCKED','NOT_EXPORTABLE','NEEDS_EYE','RUNNING','READY_TO_APPROVE','RELEASED')`
  - `batch.workspace_issues(db_path: Path, data_root: Path) -> dict` trả:
    ```
    {'data_root': str, 'digest': str, 'counts': {category: int for every category},
     'files': [{'id','source_name','folder','state','category','revision','issues':[{'id','page','kind','reason'}],'scan_pages':[int],'reason': str}],
     'patterns': [{'kind','reason','files': int}]}
    ```
    - Chỉ lấy các job có `source_path` nằm trong `data_root`.
    - Phân loại:
      - `QUEUED`, `CANCELLING` hoặc thuộc `RUNNING` → `RUNNING`.
      - `FAILED`, `CANCELLED`, `DUPLICATE`, `DELETING` → `NOT_EXPORTABLE`, `reason = STATE_REASONS[state]`.
      - `NEEDS_REVIEW` mà `current_verification` lỗi → `NOT_EXPORTABLE`, `reason = vi_message(str(exc))`.
      - `NEEDS_REVIEW` còn cảnh báo chưa xử lý (từ `review_issues`) → `BLOCKED`.
      - `NEEDS_REVIEW`, không còn cảnh báo nhưng có trang scan → `NEEDS_EYE`.
      - `NEEDS_REVIEW` còn lại → `READY_TO_APPROVE`.
      - `READY` → `RELEASED`.
    - `scan_pages`: trang có `analysis_private/<pn>.json` với `native_length == 0`.
    - `files` xếp theo thứ tự `CATEGORY_ORDER`, rồi số cảnh báo giảm dần, rồi `source_name`.
    - `patterns`: các cặp `(kind, reason)` xuất hiện trong ≥2 file, xếp theo số file giảm dần.
    - `digest` = sha256 của `json.dumps(sorted([id, revision, state, category, sorted(issue ids), scan_pages] for each file))`.
  - `batch.issue_crop_png(db_path: Path, job_id: str, finding_id: str) -> bytes`: cắt trang `working_private.pdf` của finding theo vùng `(20, y0-14, W-20, y1+14)`, 100 dpi, khung đỏ 0,7pt. Vẽ trên bản mở từ bytes, không ghi đè file. Finding không có rect thì báo `ValueError('Cảnh báo này không có vùng; mở trang để xem')`.
  - HTTP:
    - `GET /batch/workspace_issues` dùng `get_workspace_config(root)['data_root']`.
    - `GET /batch/issue_crop?queue_id=&finding_id=` trả `image/png`.
    - Chưa có workspace hoặc `Data_Root` không tồn tại: 400 `'Chưa khởi tạo workspace hoặc không thấy Data_Root'`.

- [ ] **Step 1: Viết test lỗi**

```python
import http.client, json, threading, unittest
from pathlib import Path
from unittest.mock import patch
import app, batch, engine
from delivery import init_desktop_workspace
from test_queue_qc_improvements import Fixture, make_pdf

SECRET_FINDINGS = [dict(id='f1', page=1, kind='PATIENT_NAME', text='SECRET NAME', rects=[[30, 40, 200, 55]], reason='visible_output_candidate')]

class WorkspaceFixture(Fixture):
    def setUp(self):
        super().setUp()
        self.ws = init_desktop_workspace('WS', internal_root=self.db.parent.parent, desktop_base=self.root)
        self.data_root = Path(self.ws['data_root']); folder = self.data_root / '9900000001_NGUYEN_VAN_A'
        self.ids = {}
        for name in ('a', 'b'):
            ident, row = self.enqueue_and_claim(make_pdf(folder / f'{name}.pdf'))
            batch.finish_worker(self.db, ident, self.process(row)); self.ids[name] = ident
        self.ids['c'] = batch.enqueue(self.db, [make_pdf(folder / 'c.pdf', 'Phieu 3')])[0]
        self.block(self.ids['b'])

    def block(self, ident, findings=SECRET_FINDINGS):
        job = Path(batch.get_job(self.db, ident)['job_dir']) / 'review'
        qc = json.loads((job / 'output_verification_private.json').read_text(encoding='utf8'))
        qc.update(findings=findings, unreadable_pages=[], status='NEEDS_REVIEW'); engine.save_json(job / 'output_verification_private.json', qc)

class WorkspaceIssuesTests(WorkspaceFixture):
    def test_blocked_first_no_text_running_counted(self):
        info = batch.workspace_issues(self.db, self.data_root)
        self.assertEqual(info['files'][0]['id'], self.ids['b'])
        self.assertEqual(info['files'][0]['issues'], [dict(id='f1', page=1, kind='PATIENT_NAME', reason='visible_output_candidate')])
        self.assertEqual((info['counts']['BLOCKED'], info['counts']['RUNNING'], info['counts']['READY_TO_APPROVE']), (1, 1, 1))
        self.assertNotIn('SECRET', json.dumps(info, ensure_ascii=False))

    def test_digest_changes_when_a_warning_is_resolved(self):
        before = batch.workspace_issues(self.db, self.data_root)['digest']
        job = Path(batch.get_job(self.db, self.ids['b'])['job_dir']) / 'review'
        rev = engine.approve_all_pages(job)['revision']
        batch.resolve_finding(self.db, self.ids['b'], expected_revision=rev, finding_id='f1', reason='Đã xem vùng', reviewer='BS A')
        self.assertNotEqual(batch.workspace_issues(self.db, self.data_root)['digest'], before)

    def test_patterns_group_same_kind_and_reason(self):
        self.block(self.ids['a'])
        self.assertEqual(batch.workspace_issues(self.db, self.data_root)['patterns'], [dict(kind='PATIENT_NAME', reason='visible_output_candidate', files=2)])

    def test_rows_outside_data_root_are_ignored(self):
        batch.enqueue(self.db, [make_pdf(self.root / 'other' / 'x.pdf')])
        self.assertEqual(len(batch.workspace_issues(self.db, self.data_root)['files']), 3)

    def test_issue_crop_is_png(self):
        self.assertTrue(batch.issue_crop_png(self.db, self.ids['b'], 'f1').startswith(b'\x89PNG'))

class WorkspaceHttpTests(unittest.TestCase):
    def test_endpoints_without_workspace_return_400(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        server = app.create_server(root / 'jobs', None, 0); threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        c = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=30); c.request('GET', '/batch/workspace_issues')
        r = c.getresponse(); body = json.loads(r.read())
        self.assertEqual(r.status, 400); self.assertIn('Chưa khởi tạo workspace', body['error'])
```
(Thêm `import tempfile` vào đầu file.)

- [ ] **Step 2: Chạy test, phải lỗi**

Run: `.venv/Scripts/python.exe -X utf8 -m unittest test_workspace_approval -v`
Expected: FAIL `AttributeError: module 'batch' has no attribute 'workspace_issues'`

- [ ] **Step 3: Viết `workspace_issues`, `issue_crop_png`, `STATE_REASONS` và hai route GET**

`workspace_issues` không dùng `review_lock`, vì chỉ đọc và không được chặn worker. Gặp `ValueError`/`OSError`/`KeyError` khi đọc một job thì đưa job đó sang `NOT_EXPORTABLE`, không làm hỏng cả danh sách.

- [ ] **Step 4: Chạy test**

Run: `.venv/Scripts/python.exe -X utf8 -m unittest test_workspace_approval test_batch test_queue_qc_improvements -v`
Expected: PASS (trừ 2 lỗi đã biết của `test_batch`).

- [ ] **Step 5: Commit**

```bash
git add batch.py app.py test_workspace_approval.py
git commit -m "feat(batch): workspace warning list with digest, patterns and crops"
```

---

### Task 8: Duyệt workspace bắt buộc đồng ý + nhãn bàn giao trung thực (bước 4)

**Files:**
- Modify: `batch.py`: thêm `approve_workspace`. Sửa `_approved_output` (dòng 905-913) để đặt `qc_status` theo `approval`.
- Modify: `app.py:batch_post` (trước `ident=req.get('queue_id')`, dòng 325): POST `/batch/approve_workspace`.
- Test: `test_workspace_approval.py`

**Interfaces:**
- Consumes: `workspace_issues` (Task 7), `engine.approve_all_pages`, `resolve_finding`, `set_stage_result`.
- Produces:
  - `batch.approve_workspace(db_path: Path, data_root: Path, *, reviewer, consent, digest, report_dir: Path) -> dict` trả:
    ```
    {'approved': int, 'accepted_files': [{'id','source_name','accepted': int}], 'skipped': [{'id','source_name','reason'}], 'report': str}
    ```
  - Lỗi (`ValueError`, câu cố định):
    - `consent is not True`, hoặc `reviewer` không phải chuỗi dài ≥2 ký tự sau khi `strip`: `'Phải tích đồng ý và ghi tên người duyệt'`
    - `counts['RUNNING'] > 0`: `f'Còn {n} file đang xử lý; chờ xử lý xong rồi duyệt'`
    - `digest` khác: `'Danh sách cảnh báo đã thay đổi; xem lại danh sách rồi xác nhận lại'`
    - không có file `BLOCKED`/`NEEDS_EYE`/`READY_TO_APPROVE`: `'Không có file nào để duyệt trong workspace'`
  - Với từng file thuộc ba nhóm trên:
    1. `with review_lock`: `rev = engine.approve_all_pages(job)['revision']`.
    2. Ngoài khoá: mỗi cảnh báo chưa xử lý gọi `resolve_finding(..., expected_revision=rev, reason=f'Duyệt workspace {stamp}: đồng ý chấp nhận cảnh báo', reviewer=reviewer)`.
    3. `set_stage_result(..., expected_state='NEEDS_REVIEW', result={**row['result'], 'state': 'NEEDS_REVIEW', 'revision': rev, 'reviewed_pages': pages, 'approval': dict(mode='WORKSPACE', reviewer=reviewer, at=stamp, revision=rev, accepted=k)})`.
    4. Lỗi ở một file thì ghi vào `skipped` và làm tiếp file khác.
  - File `NOT_EXPORTABLE` vào `skipped` với `reason` của nó.
  - Ghi `report_dir / f'DANH_SACH_CANH_BAO_DA_DONG_Y_{stamp:%Y%m%d_%H%M%S}.md'`: dòng đầu `# Danh sách cảnh báo đã đồng ý`, rồi người duyệt, thời gian, digest; bảng `| File | Nhóm | Cảnh báo đã chấp nhận | Trang scan cần xem |` (ô cảnh báo dạng `tr.{page} {kind}`); mục "Không duyệt" liệt kê `skipped`.
  - `_approved_output`: lấy `approval = row['result'].get('approval') or {}`; coi là duyệt hàng loạt khi `approval.get('mode') == 'WORKSPACE' and approval.get('revision') == expected_revision`. Khi đó `qc_status`/`status` = `'ACCEPTED_WARNINGS'` nếu `approval['accepted']`, ngược lại `'WORKSPACE_APPROVED'`; `report` thêm `approved_by=approval['reviewer']`. Ngoài trường hợp đó giữ `'HUMAN_REVIEWED'`.
  - HTTP POST `/batch/approve_workspace` nhận body `{reviewer, consent, digest}`; `data_root` và `report_dir` lấy từ cấu hình workspace (`report_dir = workspace_dir`).

- [ ] **Step 1: Viết test lỗi**

```python
class ApproveWorkspaceTests(WorkspaceFixture):
    def ready(self):
        batch.finish_worker(self.db, self.ids['c'], self.process(batch.claim_next(self.db)))
        return batch.workspace_issues(self.db, self.data_root)

    def approve(self, info, **kw):
        args = dict(reviewer='BS A', consent=True, digest=info['digest'], report_dir=self.data_root.parent); args.update(kw)
        return batch.approve_workspace(self.db, self.data_root, **args)

    def test_consent_and_reviewer_are_required(self):
        info = self.ready()
        for kw in (dict(consent=False), dict(consent='yes'), dict(reviewer=' '), dict(reviewer=None)):
            with self.assertRaisesRegex(ValueError, 'Phải tích đồng ý'): self.approve(info, **kw)

    def test_running_files_block_approval(self):
        info = batch.workspace_issues(self.db, self.data_root)
        with self.assertRaisesRegex(ValueError, 'Còn 1 file đang xử lý'): self.approve(info)

    def test_approval_accepts_warnings_releases_and_labels_honestly(self):
        info = self.ready(); out = self.approve(info)
        self.assertEqual(out['approved'], 3)
        self.assertEqual([(f['id'], f['accepted']) for f in out['accepted_files']], [(self.ids['b'], 1)])
        report = Path(out['report']).read_text(encoding='utf8')
        self.assertIn('BS A', report); self.assertIn('tr.1 PATIENT_NAME', report); self.assertNotIn('SECRET', report)
        res = batch.release_folder(self.db, [str(self.data_root)], self.root / 'out')
        self.assertEqual(len(res['exported']), 3)
        manifest = json.loads((Path(res['exported'][0]['output']).parent / 'manifest.json').read_text(encoding='utf8'))
        status = {Path(m['file']).name: m['qc_status'] for m in manifest['files']}
        self.assertEqual(status, {'a.pdf': 'WORKSPACE_APPROVED', 'b.pdf': 'ACCEPTED_WARNINGS', 'c.pdf': 'WORKSPACE_APPROVED'})
        self.assertNotIn('SECRET', json.dumps(out, ensure_ascii=False))

    def test_second_approval_with_old_digest_is_refused(self):
        info = self.ready(); self.approve(info)
        with self.assertRaisesRegex(ValueError, 'đã thay đổi'): self.approve(info)

    def test_failed_file_is_skipped_and_named(self):
        info = self.ready()
        with batch._db(self.db) as con: con.execute("UPDATE jobs SET state='FAILED' WHERE id=?", (self.ids['a'],))
        out = self.approve(batch.workspace_issues(self.db, self.data_root))
        self.assertEqual([s['id'] for s in out['skipped']], [self.ids['a']])
```

- [ ] **Step 2: Chạy test, phải lỗi**

Run: `.venv/Scripts/python.exe -X utf8 -m unittest test_workspace_approval.ApproveWorkspaceTests -v`
Expected: FAIL `AttributeError: ... 'approve_workspace'`

- [ ] **Step 3: Viết `approve_workspace`, sửa `_approved_output`, thêm route POST**

- [ ] **Step 4: Chạy test**

Run: `.venv/Scripts/python.exe -X utf8 -m unittest test_workspace_approval test_batch test_queue_qc_improvements test_app -v`
Expected: PASS (trừ 2 lỗi đã biết của `test_batch`; mọi test cũ đang kiểm `HUMAN_REVIEWED` vẫn đạt).

- [ ] **Step 5: Commit**

```bash
git add batch.py app.py test_workspace_approval.py
git commit -m "feat(batch): approve whole workspace with bound consent and honest labels"
```

---

### Task 9: Giao diện: bảng cảnh báo + hộp xác nhận bắt buộc

**Files:**
- Modify: `ui/review.html`: trong `#batchPanel`, ngay sau `#batchResult` (dòng 49), thêm khối:
  - `<section id="wsIssuesPanel" class="hide">` chứa `<h3>Cảnh báo trong workspace</h3>`, `#wsIssuesSummary`, `#wsPatterns`, `#wsIssuesList`, các nút `#wsRefresh` ("Làm mới") và `#wsApprove` (class `success`, "Duyệt workspace"), cùng `#wsApproveHint`.
  - Hộp `#wsApproveDialog` theo mẫu markup của `#updateModal` (`class="update-overlay hide" role="dialog" aria-modal="true"`), chứa `#wsApproveText`, `#wsApproveList`, `#wsReviewer`, `#wsConsent`, `#wsApproveConfirm`, `#wsApproveCancel`.
- Modify: `ui/review.js`: thêm các hàm bên dưới. `setMode('batch')` và `refreshBatch()` gọi `loadWorkspaceIssues()` khi `currentWorkspace` có giá trị và số `coordinator.active` vừa chuyển từ >0 về 0.
- Modify: `ui/review.css`: `.ws-chip` (nhãn nhỏ), `.ws-crop img{max-width:100%}`.
- Regenerate: `review.html` bằng `.venv/Scripts/python.exe ui/build_review.py`.
- Test: `test_ui_workspace_issues.js` (Create, chép khung `vm` ở 8 dòng đầu `test_ui_batch.js`).

**Interfaces:**
- Consumes: GET `/batch/workspace_issues`, GET `/batch/issue_crop`, POST `/batch/approve_workspace` (Task 7, 8); `request()`, `notify()`, `status()`, `openBatch(id)`, `navigate(pageIndex)` sẵn có.
- Produces (biến/hàm toàn cục trong `review.js`): `let wsIssues=null`, `async function loadWorkspaceIssues()`, `function renderWorkspaceIssues()`, `function openWorkspaceApproval()`, `function updateApproveButton()`, `async function confirmWorkspaceApproval()`.

Chuỗi giao diện (spec cố định):
- Tóm tắt: `'Bị chặn: '+c.BLOCKED+' · Không xuất được: '+c.NOT_EXPORTABLE+' · Cần xem trang scan: '+c.NEEDS_EYE+' · Đang xử lý: '+c.RUNNING+' · Sẵn sàng duyệt: '+c.READY_TO_APPROVE+' · Đã xuất: '+c.RELEASED`
- Mẫu lặp (`files>=3`): `kind+' · '+reason+' — '+files+' file (nhiều file cùng mẫu: có thể là lỗi nhận diện)'`
- Mỗi file: tên, folder, chip `'tr.'+page+' '+kind` cho từng cảnh báo, chip `'trang scan '+pn`, `reason` nếu không xuất được. Nút "Mở" chạy `await openBatch(id); navigate(first.page-1)`, tức mở file rồi nhảy tới trang có cảnh báo đầu tiên. Nút "Xem vùng" chèn một lần `<img loading="lazy" src="/batch/issue_crop?queue_id=..&finding_id=..">` cho mỗi cảnh báo có `kind !== 'OCR_UNREADABLE'`.
- `#wsApprove` bị khoá khi `RUNNING>0` (hint: `'Còn '+n+' file đang xử lý; chờ xử lý xong rồi duyệt.'`) hoặc khi không có file để duyệt (hint: `'Không có file nào để duyệt.'`).
- Hộp xác nhận: tiêu đề `Xác nhận duyệt toàn bộ workspace`; thân `'Sẽ duyệt '+n+' file. '+k+' file còn cảnh báo sẽ được ghi là đã chấp nhận và vẫn được xuất dù CHƯA chắc che sạch. '+m+' file không xuất được sẽ bị bỏ qua.'`; checkbox `Tôi đã xem danh sách cảnh báo ở trên và đồng ý chấp nhận toàn bộ cảnh báo còn lại.`; ô `Người duyệt`; nút `Đồng ý và duyệt` / `Hủy`.
- Thành công: `'Đã duyệt '+approved+' file ('+accepted_files.length+' file chấp nhận cảnh báo). Danh sách: '+report+'. Bấm "Xuất các PDF đã duyệt" để xuất.'`

Hành vi:
- `openWorkspaceApproval()` bỏ tích `#wsConsent` và đặt `#wsApproveConfirm.disabled=true`.
- `updateApproveButton()` mở nút khi `#wsConsent.checked` và `#wsReviewer.value.trim().length>=2`.
- `confirmWorkspaceApproval()` gửi `{reviewer, consent:true, digest:wsIssues.digest}`. Lỗi thì `notify(...,'err')`, gọi `loadWorkspaceIssues()` và bỏ tích đồng ý. Thành công thì đóng hộp, gọi `refreshBatch()` và `loadWorkspaceIssues()`.

- [ ] **Step 1: Viết test lỗi `test_ui_workspace_issues.js`**

Khẳng định, mỗi ý một khối `await`:
1. Fetch trả `{digest:'d1', counts:{BLOCKED:1,NOT_EXPORTABLE:0,NEEDS_EYE:0,RUNNING:0,READY_TO_APPROVE:2,RELEASED:0}, files:[{id:'b',source_name:'b.pdf',folder:'F',category:'BLOCKED',issues:[{id:'f1',page:1,kind:'PATIENT_NAME',reason:'visible_output_candidate'}],scan_pages:[]}], patterns:[]}`. Sau `loadWorkspaceIssues()`: `$('wsIssuesSummary').textContent` chứa `'Bị chặn: 1'` và `$('wsApprove').disabled===false`.
2. `counts.RUNNING=2`: `$('wsApprove').disabled===true` và `$('wsApproveHint').textContent` chứa `'Còn 2 file đang xử lý'`.
3. `openWorkspaceApproval()` thì `$('wsApproveConfirm').disabled===true`. Đặt `$('wsReviewer').value='BS A'` mà chưa tích thì sau `updateApproveButton()` vẫn `true`. Đặt `$('wsConsent').checked=true` thì `false`.
4. `confirmWorkspaceApproval()` gửi `POST /batch/approve_workspace` với body parse ra đúng `{reviewer:'BS A',consent:true,digest:'d1'}`.
5. Fetch trả `ok:false, {error:'Danh sách cảnh báo đã thay đổi; ...'}` thì có một lời gọi `/batch/workspace_issues` sau đó và `$('wsConsent').checked===false`.

- [ ] **Step 2: Chạy test, phải lỗi**

Run: `node test_ui_workspace_issues.js`
Expected: FAIL `ReferenceError: loadWorkspaceIssues is not defined`

- [ ] **Step 3: Viết markup, hàm JS, CSS; build lại `review.html`**

Run: `.venv/Scripts/python.exe ui/build_review.py`

- [ ] **Step 4: Chạy test**

Run: `node test_ui_workspace_issues.js && node test_ui_batch.js && node test_ui_file_issues.js && node test_ui_save.js && node test_ui_local_folder.js`
Expected: không có lỗi.
Run: `.venv/Scripts/python.exe -X utf8 -m unittest test_app -v`
Expected: PASS (test so `review.html` với `render_review()`).

- [ ] **Step 5: Commit**

```bash
git add ui/review.html ui/review.js ui/review.css review.html test_ui_workspace_issues.js
git commit -m "feat(ui): workspace warning list and mandatory-consent approval dialog"
```

---

### Task 10: Nghiệm thu trên dữ liệu thật + tài liệu

**Files:**
- Create: `benchmarks/deid_parity_check.py`
- Modify: `HUONG_DAN_SU_DUNG.md` (thêm mục "Dây chuyền workspace": 5 bước, ý nghĩa từng nhóm cảnh báo, ý nghĩa của việc đồng ý, các nhãn bàn giao, giới hạn D8 của spec).
- Test: `test_deid_chain.py`

**Interfaces:**
- Produces: `deid_parity_check.check(workspace: Path) -> list[dict]`.
  - Với mỗi cặp `Data_Root/<f>/<x>.pdf` ↔ `Data_Deidentified/<f>/<x>.pdf`, chạy `deid_rules.page_proposals(src_page, deid_rules.folder_values(src.parent))` (kèm điều kiện folder như worker).
  - Render trang xuất xám 150 dpi. Một rect còn pixel `< 250` thì ghi `dict(file, page, kind, rule)`.
  - Không in chữ của rect.
  - CLI: `python benchmarks/deid_parity_check.py <workspace>` in tổng số rect còn mực theo kind.

- [ ] **Step 1: Viết test lỗi**

```python
import importlib.util
class ParityTests(unittest.TestCase):
    def test_parity_reports_unmasked_rule_rect(self):
        spec = importlib.util.spec_from_file_location('parity', 'benchmarks/deid_parity_check.py'); parity = importlib.util.module_from_spec(spec); spec.loader.exec_module(parity)
        ws = Path(self.enterContext(tempfile.TemporaryDirectory()))
        src = save_source(ws / 'Data_Root' / '9900000001_NGUYEN_VAN_A' / 'a.pdf', [(40, 200, 'Ma NB: 9900000001')])
        out = ws / 'Data_Deidentified' / src.parent.name / 'a.pdf'; out.parent.mkdir(parents=True); out.write_bytes(src.read_bytes())
        self.assertEqual([(r['kind'], r['page']) for r in parity.check(ws)], [('PATIENT_ID', 1)])
```

- [ ] **Step 2: Chạy test, phải lỗi**, rồi **Step 3: viết `check` và CLI**, rồi **Step 4: chạy test, phải đạt**

Run: `.venv/Scripts/python.exe -X utf8 -m unittest test_deid_chain.ParityTests -v`

- [ ] **Step 5: Nghiệm thu thật (cần người dùng có mặt)**
  1. Tắt app, đổi tên `HMU_JOBS` thành `HMU_JOBS_backup_2026-11-30` (POLICY mới không đọc được job cũ).
  2. Mở app, tạo workspace `KiemThu_Chuoi_dot10`, chép `QuangVu_dot10\Data_Root\*` (43 file) vào `Data_Root` mới.
  3. Chạy chuỗi trên UI: Quét root → Thêm vào hàng đợi → Chạy. Ghi lại thời gian từng file và tổng thời gian.
  4. Mở "Cảnh báo trong workspace": ghi số lượng từng nhóm. Đạt khi `BLOCKED ≤ 18`. Đo thời gian tải danh sách (đạt khi < 15 s).
  5. Duyệt workspace (có đồng ý) → Xuất vào `Data_Deidentified`.
  6. `.venv/Scripts/python.exe -X utf8 benchmarks/deid_parity_check.py C:\Users\Admin\Desktop\KiemThu_Chuoi_dot10`. Đạt khi 0 rect còn mực; rect nào còn mực thì ghi lý do.
  7. Đặt `HMU_WS_DIR` bằng workspace mới, chạy `6_scan_restored.py` (OCR tên/SĐT/BHYT) và `13_contact_sheet.py` của skill /deid. Xem bằng mắt khối chữ ký, phiếu nội soi/siêu âm, phiếu xét nghiệm, đầu trang, trang scan.
  8. Ghi kết quả vào `docs/superpowers/plans/2026-11-30-workspace-deid-chain-acceptance.md`, đối chiếu với báo cáo dot10.

- [ ] **Step 6: Chạy toàn bộ test**

Run: `.venv/Scripts/python.exe -X utf8 -m unittest test_hmu_recognizers test_engine_safety test_round2 test_ocr_safety test_output_qc test_batch test_batch_worker test_name_gender_column test_queue_qc_improvements test_workflow test_app test_deid_chain test_workspace_approval`
Expected: chỉ 2 lỗi đã biết của `test_batch`.

- [ ] **Step 7: Commit**

```bash
git add benchmarks/deid_parity_check.py HUONG_DAN_SU_DUNG.md test_deid_chain.py docs/superpowers/plans/2026-11-30-workspace-deid-chain-acceptance.md
git commit -m "test(deid): parity check against /deid rules and acceptance on dot10 copy"
```

- [ ] **Step 8 (ngoài repo, cần người dùng cho phép):** cập nhật `~/.claude/skills/deid/SKILL.md`. Script 8–12 trở thành bước **kiểm tra** (`benchmarks/deid_parity_check.py`) chứ không còn là bước che. Thêm hướng dẫn dùng nút "Duyệt workspace" thay cho `1_approve_pass.py` / `5_accept_warnings_release.py`.
