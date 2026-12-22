"""Hand-over of approved files: copies the verified output PDFs with manifest.json and qc.json into the destination."""

from contextlib import ExitStack
import json
import os
from pathlib import Path
import secrets
import shutil
import time

from hmu import system
from hmu.batch.store import QueueLimits, SOURCE_CHANGED, STATE_REASONS, _db, _sha, get_job, list_jobs, outdated_rows
from hmu.batch.review import _workspace_approval, current_verification, review_issues, review_lock
from hmu.errors import vi_message


def _approved_output(row, expected_revision):
    from hmu.jobs import store

    review, qc, pdf = current_verification(row, expected_revision)
    if not all(p['reviewed'] for p in review['pages']):
        raise store.ReviewError(
            'Cần duyệt tất cả trang trước khi bàn giao', pages=[p['page'] for p in review['pages'] if not p['reviewed']]
        )
    issues, _, _ = review_issues(row, qc)
    if not qc['structural_ok'] or qc['pages_checked'] != qc['pages_expected'] or any(not f['resolved'] for f in issues):
        raise ValueError('QC còn cảnh báo chưa xử lý hoặc kiểm tra thiếu trang')
    # Bound to content, not revision: a note-only save after bulk approval must not claim a page-by-page review.
    # Any marker rules out HUMAN_REVIEWED: pages stay reviewed=True after later edits although nobody saw them.
    approval = _workspace_approval(row)
    if not approval:
        status = 'HUMAN_REVIEWED'
    elif approval['content_sha256'] != qc['content_sha256']:
        status = 'BULK_THEN_EDITED'
    else:
        status = 'ACCEPTED_WARNINGS' if approval['accepted'] or approval.get('scan_pages') else 'WORKSPACE_APPROVED'
    manifest = dict(
        case_id='CASE_' + row['id'][:16],
        pages=len(review['pages']),
        source_hash=row['source_sha256'],
        output_hash=qc['pdf_sha256'],
        policy=review['policy'],
        revision=expected_revision,
        qc_status=status,
    )
    report = dict(
        pages_checked=qc['pages_checked'],
        structural_ok=qc['structural_ok'],
        verifier_fingerprint=qc['verifier_fingerprint'],
        output_hash=qc['pdf_sha256'],
        revision=expected_revision,
        human_reviewed_pages=len(review['pages']),
        adjudicated_findings=len(issues),
        status=status,
    )
    if approval:
        report.update(human_reviewed_pages=0, unverified_scan_pages=approval.get('scan_pages', []))
        if status != 'BULK_THEN_EDITED':
            report.update(approved_by=approval['reviewer'], approved_pages=len(review['pages']))
    return pdf, manifest, report


def _mark_released(con, row, released):
    con.execute(
        "UPDATE jobs SET state='READY',revision=?,result_json=?,updated=? WHERE id=?",
        (
            released['revision'],
            json.dumps({**row['result'], 'release': released}, ensure_ascii=False),
            time.time(),
            row['id'],
        ),
    )


def _unchanged_release(row, manifest):
    """The earlier hand-over of this exact output, if it is still on disk: releasing it again adds no _Copy folder."""
    prev = (row.get('result') or {}).get('release') or {}
    out = Path(prev['output']) if prev.get('output') else None
    if prev.get('revision') == manifest['revision'] and out and out.is_file() and _sha(out) == manifest['output_hash']:
        return prev
    return None


def release_job(db_path: Path, job_id: str, *, expected_revision: int, destination: Path) -> dict:
    from hmu.jobs import store
    from hmu.delivery import source_pdf_name, resolve_target_folder_with_copy

    with review_lock(db_path, job_id) as row:
        pdf, manifest, report = _approved_output(row, expected_revision)
        destination = Path(destination).resolve()
        destination.mkdir(parents=True, exist_ok=True)
        if destination.is_relative_to((Path(row['job_dir']) / 'review').resolve()):
            raise ValueError('Không bàn giao vào cache nội bộ')
        filename = source_pdf_name(row['source_name'])
        prev = _unchanged_release(row, manifest)
        if prev:
            return prev
        if row.get('target_folder'):
            target_f = Path(row['target_folder'])
            folder_name = target_f.name
            target_folder, _, _ = resolve_target_folder_with_copy(destination, folder_name, [filename])
            folder = target_folder
        else:
            folder = destination / f"{job_id}_r{expected_revision}_{manifest['output_hash'][:12]}_named"

        if folder.exists() and (folder / filename).exists():
            try:
                if (
                    json.loads((folder / 'manifest.json').read_text(encoding='utf8')) == manifest
                    and _sha(folder / filename) == manifest['output_hash']
                ):
                    released = dict(directory=str(folder), output=str(folder / filename), revision=expected_revision)
                    with _db(db_path) as con:
                        _mark_released(con, row, released)
                    return released
            except Exception:
                pass
            if not row.get('target_folder'):
                raise ValueError('Bản bàn giao hiện có không khớp; không ghi đè')

        staging = destination / f'.pending_{job_id}_{secrets.token_hex(8)}'
        staging.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copyfile(pdf, staging / filename)
            if _sha(staging / filename) != manifest['output_hash']:
                raise ValueError('Output copy hash mismatch')
            store.save_json(staging / 'manifest.json', manifest)
            store.save_json(staging / 'qc.json', report)
            if folder.exists():
                try:
                    folder.rmdir()
                except OSError:
                    pass
            staging.rename(folder)
        finally:
            if staging.exists():
                shutil.rmtree(staging)
        released = dict(directory=str(folder), output=str(folder / filename), revision=expected_revision)
        with _db(db_path) as con:
            _mark_released(con, row, released)
        return released


def _blocking_issues(db_path, candidate):
    """Unresolved QC warnings of one blocked file as [{page, kind, reason}] (no finding text), best effort."""
    from hmu.jobs import store

    if candidate['state'] not in {'NEEDS_REVIEW', 'READY'}:
        return []
    try:
        row = get_job(db_path, candidate['id'])
        review = store.ensure_job(Path(row['job_dir']) / 'review')
        _, qc, _ = current_verification(row, review['revision'])
        issues, _, _ = review_issues(row, qc)
    except (OSError, ValueError, RuntimeError, KeyError):
        return []
    return [
        dict(page=i['page'], kind=i['kind'], reason=i.get('reason', 'unreadable_page'))
        for i in issues
        if not i['resolved']
    ]


def _merge_loose_release(staging, dest, manifests, reports, *, replace_cases=False):
    """Move staged loose PDFs into dest and add them to dest's manifest/qc lists (the patient folders keep theirs).

    replace_cases: a file written again drops its earlier qc entry too (skip-existing hand-over of a deleted file).
    """
    from hmu.jobs import store

    for name, entries in (('manifest.json', manifests), ('qc.json', reports)):
        try:
            old = json.loads((dest / name).read_text(encoding='utf8'))['files']
        except (OSError, ValueError, KeyError, TypeError):
            old = []
        if name == 'manifest.json':
            new_files = {e['file'] for e in entries}
            old = [e for e in old if e.get('file') not in new_files]
        elif replace_cases:
            new_cases = {e['case_id'] for e in entries}
            old = [e for e in old if e.get('case_id') not in new_cases]
        store.save_json(staging / name, dict(files=old + entries))
    # Not rglob('*.pdf'): that ignores case on Windows only, so on Linux 'SCAN1.PDF' stayed in staging and was deleted with it.
    for f in sorted(p for p in staging.rglob('*') if p.suffix.lower() == '.pdf'):
        out = dest / f.relative_to(staging)
        out.parent.mkdir(parents=True, exist_ok=True)
        os.replace(f, out)
    for name in ('manifest.json', 'qc.json'):
        os.replace(staging / name, dest / name)


def _release_group(row, scopes):
    """(patient folder name, sub-folder path inside it) a released row is filed under."""
    from hmu.delivery import deid_key

    src = Path(row['source_path']).resolve()
    if row.get('target_folder'):
        p_name = Path(row['target_folder']).name
        # Keep sub-folders inside the patient folder ("<id>_<TÊN>/Phiếu/x.pdf") instead of flattening.
        key = deid_key(p_name)  # the destination folder may spell the name in another case or Unicode form
        home = next((a for a in src.parents[1:] if deid_key(a.name) == key), None)
        return p_name, src.parent.relative_to(home) if home else Path()
    p_name = None
    for p, directory in scopes:
        if directory and src.is_relative_to(p):
            rel = src.relative_to(p)
            p_name = rel.parts[0] if len(rel.parts) > 1 else p.name
            break
        elif not directory and src == p:
            p_name = p.parent.name
            break
    return p_name or src.parent.name, Path()


def _existing_group_folder(dest, group_name):
    """The folder of dest that deid_key equates with group_name (other case / Unicode form), else dest/group_name."""
    from hmu.delivery import deid_key

    if dest.is_dir():
        key = deid_key(group_name)
        for child in dest.iterdir():
            if child.is_dir() and deid_key(child.name) == key:
                return child.resolve()
    return (dest / group_name).resolve()


def release_folder(db_path, paths, destination, *, skip_existing=False):
    """Hand over every approved file of the paths below destination.

    skip_existing (workspace Data_Deidentified): a file whose "<patient folder>/<sub folder>/<name>" is already there is
    not written again and never gets a "_CopyN" folder; the rest joins the folder that exists. Such files come back
    in "already". In both modes a source replaced on disk is never written from its old row: the row that holds the
    current content stands for the file, and without one the file is reported as pending.
    """
    from hmu.jobs import store
    from collections import Counter
    from hmu.delivery import (
        source_pdf_name,
        resolve_target_folder_with_copy,
        staging_folder_for,
        check_export_path_length,
        deid_key,
        index_deidentified,
    )

    if (
        not isinstance(paths, list)
        or not 1 <= len(paths) <= QueueLimits.MAX_BULK_ITEMS
        or any(not isinstance(p, str) or not p.strip().strip('"') for p in paths)
    ):
        raise ValueError('Nhập đường dẫn PDF/thư mục cần xuất')
    if not isinstance(destination, (str, Path)) or not str(destination).strip().strip('"'):
        raise ValueError('Nhập thư mục nhận PDF đã duyệt')
    roots = [Path(p.strip().strip('"')).resolve(strict=True) for p in paths]
    dest = Path(str(destination).strip().strip('"')).resolve()
    queue = Path(db_path).resolve().parent
    if dest.is_relative_to(queue) and not dest.is_relative_to(queue / 'delivered'):
        raise ValueError('Không xuất nhóm vào dữ liệu làm việc nội bộ')
    scopes = [(p, p.is_dir()) for p in roots]
    if any(dest.is_relative_to(p if directory else p.parent) for p, directory in scopes):
        raise ValueError('Chọn thư mục nhận nằm ngoài thư mục nguồn để tránh xử lý lại đầu ra')
    rows = [
        r
        for r in list_jobs(db_path, details=False)
        if any(
            Path(r['source_path']) == p or (directory and Path(r['source_path']).is_relative_to(p))
            for p, directory in scopes
        )
    ]
    if not rows:
        raise ValueError('Không có mục trong hàng đợi thuộc đường dẫn đã nhập')
    pending = []
    approved = []
    exported = []
    already = []
    comparisons = []
    released_info = {}
    target_folders_created = []
    existing = index_deidentified(dest)['files'] if skip_existing else set()
    outdated = outdated_rows(rows)
    replaced = {r['source_path'] for r in rows if r['id'] in outdated}

    with ExitStack() as locks:
        for candidate in rows:
            if outdated.get(candidate['id']):
                continue  # a newer row of the same file holds what is on disk now
            changed = candidate['id'] in outdated
            g, sub = _release_group(candidate, scopes)
            rel = sub / candidate['source_name'] if g == dest.name else Path(g) / sub / candidate['source_name']
            if skip_existing:
                if deid_key(rel.as_posix()) in existing:
                    # No lock, no QC: a file edited after its export (not READY) is flagged so the UI can warn about the old copy.
                    # The copy there came from older content: replaced on disk, or re-queued and not finished yet.
                    source_changed = changed or (candidate['source_path'] in replaced and candidate['state'] != 'READY')
                    already.append(
                        dict(
                            id=candidate['id'],
                            source_name=candidate['source_name'],
                            rel=rel.as_posix(),
                            target=str(dest / rel),
                            stale=source_changed or candidate['state'] != 'READY',
                            state=candidate['state'],
                            source_changed=source_changed,
                        )
                    )
                    continue
            try:
                if changed:
                    raise ValueError(SOURCE_CHANGED)
                if candidate['state'] == 'DUPLICATE':
                    # Say where the original is: it may sit in another patient's folder and is exported only there.
                    try:
                        original = Path(get_job(db_path, candidate['duplicate_of'])['source_path'])
                        where = str(original.relative_to(original.parents[1]))
                    except (KeyError, ValueError, TypeError, IndexError):
                        where = 'một file khác'
                    raise ValueError(
                        'Trùng nội dung với '
                        + where
                        + '; chỉ bản gốc được xuất. Nếu cần ở cả hai folder, chép tay bản đã xuất.'
                    )
                if candidate['state'] not in {'NEEDS_REVIEW', 'READY'}:
                    raise ValueError(STATE_REASONS.get(candidate['state'], 'Đang xử lý; chờ PDF và QC hoàn tất'))
                row = locks.enter_context(review_lock(db_path, candidate['id']))
                review = store.ensure_job(Path(row['job_dir']) / 'review')
                pdf, manifest, report = _approved_output(row, review['revision'])
                name = source_pdf_name(row['source_name'])
                approved.append((row, pdf, manifest, report, name))
            except (OSError, ValueError, RuntimeError, KeyError) as exc:
                where = getattr(exc, 'where', None) or {}
                pending.append(
                    dict(
                        id=candidate['id'],
                        source_name=candidate['source_name'],
                        rel=rel.as_posix(),
                        reason=vi_message(str(exc), where),
                        issues=_blocking_issues(db_path, candidate),
                        where={**where, 'file': candidate['source_name']},
                    )
                )

        if approved:
            groups = {}
            for item in approved:
                p_name, sub = _release_group(item[0], scopes)
                groups.setdefault(p_name, []).append((*item, sub))

            # Plan and check every group first: a path Windows cannot hold must stop the export before any group is released.
            plans = []
            for group_name, group_items in groups.items():
                name_counts = Counter((sub / name).as_posix().casefold() for _, _, _, _, name, sub in group_items)
                # PDFs lying directly in Data_Root go straight into Data_Deidentified, beside the patient folders.
                loose = group_name == dest.name
                rel_paths = []
                for row, _, _, _, name, sub in group_items:
                    rel_path = sub / name
                    if name_counts[rel_path.as_posix().casefold()] > 1 or (loose and (dest / rel_path).exists()):
                        rel_path = sub / row['id'] / name
                    rel_paths.append(rel_path)
                staging_parent = dest.parent if loose else dest
                staging = staging_folder_for(staging_parent)
                check_export_path_length([dest if loose else dest / group_name, staging], rel_paths)
                plans.append((group_name, group_items, loose, rel_paths, staging_parent, staging))
            planned = []
            for group_name, group_items, loose, rel_paths, staging_parent, staging in plans:
                if loose:
                    target_folder, copied, copied_from = dest, False, None
                elif skip_existing:
                    target_folder, copied, copied_from = _existing_group_folder(dest, group_name), False, None
                else:
                    expected_names = [name for _, _, _, _, name, _ in group_items]
                    target_folder, copied, copied_from = resolve_target_folder_with_copy(
                        dest, group_name, expected_names
                    )
                check_export_path_length([target_folder], rel_paths)  # a "_CopyN" folder name is a little longer
                if copied:
                    comparisons.append(
                        {
                            "source_folder": group_name,
                            "target_folder": str(target_folder),
                            "copied_from": copied_from,
                        }
                    )
                planned.append((group_items, loose, rel_paths, staging_parent, staging, target_folder))

            for group_items, loose, rel_paths, staging_parent, staging, target_folder in planned:
                staging_parent.mkdir(parents=True, exist_ok=True)
                staging.mkdir(parents=True, exist_ok=True)
                try:
                    group_manifests = []
                    group_reports = []
                    group_exported = []
                    for (row, pdf, manifest, report, name, sub), rel_path in zip(group_items, rel_paths):
                        target_file = staging / rel_path
                        target_file.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(pdf, target_file)
                        if _sha(target_file) != manifest['output_hash']:
                            raise ValueError('Output copy hash mismatch')
                        group_manifests.append({**manifest, 'file': rel_path.as_posix()})
                        group_reports.append({**report, 'case_id': manifest['case_id']})
                        group_exported.append((row, manifest, target_folder / rel_path))

                    if loose:
                        _merge_loose_release(staging, dest, group_manifests, group_reports)
                    elif skip_existing and target_folder.is_dir() and any(target_folder.iterdir()):
                        _merge_loose_release(staging, target_folder, group_manifests, group_reports, replace_cases=True)
                    else:
                        store.save_json(staging / 'manifest.json', dict(files=group_manifests))
                        store.save_json(staging / 'qc.json', dict(files=group_reports))
                        if target_folder.exists():
                            try:
                                target_folder.rmdir()
                            except OSError:
                                pass
                        staging.rename(target_folder)

                    for row, manifest, out_p in group_exported:
                        exported.append(dict(id=row['id'], output=str(out_p)))
                        released_info[row['id']] = dict(
                            directory=str(target_folder),
                            output=str(out_p),
                            revision=manifest['revision'],
                        )
                    target_folders_created.append(target_folder)
                    # Mark each group as soon as it is on disk: a later group failing must not leave it unrecorded.
                    with _db(db_path) as con:
                        for row, manifest, _ in group_exported:
                            _mark_released(con, row, released_info[row['id']])
                finally:
                    if (
                        staging.exists()
                        and staging.resolve().parent == staging_parent
                        and not staging.is_symlink()
                        and not system.is_junction(staging)
                    ):
                        shutil.rmtree(staging)

    folder = (
        target_folders_created[0] if len(target_folders_created) == 1 else (dest if target_folders_created else None)
    )
    return dict(
        directory=str(folder) if folder else None,
        exported=exported,
        pending=pending,
        comparisons=comparisons,
        already=already,
    )
