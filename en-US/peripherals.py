"""Synchronous VICI two-position valve and local Bruker OPUS interfaces. Use worker threads only."""

import math
import os
from pathlib import Path
import re
import subprocess
import threading
import time
from urllib.parse import quote

import serial


# VICI Modular Universal Actuator manual, §3.8 and Appendix D. Unaddressed two-position valves only.
# Accept LG0 short and LG1 long replies. A "Position is near to ..." reply does not confirm arrival.
_POSITION = re.compile(rb'(?:CP|Position is)\s*=?\s*(["\x27]?)([AB])\1', re.I)


class Valve:
    """Open the port without sending commands or changing LG, IFM or the actuator mode."""

    def __init__(self, port: str, *, transport=None):
        self._lock = threading.RLock()
        self._serial = transport if transport is not None else serial.Serial(
            port=port, baudrate=9600, bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE, stopbits=serial.STOPBITS_ONE,
            timeout=0.4, write_timeout=0.5, xonxoff=False, rtscts=False,
        )

    def _send(self, data: bytes) -> None:
        if self._serial.write(data) != len(data):
            raise OSError("Incomplete write to the valve port. Check the actual valve position.")

    def read(self) -> str:
        with self._lock:
            self._serial.reset_input_buffer()
            self._send(b"CP\r")
            frame = self._serial.read_until(b"\r", size=96)
            if not frame:
                raise TimeoutError("Valve query timed out. Check the port and verify 9600 baud, 8N1.")
            if not frame.endswith(b"\r"):
                raise OSError("Incomplete response from the valve.")
            position = _POSITION.fullmatch(frame.strip())
            if not position:
                raise OSError(f"Could not confirm valve position A or B. The device returned {frame!r}.")
            return position[2].decode("ascii").upper()

    def move(self, position: str) -> str:
        if position not in ("A", "B"):
            raise ValueError("Select valve position A or B.")
        with self._lock:
            # Confirm a two-position reading on this port before sending a single absolute move command.
            if self.read() == position:
                return position
            self._send(b"GO" + position.encode("ascii") + b"\r")
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                time.sleep(0.1)
                try:
                    if self.read() == position:
                        return position
                except TimeoutError:
                    # Some actuators ignore CP while switching.
                    continue
            raise TimeoutError(f"Could not verify that the valve reached position {position}. Check the actual position.")

    def close(self) -> None:
        with self._lock:
            self._serial.close()


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("mbcs" if os.name == "nt" else "cp1252", errors="replace")


def opus_command(command: str, timeout: float = 30) -> str:
    """Send one encoded command to the local OpusCommand.htm endpoint and return the response body."""
    if not isinstance(command, str) or not command.strip() or any(c in command for c in "\r\n\0"):
        raise ValueError("Enter one nonempty line for the OPUS command.")
    if not math.isfinite(timeout) or not 0.001 <= timeout <= 86400:
        raise ValueError("The OPUS timeout must be between 0.001 and 86400 seconds.")

    # Place -q first to disable user configuration. Pass the GET query on stdin
    # to avoid Windows command-line length limits and keep OPUS commands out of process arguments.
    curl = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "curl.exe"
    args = [
        str(curl), "-q", "-4", "--http0.9", "--noproxy", "*", "--globoff",
        "--proto", "=http", "--resolve", "localhost:80:127.0.0.1", "--no-location",
        "--max-time", f"{timeout:.3f}", "--silent", "--show-error",
        "--get", "--data-binary", "@-", "--write-out", r"\n%{http_code}",
        "--url", "http://localhost/OpusCommand.htm",
    ]
    try:
        result = subprocess.run(
            args, input=quote(command, safe="").encode("ascii"), capture_output=True,
            shell=False, timeout=timeout + 2, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError("OPUS timed out. The command may still be running. Check the instrument before proceeding.") from exc
    except OSError as exc:
        raise OSError(f"Could not start the Windows copy of curl.exe. {exc}") from exc
    if result.returncode == 28:
        raise TimeoutError("OPUS timed out. The command may still be running. Check the instrument before proceeding.")
    if result.returncode:
        detail = _decode(result.stderr).strip()[:500]
        raise OSError(f"Could not reach local OPUS (curl error {result.returncode}). {detail}")

    body, _, status = result.stdout.rpartition(b"\n")
    # Legacy OPUS HTTP/0.9 responses lack a status line, so curl reports 000.
    if status != b"000" and not re.fullmatch(rb"2\d\d", status):
        raise OSError(f"OPUS request failed with HTTP status {_decode(status[:3])}.")
    if not body.strip():
        raise OSError("OPUS returned an empty response. Could not confirm the result.")
    return _decode(body)
