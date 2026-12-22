"""One owned process prepares, exports and verifies one independent PDF."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import time

from hmu import POLICY, system
from hmu import fingerprint as code_fingerprint
from hmu.batch import store as queue_store
from hmu.pdf.files import by_extension


def processing_fingerprint(row):
    return dict(
        source_sha256=row['source_sha256'],
        policy=POLICY,
        code_hashes=code_fingerprint.code_hashes(code_fingerprint.PROCESSING),
    )


# The workspace's patient folder prefix; only such folders are read as one patient's.
PATIENT_FOLDER = re.compile(r'(?:BA)?\d{6,}[\s_\-]')


def patient_folder(row):
    """The nearest enclosing '<id>_<NAME>' folder, so files in its sub-folders ('Phiếu/x.pdf') keep their patient."""
    return next((a for a in Path(row['source_path']).parents if PATIENT_FOLDER.match(a.name)), None)


def folder_seeds(row):
    """Identity seeds from this file's OWN patient folder name ('<id>_<NAME>'); no other file or folder is read.

    Batch used to prepare every PDF without them, so the patient's name reached QC as a context-only candidate.
    Only folders carrying the workspace's id prefix count, so 'input' or 'Hồ sơ' never become a patient name.
    """
    from hmu.detect.recognizers import extract_case_seeds

    folder = patient_folder(row)
    if folder is None:
        return None
    try:
        return extract_case_seeds(folder, xml_index=[]) or None
    except (OSError, ValueError):
        return None


def folder_deid_values(row):
    """Patient IDs and record codes labelled in any PDF of this file's own patient folder, for page_rules.

    A big folder takes seconds to read and every file in it asks, so the result is cached in the queue directory.
    """
    from hmu.detect import page_rules
    from hmu.jobs import store

    folder = patient_folder(row)
    if folder is None:
        return None
    cache = None
    if row.get('job_dir'):
        try:
            listing = sorted(
                (p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in by_extension(folder.glob('*'), '.pdf')
            )
            rules = code_fingerprint.code_hashes(code_fingerprint.RULES)  # new rules can find new values
            key = hashlib.sha256(json.dumps([str(folder.resolve()), listing, rules]).encode()).hexdigest()
            cache = Path(row['job_dir']).parent.parent / 'folder_values_private' / f'{key}.json'
            return json.loads(cache.read_text(encoding='utf8'))
        except (OSError, ValueError):
            pass  # not cached yet, or unreadable: compute
    skipped = []
    values = page_rules.folder_values(folder, skipped)
    # A sibling locked while read gives a partial result, which must not be reused for the rest of the folder.
    if cache and not skipped:
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            store.save_json(cache, values)
        except (OSError, ValueError):
            pass  # two workers can write the same cache at once; it only saves time
    return values


# Labelled-anchor rules: the value follows an explicit label ("Địa chỉ:", "Điện thoại:"...) so masking it is safe.
FEEDBACK_RULES = {
    'v20_strict_field',
    'v20_inline_patient_field',
    'patient_phone_anchor',
    'bhyt_anchor',
    'yob_anchor',
    'workflow_document_known_review',
    # values and names already known for this patient, read again on the output
    'qc_leaked_value',
    'qc_folder_name_pair',
}
# Identifiers recognisable by their own format, unless the finding still needs context.
FEEDBACK_KINDS = {'HEALTH_INSURANCE_ID', 'NATIONAL_ID', 'PHONE_NUMBER_VN', 'CONTACT_PHONE', 'EMAIL'}


FEEDBACK_PASSES = (
    2  # a known value masked in pass 1 can show up again elsewhere on the page and only then be read by QC
)


def feedback_candidates(findings):
    """Findings the output OCR still reads that are certain enough to mask without a human: labelled fields, values and
    folder-name pairs already known for this patient, and strict-format identifiers."""
    return [
        f
        for f in findings
        if f.get('reason') == 'visible_output_candidate'
        and f.get('rects')
        and (
            f.get('rule') in FEEDBACK_RULES
            or (f.get('kind') in FEEDBACK_KINDS and f.get('review_status') != 'CONTEXT_REQUIRED')
            # an address value already masked elsewhere, read again with OCR accent noise: same value, safe to mask
            or (f.get('kind') == 'ADDRESS_VN' and f.get('rule') == 'workflow_known_accent_variant_review')
        )
    ]


def process_job(row, *, ocr_workers, render_workers):
    with queue_store.queue_lock(Path(row['job_dir']) / 'review_operation'):
        return _process_job(row, ocr_workers=ocr_workers, render_workers=render_workers)


def _process_job(row, *, ocr_workers, render_workers):
    from hmu.detect import pipeline, proposals
    from hmu.jobs import store
    from hmu.pdf import export as pdf_export
    from hmu.qc import verify_output, content_digest

    root = Path(row['job_dir'])
    root.mkdir(parents=True, exist_ok=True)
    start = time.perf_counter()
    timings = {}
    job = root / 'review'
    fingerprint = processing_fingerprint(row)
    code_hashes = fingerprint['code_hashes']
    source = queue_store.snapshot_source(row)
    checkpoint = root / 'prepare_checkpoint.json'

    peak_rss = 0
    last_sample = float('-inf')

    def sample_rss():
        nonlocal peak_rss, last_sample
        last_sample = time.monotonic()
        try:
            peak_rss = max(peak_rss, system.tree_rss())  # this worker plus its OCR children
        except OSError:
            pass  # advisory number; never fail a file over it

    def progress(stage, message=''):
        if time.monotonic() - last_sample >= 1.0:  # tree_rss costs ~10 ms and OCR callbacks come once per page/tile
            sample_rss()
        store.save_json(
            root / 'progress.json',
            {'stage': stage, 'message': message, 'updated': time.time(), 'attempt_id': row.get('attempt_id')},
        )

    progress('PREPARING')
    if checkpoint.exists():
        stored = json.loads(checkpoint.read_text(encoding='utf8'))
        if stored != fingerprint:
            raise ValueError('Processing version changed; enqueue a new generation from the original')
        review = store.ensure_job(job)
    else:
        # Preserve a partial attempt for diagnosis; prepare always owns a new directory.
        if job.exists():
            job.rename(root / f'incomplete_{time.time_ns()}')
        review = pipeline.prepare(
            source,
            job,
            study_id='CASE_' + row['id'][:16],
            case_xml_index=[],
            external_seeds=folder_seeds(row),
            deid_values=folder_deid_values(row),
            source_name=row['source_name'],
            ocr_workers=ocr_workers,
            render_workers=render_workers,
            progress_cb=lambda msg: progress('PREPARING', msg),
        )
        store.save_json(checkpoint, fingerprint)
    timings['prepare'] = time.perf_counter() - start
    progress('EXPORTING')
    phase = time.perf_counter()
    pdf = None
    auto_deselected = []
    pointer = job / 'last_export.json'
    if pointer.exists():
        previous = json.loads(pointer.read_text(encoding='utf8'))
        records = previous.get('files', [])
        cache = job / 'output_verification_private.json'
        same_content = False
        if cache.exists():
            old_qc = json.loads(cache.read_text(encoding='utf8'))
            same_content = (
                old_qc.get('content_sha256') == content_digest(review)
                and len(records) == 1
                and old_qc.get('pdf_sha256') == records[0].get('output_sha256')
            )
        if (
            len(records) == 1
            and (records[0].get('revision') == review['revision'] or same_content)
            and records[0].get('job_id') == review['job_id']
        ):
            generation = (job / 'exports' / previous['export_id']).resolve()
            candidate = (generation / records[0]['pdf']).resolve()
            if (
                generation.is_relative_to((job / 'exports').resolve())
                and candidate.parent == generation
                and candidate.is_file()
                and store.sha(candidate) == records[0].get('output_sha256')
            ):
                pdf = candidate
    if pdf is None:
        try:
            pdf, _ = pdf_export.export(job, draft=True, progress_cb=lambda msg: progress('EXPORTING', msg))
        except ValueError as exc:
            # A selected region touching clinical text must not kill the file: hand it to QC/human as a warning.
            auto_deselected = proposals.deselect_clinical_overlaps(job) if 'Clinical overlap' in str(exc) else []
            if not auto_deselected:
                raise
            review = store.ensure_job(job)
            pdf, _ = pdf_export.export(job, draft=True, progress_cb=lambda msg: progress('EXPORTING', msg))
    timings['export'] = time.perf_counter() - phase
    progress('VERIFYING')
    phase = time.perf_counter()
    verification = verify_output(
        job,
        pdf,
        expected_revision=review['revision'],
        ocr_workers=ocr_workers,
        render_workers=render_workers,
        progress_cb=lambda msg: progress('VERIFYING', msg),
    )
    qc_feedback = []
    for _ in range(FEEDBACK_PASSES):
        candidates = feedback_candidates(verification['findings'])
        added = proposals.apply_qc_feedback(job, candidates) if candidates else []
        if not added:
            break
        qc_feedback += added
        review = store.ensure_job(job)
        progress('EXPORTING')
        pdf, _ = pdf_export.export(job, draft=True, progress_cb=lambda msg: progress('EXPORTING', msg))
        progress('VERIFYING')
        verification = verify_output(
            job,
            pdf,
            expected_revision=review['revision'],
            ocr_workers=ocr_workers,
            render_workers=render_workers,
            progress_cb=lambda msg: progress('VERIFYING', msg),
        )
    timings['verify'] = time.perf_counter() - phase
    if code_fingerprint.code_hashes(code_fingerprint.PROCESSING) != code_hashes:
        raise ValueError('Processing code changed during this job; result requires a fresh run')
    sample_rss()
    result = dict(
        state='NEEDS_REVIEW',
        revision=review['revision'],
        engine_job_id=review['job_id'],
        output=str(pdf.resolve()),
        verification=verification,
        auto_deselected=auto_deselected,
        qc_feedback=qc_feedback,
        pages=len(review['pages']),
        timings=timings,
        machine_seconds=time.perf_counter() - start,
        source_sha256=row['source_sha256'],
        code_hashes=code_hashes,
        attempt_id=row.get('attempt_id'),
        peak_rss_bytes=peak_rss,
    )
    store.save_json(
        root / (f"result_{row['attempt_id']}.json" if row.get('attempt_id') else 'worker_result.json'), result
    )
    progress('NEEDS_REVIEW')
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--request', required=True)
    args = parser.parse_args()
    if sys.stdin.readline().strip() != 'START':
        raise SystemExit('Worker ownership handshake missing')
    request = json.loads(Path(args.request).read_text(encoding='utf8'))
    if request.get('ocr_fingerprint'):
        from hmu import ocr

        ocr.INHERITED_FINGERPRINT[200] = request['ocr_fingerprint']
    try:
        process_job(request['job'], ocr_workers=request['ocr_workers'], render_workers=request['render_workers'])
    except Exception as exc:
        from hmu.jobs import store
        from hmu.errors import record_error_event

        row = request['job']
        job_dir = Path(row['job_dir'])
        job_dir.mkdir(parents=True, exist_ok=True)
        batch_dir = job_dir.parent.parent
        root_dir = batch_dir.parent if batch_dir.name in {'batch', 'queue'} else batch_dir
        err = record_error_event(
            root_dir,
            exc,
            stage='BATCH_WORKER',
            source_file=row.get('source_name'),
            job_id=row.get('id'),
            queue_id=row.get('id'),
        )
        store.save_json(
            job_dir / f"error_{row['attempt_id']}.json",
            {
                **err,
                'type': type(exc).__name__,
                'message': err.get('message') or str(exc),
                'retryable': isinstance(exc, TimeoutError) or getattr(exc, 'winerror', None) in {32, 33, 1450},
            },
        )
        raise


if __name__ == '__main__':
    main()
