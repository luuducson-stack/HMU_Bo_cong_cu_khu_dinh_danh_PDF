"""Markdown audit and review reports written next to a job."""

import hashlib
import json
import re
from pathlib import Path

import fitz

from hmu import VERSION
from hmu.detect.recognizers import Finding
from hmu.pdf.redact import apply_review_to_page


def generate_audit_markdown(
    job_dir: Path, data: dict, *, applied_pages=None, watermark_proofs=None, analyses=None
) -> Path:
    """Generate Coordinate-Linked Markdown Audit Summary (AUDIT_SUMMARY.md) for fast double-check.

    `watermark_proofs` maps a page number to the watermark proof `prepare` made of that page of working_private.pdf; a
    page with no entry, or whose proof no longer fits it, is proved again (see redact.apply_review_to_page).
    `analyses` maps a page number to the parsed analysis file `ensure_job` read; a page without one is read from disk.
    """
    job_dir = Path(job_dir)
    if (
        applied_pages is not None
        and applied_pages.get("snapshot") != hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    ):
        raise ValueError("Audit snapshot changed")
    lines = [
        f"Internal PII audit; job_id={data.get('job_id', 'legacy')}; revision={data.get('revision', 0)}; draft={data.get('export_draft', 'not_exported')}; source_fingerprint={data.get('working_sha256', '')}",
        f"# Báo Cáo Khử Định Danh Bệnh Án (`{data.get('study_id', 'HMU_CASE')}`)",
        "",
        f"- **Phiên bản công cụ:** `{data.get('version', VERSION)}`",
        f"- **Tổng số trang:** `{len(data.get('pages', []))}`",
        f"- **Số trang dùng Offline OCR (trang scan/vector):** `{data.get('ocr_pages_count', 0)}`",
        f"- **Số stream watermark đã bóc tách:** `{len(data.get('watermarks_removed', []))}`",
        f"- **Chính sách:** Xóa Tên BN/Người nhà, SĐT, Địa chỉ, Ngày/Năm sinh, Tên & Chữ ký nhân viên, Mã NB, mã hồ sơ/bệnh phẩm, BHYT, logo/tên bệnh viện, mã vạch/QR; Giữ Tuổi, Giới tính, kết quả và ảnh chuyên môn.",
        "",
        "## 1. Thống kê các vùng đã tự động đánh dấu xóa (`selected = True`)",
        "",
        "| Trang | Loại thông tin (`kind`) | Nội dung phát hiện | Tọa độ `[x0, y0, x1, y1]` |",
        "| :---: | :--- | :--- | :--- |",
    ]
    for p in data.get("pages", []):
        pn = p["page"]
        for q in p.get("proposals", []):
            if q.get("selected"):
                safe_txt = str(q.get("text", "")).replace("\n", " ").replace("|", "/")
                coords = ", ".join(str(r) for r in q.get("rects", [])[:2])
                lines.append(f"| {pn} | `{q['kind']}` | {safe_txt[:80]} | `{coords}` |")
    lines.extend(
        [
            "",
            "## 2. Nội dung văn bản Markdown sau khi khử định danh (Theo từng trang)",
            "",
        ]
    )
    audit_doc = None
    try:
        for p in data.get("pages", []):
            pn = p["page"]
            lines.append(f"### Trang {pn}")
            analysis_path = job_dir / 'analysis_private' / f'{pn}.json'
            analysis = (analyses or {}).pop(pn, None)
            if analysis is None and analysis_path.exists():
                analysis = json.loads(analysis_path.read_text(encoding='utf8'))
            redacted_md = 'Analysis unavailable: source recheck required'
            if analysis:
                try:
                    if applied_pages is not None:
                        pixel_rects = applied_pages[pn]
                    else:
                        if audit_doc is None:
                            audit_doc = fitz.open(job_dir / 'working_private.pdf')
                        audit_page = audit_doc[pn - 1]
                        pixel_rects, _, _ = apply_review_to_page(
                            audit_page, p, pn, watermark_proof=(watermark_proofs or {}).get(pn)
                        )
                        pixel_rects = [list(fitz.Rect(r) * audit_page.rotation_matrix) for r in pixel_rects]
                    redacted_md = build_review_markdown(
                        analysis['text'], analysis['chars'], p, pixel_rects, analysis.get('native_length')
                    ).strip()
                except ValueError as error:
                    redacted_md = 'Preview blocked pending review: ' + str(error)

            if redacted_md:
                lines.append("```markdown")
                lines.append(redacted_md[:4000])
                lines.append("```")
            else:
                lines.append("*(Trang hình ảnh/biểu đồ không có lớp văn bản)*")
            lines.append("")
    finally:
        if audit_doc is not None:
            audit_doc.close()

    audit_path = job_dir / "AUDIT_SUMMARY.md"
    audit_path.write_text("\n".join(lines), encoding="utf-8")
    (job_dir / 'audit_revision.txt').write_text(str(data['revision']), encoding='utf8')
    return audit_path


def _build_redacted_markdown(text: str, findings: list) -> str:
    if not text:
        return ""
    spans = sorted(
        [(f.start, f.end, f.entity_type) for f in findings if 0 <= f.start < f.end <= len(text)],
        key=lambda x: (x[0], -(x[1] - x[0])),
    )
    merged = []
    for s, e, k in spans:
        if not merged or s >= merged[-1][1]:
            merged.append([s, e, k])
        else:
            merged[-1][1] = max(merged[-1][1], e)
    out = []
    last = 0
    for s, e, k in merged:
        out.append(text[last:s])
        out.append(f"[ĐÃ XÓA:{k}]")
        last = e
    out.append(text[last:])
    return "".join(out)


def build_review_markdown(text, chars, review, pixel_rects=None, native_length=None):
    fs = []

    # Plain (x0, y0, x1, y1) floats, read once: a fitz.Rect per box and per pair cost more than the test itself.
    def boxes(rects):
        floats = [tuple(map(float, r)) for r in rects]
        return [
            (x0, y0, x1, y1)
            for x0, y0, x1, y1 in floats
            if not (x0 >= x1 or y0 >= y1)  # empty
            and not (x0 == y0 == fitz.FZ_MIN_INF_RECT and x1 == y1 == fitz.FZ_MAX_INF_RECT)  # infinite
        ]

    glyphs = [(offset, ch, rs[0]) for offset, _, bbox, ch in chars if (rs := boxes([bbox]))]

    def overlaps(a, rects):
        return any(a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3] for b in rects)

    rects = list(review.get('manual_rects', [])) if pixel_rects is None else list(pixel_rects)
    for q in review['proposals']:
        if not q['selected']:
            continue
        if q['kind'] == 'WATERMARK_TEXT':
            fs.extend(Finding(q['kind'], a, b, 1, text[a:b], 'review') for a, b in q.get('text_spans', []))
        elif pixel_rects is None and q['kind'] not in {
            'IMAGE_REVIEW',
            'SIGNATURE_IMAGE',
            'WIDGET_REVIEW',
            'ANNOTATION_REVIEW',
        }:
            rects.extend(q['rects'])
        elif q['kind'] in {'IMAGE_REVIEW', 'SIGNATURE_IMAGE'} and native_length is not None:
            image_boxes = boxes(q['rects'])
            for offset, ch, bbox in glyphs:
                if offset >= native_length and not ch.isspace() and overlaps(bbox, image_boxes):
                    fs.append(Finding(q['kind'], offset, offset + 1, 1, ch, 'review'))
    rects = boxes(rects)
    for offset, ch, bbox in glyphs:
        if not ch.isspace() and overlaps(bbox, rects):
            fs.append(Finding('REGION', offset, offset + 1, 1, ch, 'review'))
    # Keep recognized entity labels for text findings still selected.
    for q in review['proposals']:
        if q['selected'] and q['kind'] not in {
            'WATERMARK_TEXT',
            'IMAGE_REVIEW',
            'SIGNATURE_IMAGE',
            'ANNOTATION_REVIEW',
            'WIDGET_REVIEW',
            'PATIENT_AGE',
        }:
            entity_boxes = boxes(q['rects'])
            for m in re.finditer(re.escape(q.get('text', '')), text):
                if m.start() < m.end() and any(
                    overlaps(bbox, entity_boxes) for offset, _, bbox in glyphs if m.start() <= offset < m.end()
                ):
                    fs.append(Finding(q['kind'], m.start(), m.end(), 1, m.group(), 'review'))
    return _build_redacted_markdown(text, fs)
