"""Command templates and TXT import. Uses synthetic data and temporary folders only."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from opus_library import CommandLibrary


LINES = [
    "GET_VERSION",
    "REQUEST_MODE",
    r"COMMAND_LINE MeasureReference (0, {EXP='Example.xpm', XPP='D:\XPM, test'})",
    r"COMMAND_LINE MeasureSample (0, {NAM='Sample_001', PTH='C:\Data Folder'})",
    r"COMMAND_LINE MeasureRepeated (0, {REP=4, DLR=3, NAM='A, B', NSS=16})",
]


class LibraryTest(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.lib = CommandLibrary(folder / "templates")
        self.txt = folder / "example.txt"
        self.store = folder / "templates" / "opus-commands.json"

    def test_import_and_deduplicate_mixed_text(self):
        contents = "\n\n".join([*LINES, LINES[1], 'curl.exe --silent "%s"',
                               "# GET_VERSION", "Time Resolution: 1 s", "COMMAND_LINE invalid("])
        self.txt.write_text(contents, encoding="utf-8-sig")
        with patch("subprocess.Popen") as process:
            self.assertEqual(self.lib.import_file(self.txt), 5)
            process.assert_not_called()
        rows = self.lib.list()
        self.assertEqual([i["name"] for i in rows], ["GET_VERSION", "REQUEST_MODE",
                         "MeasureReference", "MeasureSample", "MeasureRepeated"])
        self.assertEqual([i["command"] for i in rows], LINES)
        self.assertTrue(all(i["timeout"] == 3600 for i in rows))
        self.assertEqual(self.lib.import_file(self.txt), 0)
        self.assertEqual(self.txt.read_text(encoding="utf-8-sig"), contents)
        self.assertEqual(json.loads(self.store.read_text(encoding="utf-8")), rows)

    def test_import_other_functions_and_non_overwriting_names(self):
        existing = dict(name="MeasureSample", command="GET_VERSION", timeout=6800)
        self.lib.save(**existing)
        lines = [LINES[0], LINES[3], LINES[3].replace("001", "002"),
                 "COMMAND_LINE FutureFunction (0, {OPT='τ'})", "GET_VERSION_EXTENDED"]
        self.txt.write_text("\n".join(lines), encoding="utf-16")
        self.assertEqual(self.lib.import_file(self.txt), 4)
        rows = self.lib.list()
        self.assertEqual(rows[-1], existing)
        self.assertEqual([i["name"] for i in rows[:-1]], [
            "MeasureSample (2)", "MeasureSample (3)", "FutureFunction", "GET_VERSION_EXTENDED"])
        self.assertEqual([i["command"] for i in rows[:-1]], lines[1:])

    def test_empty_library_and_invalid_import(self):
        self.assertEqual(self.lib.list(), [])
        self.txt.write_text("Just notes\n", encoding="utf-8")
        self.assertEqual(self.lib.import_file(self.txt), 0)
        for blob in (b"\xff", b"x" * (1024**2 + 1), b"COMMAND_LINE Test(" + b"x" * 8200 + b")"):
            self.txt.write_bytes(blob)
            with self.assertRaises(ValueError):
                self.lib.import_file(self.txt)
            self.assertFalse(self.store.exists())
        with self.assertRaises(ValueError):
            self.lib.import_file(self.txt.with_name("missing.txt"))

    def test_manual_save_overwrite_and_delete(self):
        self.lib.save(" Test ", "  CUSTOM_COMMAND 'X, Y' ", 1)
        self.lib.save("Δ", LINES[2], 86400)
        fresh = CommandLibrary(self.store.parent)
        self.assertEqual(fresh.list()[1], dict(name="Test", command="CUSTOM_COMMAND 'X, Y'", timeout=1))
        for flag in (None, False, "True", 1):
            with self.assertRaises(ValueError):
                fresh.save("Test", LINES[4], overwrite=flag)
        fresh.save("Test", LINES[4], 8000, overwrite=True)
        self.assertEqual(self.lib.list()[0], dict(name="Test", command=LINES[4], timeout=8000))
        self.lib.delete(" Test ")
        self.assertEqual(fresh.list(), [dict(name="Δ", command=LINES[2], timeout=86400)])
        with self.assertRaises(ValueError):
            self.lib.delete("Test")

    def test_optional_duration_estimate_round_trip(self):
        self.lib.save("Legacy", LINES[0])
        self.lib.save("Series", LINES[4], 7200, False, 12.375)
        self.lib.save("Single", LINES[3], estimate=3)
        expected = [
            dict(name="Single", command=LINES[3], timeout=3600, estimate=3),
            dict(name="Series", command=LINES[4], timeout=7200, estimate=12.375),
            dict(name="Legacy", command=LINES[0], timeout=3600),
        ]
        self.assertEqual(json.loads(self.store.read_text(encoding="utf-8")), expected)
        self.assertEqual(CommandLibrary(self.store.parent).list(), expected)
        self.lib.save("Series", LINES[4], 7200, overwrite=True, estimate=None)
        self.assertNotIn("estimate", self.lib.list()[0])
        self.assertEqual(self.lib.list()[0]["command"], LINES[4])

    def test_invalid_estimates_do_not_overwrite(self):
        self.lib.save("Series", LINES[4], estimate=12.375)
        original = self.store.read_bytes()
        for bad in (True, False, "3", 0, -0.5, [], float("nan"), float("inf"), -float("inf"), 10**500):
            with self.subTest(estimate=bad), self.assertRaises(ValueError):
                self.lib.save("Series", LINES[0], overwrite=True, estimate=bad)
            self.assertEqual(self.store.read_bytes(), original)

    def test_limits_and_rejected_types(self):
        for name in (False, None, " ", "a\nb", "x" * 65):
            with self.assertRaises(ValueError):
                self.lib.save(name, LINES[0])
        for command in (None, 0, " ", "a\nb", "a\rb", "a\0b", "x" * 8193):
            with self.assertRaises(ValueError):
                self.lib.save("X", command)
        for timeout in (True, 1.5, 0, -1, 86401, "5", None):
            with self.assertRaises(ValueError):
                self.lib.save("X", LINES[0], timeout)
        self.lib.save("x" * 64, "x" * 8192)
        self.assertEqual(len(self.lib.list()), 1)

    def test_limit_and_failed_import_are_atomic(self):
        self.lib.save("X", LINES[0])
        before = self.store.read_bytes()
        lines = [f"COMMAND_LINE Future{i} (0, {{}})" for i in range(200)]
        self.txt.write_text("\n".join(lines), encoding="utf-8")
        with self.assertRaises(ValueError):
            self.lib.import_file(self.txt)
        self.assertEqual(self.store.read_bytes(), before)
        self.lib.delete("X")
        self.assertEqual(self.lib.import_file(self.txt), 200)
        with self.assertRaises(ValueError):
            self.lib.save("new", LINES[0])
        self.lib.save("Future1", LINES[1], overwrite=True)
        self.assertEqual(len(self.lib.list()), 200)

    def test_damaged_library_kept_intact(self):
        self.lib.save("X", LINES[0])
        row = self.lib.list()[0]
        self.txt.write_text(LINES[2], encoding="utf-8")
        for raw in (b"\x80", b"{", b"{}", b"[1]", b'[{"name":"X"}]',
                    b'[{"name":"X","command":"A","command":"B","timeout":2}]',
                    json.dumps([row | {"estimate": False}]).encode(),
                    json.dumps([row, row]).encode(), json.dumps([row | {"timeout": True}]).encode(),
                    json.dumps([row | {"unexpected_key": "data"}]).encode()):
            self.store.write_bytes(raw)
            for fn, args in [(self.lib.list, ()), (self.lib.save, ("Y", LINES[1])),
                             (self.lib.delete, ("X",)), (self.lib.import_file, (self.txt,))]:
                with self.assertRaises(ValueError):
                    fn(*args)
                self.assertEqual(self.store.read_bytes(), raw)

    def test_failed_atomic_write_keeps_previous_library(self):
        self.lib.save("X", LINES[0])
        before = self.store.read_bytes()
        with patch("opus_library.os.replace", side_effect=OSError("blocked")), self.assertRaises(ValueError):
            self.lib.save("Y", LINES[1])
        self.assertEqual(self.store.read_bytes(), before)
        self.assertFalse(list(self.store.parent.glob("*.tmp")))

    def test_concurrent_bridge_calls(self):
        def save(i):
            CommandLibrary(self.store.parent).save(str(i), f"TEST_{i}")
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(save, range(8)))
        self.assertEqual({i["name"] for i in self.lib.list()}, set(map(str, range(8))))


if __name__ == "__main__":
    unittest.main()
