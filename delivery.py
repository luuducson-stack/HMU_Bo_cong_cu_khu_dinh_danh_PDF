"""Publish completed PDF folders and export a reviewed local case."""

from contextlib import contextmanager
import json
import os
from pathlib import Path, PureWindowsPath
import re
import secrets
import shutil
import sys
import time
import unicodedata

import engine
from batch_runtime import is_junction
from error_pipeline import vi_message
from engine import export, save_json

_WINDOWS_RESERVED_NAMES = {
    'CON',
    'PRN',
    'AUX',
    'NUL',
    'COM1',
    'COM2',
    'COM3',
    'COM4',
    'COM5',
    'COM6',
    'COM7',
    'COM8',
    'COM9',
    'LPT1',
    'LPT2',
    'LPT3',
    'LPT4',
    'LPT5',
    'LPT6',
    'LPT7',
    'LPT8',
    'LPT9',
}


def is_valid_workspace_name(name: str) -> bool:
    if not isinstance(name, str) or not name.strip():
        return False
    trimmed = name.strip()
    if trimmed in {'.', '..'} or '..' in trimmed:
        return False
    if re.search(r'[<>:"/\\|?*\x00-\x1f]', trimmed):
        return False
    if trimmed.endswith('.') or trimmed.endswith(' '):
        return False
    base = trimmed.split('.')[0].upper()
    if base in _WINDOWS_RESERVED_NAMES:
        return False
    return True


def resolve_desktop_path(override_base: Path | None = None) -> Path:
    if override_base is not None:
        return Path(override_base).resolve()
    env_desktop = os.environ.get("HMU_DESKTOP_PATH")
    if env_desktop:
        return Path(env_desktop).resolve()

    if os.name == 'nt' or sys.platform == 'win32':
        # 1. Windows Shell SHGetKnownFolderPath (FOLDERID_Desktop: {B4BFCC3A-DB2C-424C-B029-7FE99A87C641})
        try:
            import ctypes
            from ctypes import wintypes

            class GUID(ctypes.Structure):
                _fields_ = [
                    ("Data1", wintypes.DWORD),
                    ("Data2", wintypes.WORD),
                    ("Data3", wintypes.WORD),
                    ("Data4", wintypes.BYTE * 8),
                ]

            desktop_guid = GUID(
                0xB4BFCC3A, 0xDB2C, 0x424C, (wintypes.BYTE * 8)(0xB0, 0x29, 0x7F, 0xE9, 0x9A, 0x87, 0xC6, 0x41)
            )
            p_path = wintypes.LPWSTR()
            if (
                ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(desktop_guid), 0, None, ctypes.byref(p_path))
                == 0
            ):
                if p_path.value:
                    val = Path(p_path.value).resolve()
                    ctypes.windll.ole32.CoTaskMemFree(p_path)
                    return val
        except Exception:
            pass

        # 2. OneDrive environment variables
        for env_key in ('OneDriveCommercial', 'OneDriveConsumer', 'OneDrive', 'ONEDRIVE'):
            od = os.environ.get(env_key)
            if od:
                cand = Path(od) / 'Desktop'
                if cand.is_dir():
                    return cand.resolve()

        # 3. USERPROFILE fallback
        userprofile = os.environ.get('USERPROFILE')
        if userprofile:
            od_cand = Path(userprofile) / 'OneDrive' / 'Desktop'
            if od_cand.is_dir():
                return od_cand.resolve()
            dt_cand = Path(userprofile) / 'Desktop'
            if dt_cand.is_dir():
                return dt_cand.resolve()

    home = Path.home()
    if (home / 'Desktop').is_dir():
        return (home / 'Desktop').resolve()
    return home / 'Desktop'


def init_desktop_workspace(workspace_name: str, *, internal_root: Path, desktop_base: Path | None = None) -> dict:
    if not isinstance(workspace_name, str) or not workspace_name.strip():
        raise ValueError('Vui lòng nhập tên Workspace')
    name = workspace_name.strip()
    if not is_valid_workspace_name(name):
        raise ValueError(f'Tên Workspace không hợp lệ: {name}')

    desktop = resolve_desktop_path(desktop_base)
    workspace_dir = desktop / name
    data_root = workspace_dir / 'Data_Root'
    data_deidentified = workspace_dir / 'Data_Deidentified'

    data_root.mkdir(parents=True, exist_ok=True)
    data_deidentified.mkdir(parents=True, exist_ok=True)

    config = {
        'workspace_name': name,
        'workspace_dir': str(workspace_dir.resolve()),
        'data_root': str(data_root.resolve()),
        'data_deidentified': str(data_deidentified.resolve()),
    }

    internal_root = Path(internal_root).resolve()
    internal_root.mkdir(parents=True, exist_ok=True)
    cfg_file = internal_root / 'workspace_config.json'
    save_json(cfg_file, config)
    return config


def get_workspace_config(internal_root: Path) -> dict | None:
    p = Path(internal_root).resolve()
    candidates = (
        p / 'workspace_config.json',
        p / 'HMU_JOBS' / 'workspace_config.json',
        p / 'jobs' / 'workspace_config.json',
        p.parent / 'workspace_config.json',
        p.parent / 'jobs' / 'workspace_config.json',
    )
    for cand in candidates:
        if cand.is_file():
            try:
                return json.loads(cand.read_text(encoding='utf-8'))
            except Exception:
                pass
    return None


def preclone_patient_folders(input_paths: list[Path], destination_root: Path, *, data_root: Path | None = None) -> dict:
    destination_root = Path(destination_root).resolve()
    destination_root.mkdir(parents=True, exist_ok=True)
    resolved_data_root = Path(data_root).resolve() if data_root is not None else None

    norm_paths = [Path(p).resolve() for p in (input_paths if isinstance(input_paths, (list, tuple)) else [input_paths])]

    if resolved_data_root is None:
        for p in norm_paths:
            if p.is_dir() and p.name == 'Data_Root':
                resolved_data_root = p
                break

    cloned_folders = set()
    created = set()
    mappings = {}
    # A folder that already goes by this name in another case or Unicode form (NFD from a Mac) is reused, not doubled.
    known = {deid_key(c.name): c.resolve() for c in destination_root.iterdir() if c.is_dir()}

    def _folder_for(name: str) -> Path:
        target = destination_root if not name else known.get(deid_key(name))
        if target is None:
            target = known[deid_key(name)] = (destination_root / name).resolve()
            target.mkdir(parents=True, exist_ok=True)
            created.add(str(target))
        cloned_folders.add(str(target))
        return target

    def _discover_pdfs(folder: Path) -> list[Path]:
        excluded = {'hmu_jobs', '.git', '.venv', 'exports', '.export_staging', 'data_deidentified'}
        result = []
        for directory, children, files in os.walk(folder, followlinks=False):
            children[:] = [
                n for n in sorted(children) if n.lower() not in excluded and not Path(directory, n).is_symlink()
            ]
            for name in sorted(files):
                p = Path(directory, name)
                if p.suffix.lower() == '.pdf' and not p.is_symlink() and p.resolve().is_relative_to(folder):
                    result.append(p.resolve())
        return result

    # Folders are made per PDF found, so a case without any PDF gets none.
    for item in norm_paths:
        if not item.exists():
            continue
        if item.is_file() and item.suffix.lower() == '.pdf':
            if resolved_data_root and item.is_relative_to(resolved_data_root):
                rel = item.relative_to(resolved_data_root)
                folder_name = rel.parts[0] if len(rel.parts) > 1 else ''
            else:
                folder_name = item.parent.name
            mappings[str(item)] = str(_folder_for(folder_name))

        elif item.is_dir():
            if resolved_data_root and item == resolved_data_root:
                for pdf in _discover_pdfs(item):
                    rel = pdf.relative_to(resolved_data_root)
                    mappings[str(pdf)] = str(_folder_for(rel.parts[0] if len(rel.parts) > 1 else ''))
            else:
                if resolved_data_root and item.is_relative_to(resolved_data_root):
                    folder_name = item.relative_to(resolved_data_root).parts[0]
                else:
                    folder_name = item.name
                pdfs = _discover_pdfs(item)
                if pdfs:
                    target_dir = str(_folder_for(folder_name))
                    mappings.update((str(pdf), target_dir) for pdf in pdfs)

    res = {
        'cloned_folders': sorted(cloned_folders),
        'created_folders': sorted(created),
        'mappings': mappings,
        'target_folders': mappings,
        'mapping': mappings,
    }
    for k, v in mappings.items():
        res[k] = v
    return res


def open_in_explorer(target_path: Path | str) -> bool:
    target_path = Path(target_path).resolve()
    if not target_path.exists():
        raise ValueError(f'Đường dẫn không tồn tại: {target_path}')
    if sys.platform == 'win32':
        import subprocess

        subprocess.Popen(['explorer', str(target_path)])
        return True
    else:
        try:
            import subprocess

            cmd = 'xdg-open' if sys.platform != 'darwin' else 'open'
            subprocess.Popen([cmd, str(target_path)])
            return True
        except Exception:
            return True


@contextmanager
def publish_folder(destination):
    destination.mkdir(parents=True, exist_ok=True)
    suffix = time.strftime('%Y%m%d_%H%M%S') + '_' + secrets.token_hex(8)
    staging = destination / ('.pending_' + suffix)
    folder = destination / ('BAN_GIAO_' + suffix)
    staging.mkdir()
    try:
        yield staging, folder
        staging.rename(folder)
    finally:
        if (
            staging.exists()
            and staging.resolve().parent == destination
            and not staging.is_symlink()
            and not is_junction(staging)
        ):
            shutil.rmtree(staging)


def resolve_target_folder_with_copy(
    base_dest: Path, folder_name: str, expected_pdfs: list[str] | None = None
) -> tuple[Path, bool, str | None]:
    """Resolve destination folder, using base_dest/folder_name if empty, or creating _CopyN if colliding."""
    base_dest = Path(base_dest).resolve()
    base_dest.mkdir(parents=True, exist_ok=True)

    if folder_name and base_dest.name != folder_name:
        target = (base_dest / folder_name).resolve()
        parent_dir = base_dest
        clean_name = folder_name
    else:
        target = base_dest
        parent_dir = base_dest.parent
        clean_name = base_dest.name

    def _has_exported_contents(folder: Path) -> bool:
        if not folder.exists() or not folder.is_dir():
            return False
        if (folder / 'manifest.json').exists():
            return True
        try:
            for child in folder.iterdir():
                if child.suffix.lower() == '.pdf':
                    return True
                if expected_pdfs and child.name in expected_pdfs:
                    return True
        except OSError:
            pass
        return False

    if not _has_exported_contents(target):
        return target, False, None

    orig_str = str(target)
    idx = 1
    while True:
        candidate = (parent_dir / f"{clean_name}_Copy{idx}").resolve()
        if not _has_exported_contents(candidate):
            return candidate, True, orig_str
        idx += 1


def staging_folder_for(parent):
    """Short temporary sibling folder: its name counts toward Windows' path limit while files are copied into it."""
    return Path(parent) / ('.pending_' + secrets.token_hex(6))


def check_export_path_length(folders, rel_paths):
    """Refuse, before anything is created, exports Windows cannot hold: 259 characters for a file, 247 for its folder.

    `folders` are the real and temporary folders that will receive `rel_paths` and the group's manifest.json.
    Skipped off Windows.
    """
    if os.name != 'nt':
        return
    longest = over = 0
    for folder in folders:
        for rel in [*rel_paths, Path('manifest.json')]:
            target = Path(folder) / rel
            longest = max(longest, len(str(target)))
            over = max(over, len(str(target)) - 259, len(str(target.parent)) - 247)
    if over > 0:
        raise ValueError(
            f'Đường dẫn xuất quá dài ({longest} ký tự; Windows chỉ cho khoảng 259): rút gọn thư mục nhận '
            f'ít nhất {over} ký tự, ví dụ chọn C:\\HMU_XUAT'
        )


def source_pdf_name(name):
    filename = PureWindowsPath(name)
    if (
        filename.name != name
        or filename.suffix.lower() != '.pdf'
        or filename.is_reserved()
        or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
    ):
        raise ValueError('Tên PDF nguồn không hợp lệ để xuất')
    return name


def export_reviewed_folder(owner, destination, *, internal_root, progress_cb=None):
    if not isinstance(destination, str) or not destination.strip().strip('"'):
        raise ValueError('Nhập thư mục nhận PDF đã duyệt')
    owner = Path(owner).resolve()
    dest = Path(destination.strip().strip('"')).resolve()
    internal = Path(internal_root).resolve()
    if dest.is_relative_to(internal) and not dest.is_relative_to(internal / 'delivered'):
        raise ValueError('Chọn thư mục nhận nằm ngoài dữ liệu làm việc nội bộ')
    if dest.is_relative_to(owner):
        raise ValueError('Không xuất vào dữ liệu làm việc đang mở')
    manifest_path = owner / 'case_manifest.json'
    is_case = manifest_path.exists()
    case_manifest_data = json.loads(manifest_path.read_text(encoding='utf8')) if is_case else None
    items = case_manifest_data['files'] if is_case else [dict(index=1, sub_job='')]
    approved = []
    pending = []
    indices = set()
    names = set()
    for item in items:
        index = item['index']
        job = (owner / item['sub_job']).resolve()
        if type(index) is not int or index < 1 or index in indices:
            raise ValueError('Invalid case file index')
        if not job.is_relative_to(owner) or (is_case and job == owner):
            raise ValueError('Invalid sub-job path')
        indices.add(index)
        name = item.get('source_name', 'PDF đang mở')
        try:
            review = engine.ensure_job(job)
            name = item.get('source_name', review.get('original_name', review.get('source_file', name)))
            if not all(p['reviewed'] for p in review['pages']):
                raise engine.ReviewError(
                    'Cần duyệt tất cả trang trước khi xuất',
                    pages=[p['page'] for p in review['pages'] if not p['reviewed']],
                )
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', review['study_id']):
                raise ValueError('Invalid research ID')
        except (OSError, ValueError, RuntimeError, KeyError) as exc:
            where = getattr(exc, 'where', None) or {}
            pending.append(
                dict(
                    index=index if is_case else None,
                    source_name=name,
                    reason=vi_message(str(exc), where),
                    where={**where, 'file': name},
                )
            )
            continue
        source_pdf_name(name)
        if name.casefold() in names:
            raise ValueError('Trùng tên PDF nguồn; không thể xuất chung mà giữ nguyên tên')
        names.add(name.casefold())
        approved.append((job, name))
    if not approved:
        return dict(
            directory=None, outputs=[], count=0, pending=pending, copied_for_comparison=False, original_directory=None
        )

    folder_name = ''
    if is_case and case_manifest_data:
        if case_manifest_data.get('target_folder'):
            folder_name = Path(case_manifest_data['target_folder']).name
        elif case_manifest_data.get('source_path'):
            src_p = Path(case_manifest_data['source_path'])
            folder_name = src_p.name if (src_p.is_dir() or not src_p.suffix) else src_p.parent.name
        else:
            folder_name = owner.name
    else:
        job, _ = approved[0]
        review = engine.ensure_job(job)
        if review.get('target_folder'):
            folder_name = Path(review['target_folder']).name
        elif review.get('source_path'):
            src_p = Path(review['source_path'])
            folder_name = src_p.parent.name if src_p.parent.name else src_p.stem
        else:
            folder_name = review.get('original_name', '')
            if folder_name.lower().endswith('.pdf'):
                folder_name = Path(folder_name).stem

    expected_names = [name for _, name in approved]
    rel_paths = [Path(n) for n in expected_names] + [Path(n).with_suffix('.qc.json') for n in expected_names]
    final = dest if not folder_name or dest.name == folder_name else dest / folder_name
    staging = staging_folder_for(final.parent)
    check_export_path_length([final, staging], rel_paths)  # before any folder exists
    target_folder, copied, copied_from = resolve_target_folder_with_copy(dest, folder_name, expected_names)
    check_export_path_length([target_folder], rel_paths)  # a "_CopyN" folder name is a little longer

    staging_parent = target_folder.parent
    staging_parent.mkdir(parents=True, exist_ok=True)
    staging.mkdir(parents=True, exist_ok=True)

    records = []
    try:
        for job, name in approved:
            out, qc = export(job, draft=False, output_path=staging / name, progress_cb=progress_cb)
            if engine.sha(out) != qc['output_sha256']:
                raise ValueError('Output hash mismatch')
            records.append(
                dict(
                    pdf=name,
                    qc=out.with_suffix('.qc.json').name,
                    output_sha256=qc['output_sha256'],
                    job_id=qc['job_id'],
                    revision=qc['revision'],
                    pages=qc['pages'],
                    status=qc['status'],
                )
            )
        save_json(staging / 'manifest.json', dict(files=records))

        if target_folder.exists():
            try:
                target_folder.rmdir()
            except OSError:
                pass
        staging.rename(target_folder)
    finally:
        if (
            staging.exists()
            and staging.resolve().parent == staging_parent
            and not staging.is_symlink()
            and not is_junction(staging)
        ):
            shutil.rmtree(staging)

    return dict(
        directory=str(target_folder),
        outputs=[str(target_folder / r['pdf']) for r in records],
        count=len(records),
        pending=pending,
        copied_for_comparison=copied,
        original_directory=copied_from,
    )


def deid_key(rel):
    """Comparison key of a path below Data_Deidentified: Windows ignores case and Vietnamese text comes as NFC or NFD."""
    return unicodedata.normalize('NFC', str(rel).replace('\\', '/')).casefold()


def _is_link(path):
    return path.is_symlink() or is_junction(path)


def index_deidentified(dest):
    """Patient folders and PDF files already in Data_Deidentified, as deid_key sets ('X_Copy1' is just another folder)."""
    folders, files = set(), set()
    dest = Path(dest)
    if not dest.is_dir():
        return {'folders': folders, 'files': files}
    for directory, children, names in os.walk(dest, followlinks=False):
        here = Path(directory)
        children[:] = [n for n in children if not n.startswith('.') and not _is_link(here / n)]  # .pending_* too
        rel_dir = here.relative_to(dest)
        if rel_dir.parts:
            folders.add(deid_key(rel_dir.as_posix()))
        files.update(
            deid_key((rel_dir / n).as_posix())
            for n in names
            if n.lower().endswith('.pdf') and not (here / n).is_symlink()
        )
    return {'folders': folders, 'files': files}


_ROOT_SKIP = {'hmu_jobs', '.git', '.venv', 'exports', '.export_staging'}  # as batch.discover_sources


def plan_root_sources(data_root, dest, sources):
    """Compare the PDFs of Data_Root with Data_Deidentified: which patient folders are new, partly done or complete.

    A file counts as present when "<patient folder>/<sub folder>/<name>" is there, the path release_folder writes.
    NEW = no folder yet; EMPTY_TARGET = folder without any PDF (still taken); PARTIAL = some or all of its files
    missing while the folder holds PDFs; DONE = complete (skipped); NO_PDF = Data_Root folder without PDF.
    # shortcut: DUPLICATE queue rows are never exported, so their folder keeps showing missing files; fine until asked.
    """
    data_root, dest = Path(data_root).resolve(), Path(dest).resolve()
    idx = index_deidentified(dest)
    with_pdf = {k.split('/')[0] for k in idx['files'] if '/' in k}
    groups = {}
    new_sources = []
    for source in sources:
        source = Path(source).resolve()
        if not source.is_relative_to(data_root):
            continue
        rel = source.relative_to(data_root)
        folder = rel.parts[0] if len(rel.parts) > 1 else ''
        group = groups.setdefault(folder, dict(name=folder, total=0, existing=0))
        group['total'] += 1
        if deid_key(rel.as_posix()) in idx['files']:
            group['existing'] += 1
        else:
            new_sources.append(source)
    for group in groups.values():
        key = deid_key(group['name'])
        group['missing'] = group['total'] - group['existing']
        if not group['missing']:
            group['status'] = 'DONE'
        elif group['existing'] or key in with_pdf:
            group['status'] = 'PARTIAL'
        elif key in idx['folders']:
            group['status'] = 'EMPTY_TARGET'
        else:
            group['status'] = 'NEW'
    if data_root.is_dir():
        for child in sorted(data_root.iterdir()):
            if (
                child.is_dir()
                and child.name not in groups
                and not child.name.startswith('.')
                and child.name.lower() not in _ROOT_SKIP
                and not _is_link(child)
            ):
                groups[child.name] = dict(name=child.name, total=0, existing=0, missing=0, status='NO_PDF')
    folders = sorted(groups.values(), key=lambda g: (g['name'].casefold(), g['name']))
    counts = {
        status: sum(g['status'] == status for g in folders)
        for status in ('NEW', 'EMPTY_TARGET', 'PARTIAL', 'DONE', 'NO_PDF')
    }
    counts.update(
        new_files=len(new_sources),
        existing_files=sum(g['existing'] for g in folders),
        total_files=sum(g['total'] for g in folders),
    )
    return dict(
        data_root=str(data_root), data_deidentified=str(dest), folders=folders, new_sources=new_sources, counts=counts
    )
