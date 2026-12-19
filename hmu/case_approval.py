"""Duyệt cả ca (Ca đang mở): duyệt mọi trang của các file trong một ca thư mục sau khi người duyệt xem danh sách."""

import hashlib
import json
from pathlib import Path

from hmu import batch
from hmu.detect import page_rules
from hmu.jobs import store
from hmu.errors import vi_message

CATEGORIES = ('READY_TO_APPROVE', 'NEEDS_EYE', 'APPROVED')


def _scan_pages(job: Path, review: dict) -> list:
    """Pages a person has not approved that look like scans/photos (same rule as the workspace approval, batch.py)."""
    import fitz

    job = Path(job)
    with fitz.open(job / 'working_private.pdf') as doc:
        return [
            pn
            for pn, page in enumerate(doc, 1)
            if not review['pages'][pn - 1].get('reviewed')
            and review['pages'][pn - 1].get('scan_mode') != 'FULL_MASK'
            and page_rules.is_scan_page(
                page, json.loads((job / 'analysis_private' / f'{pn}.json').read_text(encoding='utf8'))['native_length']
            )
        ]


def _items(owner: Path):
    """(manifest item, resolved sub-job dir) of every file; a sub-job outside the case is refused."""
    owner = Path(owner).resolve()
    manifest = json.loads((owner / 'case_manifest.json').read_text(encoding='utf-8'))
    for item in manifest['files']:
        job = (owner / item['sub_job']).resolve()
        if not job.is_relative_to(owner) or job == owner:
            raise ValueError('Invalid sub-job path')
        yield item, job


def case_summary(owner: Path) -> dict:
    """What 'Duyệt cả ca' would do. Never carries finding text (PHI): only counts, names and page numbers."""
    files = []
    for item, job in _items(owner):
        with batch._FITZ_LOCK:
            review = store.ensure_job(job)
            unreviewed = sum(not p.get('reviewed') for p in review['pages'])
            scans = _scan_pages(job, review) if unreviewed else []
        files.append(
            dict(
                index=item['index'],
                name=item['source_name'],
                job_id=review['job_id'],
                revision=review['revision'],
                pages=len(review['pages']),
                unreviewed=unreviewed,
                scan_pages=scans,
                unselected=sum(not q.get('selected') for p in review['pages'] for q in p.get('proposals', [])),
                category='APPROVED' if not unreviewed else 'NEEDS_EYE' if scans else 'READY_TO_APPROVE',
            )
        )
    signature = sorted(
        ([f['index'], f['job_id'], f['revision'], f['unreviewed'], f['scan_pages'], f['category']] for f in files),
        key=lambda s: str(s[0]),
    )
    return dict(
        digest=hashlib.sha256(json.dumps(signature).encode()).hexdigest(),
        counts={c: sum(f['category'] == c for f in files) for c in CATEGORIES},
        files=files,
    )


def approve_case(owner: Path, *, reviewer, consent, digest) -> dict:
    """Approve every page of each file without unseen scan pages; the digest proves the list shown is the list approved."""
    reviewer = ' '.join(reviewer.split()) if isinstance(reviewer, str) else ''
    if consent is not True or len(reviewer) < 2:
        raise ValueError('Phải tích đồng ý và ghi tên người duyệt')
    info = case_summary(owner)
    if digest != info['digest']:
        raise ValueError('Danh sách file trong ca đã thay đổi; xem lại danh sách rồi xác nhận lại')
    todo = [f for f in info['files'] if f['category'] == 'READY_TO_APPROVE']
    scans = [
        dict(index=f['index'], source_name=f['name'], reason=batch.SCAN_PAGES_REASON)
        for f in info['files']
        if f['category'] == 'NEEDS_EYE'
    ]
    if not todo:
        raise ValueError(batch.SCAN_PAGES_REASON if scans else 'Không có file nào cần duyệt trong ca')
    jobs = {item['index']: job for item, job in _items(owner)}
    approved, skipped = 0, []
    # shortcut: duyệt tuần tự trong request; ca ~90 file chậm thì chuyển run_task bất đồng bộ
    for f in todo:
        try:
            with batch._FITZ_LOCK:
                store.approve_all_pages(jobs[f['index']])
            approved += 1
        except (OSError, ValueError, RuntimeError, KeyError) as exc:
            skipped.append(dict(index=f['index'], source_name=f['name'], reason=vi_message(str(exc))))
    return dict(approved=approved, skipped=skipped, scan_skipped=scans, already=info['counts']['APPROVED'])
