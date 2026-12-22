"""Single-user localhost review server v2.0, no cloud services: Host/token checks, one lock, the route table, main()."""

import argparse
import json
import socket
import sys
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from hmu import system
from hmu.errors import get_error_report, record_error_event
from hmu.web import routes
from hmu.web.http import Reply, Request
from hmu.web.state import AppState, Conflict


def _run(app, route, request):
    if route.needs_job:
        if not app.active:
            return Reply(404, {'error': 'No active job'})
        request.review = app.read_review(app.active)
        if request.q('job_id') != request.review['job_id']:
            raise Conflict('Job changed; reload state')
    reply = route.handler(app, request)
    return reply if isinstance(reply, Reply) else Reply(200, reply)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, code, data, ctype='application/json'):
        if data is None:  # /favicon.ico: a bare 204
            self.send_response(code)
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        body = json.dumps(data, ensure_ascii=False).encode('utf-8') if ctype == 'application/json' else data
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def host_ok(self):
        return self.headers.get('Host') in {
            f'127.0.0.1:{self.server.server_port}',
            f'localhost:{self.server.server_port}',
        }

    def do_GET(self):
        if not self.host_ok():
            self.send(403, {'error': 'Forbidden'})
            return
        self.dispatch(b'')

    def do_POST(self):
        if not self.host_ok() or self.headers.get('X-HMU-Token') != self.server.app.token:
            # Closing a Windows socket with unread bytes can reset the 403 response.
            try:
                rejected_size = int(self.headers.get('Content-Length', '0'))
                if 0 < rejected_size <= 65536:
                    self.connection.settimeout(1)
                    self.rfile.read(rejected_size)
            except (ValueError, OSError):
                pass
            self.send(403, {'error': 'Forbidden'})
            return
        # Not caught by dispatch, as before (the old handler failed there too): a bad size closes the connection unanswered.
        size = int(self.headers.get('Content-Length', '0'))
        if not 0 < size <= 200 * 1024 * 1024:
            raise ValueError('Invalid request size')
        self.dispatch(self.rfile.read(size))

    def dispatch(self, body):
        app = self.server.app
        u = urllib.parse.urlsplit(self.path)
        path = u.path
        request = Request(self.command, path, urllib.parse.parse_qs(u.query), body, self.headers)
        try:
            route = routes.find(self.command, path)
            if route is None:
                self.send(404, {'error': 'Not found'})
            elif not route.locked:
                reply = _run(app, route, request)
                self.send(reply.status, reply.data, reply.ctype)
            else:
                with app.lock, request.operations:
                    reply = _run(app, route, request)
                    self.send(reply.status, reply.data, reply.ctype)
        except Conflict as exc:
            err = record_error_event(app.root, exc, stage='CONFLICT', http_path=path)
            self.send(409, {'error': err['message'], 'code': 'CONFLICT', 'error_detail': err})
        except Exception as exc:
            stg = (
                'WORKSPACE_INIT'
                if path == '/workspace/init'
                else ('OPEN_PATH' if path == '/open_path' else ('UPLOAD' if path == '/upload' else 'HTTP_API'))
            )
            src_f = None
            try:
                if path == '/open_path':
                    r = json.loads(body)
                    src_f = Path(r.get('path', '')).name or None
                elif path == '/upload':
                    src_f = request.original_name() or None
            except Exception:
                pass
            err = record_error_event(app.root, exc, stage=stg, source_file=src_f, http_path=path)
            self.send(400, {'error': err['message'], 'error_detail': err})


class LocalServer(ThreadingHTTPServer):
    # Windows: SO_REUSEADDR would let a second process take the port, so it binds exclusively (server_bind).
    # Elsewhere the option only lets a restart bind while old connections sit in TIME_WAIT; without it the update
    # restart and "Ctrl+C, run again" fail for a minute with "Address already in use". A listening socket still blocks.
    allow_reuse_address = not hasattr(socket, 'SO_EXCLUSIVEADDRUSE')

    def server_bind(self):
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    @property
    def repo_dir(self):
        """Tool folder the updater writes to; kept on the app state, settable here as before."""
        return self.app.repo_dir

    @repo_dir.setter
    def repo_dir(self, value):
        self.app.repo_dir = value


def create_server(root: Path, active: Path | None = None, port: int = 0, repo_dir: Path | None = None) -> LocalServer:
    """Create a loopback-only server. The caller owns serve/shutdown lifecycle."""
    app = AppState(root, active, repo_dir)
    server = LocalServer(('127.0.0.1', port), Handler)
    server.daemon_threads = True
    server.app = app
    server.save_session = app.save_session
    server.restart_requested = False
    app.server = server
    return server


def _is_hmu_server_running(port: int) -> bool:
    url = f'http://127.0.0.1:{port}/batch/status'
    req = urllib.request.Request(url, headers={'Host': f'127.0.0.1:{port}'})
    try:
        with urllib.request.urlopen(req, timeout=2) as resp:
            if resp.status != 200:
                return False
            data = json.loads(resp.read().decode('utf-8'))
            return isinstance(data, dict) and 'jobs' in data
    except Exception:
        return False


def _use_utf8_output() -> None:
    # Redirected output (`python app.py > log`, Task Scheduler, IDE) gets the ANSI code page, which cannot print the Vietnamese messages.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')


def main():
    import atexit, signal

    _use_utf8_output()
    system.configure_console()
    ap = argparse.ArgumentParser()
    ap.add_argument('--job')
    ap.add_argument('--port', type=int, default=8765)
    ap.add_argument('--root', default='HMU_JOBS')
    ap.add_argument('--no-browser', action='store_true')
    args = ap.parse_args()
    root_path = Path(args.root)
    try:
        server = create_server(root_path, Path(args.job) if args.job else None, args.port)
    except OSError as exc:
        if _is_hmu_server_running(args.port):
            url = f'http://127.0.0.1:{args.port}'
            print(f"\n[HMU THÔNG BÁO] Phiên làm việc HMU đang chạy sẵn tại: {url}")
            print("[HMU THÔNG BÁO] Đang tự động mở lại giao diện trình duyệt cho bạn...")
            if not args.no_browser:
                webbrowser.open(url)
            raise SystemExit(0)
        record_error_event(root_path, exc, stage='STARTUP')
        report_file = root_path / 'error_report.json'
        print(f"\n[HMU LỖI] Không mở được cổng {args.port}: {exc}")
        if report_file.exists():
            print(f"[HMU BÁO LỖI] Chi tiết lỗi đã ghi tại: {report_file.resolve()}")
        raise SystemExit(f'Không mở được cổng {args.port}. Kiểm tra phiên đang chạy hoặc dùng --port khác: {exc}')
    except Exception as exc:
        record_error_event(root_path, exc, stage='STARTUP')
        report_file = root_path / 'error_report.json'
        print(f"\n[HMU LỖI] Khởi động thất bại: {exc}")
        if report_file.exists():
            print(f"[HMU BÁO LỖI] Chi tiết lỗi đã ghi tại: {report_file.resolve()}")
        raise
    flush_session = getattr(server, 'save_session', None)
    if callable(flush_session):
        atexit.register(flush_session)

        def _handle_shutdown_signal(signum, frame):
            try:
                flush_session()
            except Exception:
                pass
            raise KeyboardInterrupt

        for sig_name in ('SIGINT', 'SIGTERM', 'SIGBREAK'):
            sig = getattr(signal, sig_name, None)
            if sig is not None:
                try:
                    signal.signal(sig, _handle_shutdown_signal)
                except Exception:
                    pass
    url = f'http://127.0.0.1:{server.server_port}'
    print('HMU PDF review: ' + url)
    print('========================================================================')
    print('LƯU Ý: KHÔNG ĐÓNG CỬA SỔ ĐEN NÀY KHI ĐANG DUYỆT BỆNH ÁN (Hãy thu nhỏ xuống thanh Taskbar)')
    print('========================================================================')
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if callable(flush_session):
            try:
                flush_session()
            except Exception:
                pass
        server.server_close()
        report = get_error_report(root_path)
        if report.get('total_errors', 0) > 0:
            report_file = root_path / 'error_report.json'
            print(f"\n[HMU BÁO LỖI] Phiên làm việc ghi nhận {report['total_errors']} lỗi.")
            print(f"[HMU BÁO LỖI] Báo cáo chi tiết: {report_file.resolve()}\n")
    if getattr(server, 'restart_requested', False) is True:
        raise SystemExit(42)
