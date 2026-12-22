"""Prepare a job (or a case of PDFs) from a source PDF: OCR, detection, proposals and review.json."""

import hashlib
import json
import re
import secrets
import shutil
from pathlib import Path

import fitz

from hmu import POLICY, VERSION
from hmu.detect import page_rules
from hmu.detect.graphics import barcode_rects, boxed_age_proposals, boxed_dob_and_bhyt_proposals, vector_qr_rects
from hmu.detect.names import (
    complete_address_rects,
    extend_wrapped_name_tails,
    insurance_value_rects,
    labelled_footer_name_rects,
    name_geometry_valid,
    name_in_single_table_cell,
    pad_name_rects,
    patient_name_value_rect,
    select_confirmed_name_repeats,
    staff_name_rects,
    trim_titled_name_to_column,
    validated_name_rule,
)
from hmu.detect.proposals import _precompile_additional_seeds, additional_findings, merge_and_subsume_proposals
from hmu.detect.recognizers import (
    _check_name_geometry,
    _FIELD_BOUNDARY,
    _strip_accents,
    _valid,
    analyze_hmu_document,
    build_case_xml_index,
    extract_case_seeds,
    PERSON_NAME,
    protected_hits,
    WATERMARK_RE,
)
from hmu.detect.signatures import (
    build_image_and_signature_proposals,
    clip_text_masks_to_grid,
    expand_rects_with_pixel_ink,
    footer_signature_fields,
    signature_column_proposals,
    signature_heading_confirms,
)
from hmu.jobs.audit import _build_redacted_markdown, generate_audit_markdown
from hmu.jobs.store import ensure_job, save_json, sha
from hmu.ocr import ocr_pdf_pages, ocr_pdf_regions, ocr_settings_fingerprint
from hmu.pdf.files import by_extension, windows_order
from hmu.pdf.render import _render_scan_pages, PreviewWriter
from hmu.pdf.text import char_map, combine_page_maps, page_dict, page_image_info, span_rects
from hmu.pdf.watermark import _watermark_proof, _watermark_xrefs, remove_isolated_watermarks, rotated_watermark_rects


def recover_job(job, source, new_job):
    """Recover old destructive jobs only from the byte-identical original, preserving the old job."""
    original = json.loads((Path(job) / 'review.json').read_text(encoding='utf8'))
    if sha(source) != original['source_sha256']:
        raise ValueError('Source hash does not match the original; recovery refused')
    return prepare(source, new_job, study_id=original['study_id'])


def prepare(
    source,
    job,
    study_id='HMU_CASE_0001',
    external_seeds=None,
    progress_cb=None,
    *,
    case_xml_index=None,
    source_name=None,
    ocr_workers=None,
    render_workers=None,
    deid_values: dict[str, list[str]] | None = None,
):
    source = Path(source)
    job = Path(job)
    if job.exists() and any(job.iterdir()):
        raise ValueError('Use a new empty job directory')
    job.mkdir(parents=True, exist_ok=True)
    (job / 'pages').mkdir()
    auto_seeds = _case_seeds(source, external_seeds, progress_cb, case_xml_index, source_name)
    work, wm = _write_working_pdf(source, job)

    with fitz.open(work) as doc, PreviewWriter() as previews:
        total_pages = len(doc)
        raw_texts, textless_pnos, ocr_maps = _ocr_textless_pages(
            doc, work, job, source, progress_cb, ocr_workers, render_workers
        )

        page_maps, native_lengths, findings, retry_rects, retry_pages, bounded_name_fields, seeds, precompiled_add = (
            _analyze_document(doc, raw_texts, ocr_maps, auto_seeds, work, ocr_workers)
        )
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', study_id):
            raise ValueError('Invalid research ID')
        data = {
            'version': VERSION,
            'schema_version': 2,
            'job_id': secrets.token_hex(16),
            'revision': 0,
            'study_id': study_id,
            'source_file': source.name,
            'source_sha256': sha(source),
            'working_sha256': sha(work),
            'watermarks_removed': wm,
            'ocr_pages_count': len(set(textless_pnos) | retry_pages),
            'pages': [],
            'policy': POLICY,
            'dpi': 200,
            'status': 'NEEDS_VISUAL_REVIEW',
            'case_seeds': {'PATIENT_NAME': sorted((external_seeds or {}).get('PATIENT_NAME', []))},
        }
        watermark_proofs = {}  # page number -> _watermark_proof of that page of the working PDF, for the audit
        for pn, (p, (text, chars), fs) in enumerate(zip(doc, page_maps, findings), 1):
            proposals = []
            clinical = protected_hits(text)
            all_fs = fs + additional_findings(text, seeds, _precompiled=precompiled_add)
            from hmu.detect.recognizers import _ocr_word_regex

            for f in all_fs:
                trim_titled_name_to_column(f, text, chars)
            for f in all_fs:
                parts = f.text.split()
                if f.entity_type == 'HEALTHCARE_STAFF_NAME' and len(parts) >= 3:
                    for full in seeds.get('HEALTHCARE_STAFF_NAME', []):
                        tokens = full.split()
                        if len(tokens) == len(parts) and all(
                            re.fullmatch(_ocr_word_regex(_strip_accents(w.lower())), _strip_accents(v.lower()), re.I)
                            for w, v in zip(tokens, parts)
                        ):
                            f.rule += ':confirmed_case_full'
                            break
                if f.entity_type == 'HEALTHCARE_STAFF_NAME' and f.rule.startswith('v20_title_name') and len(parts) == 2:
                    for full in seeds.get('HEALTHCARE_STAFF_NAME', []):
                        tokens = full.split()
                        if len(tokens) >= 3 and all(
                            re.fullmatch(_ocr_word_regex(_strip_accents(w.lower())), _strip_accents(v.lower()), re.I)
                            for w, v in ((tokens[0], parts[0]), (tokens[-1], parts[-1]))
                        ):
                            f.rule += ':confirmed_case_short'
                            break
                    if ':confirmed_case_short' not in f.rule and not name_geometry_valid(f, chars):
                        prior = f.rule
                        f.rule += ':confirmed_grid_short'
                        if not signature_heading_confirms(f, text, chars) or not name_in_single_table_cell(
                            p, span_rects(chars, f.start, f.end)
                        ):
                            f.rule = prior
            # The caller's patient seed (case folder name) is ground truth: a full name of >=3 words matching it needs no label context.
            for f in all_fs:
                if (
                    f.entity_type == 'PATIENT_NAME'
                    and f.review_status == 'CONTEXT_REQUIRED'
                    and ':CONTEXT_REQUIRED_REVIEW' in f.rule
                ):
                    parts = f.text.split()
                    if any(
                        len(tokens) == len(parts)
                        and all(
                            re.fullmatch(_ocr_word_regex(_strip_accents(w.lower())), _strip_accents(v.lower()), re.I)
                            for w, v in zip(tokens, parts)
                        )
                        for tokens in (n.split() for n in (external_seeds or {}).get('PATIENT_NAME', []))
                        if len(tokens) >= 3
                    ):
                        f.review_status = 'PENDING_REVIEW'
                        f.score = 0.97
                        f.rule += ':confirmed_folder_name'
            _check_name_geometry(all_fs, lambda f: name_geometry_valid(f, chars))
            for f in all_fs:
                if f.review_status == 'CONTEXT_REQUIRED' and signature_heading_confirms(f, text, chars):
                    f.review_status = 'PENDING_REVIEW'
                    f.score = 0.99
                    f.rule += ':signature_heading_geometry'
                elif validated_name_rule(f):
                    f.review_status = 'PENDING_REVIEW'
                    f.rule += ':validated_dot16'
            boxed_props, age_x0 = boxed_dob_and_bhyt_proposals(p, chars, text, start_idx=0)
            age_barriers = [r for q in boxed_age_proposals(p, chars, text) for r in q['rects']]
            seen = set()
            selected_findings_for_md = []
            for f in sorted(all_fs, key=lambda f: (f.review_status != 'CONTEXT_REQUIRED', f.score), reverse=True):
                if f.entity_type in {
                    'PATIENT_ID',
                    'MEDICAL_RECORD_ID',
                    'SOURCE_LINK_ID',
                    'WATERMARK_TEXT',
                    'PATIENT_AGE',
                }:
                    continue
                if (f.start, f.end) in seen:
                    continue
                seen.add((f.start, f.end))
                rects = (
                    staff_name_rects(text, chars, f)
                    if f.entity_type == 'HEALTHCARE_STAFF_NAME'
                    else span_rects(chars, f.start, f.end)
                )
                if f.rule == 'insurance_missing_prefix_ocr':
                    rects = insurance_value_rects(text, chars, f, p.rect)
                if f.entity_type == 'ADDRESS_VN':
                    rects = complete_address_rects(rects, chars)
                if not rects:
                    continue
                # Ensure DOB/YOB rects on cover sheet never cross into Age column
                if f.entity_type in {'DATE_OF_BIRTH', 'YEAR_OF_BIRTH'}:
                    clipped = []
                    for r in rects:
                        if r[1] < 250 and r[0] < age_x0 - 5.0:
                            r = [r[0], r[1], min(r[2], round(age_x0 - 6.0, 3)), r[3]]
                        if r[2] > r[0] + 1.0:
                            clipped.append(r)
                    rects = clipped
                    if not rects:
                        continue
                overlap = any(max(f.start, a) < min(f.end, b) for kind, a, b, _ in clinical if kind == 'ICD10')
                is_sel = ('CONFLICT' not in f.rule) and f.review_status != 'CONTEXT_REQUIRED' and not overlap
                if is_sel:
                    selected_findings_for_md.append(f)
                proposals.append(
                    {
                        'id': f'p{pn}-t{len(proposals)}',
                        'kind': f.entity_type,
                        'text': f.text,
                        'rule': f.rule,
                        'review_status': f.review_status,
                        'score': f.score,
                        'rects': rects,
                        'selected': is_sel,
                        'clinical_overlap': overlap,
                    }
                )
                if pn in retry_pages and f.entity_type == 'PATIENT_NAME':
                    proposals[-1]['provenance'] = 'patient_name_roi_retry'
                if f.review_status == 'CONTEXT_REQUIRED':
                    proposals[-1]['provenance'] = (
                        'Vùng tên nối qua các ô/cột; cần duyệt'
                        if 'GEOMETRY_REQUIRED_REVIEW' in f.rule
                        else 'Tên chưa đủ ngữ cảnh xác nhận; cần duyệt'
                    )
                    if f.rule.startswith('insurance_missing_prefix_ocr'):
                        proposals[-1]['provenance'] = 'Mã thẻ chưa khớp vị trí nhãn; cần kiểm tra vùng giá trị'
            if pn in bounded_name_fields:
                # OCR can drop a surname; explicit neighbouring labels bound the entire value.
                proposals.append(
                    dict(
                        id=f'p{pn}-patient-field',
                        kind='PATIENT_NAME',
                        text='',
                        rule='explicit_bounded_patient_field',
                        provenance='Toàn ô họ tên (in hoa), giới hạn bởi nhãn trường kế bên',
                        rects=[bounded_name_fields[pn]],
                        selected=True,
                        clinical_overlap=False,
                        score=0.99,
                    )
                )
            elif pn in retry_rects and not any(q['kind'] == 'PATIENT_NAME' for q in proposals):
                proposals.append(
                    dict(
                        id=f'p{pn}-patient-unresolved',
                        kind='PATIENT_NAME_REVIEW',
                        text='OCR cục bộ chưa nhận diện chắc tên bệnh nhân; cần khoanh/kiểm tra',
                        provenance='patient_name_roi_retry_unresolved',
                        rects=[retry_rects[pn]],
                        selected=False,
                        clinical_overlap=False,
                    )
                )
            for proposal in signature_column_proposals(text, page_maps[pn - 1][1], p.rect, page=p, mask_cells=True):
                proposal['id'] = f'p{pn}-column{len(proposals)}'
                proposals.append(proposal)
            # Add boxed DOB / BHYT proposals
            for bp in boxed_props:
                bp['id'] = f'p{pn}-box{len(proposals)}'
                proposals.append(bp)
            # Watermark bounds are display-only, never a white pixel mask.
            page_watermarks = rotated_watermark_rects(p, page_dict(p)) if raw_texts[pn - 1] else []
            # The one proof of this page: apply_review_to_page in the audit takes it from watermark_proofs. It empties
            # and restores streams, so the cached reads of p after it stay valid only because every stream is restored.
            wm_proof = _watermark_proof(p) if page_watermarks else {}
            if page_watermarks:
                watermark_proofs[pn] = wm_proof
            for wm_txt, wm_rect in page_watermarks:
                proposals.append(
                    {
                        'id': f'p{pn}-wm{len(proposals)}',
                        'kind': 'WATERMARK_TEXT',
                        'text': wm_txt,
                        'rule': 'reviewed_watermark_object',
                        'method': 'isolated_watermark_stream',
                        'stream_xrefs': _watermark_xrefs(wm_proof, wm_rect),
                        'text_spans': [[m.start(), m.end()] for m in re.finditer(re.escape(wm_txt), text)],
                        'rects': [wm_rect],
                        'selected': True,
                        'clinical_overlap': False,
                    }
                )
            # Vector barcodes carry record/specimen IDs, so they are erased by default
            drawings = p.get_cdrawings()
            for r in barcode_rects(p, drawings):
                proposals.append(
                    {
                        'id': f'p{pn}-b{len(proposals)}',
                        'kind': 'BARCODE_CANDIDATE',
                        'text': 'Mã vạch - tự động xóa (tiêu chí /deid)',
                        'rects': [r],
                        'selected': True,
                        'clinical_overlap': False,
                    }
                )
            for r in vector_qr_rects(p, drawings):
                proposals.append(
                    {
                        'id': f'p{pn}-q{len(proposals)}',
                        'kind': 'QR_VECTOR_CANDIDATE',
                        'text': 'QR dạng vector - tự động xóa',
                        'rects': [r],
                        'selected': True,
                        'clinical_overlap': False,
                    }
                )
            # Classify images & auto-select doctor signatures
            img_props = build_image_and_signature_proposals(p, chars, text, proposals, pn)
            proposals.extend(img_props)
            footer_images = [
                r
                for q in img_props
                if q['kind'] == 'IMAGE_REVIEW'
                for r in q['rects']
                if q.get('provenance') == 'clinical_heading_band' or (r[2] - r[0] > 290 and r[3] - r[1] > 175)
            ]
            proposals.extend(
                footer_signature_fields(
                    text,
                    chars,
                    p.rect,
                    pn,
                    image_rects=footer_images,
                    native_images=[list(fitz.Rect(i['bbox']) * p.rotation_matrix) for i in page_image_info(p)],
                )
            )
            for a in list(p.annots() or []):
                proposals.append(
                    {
                        'id': f'p{pn}-a{len(proposals)}',
                        'kind': 'ANNOTATION_REVIEW',
                        'text': 'Ghi chú/dấu ký: chọn nếu chứa định danh; giữ nếu có nội dung chuyên môn',
                        'rects': [list((a.rect * p.rotation_matrix) & p.rect)],
                        'selected': False,
                        'clinical_overlap': False,
                    }
                )
            for w in list(p.widgets() or []):
                if (w.rect & p.rect).is_empty:
                    continue
                is_sig_widget = (w.field_type_string == 'Signature') or ('chu_ky' in (w.field_name or '').lower())
                proposals.append(
                    {
                        'id': f'p{pn}-w{len(proposals)}',
                        'kind': 'WIDGET_REVIEW',
                        'text': 'Trường chữ ký số/biểu mẫu',
                        'rects': [list((w.rect * p.rotation_matrix) & p.rect)],
                        'selected': is_sig_widget,
                        'clinical_overlap': False,
                    }
                )
            proposals = extend_wrapped_name_tails(proposals, text, chars)
            ink_display_list = p.get_displaylist(annots=True)
            # Apply ink-bounding-box expansion for text fields to never drop trailing words (like 'Lộc' or 'Cường')
            # Protect Age column on cover sheets if pn <= 3
            protect_max_x1 = min(age_x0 - 5.0, 465.0) if pn <= 3 else (p.rect.width - 25.0)
            field_barriers = [
                r
                for m in _FIELD_BOUNDARY.finditer(text)
                for r in span_rects(chars, m.start(), min(len(text), m.end() + 18))
            ]
            field_barriers.extend(r for m in re.finditer(r'\S+', text) for r in span_rects(chars, m.start(), m.end()))
            field_barriers.extend(age_barriers)
            image_barriers = [
                r
                for q in proposals
                if q['kind'] in {'IMAGE_REVIEW', 'SIGNATURE_IMAGE'} and not q['selected']
                for r in q['rects']
            ]
            for q in proposals:
                if q['selected'] and q['kind'] in {
                    'PATIENT_NAME',
                    'HEALTHCARE_STAFF_NAME',
                    'ADDRESS_VN',
                    'RELATIVE_NAME',
                    'PERSON_NAME_UNCLASSIFIED',
                    'PERSON_NAME',
                }:
                    if (
                        q['kind'] == 'PATIENT_NAME'
                        and pn in bounded_name_fields
                        and all(fitz.Rect(bounded_name_fields[pn]).contains(fitz.Rect(r)) for r in q['rects'])
                    ):
                        q['rects'] = [list(bounded_name_fields[pn])]
                        continue
                    if q['kind'] in {'HEALTHCARE_STAFF_NAME', 'PERSON_NAME', 'RELATIVE_NAME'}:
                        q['rects'] = labelled_footer_name_rects(text, chars, q['rects'], p.rect)
                    if q['kind'] != 'ADDRESS_VN' and q.get('rule') != 'explicit_bounded_patient_field':
                        q['rects'] = pad_name_rects(
                            q['rects'],
                            field_barriers,
                            footer_images
                            if q.get('rule') == 'explicit_footer_role_instruction_name'
                            else image_barriers,
                        )
                    q['rects'] = expand_rects_with_pixel_ink(
                        p,
                        q['rects'],
                        max_expand_pt=50.0,
                        max_x1=protect_max_x1,
                        barriers=field_barriers,
                        _display_list=ink_display_list,
                    )
            grid_pix = ink_display_list.get_pixmap(
                matrix=fitz.Matrix(150 / 72, 150 / 72), colorspace=fitz.csGRAY, alpha=False
            )
            for q in proposals:
                if q['kind'] in {'PATIENT_NAME', 'HEALTHCARE_STAFF_NAME', 'PERSON_NAME', 'PERSON_NAME_UNCLASSIFIED'}:
                    q['rects'] = clip_text_masks_to_grid(p, q['rects'], _pix=grid_pix)

            folder_names = (external_seeds or {}).get('PATIENT_NAME')
            deid_found = page_rules.page_proposals(p, deid_values, folder_names)
            if pn in ocr_maps or pn in retry_pages:
                # Only what OCR added: the native text layer was just covered above.
                ocr_from = native_lengths[pn - 1] + 1 if raw_texts[pn - 1].strip() else 0
                deid_found += page_rules.ocr_proposals(
                    p, [c for c in page_maps[pn - 1][1] if c[0] >= ocr_from], deid_values, folder_names
                )
            for q in deid_found:
                q['id'] = f'p{pn}-deid{len(proposals)}'
                proposals.append(q)
            # A picture the engine keeps as clinical stays a human's call, even when it is as small as a code image.
            clinical_pictures = [q['rects'][0] for q in img_props if q.get('provenance') == 'clinical_heading_band']
            for q in proposals:
                if q.get('rule') in {'deid_code_image', 'deid_qr_image'} and any(
                    max(abs(a - b) for a, b in zip(q['rects'][0], r)) <= 0.5 for r in clinical_pictures
                ):
                    q['selected'] = False
            # The engine's yellow keep-or-mask box over a QR the rule masks is a duplicate (clinical-band pictures stay).
            qr_boxes = [q['rects'][0] for q in proposals if q.get('rule') == 'deid_qr_image' and q['selected']]
            proposals = [
                q
                for q in proposals
                if not (
                    q['kind'] == 'IMAGE_REVIEW'
                    and q.get('provenance') != 'clinical_heading_band'
                    and any(max(abs(a - b) for a, b in zip(q['rects'][0], r)) <= 0.5 for r in qr_boxes)
                )
            ]
            # A region selected over a clinical code aborts export. The engine's own logo and barcode boxes are
            # checked too: its logo box is often the very image a deid rule also boxed.
            protected_rects = [r for kind, a, b, _ in clinical if kind == 'ICD10' for r in span_rects(chars, a, b)]
            for q in proposals:
                if (
                    q['kind'] in {'HOSPITAL_LOGO', 'BARCODE_CANDIDATE'} or q.get('rule', '').startswith('deid_')
                ) and any(fitz.Rect(r).intersects(pr) for r in q['rects'] for pr in protected_rects):
                    q['selected'] = False
                    q['clinical_overlap'] = True

            blocked_cells = [
                fitz.Rect(r)
                for q in proposals
                if q.get('rule') in {'identity_cell_clinical_review', 'identity_cell_label_review'}
                for r in q['rects']
            ]
            for q in proposals:
                if q['selected'] and any(fitz.Rect(r).intersects(cell) for r in q['rects'] for cell in blocked_cells):
                    q['selected'] = False
                    q['clinical_overlap'] = True

            # Subsume smaller overlapping proposals (e.g. inner names) into larger outer proposals
            proposals = merge_and_subsume_proposals(proposals)

            # Scans and photos (dot18): mask the whole page when OCR cannot vouch for it, else mask every candidate.
            page_scan_mode = None
            if page_rules.is_scan_page(p, native_lengths[pn - 1]):
                page_scan_mode = page_rules.scan_mode(p, text)
                if page_scan_mode == 'FULL_MASK':
                    # Clinical text there cannot be told from identity text, so nothing on the page is protected.
                    proposals = [dict(page_rules.full_page_proposal(p), id=f'p{pn}-scanpage')]
                    protected_rects = []
                else:
                    for q in page_rules.scan_color_ink_proposals(p):
                        q['id'] = f'p{pn}-scanink{len(proposals)}'
                        proposals.append(q)
                    for q in proposals:
                        if q['kind'] in page_rules.SCAN_AUTO_KINDS and not q['selected'] and not q['clinical_overlap']:
                            q['selected'] = True
                            q['rule'] = q.get('rule', '') + ':scan_auto_selected'
                        if q['selected'] and any(
                            fitz.Rect(r).intersects(pr) for r in q['rects'] for pr in protected_rects
                        ):
                            q['selected'] = False
                            q['clinical_overlap'] = True

            # Clamp all proposal rects strictly inside p.rect (avoid float round-up past page edge)
            for q in proposals:
                clamped_rects = []
                for r in q.get('rects', []):
                    cr = fitz.Rect(r) & p.rect
                    if not cr.is_empty and not cr.is_infinite:
                        x0 = max(round(p.rect.x0 + 0.01, 3), round(cr.x0, 3))
                        y0 = max(round(p.rect.y0 + 0.01, 3), round(cr.y0, 3))
                        x1 = min(round(p.rect.x1 - 0.01, 3), round(cr.x1, 3))
                        y1 = min(round(p.rect.y1 - 0.01, 3), round(cr.y1, 3))
                        if x1 > x0 and y1 > y0:
                            clamped_rects.append([x0, y0, x1, y1])
                q['rects'] = clamped_rects
            proposals = [q for q in proposals if q['rects']]
            if progress_cb and (pn == 1 or pn % 10 == 0 or pn == total_pages):
                progress_cb(f'Đang nhận diện PII & dựng ảnh xem trước trang {pn}/{total_pages} ({source.name})...')
            page_png = job / 'pages' / f'{pn}.png'
            if not page_png.exists():
                previews.save(p.get_pixmap(dpi=110, alpha=False), page_png)
            raw_page_text = raw_texts[pn - 1]
            analysis = {
                'text': text,
                'chars': chars,
                'source_fingerprint': data['working_sha256'],
                'ocr_settings_fingerprint': ocr_settings_fingerprint() if pn in ocr_maps or pn in retry_pages else None,
                'native_length': native_lengths[pn - 1],
                'protected_rects': protected_rects,
            }
            (job / 'analysis_private').mkdir(exist_ok=True)
            save_json(job / 'analysis_private' / f'{pn}.json', analysis)
            data['pages'].append(
                {
                    'page': pn,
                    'width': p.rect.width,
                    'height': p.rect.height,
                    'text_sha256': hashlib.sha256(raw_page_text.encode()).hexdigest(),
                    'ocr_used': pn in ocr_maps or pn in retry_pages,
                    'reviewed': False,
                    'scan_mode': page_scan_mode,
                    'proposals': proposals,
                    'manual_rects': [],
                    'protected_rects': analysis['protected_rects'],
                    'note': '',
                    'redacted_markdown': _build_redacted_markdown(text, selected_findings_for_md),
                }
            )
    _finish(job, data, watermark_proofs)
    return data


def _case_seeds(source, external_seeds, progress_cb, case_xml_index, source_name):
    """Seeds from the case XML, with the caller's external seeds merged in (order kept, no duplicates)."""
    if progress_cb:
        progress_cb(f'Đang trích xuất hạt giống XML & kiểm tra file {source.name}...')
    auto_seeds = extract_case_seeds(source, xml_index=case_xml_index, source_name=source_name)
    if external_seeds:
        for k, v in external_seeds.items():
            auto_seeds.setdefault(k, [])
            for item in v:
                if item not in auto_seeds[k]:
                    auto_seeds[k].append(item)
    return auto_seeds


def _write_working_pdf(source, job):
    """Refuse encrypted/empty PDFs, remove isolated watermarks, save job/working_private.pdf: (path, watermarks)."""
    with fitz.open(source) as doc:
        if doc.is_encrypted:
            raise ValueError('Encrypted PDF must be unlocked in the approved environment')
        if not len(doc):
            raise ValueError('Empty PDF')
        wm = remove_isolated_watermarks(doc)
        work = job / 'working_private.pdf'
        # garbage=3/4 deduplicate objects/streams. Watermark file, 6 pages / 30 pages: garbage=3 0.8 s / 23 s,
        # garbage=4 ~17-29 s for 6 pages, ~127 s for 30, garbage=1 0.1 s / 1.3 s.
        # objstms keeps already-packed sources from growing
        doc.save(work, garbage=1, deflate=True, use_objstms=1)
    return work, wm


def _ocr_textless_pages(doc, work, job, source, progress_cb, ocr_workers, render_workers):
    """Native text of every page; pages without text or with images are rendered and OCRed.

    Returns (raw_texts, textless_pnos, ocr_maps): ocr_maps maps a 1-based page number to its OCR char map.
    """
    raw_texts = [p.get_text('text', sort=False) for p in doc]
    textless_pnos = [idx + 1 for idx, t in enumerate(raw_texts) if not t.strip() or bool(doc[idx].get_image_info())]
    if textless_pnos:
        _render_scan_pages(
            work,
            textless_pnos,
            200,
            job / 'pages',
            (lambda done, total: progress_cb(f'Đang tách ảnh trang scan {done}/{total} ({source.name})...'))
            if progress_cb
            else None,
            max_workers=render_workers,
        )
        if progress_cb:
            progress_cb(f'Đang chạy OCR bất đồng bộ 0/{len(textless_pnos)} trang scan ({source.name})...')
    ocr_maps = (
        ocr_pdf_pages(
            work,
            textless_pnos,
            dpi=200,
            progress_cb=(
                lambda done, tot: progress_cb(f'Đang chạy OCR bất đồng bộ {done}/{tot} trang scan ({source.name})...')
            )
            if progress_cb
            else None,
            pre_rendered_dir=job / 'pages',
            max_workers=ocr_workers,
        )
        if textless_pnos
        else {}
    )
    return raw_texts, textless_pnos, ocr_maps


def _analyze_document(doc, raw_texts, ocr_maps, auto_seeds, work, ocr_workers):
    """Document-level detection: page char maps (native + OCR), findings, a patient-name ROI OCR retry, case seeds.

    Returns (page_maps, native_lengths, findings, retry_rects, retry_pages, bounded_name_fields, seeds,
    precompiled_add); page_maps and findings are per page, the dicts and the set are keyed by 1-based page number.
    """
    page_maps = []
    native_lengths = []
    texts = []
    for pn, p in enumerate(doc, 1):
        native_map = char_map(p) if raw_texts[pn - 1] else ('', [])
        native_lengths.append(len(native_map[0]))
        if pn in ocr_maps:
            ot, oc = ocr_maps[pn]
            if p.rotation:
                rotation_matrix = p.rotation_matrix
                oc = [(a, line, tuple(fitz.Rect(bb) * rotation_matrix), ch) for a, line, bb, ch in oc]
            t, c = combine_page_maps(native_map, (ot, oc))
        else:
            t, c = native_map
        page_maps.append((t, c))
        texts.append(t)

    validator = lambda pn, f: name_geometry_valid(f, page_maps[pn][1])
    findings, known = analyze_hmu_document(texts, external_seeds=auto_seeds, _finding_validator=validator)
    retries = []
    retry_rects = {}
    retry_pages = set()
    bounded_name_fields = {}
    for pn, (p, (text, chars), fs) in enumerate(zip(doc, page_maps, findings), 1):
        bounded = patient_name_value_rect(text, chars, p.rect)
        if bounded:
            bounded_name_fields[pn] = bounded
        if any(f.entity_type == 'PATIENT_NAME' and f.review_status != 'CONTEXT_REQUIRED' for f in fs):
            continue
        anchor = re.search(r'(?i)\(\s*in\s*hoa\s*\)\s*[:：]', text)
        if not anchor:
            continue
        rs = span_rects(chars, anchor.start(), anchor.end())
        if not rs:
            continue
        label = fitz.Rect(rs[-1])
        right = p.rect.width - 20
        next_field = _FIELD_BOUNDARY.search(text, anchor.end())
        if next_field:
            fields = span_rects(chars, next_field.start(), min(len(text), next_field.end() + 5))
            if fields and abs(fields[0][1] - label.y0) < 10:
                right = min(right, fields[0][0] - 1)
        rect = fitz.Rect(label.x1 + 2, max(0, label.y0 - 4), right, min(p.rect.height, label.y1 + 5))
        if rect.is_empty:
            continue
        retry_rects[pn] = list(rect)
        retries.append(dict(key=f'patient-{pn}', page=pn, rect=list(rect * p.derotation_matrix), rotation=0))
    if retries:
        try:
            retry_maps = ocr_pdf_regions(work, retries, dpi=200, max_workers=ocr_workers)
        except (RuntimeError, OSError):
            retry_maps = {}
        for region in retries:
            pn = region['page']
            ot, oc = retry_maps.get(region['key'], ('', []))
            if not ot.strip():
                continue
            prefix = '\nHọ tên: '
            old_text, old_chars = page_maps[pn - 1]
            line_base = max((c[1] for c in old_chars), default=0) + 1
            oc = [
                (
                    a + len(old_text) + len(prefix),
                    line + line_base,
                    tuple(fitz.Rect(bb) * doc[pn - 1].rotation_matrix),
                    ch,
                )
                for a, line, bb, ch in oc
            ]
            page_maps[pn - 1] = (old_text + prefix + ot, old_chars + oc)
            texts[pn - 1] = page_maps[pn - 1][0]
            retry_pages.add(pn)
        findings, known = analyze_hmu_document(texts, external_seeds=auto_seeds, _finding_validator=validator)
    seeds = {
        kind: sorted(
            set(known.get(kind, []))
            | {
                f.text
                for fs in findings
                for f in fs
                if f.entity_type == kind
                and f.review_status != 'CONTEXT_REQUIRED'
                and f.score >= (0.97 if kind in {'HEALTHCARE_STAFF_NAME', 'PERSON_NAME_UNCLASSIFIED'} else 0.95)
                and not f.rule.startswith(
                    ('memorized_staff_mid_given', 'memorized_staff_sur_given', 'memorized_staff_wrapped_given')
                )
                and _valid(kind, f.text)
            }
            | set(auto_seeds.get(kind, []))
        )
        for kind in [
            'YEAR_OF_BIRTH',
            'ADDRESS_VN',
            'DATE_OF_BIRTH',
            'PHONE_NUMBER_VN',
            'PATIENT_NAME',
            'RELATIVE_NAME',
            'HEALTHCARE_STAFF_NAME',
        ]
    }
    seeds['DATE_OF_BIRTH'] = sorted(
        {f.text for fs in findings for f in fs if f.entity_type == 'DATE_OF_BIRTH' and 'CONFLICT' not in f.rule}
        | set(auto_seeds.get('DATE_OF_BIRTH', []))
    )
    base_add_per_page = [additional_findings(text, {}) for text in texts]
    for fs, (_, chars) in zip(base_add_per_page, page_maps):
        _check_name_geometry(fs, lambda f: name_geometry_valid(f, chars))
    addresses = set(seeds['ADDRESS_VN']) | {
        f.text for add_fs in base_add_per_page for f in add_fs if f.entity_type == 'ADDRESS_VN'
    }
    for value in list(addresses):
        variant = re.sub(r'(?i)^(?:phường|xã|thôn|tổ|phố|đường)\s+', '', value)
        if len(variant) >= 8:
            addresses.add(variant)
    seeds['ADDRESS_VN'] = sorted(addresses)
    seeds['PERSON_NAME'] = sorted(
        {
            f.text
            for fs, add_fs in zip(findings, base_add_per_page)
            for f in fs + add_fs
            if f.entity_type in {'PATIENT_NAME', 'RELATIVE_NAME', 'HEALTHCARE_STAFF_NAME', 'PERSON_NAME'}
            and f.review_status != 'CONTEXT_REQUIRED'
            and not f.rule.startswith(
                ('memorized_staff_mid_given', 'memorized_staff_sur_given', 'memorized_staff_wrapped_given')
            )
            and len(f.text.split()) >= 2
            and re.fullmatch(PERSON_NAME, f.text)
            and not WATERMARK_RE.match(f.text)
        }
        | set(auto_seeds.get('PATIENT_NAME', []))
        | set(auto_seeds.get('HEALTHCARE_STAFF_NAME', []))
    )
    precompiled_add = _precompile_additional_seeds(seeds)
    return page_maps, native_lengths, findings, retry_rects, retry_pages, bounded_name_fields, seeds, precompiled_add


def _finish(job, data, watermark_proofs=None):
    """Confirm name repeats across pages, then write review.json and the audit summary.

    The audit re-opens working_private.pdf, the very file `prepare` read the pages from, so the stream numbers in
    `watermark_proofs` (page number -> proof) are those of the pages it opens; apply_review_to_page checks that anyway.
    """
    select_confirmed_name_repeats(data['pages'])
    save_json(job / 'review.json', data)
    generate_audit_markdown(job, data, watermark_proofs=watermark_proofs)


def prepare_case(case_path, job_root, study_id='HMU_CASE_0001', progress_cb=None, resume=False, on_file_prepared=None):
    """Prepare either a single PDF file or a case directory of 40-90 PDFs (like 1.DHYHN) sharing case seeds."""
    case_path = Path(case_path).resolve()
    job_root = Path(job_root).resolve()
    if not resume and job_root.exists() and any(job_root.iterdir()):
        raise ValueError('Use a new empty job_root directory')
    job_root.mkdir(parents=True, exist_ok=True)
    pdfs = [case_path] if case_path.is_file() else sorted(by_extension(case_path.glob('*'), '.pdf'), key=windows_order)
    if not pdfs:
        raise ValueError(f'Không tìm thấy file PDF trực tiếp trong thư mục: {case_path}')

    existing_active = None
    if resume and (job_root / 'case_manifest.json').is_file():
        try:
            old_mf = json.loads((job_root / 'case_manifest.json').read_text(encoding='utf-8'))
            existing_active = old_mf.get('active_sub_job')
        except Exception:
            pass

    if progress_cb:
        progress_cb(f'Đang trích xuất hạt giống định danh ca bệnh ({case_path.name})...')
    case_xml_index = build_case_xml_index(case_path)
    shared_seeds = extract_case_seeds(case_path, xml_index=case_xml_index)
    # First pass over up to 5 cover/key files to enrich shared_seeds (e.g. EMR_BA001 cover sheet in 1.DHYHN)
    cover_candidates = [p for p in pdfs if 'BA001' in p.name or 'Tờ_bìa' in p.name] + pdfs[:3]
    sample_texts = []
    sample_chars = []
    for cp in list(dict.fromkeys(cover_candidates))[:4]:
        try:
            with fitz.open(cp) as d:
                for p in d[:2]:
                    t, cs = char_map(p)
                    if t.strip():
                        sample_texts.append(t)
                        sample_chars.append(cs)
        except Exception:
            pass
    if sample_texts:
        _, learned = analyze_hmu_document(
            sample_texts,
            external_seeds=shared_seeds,
            _finding_validator=lambda pn, f: name_geometry_valid(f, sample_chars[pn]),
        )
        for k, vals in learned.items():
            shared_seeds.setdefault(k, [])
            for v in vals:
                if v not in shared_seeds[k]:
                    shared_seeds[k].append(v)

    files_info = []
    combined_md = [
        f"# Báo Cáo Tổng Hợp Khử Định Danh Ca Bệnh (`{study_id}`)",
        f"- **Đường dẫn nguồn:** `{case_path}`",
        f"- **Số lượng file PDF:** `{len(pdfs)}`",
        f"- **Hạt giống định danh ca bệnh (Case Seeds):** `{json.dumps(shared_seeds, ensure_ascii=False)}`",
        "",
    ]
    manifest = {}
    for idx, pdf_file in enumerate(pdfs, 1):
        sub_id = study_id
        sub_job = job_root / f"file_{idx:03d}"
        d = None
        if resume and (sub_job / 'review.json').is_file() and (sub_job / 'working_private.pdf').is_file():
            try:
                cand_d = ensure_job(sub_job)
                if cand_d.get('source_sha256') == sha(pdf_file):
                    d = cand_d
                    if not (sub_job / 'AUDIT_SUMMARY.md').is_file():
                        generate_audit_markdown(sub_job, d)
            except Exception:
                d = None
        if d is None:
            if sub_job.exists():
                shutil.rmtree(sub_job, ignore_errors=True)
            d = prepare(
                pdf_file,
                sub_job,
                study_id=sub_id,
                external_seeds=shared_seeds,
                case_xml_index=case_xml_index,
                progress_cb=(lambda msg, i=idx, n=len(pdfs): progress_cb(f'[File {i}/{n}] {msg}'))
                if progress_cb
                else None,
            )
        files_info.append(
            {
                'index': idx,
                'source_name': pdf_file.name,
                'sub_job': str(sub_job.relative_to(job_root)),
                'pages': len(d['pages']),
                'ocr_pages_count': d.get('ocr_pages_count', 0),
            }
        )
        sub_audit = (sub_job / 'AUDIT_SUMMARY.md').read_text(encoding='utf-8')
        combined_md.append(f"---\n## File {idx}/{len(pdfs)}: `{pdf_file.name}`\n")
        combined_md.append(sub_audit)
        manifest = {
            'version': VERSION,
            'study_id': study_id,
            'source_path': str(case_path),
            'shared_seeds': shared_seeds,
            'complete': idx == len(pdfs),
            'active_sub_job': existing_active or files_info[0]['sub_job'],
            'files': list(files_info),
        }
        save_json(job_root / 'case_manifest.json', manifest)
        if callable(on_file_prepared):
            on_file_prepared(job_root, sub_job, idx, len(pdfs))

    (job_root / 'AUDIT_SUMMARY.md').write_text('\n'.join(combined_md), encoding='utf-8')
    return manifest
