"""Process lifecycle regression checks without opening a port or running jobs."""
from contextlib import ExitStack
import signal
import subprocess
import unittest
from unittest.mock import MagicMock, call, patch

from framefold import server


def child(pid):
    result = MagicMock()
    result.pid = pid
    result.poll.return_value = None
    return result


class ServerLifecycle(unittest.TestCase):
    def main_mocks(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(server, "init"))
        stack.enter_context(patch.object(server.publishing, "init"))
        stack.enter_context(patch.object(server.sys, "argv", ["clipfarm"]))
        stack.enter_context(patch.object(server.signal, "getsignal", return_value=signal.SIG_DFL))
        self.signals = stack.enter_context(patch.object(server.signal, "signal"))
        self.http = stack.enter_context(patch.object(server, "ThreadingHTTPServer"))
        self.http.return_value.__enter__.return_value.server_port = 8765
        self.popen = stack.enter_context(patch.object(server.subprocess, "Popen"))
        self.killpg = stack.enter_context(patch.object(server.os, "killpg"))
        stack.enter_context(patch.object(server.os, "name", "posix"))
        return self.http.return_value.__enter__.return_value

    def test_publisher_start_failure_stops_already_started_worker(self):
        self.main_mocks()
        worker = child(101)
        self.popen.side_effect = [worker, OSError("publisher unavailable")]
        with self.assertRaises(OSError):
            server.main()
        self.killpg.assert_called_once_with(101, signal.SIGTERM)
        worker.wait.assert_called_once_with(timeout=5)
        self.signals.assert_any_call(signal.SIGTERM, signal.SIG_DFL)

    def test_sigterm_stops_both_children_and_restores_handler(self):
        http = self.main_mocks()
        worker, publisher = child(101), child(102)
        self.popen.side_effect = [worker, publisher]
        http.serve_forever.side_effect = server._ServerStop
        server.main()
        self.assertEqual(self.killpg.call_args_list, [call(101, signal.SIGTERM), call(102, signal.SIGTERM)])
        self.assertIn("--data", self.popen.call_args_list[1].args[0])
        self.signals.assert_any_call(signal.SIGTERM, server._request_stop)
        self.signals.assert_any_call(signal.SIGTERM, signal.SIG_DFL)

    def test_exited_child_race_does_not_skip_other_child(self):
        first, second = child(101), child(102)
        with patch.object(server.os, "name", "posix"), patch.object(server.os, "killpg", side_effect=[ProcessLookupError, None]) as kill:
            server._stop_children([first, second])
        self.assertEqual(kill.call_count, 2)
        first.wait.assert_called_once_with(timeout=5)
        second.wait.assert_called_once_with(timeout=5)

    def test_hung_child_has_bounded_wait_and_is_killed(self):
        process = child(101)
        process.wait.side_effect = [subprocess.TimeoutExpired("worker", 5), None]
        with patch.object(server.os, "name", "posix"), patch.object(server.os, "killpg") as kill:
            server._stop_children([process])
        self.assertEqual(kill.call_args_list, [call(101, signal.SIGTERM), call(101, signal.SIGKILL)])
        self.assertEqual(process.wait.call_args_list, [call(timeout=5), call(timeout=5)])


if __name__ == "__main__":
    unittest.main()
