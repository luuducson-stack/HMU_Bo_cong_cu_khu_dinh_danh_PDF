"""Export approved jobs and cases.

The exporter rebuilds pages from rendered pixels after applying approved
redactions. It never copies source PDF objects into the deliverable."""

import zlib
import hashlib
import json
import re
import secrets
import shutil
from pathlib import Path

import fitz

from hmu import VERSION
from hmu.jobs.audit import generate_audit_markdown
from hmu.jobs.store import approve_all_pages, ensure_job, ReviewError, save_json, sha, validate_review
from hmu.pdf.redact import apply_review_to_page


def _page_image(final, page, pix, last):
    """Paint `pix` over the whole new page `page` of `final`.

    PyMuPDF's insert_image(pixmap=...) hashes every page with a slow md5. The image object is written here instead: the
    same Flate stream (level 1) insert_image gave. `last` is [samples, width, height, xref] of the previous image; a
    page equal to it (a repeated blank page) reuses it without compressing again, and equal images further apart are
    merged by the save (garbage=4).
    """
    samples = pix.samples
    if not last or last[:3] != [samples, pix.w, pix.h]:
        xref = final.get_new_xref()
        final.update_object(
            xref,
            f'<</Type/XObject/Subtype/Image/Width {pix.w}/Height {pix.h}/BitsPerComponent 8/ColorSpace/DeviceRGB>>',
        )
        final.update_stream(xref, zlib.compress(samples, 1), compress=False)
        final.xref_set_key(xref, 'Filter', '/FlateDecode')
        last[:] = [samples, pix.w, pix.h, xref]
    page.insert_image(page.rect, xref=last[3])


def _write_export_pair(job, snapshot, destination, draft, progress_cb=None, *, applied_pages=None, validated=False):
    """`validated`: the caller has just run validate_review on `snapshot` against this working PDF."""
    data = snapshot
    data['export_draft'] = bool(draft)
    job = Path(job)
    work = job / 'working_private.pdf'
    if not isinstance(data.get('dpi', 200), int) or not 150 <= data.get('dpi', 200) <= 600:
        raise ValueError('Export DPI must be between 150 and 600')
    if sha(work) != data['working_sha256']:
        raise ValueError('Working PDF changed; refuse export')
    if not draft and not all(p['reviewed'] for p in data['pages']):
        raise ReviewError(
            'Review all pages, or export a draft for review',
            pages=[p['page'] for p in data['pages'] if not p['reviewed']],
            file=data.get('source_file'),
        )
    study_id = data.get('study_id', 'HMU_CASE_0001')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', study_id):
        raise ValueError('Invalid research ID')
    output = Path(destination)
    if not draft and data.get('status') == 'SOURCE_RECHECK_REQUIRED':
        raise ValueError('SOURCE_RECHECK_REQUIRED: prepare a new job from the matching original PDF')
    report = []
    final = fitz.open()
    try:
        with fitz.open(work) as doc:
            total_pages = len(doc)
            if not validated:
                validate_review(data, doc)
            last = []
            for pn, (p, review) in enumerate(zip(doc, data['pages']), 1):
                if progress_cb and (pn == 1 or pn % 10 == 0 or pn == total_pages):
                    progress_cb(f'Đang xóa định danh & kết xuất PDF trang {pn}/{total_pages}...')
                try:
                    rects, removed_images, fallback = apply_review_to_page(p, review, pn)
                except ReviewError as exc:
                    exc.where.setdefault('file', data.get('source_file'))
                    raise
                if applied_pages is not None:
                    applied_pages[pn] = [list(fitz.Rect(r) * p.rotation_matrix) for r in rects]
                pix = p.get_pixmap(dpi=int(data.get('dpi', 200)), alpha=False, annots=True)
                scale = int(data.get('dpi', 200)) / 72
                samples = pix.samples_mv
                for r in rects:
                    ir = ((fitz.Rect(r) * p.rotation_matrix & p.rect) * fitz.Matrix(scale, scale)).irect & pix.irect
                    if not ir.is_empty:
                        # PyMuPDF1.26 set_rect loops over channels in Python; write exact RGB rows.
                        white = b'\xff' * (ir.width * 3)
                        for y in range(ir.y0, ir.y1):
                            start = (y - pix.y) * pix.stride + (ir.x0 - pix.x) * 3
                            samples[start : start + len(white)] = white
                new = final.new_page(width=p.rect.width, height=p.rect.height)
                _page_image(final, new, pix, last)
                report.append(
                    {
                        'page': pn,
                        'reviewed': review['reviewed'],
                        'redaction_regions': len(rects),
                        'image_paints_removed': len(removed_images),
                        'watermark_streams_removed': len(
                            {
                                xref
                                for q in review['proposals']
                                if q['selected'] and q['kind'] == 'WATERMARK_TEXT'
                                for xref in q.get('stream_xrefs', [])
                            }
                        ),
                        'image_pixel_fallback_regions': len(fallback),
                        'clinical_overlap': False,
                        'output_mode': 'rebuilt_image_page',
                    }
                )
        final.set_metadata({})
        final.save(output, garbage=4, deflate=True)
        final.close()
        with fitz.open(output) as check:
            assert len(check) == len(data['pages']) and not any(p.get_text().strip() for p in check)
            assert check.embfile_count() == 0 and not any(
                list(p.annots() or []) or list(p.widgets() or []) for p in check
            )
        result = {
            'tool': VERSION,
            'study_id': study_id,
            'output': output.name,
            'output_sha256': sha(output),
            'job_id': data['job_id'],
            'revision': data['revision'],
            'pages': len(report),
            'dpi': data.get('dpi', 200),
            'watermarks_removed': sum(p['watermark_streams_removed'] for p in report),
            'source_objects_copied': False,
            'searchable_text': False,
            'attachments': 0,
            'status': 'DRAFT_NEEDS_QC' if draft else 'HUMAN_REVIEWED_NEEDS_FINAL_QC',
            'dicom_jpeg_processed': False,
            'page_results': report,
        }
        save_json(output.with_suffix('.qc.json'), result)
        if applied_pages is not None:
            applied_pages["snapshot"] = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
        return output, result
    finally:
        if not final.is_closed:
            final.close()


def _publish_generation(job, staging, export_id, records, data):
    destination = job / 'exports' / export_id
    destination.parent.mkdir(exist_ok=True)
    staging.replace(destination)
    pointer = {
        'export_id': export_id,
        'job_id': data.get('job_id'),
        'revision': data.get('revision', 0),
        'files': records,
    }
    save_json(job / 'last_export.json', pointer)
    return destination


def export(job, draft=False, approve_all=False, output_path=None, progress_cb=None):
    job = Path(job)
    analyses = {}
    data = approve_all_pages(job, analyses) if approve_all else ensure_job(job, analyses)
    if output_path is not None:
        return _write_export_pair(job, data, output_path, draft, progress_cb, validated=approve_all)
    export_id = secrets.token_hex(12)
    staging = job / '.export_staging' / export_id
    staging.mkdir(parents=True)
    name = data['study_id'] + ('_DRAFT.pdf' if draft else '_REDACTED.pdf')
    try:
        applied_pages = {}
        out, qc = _write_export_pair(
            job, data, staging / name, draft, progress_cb, applied_pages=applied_pages, validated=approve_all
        )
        generate_audit_markdown(job, data, applied_pages=applied_pages, analyses=analyses)
        destination = _publish_generation(
            job,
            staging,
            export_id,
            [
                {
                    'pdf': name,
                    'qc': out.with_suffix('.qc.json').name,
                    'output_sha256': qc['output_sha256'],
                    'job_id': data['job_id'],
                    'revision': data['revision'],
                }
            ],
            data,
        )
        return destination / name, qc
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def export_case(job_root, draft=False, approve_all=False, progress_cb=None):
    job_root = Path(job_root).resolve()
    mp = job_root / 'case_manifest.json'
    if not mp.exists():
        out, qc = export(job_root, draft, approve_all, progress_cb=progress_cb)
        return {'outputs': [str(out)], 'qcs': [qc], 'output_dir': str(out.parent), 'count': 1}
    manifest = json.loads(mp.read_text(encoding='utf8'))
    snapshots = []
    for item in manifest['files']:
        job = (job_root / item['sub_job']).resolve()
        if not job.is_relative_to(job_root):
            raise ValueError('Invalid sub-job path')
        data = approve_all_pages(job) if approve_all else ensure_job(job)
        if not draft and not all(p['reviewed'] for p in data['pages']):
            raise ReviewError(
                'Review all files before exporting the case',
                pages=[p['page'] for p in data['pages'] if not p['reviewed']],
                file=item.get('source_name') or data.get('source_file'),
            )
        with fitz.open(job / 'working_private.pdf') as doc:
            validate_review(data, doc)
        snapshots.append((job, data))
    export_id = secrets.token_hex(12)
    staging = job_root / '.export_staging' / export_id
    staging.mkdir(parents=True)
    records = []
    qcs = []
    audits = []
    try:
        for idx, (job, data) in enumerate(snapshots, 1):
            name = f"{manifest['study_id']}_F{idx:03d}_{'DRAFT' if draft else 'REDACTED'}.pdf"
            applied_pages = {}
            out, qc = _write_export_pair(
                job, data, staging / name, draft, progress_cb, applied_pages=applied_pages, validated=True
            )
            audits.append(generate_audit_markdown(job, data, applied_pages=applied_pages).read_text(encoding='utf8'))
            qcs.append(qc)
            records.append(
                {
                    'pdf': name,
                    'qc': out.with_suffix('.qc.json').name,
                    'output_sha256': qc['output_sha256'],
                    'job_id': data['job_id'],
                    'revision': data['revision'],
                }
            )
        combined = ['# Internal case audit — contains PII'] + audits
        (job_root / 'AUDIT_SUMMARY.md').write_text('\n'.join(combined), encoding='utf8')
        destination = _publish_generation(
            job_root,
            staging,
            export_id,
            records,
            {'job_id': snapshots[0][1]['job_id'], 'revision': snapshots[0][1]['revision']},
        )
        return {
            'outputs': [str(destination / r['pdf']) for r in records],
            'qcs': qcs,
            'output_dir': str(destination),
            'count': len(records),
        }
    finally:
        if staging.exists():
            shutil.rmtree(staging)
