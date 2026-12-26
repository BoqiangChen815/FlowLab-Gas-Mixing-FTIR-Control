"""Preset validation, isolation and atomic storage. No hardware involved."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from recipes import RecipeStore


PLAN = dict(target="A", balance="C", low=10, high=40, total=100, interval=30,
            duration=3600, start_high=False, interval_unit=1, duration_unit=3600)


class RecipeStoreTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())) / "Parameters Δ"
        self.store = RecipeStore(self.folder)

    def test_whitelist_and_seconds_round_trip(self):
        self.assertEqual(self.store.list(False), [])
        self.assertFalse(self.folder.exists())
        unsafe = dict(armed=True, port="COM88", command="SENSITIVE", linked=True,
                      limits={"A": 100}, opus=True, timeout=1000, real=True)
        original = PLAN | unsafe
        self.store.save(False, " Dual-channel modulation Δ ", original)
        self.assertEqual(original, PLAN | unsafe)
        entries = RecipeStore(self.folder).list(False)
        self.assertEqual(entries, [{"name": "Dual-channel modulation Δ", "plan": PLAN}])
        text = next(self.folder.glob("*.json")).read_text(encoding="utf-8")
        self.assertIn("Dual-channel modulation Δ", text)
        self.assertNotIn("SENSITIVE", text)
        self.assertEqual(json.loads(text), entries)
        entries[0]["plan"]["target"] = "D"
        self.assertEqual(self.store.list(False)[0]["plan"]["target"], "A")

    def test_recent_first_and_explicit_overwrite(self):
        self.store.save(False, "A", PLAN)
        self.store.save(False, "B", PLAN)
        for overwrite in (False, 1, "yes", None):
            with self.subTest(overwrite=overwrite), self.assertRaises(ValueError):
                self.store.save(False, " A ", PLAN, overwrite)
        self.assertEqual([r["name"] for r in self.store.list(False)], ["B", "A"])
        changed = PLAN | dict(duration=180, duration_unit=60, start_high=True)
        self.store.save(False, "A", changed, overwrite=True)
        self.assertEqual(self.store.list(False),
                         [{"name": "A", "plan": changed}, {"name": "B", "plan": PLAN}])

    def test_isolated_mode_validation_and_delete(self):
        fast = PLAN | dict(interval=0.25, duration=2.5, duration_unit=1)
        self.store.save(False, "Duplicate name", fast)
        with self.assertRaises(ValueError):
            self.store.save(True, "Duplicate name", fast)
        self.store.save(True, "Duplicate name", PLAN)
        self.assertEqual(self.store.list(True)[0]["plan"], PLAN)
        self.assertEqual(self.store.list(False)[0]["plan"], fast)
        self.store.delete(True, "Duplicate name")
        with self.assertRaises(ValueError):
            self.store.delete(True, "Duplicate name")
        self.assertEqual(self.store.list(True), [])
        self.assertEqual(self.store.list(False)[0]["plan"], fast)

    def test_reject_incorrect_types_and_parameters(self):
        for k in PLAN:
            with self.subTest(missing=k), self.assertRaises(ValueError):
                self.store.save(False, "X", {a: b for a, b in PLAN.items() if a != k})
        for invalid in (dict(low="1"), dict(low=True), dict(high=float("inf")),
                        dict(interval=float("nan")), dict(duration=False), dict(total=10**500),
                        dict(start_high=0), dict(interval_unit=True), dict(duration_unit=60.0),
                        dict(duration_unit=24), dict(target="a"), dict(balance="A"),
                        dict(target="AZ"), dict(target=123), dict(high=101),
                        dict(low=43), dict(duration=-1), dict(interval=0.001),
                        dict(duration=2.0001), dict(duration=100001, interval=1)):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.store.save(False, "X", PLAN | invalid)
        self.assertEqual(self.store.list(False), [])

    def test_name_and_mode_validation(self):
        for bad in (False, 3, None, "", "   ", "Sta\nrt", "x" * 31):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.store.save(False, bad, PLAN)
        for bad in (0, 1, "False", None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.store.list(bad)
        self.store.save(False, "x" * 30, PLAN)
        self.assertEqual(len(self.store.list(False)), 1)

    def test_limit_per_mode_and_replacement_at_capacity(self):
        # Seed the valid JSON to avoid requiring 200 disk flushes on Windows.
        for real in [False, True]:
            self.store.save(real, "0", PLAN)
        for file in self.folder.glob("*.json"):
            file.write_text(json.dumps([dict(name=str(i), plan=PLAN) for i in range(100)]),
                            encoding="utf-8")
        for real in [False, True]:
            self.assertEqual(len(self.store.list(real)), 100)
            with self.assertRaises(ValueError):
                self.store.save(real, "101", PLAN)
            self.store.save(real, "99", PLAN, overwrite=True)
            self.assertEqual(self.store.list(real)[0]["name"], "99")
            self.store.delete(real, "99")
            self.store.save(real, "New preset", PLAN)
            self.assertEqual(len(self.store.list(real)), 100)

    def test_read_invalid_store_without_destroying_it(self):
        self.store.save(False, "Test", PLAN)
        path = next(self.folder.glob("*.json"))
        for content in (b"\x80", b"{", b'{"recipes":[]}', b'[{"name":"x","plan":{}}]',
                        json.dumps([dict(name="x", plan=PLAN)] * 2).encode()):
            path.write_bytes(content)
            with self.assertRaises(ValueError):
                self.store.save(False, "Other", PLAN)
            self.assertEqual(path.read_bytes(), content)
            self.assertEqual(self.store.list(True), [])

    def test_atomic_replace_error_does_not_damage_previous_data(self):
        self.store.save(False, "Old", PLAN)
        with patch("recipes.os.replace", side_effect=OSError("blocked")):
            with self.assertRaises(ValueError):
                self.store.save(False, "New", PLAN)
        self.assertEqual([r["name"] for r in self.store.list(False)], ["Old"])
        self.assertFalse(list(self.folder.glob("*.tmp")))

    def test_concurrent_saves_from_desktop_threads(self):
        def save(i):
            RecipeStore(self.folder).save(False, str(i), PLAN)
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(save, range(8)))
        self.assertEqual({item["name"] for item in self.store.list(False)}, set(map(str, range(8))))


if __name__ == "__main__":
    unittest.main()

