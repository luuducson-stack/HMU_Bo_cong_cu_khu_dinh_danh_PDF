"""The server can be started again on its port right after it stopped (update restart, Ctrl+C then run again)."""

import http.client
import socket
import tempfile
import threading
import unittest
from pathlib import Path

from hmu.web import server


class ServerRestartTests(unittest.TestCase):
    def serve_and_stop(self, root, port):
        """Start a server, answer one request, stop it; the server closes the connection first (TIME_WAIT on its port)."""
        running = server.create_server(root, None, port)
        thread = threading.Thread(target=running.serve_forever, daemon=True)
        thread.start()
        try:
            connection = http.client.HTTPConnection('127.0.0.1', running.server_port, timeout=30)
            connection.request('GET', '/state')
            self.assertEqual(connection.getresponse().status, 200)
            connection.close()
            return running.server_port, running
        finally:
            running.shutdown()
            running.server_close()
            thread.join()

    def test_the_port_can_be_bound_again_right_after_a_stop(self):
        with tempfile.TemporaryDirectory() as temp:
            port, _ = self.serve_and_stop(Path(temp) / 'first', 0)
            # Linux without SO_REUSEADDR: OSError "Address already in use" for about a minute.
            again = server.create_server(Path(temp) / 'second', None, port)
            self.addCleanup(again.server_close)
            self.assertEqual(again.server_port, port)

    def test_a_running_server_still_keeps_its_port(self):
        with tempfile.TemporaryDirectory() as temp:
            first = server.create_server(Path(temp) / 'first', None, 0)
            self.addCleanup(first.server_close)
            with self.assertRaises(OSError):
                server.create_server(Path(temp) / 'second', None, first.server_port)

    def test_windows_keeps_the_exclusive_bind_and_other_systems_reuse_the_address(self):
        self.assertEqual(server.LocalServer.allow_reuse_address, not hasattr(socket, 'SO_EXCLUSIVEADDRUSE'))


if __name__ == '__main__':
    unittest.main()
