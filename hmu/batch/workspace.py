"""Workspace warning list, bulk workspace approval with its consent record, and the crop image of one finding."""

from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import sqlite3

from hmu.batch.store import (
    RUNNING,
    SOURCE_CHANGED,
    STATE_REASONS,
    _FITZ_LOCK,
    get_job,
    list_jobs,
    outdated_rows,
    set_stage_result,
)
from hmu.batch.review import _save_decisions, _workspace_approval, current_verification, review_issues, review_lock
from hmu.errors import vi_message

CATEGORY_ORDER = ('BLOCKED', 'NOT_EXPORTABLE', 'NEEDS_EYE', 'RUNNING', 'READY_TO_APPROVE', 'APPROVED', 'RELEASED')


def _warning_entry(row, source_changed=False):
    """(file of the workspace warning list, QC binding of its exported output or None). Never carries finding text."""
    from hmu.jobs import store
    import fitz

    binding = None
    entry = dict(
        id=row['id'],
        source_name=row['source_name'],
        folder=Path(row['source_path']).parent.name,
        state=row['state'],
        category='NOT_EXPORTABLE',
        revision=row['revision'],
        issues=[],
        scan_pages=[],
        reason='',
    )
    if row['state'] in RUNNING | {'QUEUED', 'CANCELLING'}:
        entry['category'] = 'RUNNING'
    elif source_changed:
        entry['reason'] = SOURCE_CHANGED
    elif row['state'] == 'READY':
        entry['category'] = 'RELEASED'
    elif row['state'] != 'NEEDS_REVIEW':
        entry['reason'] = STATE_REASONS[row['state']]
    else:
        try:
            job = Path(row['job_dir']) / 'review'
            with _FITZ_LOCK:
                review = store.ensure_job(job)
                entry['revision'] = review['revision']
                _, qc, _ = current_verification(row, review['revision'])
                # Scan pages (no native text, or a scan-sized image under a thin text layer) wait for an eye unless
                # the scan rules masked the whole page at prepare time. A flat printed scan keeps waiting: the text
                # rules miss card numbers, record numbers and pen signatures there (dot18). A page a person has
                # approved in the review screen no longer waits either.
                from hmu.detect import page_rules

                with fitz.open(job / 'working_private.pdf') as doc:
                    entry['scan_pages'] = [
                        pn
                        for pn, page in enumerate(doc, 1)
                        if not review['pages'][pn - 1].get('reviewed')
                        and review['pages'][pn - 1].get('scan_mode') != 'FULL_MASK'
                        and page_rules.is_scan_page(
                            page,
                            json.loads((job / 'analysis_private' / f'{pn}.json').read_text(encoding='utf8'))[
                                'native_length'
                            ],
                        )
                    ]
            issues, binding, _ = review_issues(row, qc)
            entry['issues'] = [
                dict(id=i['id'], page=i['page'], kind=i['kind'], reason=i.get('reason', 'unreadable_page'))
                for i in issues
                if not i['resolved']
            ]
            # Same refusal as _approved_output: such a file can never be released.
            if not qc['structural_ok'] or qc['pages_checked'] != qc['pages_expected']:
                entry['reason'] = 'QC còn cảnh báo chưa xử lý hoặc kiểm tra thiếu trang'
            else:
                # Every page approved (by hand or by the workspace approval): waiting only for export.
                entry['category'] = (
                    'BLOCKED'
                    if entry['issues']
                    else 'APPROVED'
                    if all(p.get('reviewed') for p in review['pages'])
                    else 'NEEDS_EYE'
                    if entry['scan_pages']
                    else 'READY_TO_APPROVE'
                )
        except (OSError, ValueError, RuntimeError, KeyError) as exc:
            entry['reason'] = vi_message(str(exc))
    return entry, binding


def workspace_issues(db_path: Path, data_root: Path) -> dict:
    """Warning list of every queued file under data_root. No review_lock: read-only and must not block workers."""
    return _workspace_snapshot(db_path, data_root)[0]


def _workspace_snapshot(db_path, data_root):
    """(warning list, {job id: QC binding of the output it describes})."""
    data_root = Path(data_root).resolve()
    rows = [r for r in list_jobs(db_path, details=False) if Path(r['source_path']).is_relative_to(data_root)]
    outdated = outdated_rows(rows)
    entries = [_warning_entry(r, r['id'] in outdated) for r in rows if not outdated.get(r['id'])]
    files = [f for f, _ in entries]
    files.sort(key=lambda f: (CATEGORY_ORDER.index(f['category']), -len(f['issues']), f['source_name']))
    shared = {}
    for f in files:
        for pair in {(i['kind'], i['reason']) for i in f['issues']}:
            shared[pair] = shared.get(pair, 0) + 1
    # The binding ties consent to the exported bytes: a re-export at the same revision must change the digest.
    signature = sorted(
        [
            f['id'],
            f['revision'],
            f['state'],
            f['category'],
            sorted(i['id'] for i in f['issues']),
            f['scan_pages'],
            binding,
        ]
        for f, binding in entries
    )
    info = dict(
        data_root=str(data_root),
        digest=hashlib.sha256(json.dumps(signature).encode()).hexdigest(),
        counts={c: sum(f['category'] == c for f in files) for c in CATEGORY_ORDER},
        files=files,
        patterns=[
            dict(kind=kind, reason=reason, files=n)
            for (kind, reason), n in sorted(shared.items(), key=lambda item: (-item[1], item[0]))
            if n >= 2
        ],
    )
    return info, {f['id']: binding for f, binding in entries}


def _approve_file(db_path, entry, binding, reviewer, stamp):
    """Approve every page of one file and accept only the warnings listed in `entry`; returns how many."""
    from hmu.jobs import store

    # One lock for check and acceptance, so nothing can change between what was shown and what is recorded.
    with review_lock(db_path, entry['id']) as row, _FITZ_LOCK:
        job = Path(row['job_dir']) / 'review'
        _, qc, _ = current_verification(row, store.ensure_job(job)['revision'])
        issues, current, decisions = review_issues(row, qc)
        pending = [i['id'] for i in issues if not i['resolved']]
        if (
            row['state'] != 'NEEDS_REVIEW'
            or current != binding
            or not set(pending) <= {i['id'] for i in entry['issues']}
        ):
            raise ValueError('Cảnh báo đã thay đổi trong lúc duyệt; xem lại danh sách')
        previous = _workspace_approval(row)
        earlier = previous['accepted'] if previous.get('content_sha256') == qc['content_sha256'] else 0
        at = stamp.isoformat(timespec='seconds')
        marker = Path(row['job_dir']) / 'workspace_approval_private.json'
        # The marker is written first and restored last: a killed or half-undone approval keeps the weaker label.
        paths = [job / 'review.json', Path(row['job_dir']) / 'decisions_private.json', marker]
        before = [p.read_bytes() if p.exists() else None for p in paths]
        try:
            store.save_json(
                marker,
                dict(
                    mode='WORKSPACE',
                    reviewer=reviewer,
                    at=at,
                    content_sha256=qc['content_sha256'],
                    accepted=earlier + len(pending),
                    scan_pages=entry['scan_pages'],
                ),
            )
            review = store.approve_all_pages(job)
            revision = review['revision']
            if pending:
                _save_decisions(
                    row,
                    current,
                    decisions,
                    pending,
                    revision,
                    f'Duyệt workspace {at}: đồng ý chấp nhận cảnh báo',
                    reviewer,
                )
            # Last, and the only database write: any failure up to here is undone by restoring the files.
            set_stage_result(
                db_path,
                row['id'],
                expected_state='NEEDS_REVIEW',
                result={
                    **row['result'],
                    'state': 'NEEDS_REVIEW',
                    'revision': revision,
                    'reviewed_pages': len(review['pages']),
                    'approval': dict(
                        mode='WORKSPACE', reviewer=reviewer, at=at, revision=revision, accepted=len(pending)
                    ),
                },
            )
        except BaseException:
            for path, data in zip(paths, before):
                if data is None:
                    path.unlink(missing_ok=True)
                else:
                    store.save_json(path, json.loads(data))
            raise
    return len(pending)


SCAN_PAGES_REASON = 'Có trang scan/ảnh chụp chưa xem: mở file, che tay rồi duyệt các trang đó'
# Reasons the consent record may quote. Any other text comes from an exception and can contain file paths.
_RECORD_REASONS = {
    *STATE_REASONS.values(),
    SOURCE_CHANGED,
    SCAN_PAGES_REASON,
    'File đang xử lý; chờ PDF để duyệt',
    'Vùng khử hoặc phiên bản QC thay đổi; cần xuất và kiểm lại',
    'QC còn cảnh báo chưa xử lý hoặc kiểm tra thiếu trang',
    'Cảnh báo đã thay đổi trong lúc duyệt; xem lại danh sách',
    'Chưa duyệt: phiên duyệt bị gián đoạn',
}


def approve_workspace(db_path: Path, data_root: Path, *, reviewer, consent, digest, report_dir: Path) -> dict:
    """Approve every exportable file under data_root, accepting exactly the warnings the digest covers."""
    reviewer = ' '.join(reviewer.split()) if isinstance(reviewer, str) else ''
    if consent is not True or len(reviewer) < 2:
        raise ValueError('Phải tích đồng ý và ghi tên người duyệt')
    info, bindings = _workspace_snapshot(db_path, data_root)
    running = info['counts']['RUNNING']
    if running:
        raise ValueError(f'Còn {running} file đang xử lý; chờ xử lý xong rồi duyệt')
    if digest != info['digest']:
        raise ValueError('Danh sách cảnh báo đã thay đổi; xem lại danh sách rồi xác nhận lại')
    # Handwriting and photos defeat the rules (dot16): unseen scan pages are masked by hand, never bulk-approved.
    todo = [
        f
        for f in info['files']
        if f['category'] in {'BLOCKED', 'NEEDS_EYE', 'READY_TO_APPROVE'} and not f['scan_pages']
    ]
    unseen = [
        f for f in info['files'] if f['category'] in {'BLOCKED', 'NEEDS_EYE', 'READY_TO_APPROVE'} and f['scan_pages']
    ]
    if not todo:
        if unseen:
            raise ValueError(SCAN_PAGES_REASON)
        raise ValueError('Không có file nào để duyệt trong workspace')
    report_dir = Path(report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now()
    report = report_dir / f'DANH_SACH_CANH_BAO_DA_DONG_Y_{stamp:%Y%m%d_%H%M%S}.md'
    while report.exists():  # Never overwrite an earlier consent record.
        report = report.with_stem(report.stem + '_2')
    approved, accepted_files, lines, handled = 0, [], [], set()
    skipped = [
        dict(id=f['id'], source_name=f['source_name'], reason=f['reason'])
        for f in info['files']
        if f['category'] == 'NOT_EXPORTABLE'
    ]
    skipped += [dict(id=f['id'], source_name=f['source_name'], reason=SCAN_PAGES_REASON) for f in unseen]

    # The CASE_ id tells same-named files apart and matches manifest.json without writing patient folder names.
    def name(f):
        return f"{f['source_name']} (CASE_{f['id'][:16]})"

    def line(f, issues):
        warnings = ', '.join(f"tr.{i['page']} {i['kind']}" for i in issues)
        return f"| {name(f)} | {f['category']} | {warnings or '-'} | {', '.join(map(str, f['scan_pages'])) or '-'} |"

    def write_record(state, column, rows):
        pending = report.with_suffix('.pending')
        pending.write_text(
            '\n'.join(
                [
                    '# Danh sách cảnh báo đã đồng ý',
                    '',
                    f'- Người duyệt: {reviewer}',
                    f'- Thời gian: {stamp:%Y-%m-%d %H:%M:%S}',
                    f"- Digest: {info['digest']}",
                    f'- Tình trạng: {state}',
                    '',
                    f'| File | Nhóm | {column} | Trang scan cần xem |',
                    '|---|---|---|---|',
                    *rows,
                    '',
                    '## Không duyệt',
                    '',
                    *(
                        [
                            f"- {name(s)}: {s['reason'] if s['reason'] in _RECORD_REASONS else 'Lỗi khi duyệt file; xem thông báo trong công cụ'}"
                            for s in skipped
                        ]
                        or ['- Không có']
                    ),
                    '',
                ]
            ),
            encoding='utf8',
        )
        os.replace(pending, report)

    # Written before the first approval: an unwritable folder accepts nothing, and a killed run keeps what was consented.
    write_record(
        'đang duyệt; bảng dưới là kế hoạch, chưa phải kết quả',
        'Cảnh báo dự kiến chấp nhận',
        [line(f, f['issues']) for f in todo],
    )
    try:
        # shortcut: files are approved one by one inside the request; run in background if large workspaces stall the UI.
        for f in todo:
            try:
                count = _approve_file(db_path, f, bindings[f['id']], reviewer, stamp)
            except (OSError, ValueError, RuntimeError, KeyError, sqlite3.Error) as exc:
                skipped.append(dict(id=f['id'], source_name=f['source_name'], reason=vi_message(str(exc))))
                handled.add(f['id'])
                continue
            handled.add(f['id'])
            approved += 1
            if count:
                accepted_files.append(dict(id=f['id'], source_name=f['source_name'], accepted=count))
            lines.append(line(f, f['issues'] if count else []))
    finally:
        skipped += [
            dict(id=f['id'], source_name=f['source_name'], reason='Chưa duyệt: phiên duyệt bị gián đoạn')
            for f in todo
            if f['id'] not in handled
        ]
        write_record('đã kết thúc', 'Cảnh báo đã chấp nhận', lines)
    return dict(approved=approved, accepted_files=accepted_files, skipped=skipped, report=str(report))


def issue_crop_png(db_path: Path, job_id: str, finding_id: str) -> bytes:
    """PNG strip of the source page around one finding, boxed in red; the working PDF is only read."""
    from hmu.jobs import store
    import fitz

    row = get_job(db_path, job_id)
    job = Path(row['job_dir']) / 'review'
    if not row['result'].get('output') or not all(
        (job / name).is_file() for name in ('review.json', 'working_private.pdf', 'output_verification_private.json')
    ):
        raise ValueError('File này chưa có bản xử lý để xem vùng')
    with _FITZ_LOCK:
        review = store.ensure_job(job)
        _, qc, _ = current_verification(row, review['revision'])
        issues, _, _ = review_issues(row, qc)
        finding = next((f for f in issues if f['id'] == finding_id), None)
        if finding is None:
            raise ValueError('Unknown finding')
        if not finding['rects']:
            raise ValueError('Cảnh báo này không có vùng; mở trang để xem')
        with fitz.open(stream=(job / 'working_private.pdf').read_bytes(), filetype='pdf') as doc:
            page = doc[finding['page'] - 1]
            boxes = [fitz.Rect(r) for r in finding['rects']]
            for box in boxes:
                # Finding rects are in display coordinates; drawing wants unrotated ones.
                page.draw_rect(box * page.derotation_matrix, color=(1, 0, 0), width=0.7)
            clip = (
                fitz.Rect(20, min(b.y0 for b in boxes) - 14, page.rect.width - 20, max(b.y1 for b in boxes) + 14)
                & page.rect
            )
            return page.get_pixmap(dpi=100, clip=clip, alpha=False).tobytes('png')
