"""Offline protocol tests. No serial port is opened."""

import unittest
from unittest.mock import patch

from alicat import AlicatBus, GASES


def layout(total=False):
    fields = [
        "ID_ NAME TYPE WIDTH NOTES", "700 Unit ID string 1",
        "002 Abs Press s decimal 7/2 010 02 PSIA",
        "003 Flow Temp s decimal 7/2 002 02 \x60C",
        "004 Volu Flow s decimal 7/2 012 02 CCM",
        "005 Mass Flow s decimal 7/2 012 02 SCCM",
        "037 Mass Flow Setpt s decimal 7/2 012 02 SCCM",
    ]
    if total:
        fields.append("009 Total Mass decimal 9/2 004 02 SL")
    fields += ["703 Gas string 6", "701 *Error string 3 ADC", "702 *Status string 3 MOV"]
    return [f"D{i:02} {field}" for i, field in enumerate(fields)]


class Fake:
    """Minimal stateful pyserial substitute for two controllers and fault injection."""
    def __init__(self):
        self.closed = False
        self.out = []
        self.commands = []
        self.gas = {"A": "Air", "C": "Ar"}
        self.sp = {"A": 0.0, "C": 0.0}
        self.modern = True
        self.total = False
        self.overrides = {}

    def reset_input_buffer(self):
        self.out.clear()

    def write(self, data):
        assert not self.closed and data.count(b"\r") == 1 and data.endswith(b"\r")
        text = data[:-1].decode("ascii")
        self.commands.append(text)
        unit, cmd = text[0], text[1:]
        if text in self.overrides:
            self.out.extend(self.overrides[text])
            return len(data)
        if cmd == "??D*":
            rows = layout(self.total)
        elif cmd == "??M*":
            version = "10v20.0" if self.modern else "9v02.0"
            rows = ["M00 ALICAT SCIENTIFIC", "M04 Model Number MC-100SCCM-D",
                    "M09 Software Revision " + version]
        elif cmd == "??G*":
            rows = ["G00     Air", "G01 Ar", "G08 N2"]
        elif cmd == "LR":
            rows = ["37 12 SCCM" + (" +0.00 +100.00" if self.modern else "")]
        elif cmd == "LSS":
            rows = ["S"]
        elif cmd == "FPF 5":
            rows = ["+100.00 12 SCCM"]
        elif cmd.startswith("LS "):
            _, value, code = cmd.split()
            assert code == "12"
            self.sp[unit] = float(value)
            rows = [f"+{value} +{value} 12 SCCM"]
        elif cmd == "GS 8 0":
            self.gas[unit] = "N2"
            rows = ["8 N2 Nitrogen"]
        elif cmd in ("", "G8"):
            if cmd:
                self.gas[unit] = "N2"
            total = "+1.25 " if self.total else ""
            rows = [f"+014.70 +023.60 -000.00 +000.00 +{self.sp[unit]:06.2f} {total}   {self.gas[unit]}"]
        else:
            raise AssertionError("Unexpected command " + text)
        self.out.extend(f"{unit} {line}\r".encode("ascii") for line in rows)
        return len(data)

    def read_until(self, expected, size):
        assert expected == b"\r" and size > 1
        return self.out.pop(0) if self.out else b""

    def close(self):
        self.closed = True

    @property
    def changes(self):
        return [c for c in self.commands if c[1:].startswith(("LS ", "G"))]


class AlicatTests(unittest.TestCase):
    def setUp(self):
        self.io = Fake()
        self.bus = AlicatBus("TEST", transport=self.io)
        self.addCleanup(self.bus.close)

    def test_serial_parameters_and_passive_open_close(self):
        with patch("alicat.serial.Serial", return_value=self.io) as serial_open:
            bus = AlicatBus("COM9")
            bus.close()
            params = serial_open.call_args.kwargs
            self.assertEqual((params["baudrate"], params["bytesize"], params["parity"],
                              params["stopbits"]), (19200, 8, "N", 1))
            self.assertFalse(params["rtscts"] or params["xonxoff"])
            self.assertEqual(self.io.commands, [])

    def test_multiple_channels_read_only_and_cached_format(self):
        self.assertEqual(self.bus.read("C")["gas"], "Ar")
        sample = self.bus.read("A")
        self.assertEqual(sample["temperature"], 23.6)
        self.assertEqual(sample["pressure"], 14.7)
        self.assertEqual(sample["mass_flow"], 0)
        self.assertIsNone(sample["totalizer"])
        self.bus.read("A")
        self.assertEqual(self.io.commands, ["C??D*", "C", "A??D*", "A", "A"])
        for action in (self.bus.set_setpoint, self.bus.set_gas):
            with self.assertRaises(PermissionError):
                action("A", 1)
        self.assertFalse(self.io.changes)

    def test_optional_totalizer_converts_standard_liters(self):
        self.io.total = True
        self.assertEqual(self.bus.read("A")["totalizer"], 1250)

    def test_never_send_invalid_addresses(self):
        for unit in ("a", "@", "??", "AA", "A\rAS2", 1, None):
            with self.subTest(unit=unit), self.assertRaises(ValueError):
                self.bus.read(unit)
        self.assertFalse(self.io.commands)

    def test_invalid_or_faulted_poll_disarms_every_channel(self):
        for reply in (b"", b"A 1 2 3 4 5 Air", b"?\r", b"C 1 2 3 4 5 Air\r",
                      b"A 1 2 3 4 Air\r", b"A 1 nan 3 4 5 Air\r",
                      b"A 1 2 inf 4 5 Air\r", b"A 1 2 3 4 5 Air MOV\r",
                      b"A 1 2 3 4 5 MOV\r", b"A 1 2 3 4 5 0\r", b"A 1 2 3 4 5 6 Air\r",
                      b"A 1 2 3 4 5 Air HLD MOV TMF\r"):
            with self.subTest(reply=reply):
                self.bus.enable_writes({"A": 10, "C": 15})
                self.io.overrides["A"] = [reply]
                with self.assertRaises(OSError):
                    self.bus.read("A")
                with self.assertRaises(PermissionError):
                    self.bus.set_setpoint("C", 5)
                self.io.overrides.clear()
                self.assertFalse(self.io.changes)

    def test_unknown_layout_units_and_field_order_rejected(self):
        for bad in ("SLPM", "CCM", "ID", "gap", "extra"):
            rows = layout()
            if bad == "gap":
                del rows[2]
            elif bad == "ID":
                rows[6] = rows[6].replace("037", "036")
            elif bad == "extra":
                rows.append("D10 011 Batch")
            else:
                rows[6] = rows[6].replace("SCCM", bad)
            self.io.overrides["A??D*"] = [f"A {row}\r".encode() for row in rows]
            with self.subTest(bad=bad), self.assertRaises(OSError):
                self.bus.read("A")

    def test_no_partial_authorization(self):
        for cmd, reply in (("C??M*", b"C M04 Model Number M-10SCCM-D\r"),
                           ("CLR", b"C 34 10 PSIA 0 20\r"), ("CLSS", b"C A\r"),
                           ("CFPF 5", b"C 1.00 7 SLPM\r"), ("CFPF 5", b"C 1.00 12 SCCM\r")):
            self.io.overrides = {cmd: [reply]}
            with self.subTest(cmd=cmd), self.assertRaises((ValueError, OSError)):
                self.bus.enable_writes({"A": 10, "C": 10})
            with self.assertRaises(PermissionError):
                self.bus.set_setpoint("A", 1)
        self.assertFalse(self.io.changes)

    def test_finite_limits_range_and_decimal_precision(self):
        for invalid in (0, -1, 101, float("inf"), float("nan"), True, "1"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.bus.enable_writes({"A": invalid})
        self.io.overrides["ALR"] = [b"A 37 12 SCCM +1.00 +80.00\r"]
        self.bus.enable_writes({"A": 50})
        count = len(self.io.commands)
        for invalid in (-1, 0, 51, 12.345, float("nan"), float("inf"), True, "12\r"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.bus.check_setpoint("A", invalid)
        self.assertEqual(len(self.io.commands), count)
        self.assertFalse(self.io.changes)

    def test_setpoint_has_address_and_unit_and_separate_readback(self):
        self.bus.enable_writes({"A": 50, "C": 60})
        self.assertFalse(self.io.changes)
        self.assertEqual(self.bus.set_setpoint("C", 9.25)["setpoint"], 9.25)
        self.assertEqual(self.io.commands[-2:], ["CLS 9.25 12", "C"])
        self.assertEqual(self.io.sp["A"], 0)
        self.bus.disable_writes()
        with self.assertRaises(PermissionError):
            self.bus.set_setpoint("C", 0)
        self.bus.close()
        self.assertEqual(self.io.changes, ["CLS 9.25 12"])

    def test_changed_control_variable_or_external_gas_prevents_write(self):
        self.bus.enable_writes({"A": 50})
        self.io.overrides["ALR"] = [b"A 36 12 CCM 0 100\r"]
        with self.assertRaises(OSError):
            self.bus.set_setpoint("A", 5)
        self.io.overrides.clear()
        self.bus.enable_writes({"A": 50})
        self.io.gas["A"] = "He"
        with self.assertRaises(OSError):
            self.bus.set_setpoint("A", 5)
        self.assertFalse(self.io.changes)

    def test_write_ambiguity_revokes_permission_without_retry(self):
        for ack in (b"", b"A 0 12.00 12 SCCM\r", b"A 12.00 12.00 12 SCCM\r"):
            self.bus.enable_writes({"A": 50})
            self.io.commands.clear()
            # Last case echoes requested value but leaves the actual setting unchanged.
            self.io.overrides["ALS 12.00 12"] = [ack]
            with self.subTest(ack=ack), self.assertRaises(OSError):
                self.bus.set_setpoint("A", 12)
            with self.assertRaises(PermissionError):
                self.bus.set_setpoint("A", 13)
            self.assertEqual(self.io.changes, ["ALS 12.00 12"])

    def test_gas_selection_checks_installation_and_zero(self):
        self.assertEqual([GASES[k] for k in ("Air", "Ar", "CO2", "N2")], [0, 1, 4, 8])
        self.bus.enable_writes({"A": 50})
        with self.assertRaises(OSError):
            self.bus.set_gas("A", "CO2")
        self.bus.enable_writes({"A": 50})
        self.io.sp["A"] = 1
        with self.assertRaises(ValueError):
            self.bus.set_gas("A", "N2")
        self.assertFalse(self.io.changes)

    def test_gas_selection_uses_supported_command_and_readback(self):
        for modern, command in ((True, "AGS 8 0"), (False, "AG8")):
            self.io.modern = modern
            self.io.gas["A"] = "Air"
            self.bus.enable_writes({"A": 50})
            self.assertEqual(self.bus.set_gas("A", "N2")["gas"], "N2")
            self.assertEqual(self.io.commands[-2:], [command, "A"])

    def test_partial_write_closes_transport(self):
        with patch.object(self.io, "write", return_value=1), self.assertRaises(OSError):
            self.bus.read("A")
        self.assertTrue(self.io.closed)
        with self.assertRaises(OSError):
            self.bus.read("A")

    def test_write_timeout_closes_transport(self):
        with patch.object(self.io, "write", side_effect=TimeoutError), self.assertRaises(TimeoutError):
            self.bus.read("A")
        self.assertTrue(self.io.closed)

    def test_old_firmware_can_read_but_cannot_write(self):
        self.io.overrides["A??M*"] = [b"A M00 ALICAT SCIENTIFIC\r",
                                    b"A M04 Model Number MC-100SCCM-D\r",
                                    b"A M09 Software Revision 8v30.0-R23\r"]
        self.assertEqual(self.bus.read("A")["gas"], "Air")
        with self.assertRaises(OSError):
            self.bus.enable_writes({"A": 10})
        with self.assertRaises(PermissionError):
            self.bus.set_setpoint("A", 1)
        self.assertFalse(self.io.changes)


if __name__ == "__main__":
    unittest.main()
