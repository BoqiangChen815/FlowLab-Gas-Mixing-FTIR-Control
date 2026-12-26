"""Integration checks for local OPUS settings and calculated concentration columns."""
import csv
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
import subprocess

from app import Bridge
from controller import Controller
from peripherals import opus_command


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.c = Controller(folder.name, clock=lambda: 5.0)
        self.addCleanup(self.c.close)
        self.api = Bridge(self.c)
        self.api._window = Mock()

    def test_editing_and_import_do_not_dispatch(self):
        with patch.object(self.c, "_send") as dispatch:
            self.assertEqual(self.api.opus_editor("list")["items"], [])
            command = dict(name="Demo", command="COMMAND_LINE MeasureSample (0, {EXP='demo.xpm'})",
                           timeout=7200, estimate=3.75)
            self.assertEqual(self.api.opus_editor("save", command)["items"], [command])
            self.assertFalse(self.api.opus_editor("save", command)["ok"])
            self.assertTrue(self.api.opus_editor("delete", {"name": "Demo"})["ok"])
            self.api._window.create_file_dialog.return_value = None
            self.assertTrue(self.api.opus_editor("import")["canceled"])
            fixture = self.c.folder / "demo.txt"
            fixture.write_text("GET_VERSION\nREQUEST_MODE\ncurl.exe --silent", encoding="utf-8")
            self.api._window.create_file_dialog.return_value = (str(fixture),)
            self.assertEqual(self.api.opus_editor("import")["count"], 2)
            self.assertEqual(self.api.opus_editor("import")["count"], 0)
            dispatch.assert_not_called()

    @patch("peripherals.subprocess.run")
    def test_long_wait_applies_to_transport(self, run):
        self.assertEqual(self.c._check_opus({"command": "GET_VERSION"})[1], 3600)
        run.return_value = subprocess.CompletedProcess([], 0, b"OK\n200", b"")
        for seconds in (3601, 7200, 86400):
            args = self.c._check_opus(dict(command="GET_VERSION", timeout=seconds))
            self.assertEqual(opus_command(*args), "OK")
            options = run.call_args.args[0]
            self.assertEqual(float(options[options.index("--max-time")+1]), seconds)
            self.assertEqual(run.call_args.kwargs["timeout"], seconds+2)
        for seconds in (0, 86401, True):
            with self.assertRaises(ValueError):
                self.c._check_opus(dict(command="GET_VERSION", timeout=seconds))

    def test_rounding_is_logged_separately_from_requested_target(self):
        p = dict(generation=self.c.generation, mode="percent", target="A", balance="C",
                 low=0, high=5, stock=30, background=0, precision=1, total=100,
                 duration=5, interval=1, start_high=True)
        self.assertTrue(self.c.command("start", p)["ok"])
        self.c.tick()
        with self.c.record.path.open(encoding="utf-8-sig",newline="") as src:
            row = list(csv.DictReader(src))[-1]
        self.assertEqual(row["input_mode"], "percent")
        self.assertEqual(float(row["target_pct"]), 5)
        self.assertAlmostEqual(float(row["calculated_pct"]), 5.01)
        self.assertEqual(float(row["stock_pct"]), 30)
        self.assertEqual(float(row["background_pct"]), 0)
        self.assertEqual(row["flow_decimals"], "1")

    def test_fixed_target_has_no_follow_up_writes(self):
        p = dict(generation=self.c.generation, mode="percent", constant=True, target="A", balance="C",
                 low=5, high=5, stock=20, background=0, precision=2, total=100,
                 duration=3, interval=3, start_high=True)
        with patch.object(self.c.bus,"set_setpoint",wraps=self.c.bus.set_setpoint) as setpoint:
            self.assertTrue(self.c.command("start", p)["ok"])
            self.assertEqual(self.c.data["A"]["setpoint"], 25)
            self.assertEqual(self.c.data["C"]["setpoint"], 75)
            self.c.clock = lambda: 8.0
            self.c.tick()
            self.assertEqual(self.c.status, "done")
            self.assertEqual(setpoint.call_count, 2)

