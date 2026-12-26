"""Offline tests for serial and OPUS communication."""

import subprocess
import unittest
from unittest.mock import Mock, patch

from peripherals import Valve, opus_command


class ValveTest(unittest.TestCase):
    def setUp(self):
        self.port = Mock()
        self.port.write.side_effect = len
        self.valve = Valve("TEST", transport=self.port)

    def commands(self):
        return [args[0] for args, kwargs in self.port.write.call_args_list]

    @patch("peripherals.serial.Serial")
    def test_serial_setup(self, serial):
        valve = Valve("COM_TEST")
        settings = serial.call_args.kwargs
        self.assertEqual(
            tuple(settings[key] for key in ("port", "baudrate", "bytesize", "parity", "stopbits")),
            ("COM_TEST", 9600, 8, "N", 1),
        )
        serial.return_value.write.assert_not_called()
        valve.close()
        serial.return_value.close.assert_called_once()

    def test_read(self):
        self.assertEqual(self.commands(), [])
        for reply, expected in [
            (b"CPA\r", "A"), (b"CPB\r", "B"), (b"Position is = B\n\r", "B"),
            (b'Position is "A"\r', "A"), (b"Position is B\r", "B"),
        ]:
            with self.subTest(reply=reply):
                self.port.read_until.return_value = reply
                self.assertEqual(self.valve.read(), expected)
        self.assertEqual(self.commands(), [b"CP\r"] * 5)

    def test_unverified_port_cannot_move(self):
        for bad in [b"", b"CPA", b"CP10\r", b"E1\r", b"Position is near to = B\r", b"CPA!\r"]:
            with self.subTest(reply=bad), self.assertRaises(OSError):
                self.port.read_until.return_value = bad
                self.valve.move("B")
        self.assertEqual(self.commands(), [b"CP\r"] * 6)

    def test_reject_invalid_target(self):
        for bad in ("", "BA", "A\rGO", "1", None):
            with self.assertRaises(ValueError):
                self.valve.move(bad)
        self.assertEqual(self.commands(), [])

    def test_already_in_position(self):
        self.port.read_until.return_value = b"CPB\r"
        self.assertEqual(self.valve.move("B"), "B")
        self.assertEqual(self.commands(), [b"CP\r"])

    @patch("peripherals.time.sleep")
    def test_move_polls_without_repeating_go(self, sleep):
        self.port.read_until.side_effect = [b"CPA\r", b"", b"CPA\r", b"CPB\r", b"CPB\r", b"CPA\r"]
        self.assertEqual(self.valve.move("B"), "B")
        self.assertEqual(self.valve.move("A"), "A")
        self.assertEqual(self.commands(), [
            b"CP\r", b"GOB\r", b"CP\r", b"CP\r", b"CP\r", b"CP\r", b"GOA\r", b"CP\r"
        ])

    def test_move_never_verified(self):
        self.port.read_until.return_value = b"CPA\r"
        with patch("peripherals.time.monotonic", side_effect=[0, 1, 4]), \
                patch("peripherals.time.sleep"), self.assertRaises(TimeoutError):
            self.valve.move("B")
        self.assertEqual(self.commands(), [b"CP\r", b"GOB\r", b"CP\r"])

    def test_partial_write(self):
        self.port.write.side_effect = [3, 1]
        self.port.read_until.return_value = b"CPA\r"
        with self.assertRaises(OSError):
            self.valve.move("B")
        self.assertEqual(self.commands(), [b"CP\r", b"GOB\r"])


@patch("peripherals.subprocess.run")
class OpusTest(unittest.TestCase):
    def test_encoded_local_get(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, b"OK\r\n1.0\n200", b"")
        result = opus_command('A(" +&?=/∆")')
        self.assertEqual(result, "OK\r\n1.0")
        args = run.call_args.args[0]
        kwargs = run.call_args.kwargs
        self.assertEqual(kwargs["input"], b"A%28%22%20%2B%26%3F%3D%2F%E2%88%86%22%29")
        self.assertFalse(kwargs["shell"])
        self.assertEqual(args[1], "-q")
        for option in ("--http0.9", "--no-location", "--get", "--globoff", "--data-binary", "@-"):
            self.assertIn(option, args)
        self.assertEqual(args[args.index("--url") + 1], "http://localhost/OpusCommand.htm")
        self.assertEqual(args[args.index("--noproxy") + 1], "*")
        self.assertEqual(args[args.index("--resolve") + 1], "localhost:80:127.0.0.1")

    def test_legacy_response_and_long_input(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, "Spectrum Δ\n000".encode(), b"")
        cmd = "TEST" * 10000
        self.assertEqual(opus_command(cmd, timeout=3600), "Spectrum Δ")
        self.assertEqual(run.call_args.kwargs["input"], cmd.encode())
        self.assertNotIn(cmd, " ".join(run.call_args.args[0]))

    def test_rejects_bad_input(self, run):
        for cmd in ("", "  ", "A\rB", "A\n", "A\0"):
            with self.assertRaises(ValueError):
                opus_command(cmd)
        for timeout in (0, -1, float("nan"), float("inf"), 86401):
            with self.assertRaises(ValueError):
                opus_command("GET_VERSION_EXTENDED", timeout)
        run.assert_not_called()

    def test_transport_and_http_errors(self, run):
        for code, body in [(7, b"\n000"), (0, b"redirect\n302"), (0, b"bad\n500"), (0, b"\n200")]:
            with self.subTest(code=code, body=body), self.assertRaises(OSError):
                run.return_value = subprocess.CompletedProcess([], code, body, b"error")
                opus_command("GET_VERSION_EXTENDED")
        run.side_effect = FileNotFoundError()
        with self.assertRaisesRegex(OSError, "curl.exe"):
            opus_command("TEST")

    def test_timeout_without_automatic_retry(self, run):
        run.return_value = subprocess.CompletedProcess([], 28, b"", b"timeout")
        with self.assertRaises(TimeoutError):
            opus_command("TEST")
        self.assertEqual(run.call_count, 1)
        run.side_effect = subprocess.TimeoutExpired("curl", 10)
        with self.assertRaises(TimeoutError):
            opus_command("TEST")
        self.assertEqual(run.call_count, 2)


if __name__ == "__main__":
    unittest.main()
