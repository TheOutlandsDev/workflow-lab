"""Pure socket-path boundary regressions; these tests start no services."""
from pathlib import Path
import errno
import signal
import subprocess
import unittest
from unittest.mock import Mock, call, patch

from smoke_postgres_migration import PORT, require_socket_path_length
from postgres_api_checks import (require_unused_loopback_port, reserved_loopback_listener,
                                 stop_process)


class SocketPathSafetyTests(unittest.TestCase):
    def test_short_ascii_and_utf8_directories_are_valid(self):
        for directory in (Path("/tmp/tmo-pg-example/socket"),
                          Path("/tmp/tmo-pg-fictional-é/socket")):
            with self.subTest(directory=directory):
                require_socket_path_length(directory)

    def test_exact_linux_byte_limit_is_valid(self):
        suffix = f"/socket/.s.PGSQL.{PORT}"
        directory = Path("/" + "a" * (107 - len(suffix.encode("utf-8")) - 1)) / "socket"
        self.assertEqual(len(str(directory / f".s.PGSQL.{PORT}").encode("utf-8")), 107)
        require_socket_path_length(directory)

    def test_one_byte_over_limit_fails_with_explicit_tmpdir_guidance(self):
        suffix = f"/socket/.s.PGSQL.{PORT}"
        directory = Path("/" + "a" * (108 - len(suffix.encode("utf-8")) - 1)) / "socket"
        with self.assertRaisesRegex(RuntimeError, r"108 UTF-8 bytes.*TMPDIR.*no fallback"):
            require_socket_path_length(directory)

    def test_multibyte_path_uses_encoded_bytes_not_character_count(self):
        directory = Path("/tmp") / ("é" * 50) / "socket"
        endpoint = str(directory / f".s.PGSQL.{PORT}")
        self.assertLess(len(endpoint), 107)
        self.assertGreater(len(endpoint.encode("utf-8")), 107)
        with self.assertRaisesRegex(RuntimeError, r"UTF-8 bytes.*shorter owner-private"):
            require_socket_path_length(directory)


class HarnessOwnershipTests(unittest.TestCase):
    def test_occupied_port_error_is_not_suppressed_or_reused(self):
        for operation in ("probe", "listener"):
            with self.subTest(operation=operation), patch("postgres_api_checks.socket.socket") as factory:
                socket = factory.return_value.__enter__.return_value
                socket.bind.side_effect = OSError(errno.EADDRINUSE, "occupied test port")
                with self.assertRaises(OSError) as raised:
                    if operation == "probe":
                        require_unused_loopback_port(8000)
                    else:
                        with reserved_loopback_listener(8000):
                            self.fail("an occupied listener must never be yielded")
                self.assertEqual(raised.exception.errno, errno.EADDRINUSE)
                socket.listen.assert_not_called()

    def test_cleanup_escalates_and_reaps_only_the_owned_child_session(self):
        child = Mock(pid=12345)
        child.wait.side_effect = [subprocess.TimeoutExpired("synthetic-child", 3), 0]
        with patch("postgres_api_checks.os.killpg") as kill_group:
            stop_process(child)
        self.assertEqual(child.wait.call_args_list, [call(timeout=3), call(timeout=3)])
        self.assertEqual(kill_group.call_args_list, [
            call(12345, signal.SIGTERM), call(12345, signal.SIGKILL), call(12345, signal.SIGKILL)])


if __name__ == "__main__":
    unittest.main()
