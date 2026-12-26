"""Alicat MC series, ASCII polling, unique A–Z addresses, 8N1, no flow control.

Only standard mass flow controller frames verified by ??D* are accepted.
Writes require firmware 9v00+ and an operator-approved limit in SCCM.
Readback verifies the setpoint. Measured flow may still be settling.
See https://documents.alicat.com/Alicat-Serial-Primer.pdf, pp. 8, 11–12, 15, 17, 19, 26–31.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import math
import re
import threading

import serial


# Factory gas codes. Verify the device's ??G* table before changing the calibration gas.
GASES = {
    "Air": 0, "Ar": 1, "CH4": 2, "CO": 3, "CO2": 4, "C2H6": 5,
    "H2": 6, "He": 7, "N2": 8, "N2O": 9, "Ne": 10, "O2": 11,
    "C3H8": 12, "Kr": 17, "Xe": 18,
}


def _unit(unit):
    if not isinstance(unit, str) or not re.fullmatch("[A-Z]", unit):
        raise ValueError("Each Alicat ID must be a single uppercase letter from A to Z.")
    return unit


def _number(value):
    if re.fullmatch(r"[+-]?\d{1,12}(?:\.\d{1,12})?", value, re.ASCII):
        return float(value)
    raise OSError(f"Invalid numeric value from Alicat ({value!r}).")


def _finite(value):
    return type(value) in (float, int) and 0 <= value <= 1e8 and math.isfinite(value)


@dataclass(frozen=True)
class _Layout:
    decimals: int
    total_factor: float | None
    status_codes: frozenset[str]


@dataclass
class _Permit:
    low: float
    high: float
    modern: bool
    gas: str


def _layout(unit, rows):
    # The ??D* table lists statistic codes, field widths and units in frame order.
    # Columns 701 and 702 appear only for errors or status flags.
    fields = {}
    flags = set()
    for i, row in enumerate(rows):
        if len(row) < 4 or row[1] != f"D{i:02d}":
            raise OSError(f"Incomplete ??D* table from {unit}.")
        if i == 0 and row[2].startswith("ID"):
            continue
        if not re.fullmatch(r"\d{1,3}", row[2]):
            raise OSError(f"Unrecognized ??D* table format from {unit}.")
        code = int(row[2])
        if code in (701, 702):
            flags.add(row[-1])
        elif flags or code in fields:
            raise OSError(f"Device {unit} returned duplicate columns or an unsupported column order.")
        else:
            fields[code] = row
    if list(fields) not in ([700, 2, 3, 4, 5, 37, 703], [700, 2, 3, 4, 5, 37, 9, 703]):
        raise OSError(f"Device {unit} returned a nonstandard mass flow controller frame. Check ??D*, the control variable and extra columns.")
    for code, number, labels in ((2, 10, ("PSIA",)), (3, 2, ("C", "\x60C", "°C")),
                                 (4, 12, ("CCM",)), (5, 12, ("SCCM",)), (37, 12, ("SCCM",))):
        row = fields[code]
        if not row[-3].isdigit() or int(row[-3]) != number or row[-1] not in labels:
            raise OSError(f"Unit mismatch on {unit}. Only PSIA, °C, CCM and SCCM are supported.")
    width = re.fullmatch(r"\d+/(\d)", fields[37][-4])
    if not width:
        raise OSError(f"Could not verify setpoint precision on {unit}.")
    factor = None
    if 9 in fields:
        row = fields[9]
        if row[-3].lstrip("0") == "4" and row[-1] == "SL":
            factor = 1000.0
        elif (row[-3].lstrip("0"), row[-1]) in (("3", "SmL"), ("6", "Scm3"),
                                                 ("6", "Scm³"), ("6", "SCC")):
            factor = 1.0
        else:
            raise OSError(f"Unsupported totalizer units on {unit}.")
    return _Layout(int(width[1]), factor, frozenset(flags))


def _frame(unit, text, layout):
    values = text.split()
    count = 7 if layout.total_factor is None else 8
    if (len(values) != count or values[0] != unit or values[-1] in layout.status_codes
            or not re.fullmatch(r"(?=.*[A-Za-z])[A-Za-z0-9_-]{1,8}", values[-1])):
        raise OSError(f"Device {unit} returned a status flag or a nonstandard data frame. Check the instrument. Raw response {text!r}")
    pressure, temp, volume, mass, setpoint = map(_number, values[1:6])
    total = None if count == 7 else _number(values[6]) * layout.total_factor
    return dict(id=unit, pressure=pressure, temperature=temp, volumetric_flow=volume,
                mass_flow=mass, setpoint=setpoint, totalizer=total, gas=values[-1], raw=text)


class AlicatBus:
    """Serialize all traffic on one port. Revoke writes on close or error without sending a reset."""

    def __init__(self, port, baudrate=19200, timeout=0.5, *, transport=None):
        if not _finite(timeout) or timeout == 0:
            raise ValueError("Use a finite timeout greater than zero.")
        self._lock = threading.RLock()
        self._layouts = {}
        self._permits = {}
        self._closed = False
        self.before_setpoint = None
        self._serial = transport if transport is not None else serial.Serial(
            port=port, baudrate=baudrate, bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE, stopbits=serial.STOPBITS_ONE,
            timeout=timeout, write_timeout=timeout, xonxoff=False, rtscts=False,
        )

    @contextmanager
    def _transaction(self):
        with self._lock:
            if self._closed:
                raise OSError("The Alicat serial port is closed.")
            try:
                yield
            except Exception:
                self._permits.clear()
                self._layouts.clear()
                raise

    def _send(self, unit, command):
        data = (_unit(unit) + command + "\r").encode("ascii")
        self._serial.reset_input_buffer()
        try:
            count = self._serial.write(data)
        except OSError:
            # Disconnect so the next poll cannot be appended to a partial command.
            self.close()
            raise
        if count != len(data):
            self.close()
            raise OSError(f"Incomplete serial write to {unit}. Check the instrument before reconnecting.")

    def _line(self, unit, allow_end=False):
        reply = self._serial.read_until(b"\r", size=256).removeprefix(b"\n")
        if not reply:
            if allow_end:
                return ""
            raise TimeoutError(f"No response from {unit}. Check the port, baud rate, address and polling mode.")
        if not reply.endswith(b"\r"):
            raise OSError(f"Incomplete response from {unit}.")
        text = reply[:-1].decode("latin-1").strip()
        if (not text.startswith(unit + " ") or "?" in text
                or any(ord(char) < 32 for char in text)):
            raise OSError(f"Unexpected address or unsupported command on {unit} ({text!r}).")
        return text

    def _query(self, unit, command=""):
        self._send(unit, command)
        return self._line(unit)

    def _table(self, unit, tag):
        self._send(unit, f"??{tag}*")
        rows = []
        for _ in range(257):
            line = self._line(unit, allow_end=bool(rows))
            if not line:
                return rows
            row = line.split()
            if len(row) < 3 or not re.fullmatch(tag + r"\d{2,3}", row[1]):
                raise OSError(f"Device {unit} returned a malformed ??{tag}* table.")
            rows.append(row)
        raise OSError(f"Device {unit} returned too many rows in the ??{tag}* table.")

    def _poll(self, unit):
        if unit not in self._layouts:
            self._layouts[unit] = _layout(unit, self._table(unit, "D"))
        return _frame(unit, self._query(unit), self._layouts[unit])

    def read(self, unit):
        with self._transaction():
            data = self._poll(_unit(unit))
            if unit in self._permits and data["gas"] != self._permits[unit].gas:
                raise OSError(f"The gas calibration on {unit} changed outside FlowLab. Verify it again.")
            return data

    def _range(self, unit, modern):
        # LR without arguments reads the active loop. Code 37 is the mass flow setpoint and 12 is SCCM.
        fields = self._query(unit, "LR").split()
        if (len(fields) != (6 if modern else 4) or fields[1].lstrip("0") != "37"
                or fields[2].lstrip("0") != "12" or fields[3] != "SCCM"):
            raise OSError(f"Device {unit} must use mass flow control with setpoints in SCCM.")
        if modern and self._query(unit, "LSS").split() != [unit, "S"]:
            raise OSError(f"Device {unit} must use the serial port or front panel as its setpoint source.")
        scale = self._query(unit, "FPF 5").split()
        if len(scale) != 4 or scale[2].lstrip("0") != "12" or scale[3] != "SCCM":
            raise OSError(f"The full-scale value on {unit} must be in SCCM.")
        maximum = _number(scale[1])
        if modern:
            return max(0, _number(fields[4])), min(maximum, _number(fields[5]))
        return 0, maximum

    def enable_writes(self, limits):
        """Run read-only checks on every channel. Enable writes only if all channels pass."""
        with self._transaction():
            self._permits.clear()
            if not limits or any(not _finite(v) or v == 0 for v in limits.values()):
                raise ValueError("Verify a positive flow limit in SCCM for each channel before enabling writes.")
            permits = {}
            for unit, limit in limits.items():
                _unit(unit)
                info = {row[1]: " ".join(row[2:]) for row in self._table(unit, "M")}
                version = re.match(r"Software Revision (\d+)v(\d+)", info.get("M09", ""))
                if (not info.get("M00", "").upper().startswith("ALICAT SCIENTIFIC")
                        or not re.match(r"Model Number MC[A-Z]*-", info.get("M04", ""))
                        or not version or int(version[1]) < 9):
                    raise OSError(f"Device {unit} is read-only. Could not verify an MC series controller with firmware 9v00 or later.")
                modern = (int(version[1]), int(version[2])) >= (10, 5)
                self._layouts.pop(unit, None)
                data = self._poll(unit)
                low, high = self._range(unit, modern)
                if not low <= limit <= high:
                    raise ValueError(f"The write limit on {unit} must be between {low:g} and {high:g} SCCM.")
                if data["gas"] not in GASES:
                    raise OSError(f"The current gas calibration on {unit} is unsupported.")
                permits[unit] = _Permit(low, limit, modern, data["gas"])
            self._permits = permits

    def _permit(self, unit):
        if _unit(unit) not in self._permits:
            raise PermissionError(f"Device {unit} is read-only. Verify the range and enable writes first.")
        return self._permits[unit]

    def check_setpoint(self, unit, value):
        with self._lock:
            permit = self._permit(unit)
            if not _finite(value) or not permit.low <= value <= permit.high:
                raise ValueError(f"The setpoint on {unit} must be between {permit.low:g} and {permit.high:g} SCCM.")
            places = self._layouts[unit].decimals
            if round(value, places) != value:
                raise ValueError(f"Device {unit} accepts at most {places} decimal places for its setpoint.")

    def _preflight(self, unit):
        permit = self._permit(unit)
        low, high = self._range(unit, permit.modern)
        if low > permit.low or high < permit.high:
            raise OSError(f"The available range on {unit} changed. Verify it again.")
        return self.read(unit)

    def set_setpoint(self, unit, value):
        with self._transaction():
            self.check_setpoint(unit, value)
            self._preflight(unit)
            # LS specifies SCCM explicitly. Check the reply and a separate poll without retrying the write.
            target = f"{value:.{self._layouts[unit].decimals}f}"
            # Recheck timing after the serial preflight, before committing the change.
            if self.before_setpoint:
                self.before_setpoint()
            ack = self._query(unit, f"LS {target} 12").split()
            if (len(ack) != 5 or ack[3].lstrip("0") != "12" or ack[4] != "SCCM"
                    or _number(ack[1]) != value or _number(ack[2]) != value):
                raise OSError(f"Device {unit} did not confirm the setpoint. Check the actual value, ramp settings, limits and connection.")
            result = self.read(unit)
            if result["setpoint"] != value:
                raise OSError(f"Setpoint readback mismatch on {unit}. Check the setpoint on the device.")
            return result

    def set_gas(self, unit, gas):
        """Change only the calibration gas. On newer firmware, GS with 0 preserves the power-up setting."""
        with self._transaction():
            permit = self._permit(unit)
            if gas not in GASES:
                raise ValueError("Unsupported gas calibration.")
            code = GASES[gas]
            rows = self._table(unit, "G")
            if [row[2] for row in rows if int(row[1][1:]) == code] != [gas]:
                raise OSError(f"Device {unit} did not confirm that the {gas} calibration is installed.")
            before = self._preflight(unit)
            if any(before[k] != 0 for k in ("setpoint", "mass_flow", "volumetric_flow")):
                raise ValueError(f"Verify zero flow and a zero setpoint on {unit} before changing the calibration gas.")
            if permit.modern:
                ack = self._query(unit, f"GS {code} 0").split()
                if len(ack) < 3 or ack[1].zfill(3) != f"{code:03d}" or ack[2] != gas:
                    raise OSError(f"Device {unit} did not confirm the gas calibration.")
            else:
                ack = _frame(unit, self._query(unit, f"G{code}"), self._layouts[unit])
                if ack["gas"] != gas or ack["setpoint"] != 0:
                    raise OSError(f"Device {unit} did not confirm the gas calibration.")
            permit.gas = gas
            result = self.read(unit)
            if result["setpoint"] != 0:
                raise OSError(f"The setpoint on {unit} is nonzero after the calibration change. Check the device.")
            return result

    def disable_writes(self):
        with self._lock:
            self._permits.clear()

    def close(self):
        with self._lock:
            self.disable_writes()
            self._closed = True
            self._serial.close()
