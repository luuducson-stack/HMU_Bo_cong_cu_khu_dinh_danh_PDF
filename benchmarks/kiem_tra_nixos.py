"""Field check for the NixOS build. kiem_tra_nixos.sh runs it inside nix-shell, one sub-command per step.

kiem_tra_nixos.py moi-truong                    versions, programs, Desktop folder, RAM and disk the queue sees
kiem_tra_nixos.py parity-chu BASELINE.json      text-layer parity cases against the Windows baseline, counts only
kiem_tra_nixos.py thu-muc ROOT [WINDOWS_OUT]    process a folder of real PDFs the way the queue does, counts only

Every line goes through `_in` as `STATE|text` (STATE is DAT, KHONG DAT or DEM for a plain number). `thu-muc` reads
patient data: it never prints a file name, a folder name, a path or text taken from a PDF, and of an error only the
class name. It works inside a temp folder (TMPDIR when set) that it deletes at the end.
"""

import collections
import contextlib
import io
import json
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# What the Windows build runs on (requirements.txt pins the first and the last; MuPDF comes inside the PyMuPDF wheel).
EXPECTED = {'pymupdf': '1.26.6', 'mupdf': '1.26.11', 'pypdf': '6.10.0'}
TEXT_CASES = ('native10', 'vector20', 'case50', 'watermark10')  # parity cases whose pages have a text layer (no OCR)
GIB = 1024**3
KINDS_SHOWN = ('NAME', 'PHONE', 'BHYT')  # the tags compare_outputs.py gives to what must stay masked
SAME_SHARE = 0.001  # scan pages: masked share within this of Windows counts as the same


def _in(ok, text):
    """The only place that prints. ok True -> DAT, False -> KHONG DAT, None -> DEM (a number, no verdict)."""
    print('DEM' if ok is None else 'DAT' if ok else 'KHONG DAT', text, sep='|', flush=True)


def _short(path):
    """The path with the home folder as ~, so the login name stays out of what the user sends back."""
    text, home = str(path), str(Path.home())
    return '~' + text[len(home) :] if text.startswith(home) else text


def _tesseract_languages():
    try:
        out = subprocess.run(['tesseract', '--list-langs'], capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return {line.strip() for line in out.stdout.splitlines()[1:]}


def moi_truong():
    import fitz
    import pypdf

    _in(sys.version_info[:2] == (3, 12), f'Python {platform.python_version()} (cần 3.12)')
    _in(fitz.VersionBind == EXPECTED['pymupdf'], f'PyMuPDF {fitz.VersionBind} (cần {EXPECTED["pymupdf"]})')
    _in(fitz.VersionFitz == EXPECTED['mupdf'], f'MuPDF {fitz.VersionFitz} (cần {EXPECTED["mupdf"]})')
    _in(pypdf.__version__ == EXPECTED['pypdf'], f'pypdf {pypdf.__version__} (cần {EXPECTED["pypdf"]})')

    from hmu.ocr import tesseract

    langs = _tesseract_languages()
    if langs is None:
        _in(False, 'Tesseract: không chạy được lệnh tesseract')
    else:
        missing = [lang for lang in ('vie', 'eng') if lang not in langs]
        _in(
            not missing,
            f'{tesseract.recognizer_language()}: '
            + ('có vie và eng' if not missing else f'thiếu {", ".join(missing)}'),
        )
    for tool in ('zenity', 'xdg-open', 'xdg-user-dir', 'systemd-inhibit'):
        _in(shutil.which(tool) is not None, f'{tool}: ' + ('tìm thấy' if shutil.which(tool) else 'không tìm thấy'))

    from hmu import system
    from hmu.batch import coordinator
    from hmu.batch.store import QueueLimits

    desktop = system.resolve_desktop_path()
    _in(
        desktop.is_dir(),
        f'Thư mục Desktop công cụ sẽ dùng: {_short(desktop)}' + ('' if desktop.is_dir() else ' (chưa có)'),
    )
    stats = system.resources(ROOT)
    admit = coordinator.can_admit(
        available_ram=stats['available_ram'],
        batch_rss=stats['batch_rss'],
        next_peak=QueueLimits.WORKER_PEAK_BYTES,
        free_disk=stats['free_disk'],
        reserved_disk=0,
        total_ram=stats['total_ram'],
        power_ok=stats['power_ok'],
    )
    _in(
        admit,
        f'RAM trống {stats["available_ram"] / GIB:.1f} / {stats["total_ram"] / GIB:.1f} GiB, '
        f'ổ đĩa trống {stats["free_disk"] / GIB:.1f} GiB, '
        f'nguồn điện {"ổn" if stats["power_ok"] else "đang dùng pin"}; '
        f'hàng đợi {"sẽ" if admit else "sẽ không"} nhận thêm file',
    )


def parity_chu(baseline):
    """Run the text-layer parity cases here and count how many equal the Windows baseline."""
    from benchmarks import parity

    cases = {name: spec for name, spec in parity.CASES.items() if name in TEXT_CASES}
    with tempfile.TemporaryDirectory(prefix='hmu_kiemtra_') as temp:
        temp = Path(temp)
        windows = {
            k: v for k, v in json.loads(Path(baseline).read_text(encoding='utf8')).items() if k.split('/')[0] in cases
        }
        (temp / 'windows.json').write_text(json.dumps(windows), encoding='utf8')
        parity.CASES, original = cases, parity.CASES  # snapshot() walks parity.CASES: keep only the text cases
        try:
            with contextlib.redirect_stdout(io.StringIO()):  # snapshot prints each case name as it records it
                parity.snapshot(temp / 'here.json')
        finally:
            parity.CASES = original
        found = parity.compare(temp / 'windows.json', temp / 'here.json')
    different = {line.split('/')[0] for line in found}  # every difference line starts with "<case>/<file>"
    equal = len(cases) - len(different & cases.keys())
    _in(
        not found,
        f'Trang chữ: {equal} bộ giống Windows, {len(different)} bộ khác ({len(cases)} bộ, {len(found)} chỗ lệch)',
    )


def _process_folder(root, pdfs, temp, totals, kinds):
    """Queue-equivalent work on each PDF; fills `totals` and `kinds`, copies each output to temp/out/<same relative path>."""
    from hmu.batch import worker
    from hmu.jobs import store

    for number, source in enumerate(pdfs):
        job_dir = temp / 'jobs' / f'j{number}'
        try:
            row = {
                'id': f'kt{number:06d}',
                'source_path': str(source),
                'source_name': source.name,
                'source_sha256': store.sha(source),
                'job_dir': str(job_dir),
            }
            result = worker.process_job(row, ocr_workers=1, render_workers=1)
            review = json.loads((job_dir / 'review' / 'review.json').read_text(encoding='utf8'))
            target = temp / 'out' / source.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(result['output'], target)
        except Exception as exc:  # noqa: BLE001 -- any failure of one file is only counted
            totals['loi'] += 1
            totals['loi:' + type(exc).__name__] += 1  # the class name only: a message may carry a file name
            continue
        finally:
            shutil.rmtree(job_dir, ignore_errors=True)  # private data goes as soon as the file is counted
        verification = result['verification']
        totals['file'] += 1
        totals['trang'] += len(review['pages'])
        totals['trang_scan'] += sum(1 for page in review['pages'] if page.get('scan_mode'))
        totals['trang_ocr'] += sum(1 for page in review['pages'] if page.get('ocr_used'))
        totals['canh_bao'] += len(verification['findings'])
        totals['trang_khong_doc'] += len(verification['unreadable_pages'])
        totals['file_canh_bao'] += bool(verification['findings'] or verification['unreadable_pages'])
        totals['qc:' + str(verification['status'])] += 1
        for page in review['pages']:
            for proposal in page['proposals']:
                kind = proposal['kind'] if str(proposal['kind']).isidentifier() else 'KHAC'
                kinds[kind, bool(proposal['selected'])] += 1


def _compare_with_windows(root, temp, windows_out):
    """Run compare_outputs.py on our outputs and the Windows ones (its output is thrown away), then count its file."""
    jsonl = temp / 'compare.jsonl'
    done = subprocess.run(
        [sys.executable, '-X', 'utf8', str(ROOT / 'benchmarks' / 'compare_outputs.py'), str(root), str(jsonl)]
        + [f'NIXOS={temp / "out"}', f'WINDOWS={windows_out}'],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if done.returncode:
        _in(False, f'So với Windows: compare_outputs.py lỗi (mã {done.returncode})')
    else:
        _print_comparison(jsonl)


def _print_comparison(jsonl):
    """Count what compare_outputs.py recorded: words still shown by NixOS that Windows masked, and scan-page coverage."""
    words = collections.defaultdict(collections.Counter)
    scan = collections.Counter()
    files = missing = 0
    for line in jsonl.read_text(encoding='utf8').splitlines():
        record = json.loads(line)
        files += 1
        missing += bool(record['missing'])
        for page in record['pages']:
            here, there = (page.get('scan_changed') or {}).get('NIXOS'), (page.get('scan_changed') or {}).get('WINDOWS')
            if here is not None and there is not None:
                scan['trang'] += 1
                scan[
                    'che_it_hon'
                    if here < there - SAME_SHARE
                    else 'che_nhieu_hon'
                    if here > there + SAME_SHARE
                    else 'nhu_nhau'
                ] += 1
            for _text, tag, _x, _y, state in page['w']:
                n, w = state.get('NIXOS'), state.get('WINDOWS')
                if n and w:
                    words[tag]['tu'] += 1
                    words[tag]['nixos_hien'] += n == 'shown'
                    words[tag]['windows_hien'] += w == 'shown'
                    words[tag]['lo_them'] += n == 'shown' and w == 'masked'
                    words[tag]['che_them'] += n == 'masked' and w == 'shown'
    _in(None, f'So với Windows: {files} file, {missing} file thiếu bản Windows hoặc bản NixOS')
    for tag, c in sorted(words.items()):
        _in(
            None,
            f'Từ loại {tag}: {c["tu"]} từ; còn hiện: NixOS {c["nixos_hien"]}, Windows {c["windows_hien"]}; '
            f'NixOS lộ thêm {c["lo_them"]}, che thêm {c["che_them"]}',
        )
    leaked = sum(words[tag]['lo_them'] for tag in KINDS_SHOWN)
    _in(leaked == 0, f'Tên, SĐT, BHYT: NixOS lộ thêm {leaked} từ so với Windows (cần 0)')
    _in(
        None,
        f'Trang scan: {scan["trang"]} trang so được; diện tích che: NixOS ít hơn Windows {scan["che_it_hon"]}, '
        f'nhiều hơn {scan["che_nhieu_hon"]}, như nhau {scan["nhu_nhau"]} (chỉ là ước lượng, không thay xem bằng mắt)',
    )


def thu_muc(root, windows_out=None):
    """Process every PDF under `root` and print counts; with `windows_out` (a Windows Data_Deidentified) compare too."""
    root = Path(root).resolve()
    pdfs = sorted(p for p in root.rglob('*') if p.is_file() and p.suffix.lower() == '.pdf')  # .PDF counts too
    if not pdfs:
        _in(False, 'Thư mục hồ sơ không có file PDF nào')
        return
    totals, kinds = collections.Counter(), collections.Counter()
    start = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix='hmu_kiemtra_') as temp:
        temp = Path(temp)
        _process_folder(root, pdfs, temp, totals, kinds)
        seconds = time.perf_counter() - start
        failed = {key[4:]: n for key, n in totals.items() if key.startswith('loi:')}
        _in(
            not totals['loi'],
            f'Đã xử lý {totals["file"]} / {len(pdfs)} file'
            + (
                f'; {totals["loi"]} file lỗi ({", ".join(f"{k} x{n}" for k, n in sorted(failed.items()))})'
                if totals['loi']
                else ''
            ),
        )
        _in(None, f'Trang: {totals["trang"]}, trong đó scan {totals["trang_scan"]}, cần OCR {totals["trang_ocr"]}')
        odd = sum(p.suffix != '.pdf' for p in pdfs)  # a count only: never a name
        _in(None, f'File có đuôi không viết thường hoàn toàn (như .PDF): {odd} / {len(pdfs)}')
        for kind in sorted({k for k, _ in kinds}):
            _in(None, f'Vùng đề xuất {kind}: {kinds[kind, True] + kinds[kind, False]} (đã chọn {kinds[kind, True]})')
        statuses = ', '.join(f'{key[3:]} {n}' for key, n in sorted(totals.items()) if key.startswith('qc:'))
        _in(
            None,
            f'Cảnh báo QC: {totals["canh_bao"]} cảnh báo ở {totals["file_canh_bao"]} file, {totals["trang_khong_doc"]} trang không đọc được; trạng thái: {statuses or "không có"}',
        )
        _in(
            None,
            f'Thời gian xử lý: {seconds:.0f} giây'
            + (f', {seconds / totals["file"]:.1f} giây mỗi file' if totals['file'] else ''),
        )
        if windows_out and totals['file']:
            _compare_with_windows(root, temp, Path(windows_out).resolve())


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ['moi-truong'] and len(args) == 1:
        moi_truong()
    elif args[:1] == ['parity-chu'] and len(args) == 2:
        parity_chu(args[1])
    elif args[:1] == ['thu-muc'] and len(args) in (2, 3):
        for sig in (
            signal.SIGTERM,
            getattr(signal, 'SIGHUP', None),
        ):  # a closed terminal must not leave patient data behind
            if sig is not None:
                signal.signal(sig, lambda *_: sys.exit(1))
        thu_muc(*args[1:])
    else:
        sys.exit(__doc__)
    return 0


if __name__ == '__main__':
    sys.exit(main())
