"""Linux system layer (hmu/system/linux.py): /proc and /sys parsing runs on fake trees everywhere, process ownership on Linux."""

import io
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from hmu import REPO_ROOT, delivery, system
from hmu.system import linux

LINUX = sys.platform.startswith('linux')
PAGE = 4096
MIB = 1024 * 1024
VI_E = '\u1ec7'  # 3 bytes in UTF-8


class TreeCase(unittest.TestCase):
    """A fake /proc and /sys in a temp folder."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.proc = self.root / 'proc'
        self.sys = self.root / 'sys'
        self.proc.mkdir()

    def add_process(self, pid, name, state, ppid, pages, statm=True):
        folder = self.proc / str(pid)
        folder.mkdir()
        # the first 24 fields as the kernel writes them: pid (name) state ppid pgrp session ... rss
        (folder / 'stat').write_text(
            f'{pid} ({name}) {state} {ppid} {pid} {pid} 0 -1 4194560 10 0 0 0 1 1 0 0 20 0 1 0 5 100000000 {pages}\n',
            encoding='utf8',
        )
        if statm:
            (folder / 'statm').write_text(f'25000 {pages} 300 5 0 900 0\n', encoding='utf8')

    def add_supply(self, name, kind, online=None, scope=None, status=None):
        folder = self.sys / 'class' / 'power_supply' / name
        folder.mkdir(parents=True)
        (folder / 'type').write_text(kind + '\n', encoding='utf8')
        if scope is not None:
            (folder / 'scope').write_text(scope + '\n', encoding='utf8')
        if online is not None:
            (folder / 'online').write_text(f'{online}\n', encoding='utf8')
        if status is not None:
            (folder / 'status').write_text(status + '\n', encoding='utf8')
        return folder


class ProcParsingTests(TreeCase):
    def test_meminfo_is_read_in_bytes(self):
        (self.proc / 'meminfo').write_text(
            'MemTotal:       16384000 kB\nMemFree:          100000 kB\nMemAvailable:    8192000 kB\n'
            'Buffers:            5000 kB\nHugePages_Total:       0\n',
            encoding='utf8',
        )
        self.assertEqual(linux.meminfo(self.proc), {'MemTotal': 16384000 * 1024, 'MemAvailable': 8192000 * 1024})

    def test_stat_name_with_brackets_and_spaces_does_not_move_the_fields(self):
        self.add_process(41, 'a) (b c) d', 'S', 7, 3)
        self.add_process(42, 'Web Content', 'Z', 8, 3)
        self.assertEqual(linux._read_stat(41, self.proc), ('S', 7))
        self.assertEqual(linux._read_stat('42', self.proc), ('Z', 8))

    def test_stat_of_a_missing_or_cut_off_process_is_none(self):
        self.assertIsNone(linux._read_stat(99, self.proc))
        (self.proc / '98').mkdir()
        (self.proc / '98' / 'stat').write_text('', encoding='utf8')
        self.assertIsNone(linux._read_stat(98, self.proc))
        (self.proc / '97').mkdir()
        (self.proc / '97' / 'stat').write_text('97 (cut', encoding='utf8')
        self.assertIsNone(linux._read_stat(97, self.proc))

    def test_tree_rss_sums_the_descendants_of_the_root_only(self):
        self.add_process(100, 'root', 'S', 1, 1)
        self.add_process(101, 'child', 'S', 100, 2)
        self.add_process(102, 'name) (with spaces', 'R', 100, 4)
        self.add_process(103, 'grandchild', 'S', 101, 8)
        self.add_process(200, 'other', 'S', 1, 16)
        (self.proc / 'meminfo').write_text('MemTotal: 1 kB\n', encoding='utf8')  # not a process
        (self.proc / 'self').mkdir()
        with patch.object(os, 'sysconf', create=True, return_value=PAGE):
            self.assertEqual(linux.tree_rss(100, self.proc), (1 + 2 + 4 + 8) * PAGE)
            self.assertEqual(linux.tree_rss(101, self.proc), (2 + 8) * PAGE)
            self.assertEqual(linux.tree_rss(103, self.proc), 8 * PAGE)
            with patch.object(os, 'getpid', return_value=100):
                self.assertEqual(linux.tree_rss(proc=self.proc), (1 + 2 + 4 + 8) * PAGE)

    def test_tree_rss_skips_a_process_that_ended_during_the_scan(self):
        self.add_process(100, 'root', 'S', 1, 1)
        self.add_process(101, 'gone', 'S', 100, 2, statm=False)  # listed, statm already unreadable
        self.add_process(102, 'cut', 'S', 100, 4)
        (self.proc / '102' / 'statm').write_text('', encoding='utf8')
        with patch.object(os, 'sysconf', create=True, return_value=PAGE):
            self.assertEqual(linux.tree_rss(100, self.proc), 1 * PAGE)

    def test_a_zombie_is_dead_and_a_live_process_is_alive(self):
        self.add_process(50, 'zombie', 'Z', 1, 0)
        self.add_process(51, 'sleeper', 'S', 1, 1)
        with patch.object(os, 'kill'):  # signal 0 would be CTRL_C_EVENT on Windows
            self.assertFalse(linux.process_alive(50, self.proc))
            self.assertTrue(linux.process_alive(51, self.proc))

    def test_kill_errors_decide_when_the_process_cannot_be_signalled(self):
        self.add_process(51, 'sleeper', 'S', 1, 1)
        with patch.object(os, 'kill', side_effect=ProcessLookupError):
            self.assertFalse(linux.process_alive(51, self.proc))
        with patch.object(os, 'kill', side_effect=PermissionError):
            self.assertTrue(linux.process_alive(51, self.proc))  # someone else's process, not a zombie
        with patch.object(os, 'kill') as kill:
            self.assertFalse(linux.process_alive(0, self.proc))  # kill(0, ...) would signal our own group
            kill.assert_not_called()

    def test_resources_have_the_same_keys_as_windows(self):
        (self.proc / 'meminfo').write_text('MemTotal: 2000 kB\nMemAvailable: 1000 kB\n', encoding='utf8')
        self.add_process(100, 'root', 'S', 1, 5)
        with patch.object(os, 'sysconf', create=True, return_value=PAGE), patch.object(os, 'getpid', return_value=100):
            result = linux.resources(self.root, self.proc, self.sys)
        self.assertEqual(set(result), {'total_ram', 'available_ram', 'batch_rss', 'free_disk', 'power_ok'})
        self.assertEqual((result['total_ram'], result['available_ram']), (2000 * 1024, 1000 * 1024))
        self.assertEqual(result['batch_rss'], 5 * PAGE)
        self.assertGreater(result['free_disk'], 0)
        self.assertIs(result['power_ok'], True)


class PowerTests(TreeCase):
    def test_mains_online_is_ok_even_with_a_battery(self):
        self.add_supply('BAT0', 'Battery')
        self.add_supply('AC', 'Mains', online=1)
        self.assertIs(linux.power_ok(self.sys), True)

    def test_mains_offline_with_a_battery_is_not_ok(self):
        self.add_supply('BAT0', 'Battery')
        self.add_supply('AC', 'Mains', online=0)
        self.assertIs(linux.power_ok(self.sys), False)

    def test_a_battery_alone_is_not_ok(self):
        self.add_supply('BAT0', 'Battery')
        self.assertIs(linux.power_ok(self.sys), False)

    def test_no_supply_is_ok(self):
        self.assertIs(linux.power_ok(self.sys), True)  # no /sys/class/power_supply at all
        (self.sys / 'class' / 'power_supply').mkdir(parents=True)
        self.assertIs(linux.power_ok(self.sys), True)  # empty
        self.add_supply('AC', 'Mains', online=0)
        self.assertIs(linux.power_ok(self.sys), True)  # a desktop: mains without a battery

    def test_the_battery_of_a_wireless_device_is_not_the_machines(self):
        # A desktop with a Bluetooth mouse: its battery is under /sys/class/power_supply with scope Device.
        self.add_supply('hidpp_battery_0', 'Battery', scope='Device')
        self.assertIs(linux.power_ok(self.sys), True)
        self.add_supply('BAT0', 'Battery', scope='System')
        self.assertIs(linux.power_ok(self.sys), False)  # a real battery still counts, without mains
        self.add_supply('AC', 'Mains', online=1)
        self.assertIs(linux.power_ok(self.sys), True)

    def test_a_usb_c_charger_seen_only_as_a_usb_supply_is_mains(self):
        for kind in ('USB', 'USB_C', 'USB_PD'):
            with self.subTest(kind=kind):
                shutil.rmtree(self.sys / 'class', ignore_errors=True)
                self.add_supply('BAT0', 'Battery')
                charger = self.add_supply('ucsi-source-psy-0', kind, online=0)
                self.assertIs(linux.power_ok(self.sys), False)  # the charger is not plugged in
                (charger / 'online').write_text('1\n', encoding='utf8')
                self.assertIs(linux.power_ok(self.sys), True)

    def test_a_battery_that_charges_or_is_full_is_on_mains(self):
        for status, expected in (('Charging', True), ('Full', True), ('Discharging', False), ('Unknown', False)):
            with self.subTest(status=status):
                shutil.rmtree(self.sys / 'class', ignore_errors=True)
                self.add_supply('BAT0', 'Battery', status=status)
                self.assertIs(linux.power_ok(self.sys), expected)

    def test_unreadable_is_ok(self):
        self.add_supply('BAT0', 'Battery')
        broken = self.sys / 'class' / 'power_supply' / 'AC'
        (broken / 'type').mkdir(parents=True)  # reading a folder fails
        self.assertIs(linux.power_ok(self.sys), True)


class NameBytesTests(TreeCase):
    def test_255_bytes_pass_and_256_are_refused_with_the_name_in_the_message(self):
        ok = VI_E * 85  # 255 bytes, 85 characters
        linux.check_name_bytes([self.root / ok])
        long = ok + 'a'
        with self.assertRaises(ValueError) as caught:
            linux.check_name_bytes([self.root / 'Bệnh nhân' / long / 'file.pdf'])
        message = str(caught.exception)
        self.assertIn(VI_E * 30, message)
        self.assertNotIn(long, message)  # shortened
        self.assertIn('256', message)
        self.assertIn('rút gọn', message)

    def test_bytes_are_counted_not_characters_and_strings_and_generators_work(self):
        with self.assertRaises(ValueError):
            linux.check_name_bytes(str(self.root / (VI_E * 100)) for _ in range(1))  # 100 characters, 300 bytes
        linux.check_name_bytes([str(self.root / ('a' * 255))])

    def test_export_check_runs_before_the_windows_length_rule_and_without_it(self):
        with patch.object(system, 'check_name_bytes', linux.check_name_bytes), patch.object(system, 'MAX_PATH', None):
            with self.assertRaises(ValueError):
                delivery.check_export_path_length([self.root], [Path('Bệnh nhân') / (VI_E * 86)])
            with self.assertRaises(ValueError):
                delivery.check_export_path_length([self.root / (VI_E * 86)], [Path('a.pdf')])  # the folder itself
            delivery.check_export_path_length([self.root], [Path('Bệnh nhân') / ('a' * 255)])

    def test_a_workspace_name_linux_cannot_hold_is_refused_before_any_folder_exists(self):
        with patch.object(system, 'check_name_bytes', linux.check_name_bytes):
            with self.assertRaisesRegex(ValueError, 'byte'):
                delivery.init_desktop_workspace(
                    VI_E * 86, internal_root=self.root / 'jobs', desktop_base=self.root / 'desktop'
                )
            made = delivery.init_desktop_workspace(
                VI_E * 85, internal_root=self.root / 'jobs', desktop_base=self.root / 'desktop'
            )
        self.assertEqual(Path(made['workspace_dir']).name, VI_E * 85)
        self.assertEqual(
            [p.name for p in (self.root / 'desktop').iterdir()], [VI_E * 85]
        )  # nothing from the refused one

    @unittest.skipUnless(os.name == 'nt', 'Windows has no byte limit on a name')
    def test_nothing_is_checked_on_windows(self):
        system.check_name_bytes([Path('a' * 300)])


class DesktopTests(TreeCase):
    def xdg(self, out='', which='/usr/bin/xdg-user-dir', error=None):
        run = MagicMock(return_value=subprocess.CompletedProcess([], 0, stdout=out, stderr=''), side_effect=error)
        with patch.object(system.shutil, 'which', return_value=which), patch.object(system.subprocess, 'run', run):
            return system._xdg_desktop(), run

    def test_an_absolute_folder_is_used_and_asked_with_a_timeout(self):
        folder = self.root / 'Bureau'
        found, run = self.xdg(f'{folder}\n')
        self.assertEqual(found, folder.resolve())
        self.assertEqual(run.call_args.args[0], ['xdg-user-dir', 'DESKTOP'])
        self.assertEqual(run.call_args.kwargs['timeout'], 5)

    def test_home_itself_a_relative_path_or_nothing_is_not_used(self):
        with patch.object(Path, 'home', return_value=self.root):
            self.assertIsNone(self.xdg(f'{self.root}\n')[0])
        self.assertIsNone(self.xdg('Desktop\n')[0])
        self.assertIsNone(self.xdg('')[0])

    def test_a_missing_or_failing_tool_is_not_used(self):
        found, run = self.xdg(f'{self.root}', which=None)
        self.assertIsNone(found)
        run.assert_not_called()
        self.assertIsNone(self.xdg(error=subprocess.TimeoutExpired(['xdg-user-dir'], 5))[0])
        self.assertIsNone(self.xdg(error=FileNotFoundError())[0])

    @unittest.skipUnless(LINUX, 'the desktop lookup of Linux')
    def test_order_is_env_then_xdg_then_home_desktop(self):
        env_dir, xdg_dir, home = self.root / 'env', self.root / 'xdg', self.root / 'home'
        (home / 'Desktop').mkdir(parents=True)
        with patch.dict(os.environ, {'HMU_DESKTOP_PATH': str(env_dir)}):
            with patch.object(system, '_xdg_desktop', return_value=xdg_dir):
                self.assertEqual(system.resolve_desktop_path(), env_dir.resolve())
            del os.environ['HMU_DESKTOP_PATH']
            with patch.object(system, '_xdg_desktop', return_value=xdg_dir):
                self.assertEqual(system.resolve_desktop_path(), xdg_dir)
            with patch.object(system, '_xdg_desktop', return_value=None), patch.object(Path, 'home', return_value=home):
                self.assertEqual(system.resolve_desktop_path(), (home / 'Desktop').resolve())


class JunctionTests(TreeCase):
    def test_off_windows_nothing_is_a_junction_and_the_windows_constant_is_not_needed(self):
        for owner, name in ((Path, 'is_junction'), (stat, 'IO_REPARSE_TAG_MOUNT_POINT')):  # as on Python 3.11 / Linux
            if name in vars(owner):
                saved = getattr(owner, name)
                delattr(owner, name)
                self.addCleanup(setattr, owner, name, saved)
        with patch.object(system, 'os', SimpleNamespace(name='posix', lstat=os.lstat)):
            self.assertIs(system.is_junction(self.root), False)
            self.assertIs(system.is_junction(self.root / 'missing'), False)


class PlatformModuleTests(unittest.TestCase):
    def test_only_the_module_of_this_platform_is_imported(self):
        other = 'hmu.system.linux' if os.name == 'nt' else 'hmu.system.windows'
        code = f"import sys, hmu.system; assert {other!r} not in sys.modules, sorted(m for m in sys.modules if 'system' in m)"
        done = subprocess.run(
            [sys.executable, '-X', 'utf8', '-c', code], cwd=REPO_ROOT, capture_output=True, text=True, check=False
        )
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_the_public_names_come_from_the_module_of_this_platform(self):
        if os.name == 'nt':
            from hmu.system import windows as module
        else:
            module = linux
        for name in (
            'ManagedProcess',
            'keep_awake',
            'process_alive',
            'resources',
            'tree_rss',
            'background_popen_kwargs',
        ):
            with self.subTest(name):
                self.assertIs(getattr(system, name), getattr(module, name))

    def test_the_detached_coordinator_gets_this_platforms_popen_arguments(self):
        from hmu.batch import coordinator

        with tempfile.TemporaryDirectory() as temp, patch.object(coordinator.subprocess, 'Popen') as popen:
            coordinator.start_background(Path(temp) / 'queue' / 'queue.sqlite3')
        kwargs = popen.call_args.kwargs
        expected = system.background_popen_kwargs()
        self.assertEqual({k: kwargs[k] for k in expected}, expected)

    def test_linux_detaches_the_coordinator_in_a_session_of_its_own(self):
        self.assertEqual(linux.background_popen_kwargs(), {'start_new_session': True})

    @unittest.skipUnless(os.name == 'nt', 'Windows keeps its console-less coordinator')
    def test_windows_hides_the_console_of_the_coordinator(self):
        self.assertEqual(system.background_popen_kwargs(), {'creationflags': subprocess.CREATE_NO_WINDOW})


class OwnSessionTests(unittest.TestCase):
    """The worker is tied to its parent by a re-exec wrapper, not by preexec_fn (unsafe when the parent has threads)."""

    def test_no_python_code_runs_in_the_forked_child(self):
        command, options = linux._own_session(['prog', 'a b'])
        self.assertEqual(options, {'start_new_session': True})  # no preexec_fn
        self.assertEqual(command[0], sys.executable)
        self.assertEqual(command[-2:], ['prog', 'a b'])
        self.assertEqual(command[command.index('-c') + 2], str(os.getpid()))  # the parent the child must outlive

    def run_wrapper(self, prctl_result, parent_is_alive=True):
        """Run the wrapper source in this process with ctypes, getppid and execvp faked; (prctl calls, execvp calls)."""
        prctl_calls = []
        fake_ctypes = SimpleNamespace(
            CDLL=lambda name: SimpleNamespace(prctl=lambda *a: prctl_calls.append(a) or prctl_result)
        )
        parent = os.getpid() if parent_is_alive else os.getpid() + 1
        with (
            patch.dict(sys.modules, {'ctypes': fake_ctypes}),
            patch.object(sys, 'argv', ['-c', str(os.getpid()), 'prog', 'x']),
            patch.object(signal, 'SIGKILL', 9, create=True),
            patch.object(os, 'getppid', return_value=parent),
            patch.object(os, 'execvp') as execvp,
        ):
            try:
                exec(linux._DIE_WITH_PARENT, {})  # noqa: S102 -- our own wrapper source, with faked modules
            except SystemExit as stop:
                return prctl_calls, execvp.call_args_list, str(stop)
        return prctl_calls, execvp.call_args_list, None

    def test_the_wrapper_sets_the_signal_then_replaces_itself_with_the_command(self):
        prctl_calls, execs, stopped = self.run_wrapper(0)
        self.assertEqual(prctl_calls, [(1, 9)])  # PR_SET_PDEATHSIG, SIGKILL
        self.assertEqual(execs, [(('prog', ['prog', 'x']),)])
        self.assertIsNone(stopped)

    def test_the_wrapper_starts_nothing_when_prctl_fails_or_the_parent_is_gone(self):
        for result, alive in ((-1, True), (0, False)):
            with self.subTest(prctl=result, parent_alive=alive):
                _, execs, stopped = self.run_wrapper(result, alive)
                self.assertEqual(execs, [])
                self.assertIn('cannot tie', stopped)

    @unittest.skipUnless(LINUX, 'prctl exists on Linux only')
    def test_the_command_runs_with_its_arguments_and_the_parent_death_signal(self):
        read = (
            'import ctypes, sys; value = ctypes.c_int(); ctypes.CDLL(None).prctl(2, ctypes.byref(value)); '
            'print(value.value, sys.argv[1:])'
        )  # PR_GET_PDEATHSIG
        command, options = linux._own_session([sys.executable, '-c', read, 'a b', 'ü'])
        done = subprocess.run(command, capture_output=True, text=True, encoding='utf8', check=False, **options)
        self.assertEqual(done.stdout.strip(), f"{int(signal.SIGKILL)} ['a b', 'ü']", done.stderr)

    @unittest.skipUnless(LINUX, 'prctl exists on Linux only')
    def test_a_parent_that_is_already_gone_starts_nothing(self):
        wrong_parent = str(os.getpid() + 1)  # what getppid() would not return: the parent died before prctl
        command = [sys.executable, '-I', '-S', '-c', linux._DIE_WITH_PARENT, wrong_parent, sys.executable, '-c']
        done = subprocess.run([*command, 'print("ran")'], capture_output=True, text=True, check=False)
        self.assertNotEqual(done.returncode, 0)
        self.assertNotIn('ran', done.stdout)
        self.assertIn('parent', done.stderr)


def process_that(*polls):
    """A stand-in for the Popen of systemd-inhibit: poll() answers `polls` in turn, then the last one for ever."""
    answers = list(polls)
    process = MagicMock()
    process.poll.side_effect = lambda: answers.pop(0) if len(answers) > 1 else answers[0]
    return process


class KeepAwakeTests(unittest.TestCase):
    """keep_awake never raises on Linux: without systemd-inhibit, or when it cannot start, the queue just runs."""

    def run_awake(self, which, popen, stderr=None, wait=0.05):
        stderr = io.StringIO() if stderr is None else stderr
        with (
            patch.object(linux.shutil, 'which', return_value=which),
            patch.object(linux.subprocess, 'Popen', popen),
            patch.object(linux, '_own_session', side_effect=lambda command: (command, {})),
            patch.object(linux, '_kill_group') as kill,
            patch.object(linux, 'INHIBIT_WAIT', wait),
            patch.object(sys, 'stderr', stderr),
            linux.keep_awake() as notice,
        ):
            self.notice = notice
        return kill, stderr

    def test_without_systemd_inhibit_nothing_starts_and_nothing_is_said(self):
        popen = MagicMock()
        _, stderr = self.run_awake(None, popen)
        popen.assert_not_called()
        self.assertEqual(stderr.getvalue(), '')
        self.assertEqual(self.notice, '')

    def test_a_tool_that_cannot_start_is_ignored(self):
        for error in (FileNotFoundError(), subprocess.SubprocessError('prctl')):
            with self.subTest(error=error):
                kill, stderr = self.run_awake('/usr/bin/systemd-inhibit', MagicMock(side_effect=error))
                kill.assert_not_called()
                self.assertEqual(stderr.getvalue(), linux.INHIBIT_FAILED + '\n')

    def test_the_inhibitor_holds_sleep_and_idle_and_is_killed_on_exit(self):
        popen = MagicMock(return_value=process_that(None))
        kill, stderr = self.run_awake('/usr/bin/systemd-inhibit', popen)
        popen.assert_called_once()
        command = popen.call_args.args[0]
        self.assertEqual(command[0], 'systemd-inhibit')
        self.assertIn('--what=sleep:idle', command)
        self.assertIn('--who=HMU', command)
        self.assertIn('--mode=block', command)
        self.assertEqual(command[-2:], ['sleep', 'infinity'])
        self.assertTrue(any(a.startswith('--why=') and 'khử định danh' in a for a in command))
        kill.assert_called_once_with(popen.return_value)
        self.assertEqual(stderr.getvalue(), '')
        self.assertEqual(self.notice, '')

    def test_one_that_exits_at_once_is_retried_with_idle_only(self):
        refused, held = process_that(1), process_that(None)
        popen = MagicMock(side_effect=[refused, held])
        kill, stderr = self.run_awake('/usr/bin/systemd-inhibit', popen)
        self.assertEqual([c.args[0][1] for c in popen.call_args_list], ['--what=sleep:idle', '--what=idle'])
        kill.assert_called_once_with(held)  # the refused one is already reaped by poll()
        self.assertEqual(stderr.getvalue(), '')

    def test_one_that_exits_while_we_wait_counts_as_refused(self):
        popen = MagicMock(side_effect=[process_that(None, None, 1), process_that(None, 1)])
        _, stderr = self.run_awake('/usr/bin/systemd-inhibit', popen, wait=30)  # the poll, not the clock, ends the wait
        self.assertEqual(popen.call_count, 2)
        self.assertEqual(stderr.getvalue(), linux.INHIBIT_FAILED + '\n')

    def test_when_both_are_refused_one_vietnamese_line_goes_to_stderr(self):
        popen = MagicMock(side_effect=[process_that(1), process_that(1)])
        kill, stderr = self.run_awake('/usr/bin/systemd-inhibit', popen)
        self.assertEqual(popen.call_count, 2)
        kill.assert_not_called()
        self.assertEqual(stderr.getvalue(), linux.INHIBIT_FAILED + '\n')
        self.assertIn('hàng đợi', linux.INHIBIT_FAILED)
        self.assertEqual(self.notice, linux.INHIBIT_FAILED, 'the coordinator needs it for the queue status')

    def test_the_poll_ends_when_the_wait_is_over_even_if_the_process_never_exits(self):
        started = time.monotonic()
        popen = MagicMock(return_value=process_that(None))
        self.run_awake('/usr/bin/systemd-inhibit', popen)
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertEqual(popen.call_count, 1)

    def test_a_hung_up_terminal_does_not_stop_the_queue(self):
        class HungUp:
            def write(self, text):
                raise OSError(5, 'Input/output error')

            def flush(self):
                raise OSError(5, 'Input/output error')

        popen = MagicMock(side_effect=[process_that(1), process_that(1)])
        self.run_awake('/usr/bin/systemd-inhibit', popen, stderr=HungUp())  # must not raise


@unittest.skipUnless(LINUX, 'systemd-inhibit is a Linux tool')
class KeepAwakeWithFakeInhibitorTests(unittest.TestCase):
    """A fake systemd-inhibit on PATH, as in a session without a seat: it fails at once with 'Access denied'."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.log = self.root / 'calls.log'

    def fake(self, body):
        tool = self.root / 'systemd-inhibit'
        tool.write_text(f'#!/bin/sh\necho "$$ $1" >> "{self.log}"\n{body}\n', encoding='utf8')
        tool.chmod(0o755)

    def run_awake(self):
        stderr = io.StringIO()
        with (
            patch.dict(os.environ, {'PATH': f'{self.root}{os.pathsep}{os.environ["PATH"]}'}),
            patch.object(sys, 'stderr', stderr),
            linux.keep_awake(),
        ):
            pass
        return [line.split() for line in self.log.read_text(encoding='utf8').splitlines()], stderr.getvalue()

    def test_denied_for_sleep_and_for_idle_gives_two_tries_and_one_message(self):
        self.fake("echo 'Failed to inhibit: Access denied' >&2\nexit 1")
        calls, stderr = self.run_awake()
        self.assertEqual([c[1] for c in calls], ['--what=sleep:idle', '--what=idle'])
        self.assertEqual(stderr, linux.INHIBIT_FAILED + '\n')

    def test_denied_for_sleep_but_allowed_for_idle_holds_idle_and_stops_it_afterwards(self):
        self.fake('[ "$1" = --what=idle ] && exec sleep 60\nexit 1')
        calls, stderr = self.run_awake()
        self.assertEqual([c[1] for c in calls], ['--what=sleep:idle', '--what=idle'])
        self.assertEqual(stderr, '')
        pid = int(calls[1][0])
        deadline = time.monotonic() + 10
        while system.process_alive(pid) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(system.process_alive(pid), 'the inhibitor outlived keep_awake')


@unittest.skipUnless(LINUX, 'Linux process ownership')
class ProcessOwnershipTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def script(self, name, text):
        path = self.root / name
        path.write_text(text, encoding='utf8')
        return path

    def wait_for(self, condition, seconds=10):
        deadline = time.monotonic() + seconds
        while not (result := condition()) and time.monotonic() < deadline:
            time.sleep(0.05)
        return result

    def pid_in(self, path):
        text = path.read_text(encoding='utf8').strip() if path.exists() else ''
        return int(text) if text.isdigit() else None

    def kill_later(self, pid):
        def kill():
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

        self.addCleanup(kill)

    def test_worker_waits_for_start_logs_to_the_file_and_close_kills_the_whole_group(self):
        child = self.script(
            'child.py',
            "import subprocess, sys, time\nfrom pathlib import Path\n"
            "assert sys.stdin.readline().strip() == 'START'\nprint('started', flush=True)\n"
            "grand = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
            "Path(sys.argv[1]).write_text(str(grand.pid))\ntime.sleep(60)\n",
        )
        pidfile = self.root / 'grand.pid'
        managed = linux.ManagedProcess([sys.executable, str(child), str(pidfile)], self.root / 'logs' / 'worker.log')
        self.addCleanup(managed.close)
        grand = self.wait_for(lambda: self.pid_in(pidfile))
        self.assertIsNotNone(grand, (self.root / 'logs' / 'worker.log').read_text(encoding='utf8'))
        self.kill_later(grand)
        self.assertTrue(linux.process_alive(grand))
        self.assertIsNone(managed.process.poll())
        self.assertIn('started', (self.root / 'logs' / 'worker.log').read_text(encoding='utf8'))
        managed.close()
        self.assertTrue(
            self.wait_for(lambda: not linux.process_alive(grand), 5), 'the grandchild must not stay orphaned'
        )
        self.assertEqual(managed.process.poll(), -signal.SIGKILL)
        self.assertTrue(managed.log.closed)
        managed.close()  # safe twice

    def test_a_worker_whose_coordinator_is_killed_dies_too(self):
        child = self.script(
            'child.py',
            "import os, sys, time\nfrom pathlib import Path\nsys.stdin.readline()\n"
            "Path(sys.argv[1]).write_text(str(os.getpid()))\ntime.sleep(60)\n",
        )
        parent = self.script(
            'parent.py',
            "import sys, time\nfrom pathlib import Path\nfrom hmu.system.linux import ManagedProcess\n"
            "ManagedProcess([sys.executable, sys.argv[1], sys.argv[2]], Path(sys.argv[2]).with_suffix('.log'))\n"
            "time.sleep(60)\n",
        )
        pidfile = self.root / 'worker.pid'
        env = dict(os.environ, PYTHONPATH=str(REPO_ROOT))
        coordinator = subprocess.Popen(
            [sys.executable, '-X', 'utf8', str(parent), str(child), str(pidfile)], cwd=self.root, env=env
        )
        self.addCleanup(coordinator.wait)
        self.addCleanup(coordinator.kill)
        worker = self.wait_for(lambda: self.pid_in(pidfile))
        self.assertIsNotNone(worker, 'the worker did not start')
        self.kill_later(worker)
        self.assertTrue(linux.process_alive(worker))
        coordinator.kill()  # SIGKILL: no chance to clean up
        coordinator.wait()
        self.assertTrue(
            self.wait_for(lambda: not linux.process_alive(worker), 5), 'the worker outlived its coordinator'
        )

    def test_tree_rss_counts_the_memory_of_a_child(self):
        before = system.tree_rss()
        child = subprocess.Popen(
            [
                sys.executable,
                '-c',
                "import time; data = b'x' * (64 * 1024 * 1024); print('ready', flush=True); time.sleep(60)",
            ],
            stdout=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        self.assertEqual(child.stdout.readline().strip(), 'ready')
        child_rss = system.tree_rss(child.pid)
        self.assertGreaterEqual(child_rss, 64 * MIB)
        self.assertGreater(system.tree_rss() - before, child_rss // 2)

    def test_process_alive_for_self_a_zombie_and_a_reaped_child(self):
        self.assertTrue(system.process_alive(os.getpid()))
        child = subprocess.Popen([sys.executable, '-c', 'pass'])
        self.addCleanup(child.wait)
        self.assertTrue(self.wait_for(lambda: linux._read_stat(child.pid) == ('Z', os.getpid())))
        self.assertFalse(system.process_alive(child.pid), 'an unreaped zombie is dead')
        child.wait()
        self.assertFalse(system.process_alive(child.pid))

    def test_resources_of_this_machine(self):
        result = system.resources(self.root)
        self.assertGreater(result['total_ram'], 0)
        self.assertGreater(result['available_ram'], 0)
        self.assertGreater(result['batch_rss'], 0)
        self.assertGreater(result['free_disk'], 0)
        self.assertIsInstance(result['power_ok'], bool)

    def test_keep_awake_enters_and_exits_without_error(self):
        with system.keep_awake():
            pass


if __name__ == '__main__':
    unittest.main()
