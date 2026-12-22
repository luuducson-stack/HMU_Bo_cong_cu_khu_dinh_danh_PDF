"""Review routes: the page and its assets, open/upload a PDF or folder, save the review, export, session."""

import json
import math
import re
import secrets
import unicodedata
from pathlib import Path

from hmu import REPO_ROOT, batch
from hmu.delivery import export_reviewed_folder, get_workspace_config, preclone_patient_folders
from hmu.detect.pipeline import prepare, prepare_case
from hmu.detect.recognizers import _strip_accents, extract_case_seeds
from hmu.jobs.audit import generate_audit_markdown
from hmu.jobs.store import approve_all_pages, save_json
from hmu.pdf.export import export, export_case
from hmu.pdf.files import by_extension
from hmu.web.http import Reply
from hmu.web.state import Conflict
from ui.build_review import review_js

_WORKSPACE_ROOTS = [
    Path(r"D:\Workspaces\10TB_User3"),
    Path(r"D:\Workspaces\10TB_User2"),
    Path(r"D:\Workspaces\Database (Test-Case1)"),
    Path(r"D:\Workspaces\Database"),
    Path(r"D:\Workspaces\Database (Root)"),
]


def _find_original_in_workspace(filename: str) -> Path | None:
    if not filename:
        return None
    fname_nfc = unicodedata.normalize('NFC', filename.strip())
    stem_nfc = Path(fname_nfc).stem
    fold_name = _strip_accents(fname_nfc.lower())
    m_id = re.match(r'^(\d{8,12}|BA\d{6,12})\b', fname_nfc, re.I)
    lead_id = m_id.group(1).lower() if m_id else None

    # 1. Fast check in common BVQT / DHYHN / BV71 pdf directories
    fast_Parents = []
    for wroot in _WORKSPACE_ROOTS:
        if not wroot.exists():
            continue
        for sub in (
            wroot / "HH" / "pdf",
            wroot / "3.BVQT" / "HH" / "pdf",
            wroot / "1.DHYHN",
            wroot / "2.BV71",
        ):
            if sub.is_dir():
                fast_Parents.append(sub)
        for child in wroot.iterdir():
            if child.is_dir() and (child / "pdf").is_dir():
                fast_Parents.append(child / "pdf")

    for pdir in fast_Parents:
        direct = pdir / stem_nfc / fname_nfc
        if direct.is_file():
            return direct
        direct2 = pdir / fname_nfc
        if direct2.is_file():
            return direct2
        for item in pdir.iterdir():
            item_fold = _strip_accents(item.name.lower())
            if item_fold == fold_name and item.is_file():
                return item
            if lead_id and item_fold.startswith(lead_id):
                if item.is_dir():
                    pdfs = by_extension(item.glob("*"), ".pdf")
                    if pdfs:
                        return pdfs[0]
                elif item.is_file() and item.suffix.lower() == ".pdf":
                    return item

    # 2. Fallback rglob in Database (Test-Case1)
    db_root = Path(r"D:\Workspaces\Database (Test-Case1)")
    if db_root.exists():
        for match in db_root.rglob(fname_nfc):
            if match.is_file():
                return match
    return None


def _resolve_local_path(raw_path: str) -> Path:
    s = raw_path.strip().strip('"').strip("'").rstrip('\\/')
    if not s:
        raise ValueError('Vui lòng nhập đường dẫn tệp PDF hoặc thư mục ca bệnh')
    for form in ('NFC', 'NFD'):
        cand = Path(unicodedata.normalize(form, s))
        if cand.exists():
            return cand.resolve()

    p = Path(unicodedata.normalize('NFC', s))
    parent = p.parent
    if not parent.exists() and parent != p:
        try:
            parent = _resolve_local_path(str(parent))
        except Exception:
            parent = None

    if parent and parent.is_dir():
        target_name = p.name
        target_fold = _strip_accents(target_name.lower())
        m_id = re.match(r'^(\d{8,12}|BA\d{6,12})\b', target_name, re.I)
        lead_id = m_id.group(1).lower() if m_id else None
        want_pdf = target_name.lower().endswith('.pdf')
        id_matches = []
        for child in parent.iterdir():
            c_fold = _strip_accents(child.name.lower())
            if c_fold == target_fold:
                return child.resolve()
            if not want_pdf and c_fold == target_fold + '.pdf':
                id_matches.insert(0, child.resolve())
            elif lead_id and c_fold.startswith(lead_id):
                if (want_pdf and child.is_file() and child.suffix.lower() == '.pdf') or (
                    not want_pdf and child.is_dir()
                ):
                    id_matches.insert(0, child.resolve())
                else:
                    id_matches.append(child.resolve())
        if id_matches:
            return id_matches[0]

    found = _find_original_in_workspace(p.name)
    if found:
        if not p.name.lower().endswith('.pdf') and found.parent.name != 'pdf':
            return found.parent.resolve()
        return found.resolve()
    raise ValueError(f'Đường dẫn không tồn tại: {raw_path}')


def guard(app, queue=False):
    """No task may be running; with queue=True the batch coordinator must not be running a file either."""
    if app.progress['status'] == 'running':
        raise Conflict('Đang xử lý tác vụ. Hãy đợi hoàn tất.')
    if queue and app.batch_status()['coordinator'].get('active', 0):
        raise Conflict(
            'Máy đang chạy hàng đợi. Thêm file vào hàng đợi hoặc tạm dừng và đợi file đang chạy xong; vẫn có thể duyệt file khác.'
        )


def checked_job(app, request, req=None):
    """The open job's review, after taking its queue review lock (held until the reply is sent) and matching job_id/revision.

    `req` is the already parsed body, for a handler that needs it too.
    """
    if app.active_queue_id:
        request.operations.enter_context(batch.review_lock(app.batch_db, app.active_queue_id))
    return app.check_identity(request.json() if req is None else req)


def index(app, request):
    return Reply(200, (REPO_ROOT / 'review.html').read_bytes(), 'text/html; charset=utf-8')


def favicon(app, request):
    return Reply(204, None)


def asset(app, request):
    if request.path == '/ui/review.js':
        return Reply(200, review_js().encode('utf-8'), 'text/javascript; charset=utf-8')
    asset = REPO_ROOT / request.path.lstrip('/')
    mime = 'text/javascript' if asset.suffix == '.js' else 'text/css'
    return Reply(200, asset.read_bytes(), mime + '; charset=utf-8')


def progress(app, request):
    if request.q('task_id') != app.progress['task_id']:
        raise Conflict('Unknown or expired task')
    return dict(app.progress)


def state(app, request):
    return {'token': app.token, **app.state()}


def audit(app, request):
    d, active = request.review, app.active
    if app.progress['status'] == 'running':
        raise Conflict('Đang xử lý tác vụ; đợi hoàn tất trước khi mở audit')
    if request.q('revision') != str(d['revision']):
        raise Conflict('Review changed')
    audit = active / 'AUDIT_SUMMARY.md'
    stamp = active / 'audit_revision.txt'
    if not audit.exists() or not stamp.exists() or stamp.read_text() != str(d['revision']):
        generate_audit_markdown(active, d)
        stamp.write_text(str(d['revision']))
    return {'markdown': audit.read_text(encoding='utf-8'), 'revision': d['revision']}


def page(app, request):
    n = request.path[6:]
    if not n.isdigit() or not 1 <= int(n) <= len(request.review['pages']):
        raise ValueError('Invalid page')
    return Reply(200, (app.active / 'pages' / f'{int(n)}.png').read_bytes(), 'image/png')


def download(app, request):
    case_root = app.case_root
    owner = case_root if request.q('scope', 'file') == 'case' and case_root else app.active
    pointer = json.loads((owner / 'last_export.json').read_text(encoding='utf-8'))
    generation = (owner / 'exports' / pointer['export_id']).resolve()
    if not generation.is_relative_to((owner / 'exports').resolve()):
        raise ValueError('Invalid export')
    index = int(request.q('file_index', '1')) - 1
    if not 0 <= index < len(pointer['files']):
        raise ValueError('Invalid output index')
    filename = pointer['files'][index]['pdf']
    out = (generation / filename).resolve()
    if out.parent != generation:
        raise ValueError('Invalid output path')
    return Reply(200, out.read_bytes(), 'application/pdf')


def session_save(app, request):
    req = request.json()
    if not isinstance(req, dict):
        raise ValueError('Invalid session payload')
    updates = {}
    for k in (
        'selected_path',
        'destination',
        'study_id',
        'whole_case',
        'active_file_index',
        'active_page',
    ):
        if k in req and req[k] is not None:
            updates[k] = req[k]
    app.save_session(**updates)
    return {'saved': True, 'session': dict(app.session_meta)}


def open_source(app, request):
    """/upload (PDF bytes in the body) and /open_path (a local PDF or case folder)."""
    path, root, lock, save_session, set_progress = request.path, app.root, app.lock, app.save_session, app.set_progress
    original_name = request.original_name()
    guard(app, queue=True)
    async_mode = request.headers.get('X-HMU-Async') == '1'
    req = {} if path == '/upload' else request.json()
    sid = (
        request.headers.get('X-Study-ID', 'HMU_CASE_0001')
        if path == '/upload'
        else str(req.get('study_id', 'HMU_CASE_0001'))
    )
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', sid):
        raise ValueError('Invalid research ID')
    target = None if path == '/upload' else _resolve_local_path(str(req.get('path', '')))
    if path == '/open_path' and target:
        save_session(
            selected_path=str(target.resolve()),
            destination=req.get('destination') if req.get('destination') is not None else None,
            study_id=sid,
            whole_case=req.get('whole_case') if req.get('whole_case') is not None else None,
        )
    folder = None
    if path == '/upload':
        folder = root / (sid + '_' + secrets.token_hex(8))
        folder.mkdir(mode=0o700)
        target = folder / 'source_private.pdf'
        target.write_bytes(request.body)

    def work_open():
        nonlocal folder
        cloned_folders = []
        created_folders = []
        target_mapping = {}
        if path == '/open_path' and target:
            ws_cfg = get_workspace_config(root)
            dest_root = None
            data_root = None
            if req.get('destination'):
                dest_root = Path(str(req['destination']).strip().strip('"'))
            elif ws_cfg and ws_cfg.get('data_deidentified'):
                dest_root = Path(ws_cfg['data_deidentified'])
                if ws_cfg.get('data_root'):
                    data_root = Path(ws_cfg['data_root'])
            if dest_root:
                pc_res = preclone_patient_folders([target], dest_root, data_root=data_root)
                cloned_folders = pc_res.get('cloned_folders', [])
                created_folders = pc_res.get('created_folders', [])
                target_mapping = pc_res.get('mappings', {})

        def _on_case_file_prepared(c_root, sub_job, idx, total):
            with lock:
                if app.case_root != c_root or app.active is None or not app.active.is_relative_to(c_root):
                    app.case_root = c_root
                    app.active = sub_job
                    app.active_queue_id = None
                save_session(
                    selected_path=str(target.resolve()),
                    destination=req.get('destination') if req.get('destination') is not None else None,
                    study_id=sid,
                    whole_case=req.get('whole_case') if req.get('whole_case') is not None else None,
                )

        reused = (
            app.find_reusable_open_path(target) if path == '/open_path' and not req.get('force_reprepare') else None
        )
        if reused:
            new_case, new_active, is_complete = reused
            if not is_complete and new_case is not None:
                manifest = prepare_case(
                    target,
                    new_case,
                    study_id=sid,
                    progress_cb=set_progress,
                    resume=True,
                    on_file_prepared=_on_case_file_prepared,
                )
                if not new_active or not (new_active / 'review.json').is_file():
                    new_active = new_case / manifest['files'][0]['sub_job']
        else:
            if folder is None:
                folder = root / (sid + '_' + secrets.token_hex(8))
                folder.mkdir(mode=0o700)
            if target.is_dir():
                manifest = prepare_case(
                    target,
                    folder / 'case',
                    study_id=sid,
                    progress_cb=set_progress,
                    resume=False,
                    on_file_prepared=_on_case_file_prepared,
                )
                new_case = folder / 'case'
                new_active = new_case / manifest['files'][0]['sub_job']
            else:
                new_case = None
                new_active = folder / 'review'
                external = None
                if path == '/upload' and original_name:
                    original = _find_original_in_workspace(original_name)
                    if original:
                        external = extract_case_seeds(original)
                prepared = prepare(
                    target,
                    new_active,
                    sid,
                    external_seeds=external,
                    progress_cb=set_progress,
                    source_name=original_name if path == '/upload' else None,
                )
                if path == '/open_path':
                    prepared['source_path'] = str(target.resolve())
                    if target_mapping.get(str(target.resolve())):
                        prepared['target_folder'] = target_mapping[str(target.resolve())]
                    save_json(new_active / 'review.json', prepared)
                elif path == '/upload' and original_name.lower().endswith('.pdf'):
                    prepared['original_name'] = original_name
                    save_json(new_active / 'review.json', prepared)
        if new_case and (new_case / 'case_manifest.json').is_file():
            mf_path = new_case / 'case_manifest.json'
            try:
                mf_data = json.loads(mf_path.read_text(encoding='utf-8'))
                for f in mf_data.get('files', []):
                    full_f = str((target / f['source_name']).resolve()) if target.is_dir() else str(target.resolve())
                    if full_f in target_mapping:
                        f['target_folder'] = target_mapping[full_f]
                if cloned_folders:
                    mf_data['target_folder'] = cloned_folders[0]
                elif target_mapping:
                    mf_data['target_folder'] = next(iter(target_mapping.values()))
                save_json(mf_path, mf_data)
            except Exception:
                pass
        with lock:
            app.active = new_active
            app.case_root = new_case
            app.active_queue_id = None
            app.validated_jobs.clear()
            if path == '/open_path' and target:
                save_session(
                    selected_path=str(target.resolve()),
                    destination=req.get('destination') if req.get('destination') is not None else None,
                    study_id=sid,
                    whole_case=req.get('whole_case') if req.get('whole_case') is not None else None,
                    active_page=1 if not reused else None,
                )
            else:
                save_session(active_page=1)
            cur_state = app.state()
            cur_state['cloned_folders'] = cloned_folders
            cur_state['created_folders'] = created_folders
            return cur_state

    return app.run_task(
        async_mode,
        work_open,
        stage='PREPARE',
        source_file=original_name or (target.name if target else None),
    )


def select_file(app, request):
    guard(app)
    checked_job(app, request)
    req = request.json()
    case_root = app.case_root
    if not case_root:
        raise ValueError('Not a case')
    manifest = json.loads((case_root / 'case_manifest.json').read_text(encoding='utf-8'))
    items = [x for x in manifest['files'] if x['index'] == req.get('file_index')]
    if len(items) != 1:
        raise ValueError('Invalid file index')
    selected = (case_root / items[0]['sub_job']).resolve()
    if not selected.is_relative_to(case_root):
        raise ValueError('Invalid sub-job')
    manifest['active_sub_job'] = items[0]['sub_job']
    save_json(case_root / 'case_manifest.json', manifest)
    app.active = selected
    app.save_session(active_file_index=int(items[0]['index']), active_page=1)
    return app.state()


def save(app, request):
    """/save (every page) and /save_page (one page)."""
    path, save_session, active_queue_id, batch_db = request.path, app.save_session, app.active_queue_id, app.batch_db
    guard(app)
    req = request.json()
    current = checked_job(app, request, req)
    job = app.active
    # `current` was just read from disk for this request alone, so it is edited in place; nothing is written unless every page passes.
    from hmu.qc import content_digest

    ready = bool(active_queue_id) and batch.get_job(batch_db, active_queue_id)['state'] == 'READY'
    before = content_digest(current) if ready else None
    updated = current
    pages = req.get('pages') if path == '/save' else [req]
    if path == '/save' and (not isinstance(pages, list) or len(pages) != len(current['pages'])):
        raise ValueError('Page count mismatch')
    if path == '/save' and [x['page'] for x in pages] != [x['page'] for x in current['pages']]:
        raise ValueError('Page order mismatch')
    for src in pages:
        n = src['page']
        if type(n) != int or not 1 <= n <= len(updated['pages']):
            raise ValueError('Invalid page')
        dst = updated['pages'][n - 1]
        selections = src.get('selections', src.get('proposals', []))
        if len(selections) != len(dst['proposals']) or [x['id'] for x in selections] != [
            x['id'] for x in dst['proposals']
        ]:
            raise ValueError('Finding identity differs')
        rects = src['manual_rects']
        if not isinstance(rects, list):
            raise ValueError('Invalid rectangles')
        for r in rects:
            if len(r) != 4 or any(type(v) not in (int, float) or not math.isfinite(v) for v in r):
                raise ValueError('Invalid rectangle')
            if not 0 <= r[0] < r[2] <= dst['width'] or not 0 <= r[1] < r[3] <= dst['height']:
                raise ValueError('Rectangle outside page')
        if type(src['reviewed']) != bool:
            raise ValueError('Invalid reviewed value')
        dst.update(reviewed=src['reviewed'], manual_rects=rects, note=str(src.get('note', '')))
        for x, y in zip(selections, dst['proposals']):
            if type(x['selected']) != bool:
                raise ValueError('Invalid selection')
            y['selected'] = x['selected']
    updated['revision'] += 1
    save_json(job / 'review.json', updated)
    if path == '/save_page':
        save_session(active_page=int(req['page']))
    else:
        save_session()
    if active_queue_id:
        row = batch.get_job(batch_db, active_queue_id)
        # Only page-reviewed flags/notes changed on a delivered file: its output is still valid, keep it delivered.
        if not (row['state'] == 'READY' and before is not None and content_digest(updated) == before):
            batch.set_stage_result(
                batch_db,
                active_queue_id,
                expected_state=row['state'],
                result={
                    **row['result'],
                    'state': 'NEEDS_REVIEW',
                    'revision': updated['revision'],
                    'reviewed_pages': sum(1 for x in updated['pages'] if x['reviewed']),
                },
            )
    return {'saved': True, 'revision': updated['revision']}


def approve_all(app, request):
    active_queue_id, batch_db = app.active_queue_id, app.batch_db
    guard(app)
    current = checked_job(app, request)
    job = app.active
    updated = approve_all_pages(job)
    if updated.get('revision', 0) <= current['revision']:
        updated['revision'] = current['revision'] + 1
        save_json(job / 'review.json', updated)
    app.save_session()
    if active_queue_id:
        row = batch.get_job(batch_db, active_queue_id)
        batch.set_stage_result(
            batch_db,
            active_queue_id,
            expected_state=row['state'],
            result={**row['result'], 'reviewed_pages': len(updated['pages'])},
        )
    return {'review': updated}


def export_folder(app, request):
    guard(app, queue=True)
    async_mode = request.headers.get('X-HMU-Async') == '1'
    checked_job(app, request)
    req = request.json()
    job, captured_case, root, set_progress = app.active, app.case_root, app.root, app.set_progress
    if app.active_queue_id:
        raise ValueError('Dùng chức năng xuất thư mục trong hàng đợi cho hồ sơ này')
    destination = req.get('destination')

    def work_export_folder():
        return export_reviewed_folder(captured_case or job, destination, internal_root=root, progress_cb=set_progress)

    return app.run_task(async_mode, work_export_folder, stage='EXPORT')


def export_job(app, request):
    """/export: draft or final PDF of the open file, or of the whole open case."""
    guard(app, queue=True)
    async_mode = request.headers.get('X-HMU-Async') == '1'
    checked_job(app, request)
    req = request.json()
    job, captured_case, set_progress = app.active, app.case_root, app.set_progress
    if app.active_queue_id:
        raise ValueError('Dùng Xuất lại và kiểm PDF hoặc Bàn giao trong hàng đợi')
    draft = req.get('draft', False)
    scope = req.get('scope', 'file')
    if type(draft) is not bool:
        raise ValueError('Invalid draft value')
    if scope not in {'file', 'case'}:
        raise ValueError('Invalid export scope')
    if scope == 'case' and not captured_case:
        raise ValueError('Not a case')

    def work_export():
        if scope == 'case':
            result = export_case(captured_case, draft=draft, approve_all=False, progress_cb=set_progress)
            return {
                **result,
                'file': Path(result['outputs'][0]).name,
                'scope': 'case',
                'directory': result['output_dir'],
            }
        out, qc = export(job, draft=draft, progress_cb=set_progress)
        return {'file': out.name, 'qc': qc, 'directory': str(out.parent), 'scope': 'file'}

    return app.run_task(async_mode, work_export, stage='EXPORT')
