"""Linux worker ownership (process groups and the parent-death signal), resource admission and keep-awake, standard library only.

Mirrors hmu/system/windows.py. /proc and /sys are read through small functions that take their root folder, so tests
can feed a fake tree (they also run on Windows).
"""

import os
import shutil
import signal
import subprocess
import sys
import time
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

Root = str | os.PathLike  # /proc and /sys, or a fake tree in a test
PR_SET_PDEATHSIG = 1
NAME_MAX = 255  # bytes in one file or folder name on Linux file systems
INHIBIT_REASON = 'HMU đang khử định danh PDF hàng loạt'
INHIBIT_WAIT = 0.5  # seconds systemd-inhibit gets to say "Access denied" before we take it that it holds the lock
INHIBIT_FAILED = (
    'Không giữ được máy thức trong lúc chạy hàng đợi: hãy chạy công cụ từ cửa sổ terminal của màn hình desktop, '
    'hoặc tắt chế độ ngủ'
)


def _read_stat(pid, proc: Root = '/proc'):
    """(state, parent pid) of a process, or None once it is gone.

    The name in /proc/<pid>/stat sits between brackets and may hold spaces and brackets itself: split after the LAST ')'.
    """
    try:
        fields = Path(proc, str(pid), 'stat').read_text(encoding='utf8', errors='replace').rpartition(')')[2].split()
        return fields[0], int(fields[1])
    except (OSError, IndexError, ValueError):
        return None


def process_alive(pid, proc: Root = '/proc'):
    if pid <= 0:  # kill(0, ...) would signal our own process group
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass  # exists, belongs to someone else
    stat = _read_stat(pid, proc)
    return stat is None or stat[0] != 'Z'  # a zombie is dead, it only waits to be reaped


# Runs in a fresh interpreter between our fork and the real program. preexec_fn would run Python code in the forked
# child of a process that may have threads, which Python documents as able to deadlock; this child only execs.
_DIE_WITH_PARENT = f"""import ctypes, os, signal, sys
if ctypes.CDLL(None).prctl({PR_SET_PDEATHSIG}, int(signal.SIGKILL)) != 0 or os.getppid() != int(sys.argv[1]):
    sys.exit('HMU: cannot tie this process to its parent (prctl failed or the parent is already gone)')
os.execvp(sys.argv[2], sys.argv[2:])
"""


def _own_session(command) -> tuple[list[str], dict[str, Any]]:
    """(command, Popen arguments) that give the child a process group of its own and kill it when this process dies, however it dies."""
    # shortcut: the signal reaches the direct child only (grandchildren do not inherit it) and fires when the forking
    # thread ends; a normal stop kills the whole group instead. Upgrade if OCR children must die with a crashed worker.
    return [sys.executable, '-I', '-S', '-c', _DIE_WITH_PARENT, str(os.getpid()), *command], {'start_new_session': True}


def _kill_group(process):
    # shortcut: this also runs after poll() reaped the worker, to kill orphaned OCR grandchildren; if the group is empty its id
    # is free and an unrelated group leader could hold it, but pids are handed out in order, so that window is microseconds.
    # Upgrade (skip killpg when no /proc/*/stat has this pgid) if pids ever wrap fast, e.g. a tiny pid_max.
    with suppress(ProcessLookupError):  # the group is already empty
        os.killpg(process.pid, signal.SIGKILL)  # the group id is the child's pid (start_new_session)
    process.wait(timeout=10)


class ManagedProcess:
    """Worker waits for START until its entire future child tree belongs to our process group."""

    def __init__(self, command, log_path, cwd=None):
        self.process = None
        Path(log_path).parent.mkdir(parents=True, exist_ok=True)
        self.log = Path(log_path).open('ab')  # noqa: SIM115 -- stays open for the worker's whole life
        try:
            command, options = _own_session(command)
            self.process = subprocess.Popen(
                command, stdin=subprocess.PIPE, stdout=self.log, stderr=self.log, cwd=cwd, **options
            )
            self.process.stdin.write(b'START\n')
            self.process.stdin.flush()
            self.process.stdin.close()
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.process is not None:
            _kill_group(self.process)  # also the OCR grandchildren
            if self.process.stdin and not self.process.stdin.closed:
                self.process.stdin.close()
        if not self.log.closed:
            self.log.close()


def meminfo(proc: Root = '/proc'):
    """MemTotal and MemAvailable of /proc/meminfo, in bytes."""
    found = {}
    for line in Path(proc, 'meminfo').read_text(encoding='utf8').splitlines():
        key, _, rest = line.partition(':')
        if key in ('MemTotal', 'MemAvailable'):
            found[key] = int(rest.split()[0]) * 1024  # the file counts in kB
    return found


def power_ok(sys_root: Root = '/sys'):
    """True on mains power, or on a machine without a battery; anything unreadable counts as fine."""
    # A USB-C laptop charger often shows up only as a USB supply, and a battery that charges or is full is on mains.
    mains, on_mains = ('Mains', 'USB', 'USB_C', 'USB_PD'), ('Charging', 'Full')
    battery = False
    try:
        for supply in Path(sys_root, 'class', 'power_supply').iterdir():
            if (supply / 'scope').is_file() and (supply / 'scope').read_text(encoding='utf8').strip() == 'Device':
                continue  # the battery of a wireless mouse, keyboard or headset, not of this machine
            kind = (supply / 'type').read_text(encoding='utf8').strip()
            if kind in mains and (supply / 'online').read_text(encoding='utf8').strip() == '1':
                return True
            if kind == 'Battery':
                battery = True
                if (supply / 'status').is_file() and (supply / 'status').read_text(encoding='utf8').strip() in on_mains:
                    return True
    except (OSError, ValueError):
        return True
    return not battery


def resources(directory, proc: Root = '/proc', sys_root: Root = '/sys'):
    memory = meminfo(proc)
    return {
        'total_ram': memory['MemTotal'],
        'available_ram': memory['MemAvailable'],
        'batch_rss': tree_rss(proc=proc),
        'free_disk': shutil.disk_usage(directory).free,
        'power_ok': power_ok(sys_root),
    }


def tree_rss(root_pid=None, proc: Root = '/proc'):
    """Resident bytes of `root_pid` (default: this process) and all its descendants."""
    parents = {}
    for name in os.listdir(proc):
        if name.isdigit() and (stat := _read_stat(name, proc)):
            parents[int(name)] = stat[1]
    pids = {root_pid or os.getpid()}
    while (extended := pids | {pid for pid, parent in parents.items() if parent in pids}) != pids:
        pids = extended
    total = 0
    page = os.sysconf('SC_PAGE_SIZE')
    for pid in pids:
        try:
            total += int(Path(proc, str(pid), 'statm').read_text(encoding='utf8').split()[1]) * page
        except (OSError, IndexError, ValueError):
            pass  # the process ended during the scan
    return total


def _inhibit(what):
    """Start systemd-inhibit for `what`; the process while it holds the lock, None when it cannot start or exits at once."""
    command = ['systemd-inhibit', f'--what={what}', '--who=HMU', f'--why={INHIBIT_REASON}', '--mode=block']
    command, options = _own_session([*command, 'sleep', 'infinity'])
    try:
        process = subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **options
        )
    except (OSError, subprocess.SubprocessError):
        return None
    deadline = time.monotonic() + INHIBIT_WAIT
    while process.poll() is None:  # outside a logind seat session (su, SSH, no polkit) it exits at once: "Access denied"
        if time.monotonic() >= deadline:
            return process
        time.sleep(0.02)
    return None  # already reaped by poll(): nothing left to kill


@contextmanager
def keep_awake():
    """Keep the machine from sleeping while the queue runs. Best effort: never raises; one console line when it cannot.

    A session without a seat is refused `sleep:idle` but may hold `idle` alone, so that is the second try.
    Yields INHIBIT_FAILED when both were refused, else '': the coordinator shows it in the queue status, since its
    own stderr goes to coordinator.log, which nobody reads.
    """
    inhibitor, notice = None, ''
    if shutil.which('systemd-inhibit'):
        inhibitor = _inhibit('sleep:idle') or _inhibit('idle')
        if inhibitor is None:
            notice = INHIBIT_FAILED
            with suppress(OSError, ValueError):  # a closed or hung-up terminal must not stop the queue
                print(INHIBIT_FAILED, file=sys.stderr, flush=True)
    try:
        yield notice
    finally:
        if inhibitor is not None:
            _kill_group(inhibitor)


def background_popen_kwargs() -> dict[str, Any]:
    """Popen arguments for the detached coordinator: a session of its own, so closing the terminal does not kill the queue."""
    return {'start_new_session': True}


def check_name_bytes(paths):
    """Refuse a path with a file or folder name over 255 bytes (UTF-8), which Linux cannot create."""
    for path in paths:
        for part in Path(path).parts:
            size = len(part.encode('utf-8', 'surrogateescape'))
            if size > NAME_MAX:
                short = part if len(part) <= 40 else part[:37] + '...'
                raise ValueError(
                    f'Tên "{short}" dài {size} byte, Linux chỉ cho tối đa {NAME_MAX} byte mỗi tên: '
                    'rút gọn tên file hoặc thư mục này'
                )
