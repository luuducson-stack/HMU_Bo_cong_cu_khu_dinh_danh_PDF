"""Everything that depends on the operating system: file locks, desktop and console, folder dialog, worker processes.

Callers always go through the module (`from hmu import system` ... `system.resources(...)`), so tests patch one place.
"""

import inspect
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

# Only the module of this platform is imported: ctypes.wintypes may not import on Linux.
if os.name == 'nt':
    from hmu.system.windows import (
        ManagedProcess,
        background_popen_kwargs,
        check_name_bytes,
        keep_awake,
        process_alive,
        resources,
        tree_rss,
    )
else:
    from hmu.system.linux import (
        ManagedProcess,
        background_popen_kwargs,
        check_name_bytes,
        keep_awake,
        process_alive,
        resources,
        tree_rss,
    )

PLATFORM = 'windows' if os.name == 'nt' else 'linux'  # the web page shows its OS-specific texts from this
MAX_PATH = 259 if os.name == 'nt' else None  # longest path Windows stores; None where there is no such limit


def try_lock(stream) -> None:
    """Take an exclusive lock on byte 0 of `stream` without waiting; raises OSError while someone else holds it."""
    stream.seek(0)
    if os.name == 'nt':
        import msvcrt

        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)


def unlock(stream) -> None:
    stream.seek(0)
    if os.name == 'nt':
        import msvcrt

        msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(stream, fcntl.LOCK_UN)


def is_junction(path):
    """Path.is_junction() only exists from Python 3.12; older versions read the Windows reparse tag themselves.

    A junction is a Windows feature: elsewhere the answer is always False.
    """
    p = Path(path)
    if hasattr(p, 'is_junction'):
        return p.is_junction()
    try:
        return os.name == 'nt' and getattr(os.lstat(p), 'st_reparse_tag', 0) == stat.IO_REPARSE_TAG_MOUNT_POINT
    except OSError:
        return False


def rmtree(path, handler):
    """shutil.rmtree with handler(func, path, exception): `onexc` exists from Python 3.12, `onerror` (exc_info) before."""
    if 'onexc' in inspect.signature(shutil.rmtree).parameters:
        shutil.rmtree(path, onexc=handler)
    else:
        shutil.rmtree(path, onerror=lambda func, p, info: handler(func, p, info[1]))


def pick_folder_dialog(initial_dir: str | None = None) -> str | None:
    start_dir = None
    if initial_dir and isinstance(initial_dir, str) and initial_dir.strip():
        cand = Path(initial_dir.strip().strip('"').strip("'"))
        if cand.is_file():
            start_dir = str(cand.parent)
        elif cand.is_dir():
            start_dir = str(cand)
        elif cand.parent.is_dir():
            start_dir = str(cand.parent)
    try:
        import tkinter
        from tkinter import filedialog

        root = tkinter.Tk()
        root.withdraw()
        try:
            root.attributes('-topmost', True)
        except Exception:
            pass
        try:
            chosen = filedialog.askdirectory(title='Chọn thư mục', initialdir=start_dir or None)
        finally:
            try:
                root.destroy()
            except Exception:
                pass
        if isinstance(chosen, str) and chosen.strip():
            return str(Path(chosen.strip()))
        return None
    except Exception:
        pass
    if sys.platform == 'win32' or os.name == 'nt':
        ps_script = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$d = New-Object System.Windows.Forms.FolderBrowserDialog; "
            "$d.Description = 'Chọn thư mục'; "
        )
        if start_dir:
            escaped = start_dir.replace("'", "''")
            ps_script += f"$d.SelectedPath = '{escaped}'; "
        ps_script += "if ($d.ShowDialog() -eq 'OK') { [Console]::Out.Write($d.SelectedPath) }"
        proc = subprocess.run(
            ['powershell', '-NoProfile', '-STA', '-Command', ps_script], capture_output=True, text=True, timeout=300
        )
        out = (proc.stdout or '').strip()
        return str(Path(out)) if proc.returncode == 0 and out else None
    if shutil.which('zenity'):
        cmd = ['zenity', '--file-selection', '--directory', '--title=Chọn thư mục']
        if start_dir:
            cmd.append(f'--filename={start_dir.rstrip("/")}/')
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        out = (proc.stdout or '').strip()
        return str(Path(out)) if proc.returncode == 0 and out else None
    if shutil.which('kdialog'):
        cmd = ['kdialog', '--getexistingdirectory', start_dir or str(Path.home())]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        out = (proc.stdout or '').strip()
        return str(Path(out)) if proc.returncode == 0 and out else None
    raise RuntimeError('Không mở được hộp thoại chọn thư mục trên hệ thống này')


def open_in_explorer(target_path: Path | str) -> bool:
    target_path = Path(target_path).resolve()
    if not target_path.exists():
        raise ValueError(f'Đường dẫn không tồn tại: {target_path}')
    if sys.platform == 'win32':
        subprocess.Popen(['explorer', str(target_path)])
        return True
    else:
        try:
            cmd = 'xdg-open' if sys.platform != 'darwin' else 'open'
            subprocess.Popen([cmd, str(target_path)])
            return True
        except Exception:
            return True


def _xdg_desktop() -> Path | None:
    """The desktop folder `xdg-user-dir DESKTOP` names (it follows the user's language), or None when it says nothing useful."""
    if not shutil.which('xdg-user-dir'):
        return None
    try:
        out = subprocess.run(['xdg-user-dir', 'DESKTOP'], capture_output=True, text=True, timeout=5, check=False).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    path = Path(out) if out else None
    # xdg-user-dir prints $HOME when no desktop folder is configured
    if path is None or not path.is_absolute() or path.resolve() == Path.home().resolve():
        return None
    return path.resolve()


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
    elif (xdg := _xdg_desktop()) is not None:
        return xdg

    home = Path.home()
    if (home / 'Desktop').is_dir():
        return (home / 'Desktop').resolve()
    return home / 'Desktop'


def configure_console() -> None:
    if os.name != 'nt':
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        STD_INPUT_HANDLE = -10
        ENABLE_QUICK_EDIT_MODE = 0x0040
        ENABLE_EXTENDED_FLAGS = 0x0080
        handle = kernel32.GetStdHandle(STD_INPUT_HANDLE)
        if handle and handle != -1:
            mode = ctypes.c_uint32()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                new_mode = (mode.value & ~ENABLE_QUICK_EDIT_MODE) | ENABLE_EXTENDED_FLAGS
                kernel32.SetConsoleMode(handle, new_mode)
        kernel32.SetConsoleTitleW("HMU - Công cụ Khử Định Danh PDF (KHÔNG ĐÓNG CỬA SỔ NÀY)")
    except Exception:
        pass


def venv_python(repo_dir: Path) -> str:
    win_py = repo_dir / '.venv' / 'Scripts' / 'python.exe'
    if win_py.is_file() and (os.name == 'nt' or os.access(win_py, os.X_OK)):
        return str(win_py)
    posix_py = repo_dir / '.venv' / 'bin' / 'python'
    if posix_py.is_file() and os.access(posix_py, os.X_OK):
        return str(posix_py)
    return sys.executable
