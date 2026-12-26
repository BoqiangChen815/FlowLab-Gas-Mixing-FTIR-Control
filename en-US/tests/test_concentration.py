"""Concentration calculations and preset migration. No devices are accessed."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from model import Plan
from recipes import RecipeStore


LIMITS = {"A": 100, "C": 100}
FLOW = dict(target="A", balance="C", low=1, high=5, total=100, interval=30,
            duration=75, start_high=False, interval_unit=1, duration_unit=1)
MIX = FLOW | dict(mode="percent", stock=20)
FIXED = MIX | dict(constant=True, low=5, high=5, interval=75, start_high=True,
                   precision=2, background=0)


class ConcentrationPlanTest(unittest.TestCase):
    def test_legacy_flow_is_unchanged(self):
        p = Plan.parse(FLOW, LIMITS)
        self.assertEqual(p, Plan.parse(FLOW | dict(mode="flow"), LIMITS))
        self.assertEqual(p.mode, "flow")
        self.assertEqual((p.stock, p.background, p.low_pct, p.high_pct, p.precision), (None,) * 5)
        self.assertEqual(p.values(0), {"A": 1, "C": 99})
        self.assertEqual(p.values(1), {"A": 5, "C": 95})

    def test_fixed_target_single_segment(self):
        self.assertFalse(Plan.parse(FLOW, LIMITS).constant)
        self.assertFalse(Plan.parse(MIX, LIMITS).constant)
        for seconds, real in ((0.25, False), (1, True), (75.001, True), (86400, True)):
            with self.subTest(seconds=seconds):
                p = Plan.parse(FIXED | dict(interval=seconds, duration=seconds), LIMITS, real)
                self.assertTrue(p.constant)
                self.assertEqual((p.low_pct, p.high_pct), (5, 5))
                self.assertEqual(p.segments, 1)
                self.assertEqual(p.end_ms(0), round(seconds * 1000))
                for elapsed in (0, seconds / 2, seconds, seconds + 1):
                    self.assertEqual(p.index(elapsed), 0)
                    self.assertEqual(p.values(p.index(elapsed)), {"A": 25, "C": 75})

    def test_fixed_target_endpoints_rounding_and_limits(self):
        for target, expected in ((2, 0), (3, 33.33), (5, 100)):
            data = FIXED | dict(background=2, stock=5, low=target, high=target)
            self.assertEqual(Plan.parse(data, LIMITS).values(0),
                             {"A": expected, "C": round(100 - expected, 2)})
        for limits in ({"A": 24.99, "C": 100}, {"A": 100, "C": 74.99}):
            with self.subTest(limits=limits), self.assertRaises(ValueError):
                Plan.parse(FIXED, limits)

    def test_fixed_target_requires_one_explicitly_selected_concentration(self):
        for changes in (dict(constant=False), dict(constant=1), dict(constant="true"),
                        dict(mode="flow", low=1), dict(low=1), dict(high=5.000001),
                        dict(background=6), dict(stock=4), dict(stock=5, background=5),
                        dict(interval=74), dict(interval=76), dict(interval_unit=60),
                        dict(start_high=False), dict(interval=86401, duration=86401),
                        dict(interval=0.999, duration=0.999), dict(interval=5.0001, duration=5.0001)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                Plan.parse(FIXED | changes, LIMITS, real=True)

    def test_stock_dilution_and_timing(self):
        p = Plan.parse(MIX, LIMITS)
        self.assertEqual((p.mode, p.stock, p.background, p.precision), ("percent", 20, 0, 6))
        self.assertEqual((p.low_pct, p.high_pct), (1, 5))
        self.assertEqual((p.low, p.high), (5, 25))
        self.assertEqual(p.segments, 3)
        self.assertEqual(p.values(p.index(29.999)), {"A": 5, "C": 95})
        self.assertEqual(p.values(p.index(30)), {"A": 25, "C": 75})
        self.assertEqual(p.values(p.index(60)), {"A": 5, "C": 95})
        self.assertEqual(p.end_ms(2), 75000)

    def test_nonzero_background_and_swapped_channels(self):
        p = Plan.parse(MIX | dict(stock=22, background=2, low=4, high=7,
                                  target="C", balance="A", start_high=True), LIMITS)
        self.assertEqual(p.values(0), {"C": 25, "A": 75})
        self.assertEqual(p.values(1), {"C": 10, "A": 90})

    def test_concentration_endpoints(self):
        p = Plan.parse(MIX | dict(background=1, high=20), LIMITS)
        self.assertEqual(p.values(0), {"A": 0, "C": 100})
        self.assertEqual(p.values(1), {"A": 100, "C": 0})

    def test_round_half_up_and_complement(self):
        p = Plan.parse(MIX | dict(stock=8, low=1, high=3, precision=0), LIMITS)
        self.assertEqual(p.values(0), {"A": 13, "C": 87})
        self.assertEqual(p.values(1), {"A": 38, "C": 62})
        # Binary round() would give 1.00 for 1.005. The exact half rounds up.
        p = Plan.parse(MIX | dict(stock=100, low=10.05, high=20, total=10, precision=2), LIMITS)
        self.assertEqual(p.values(0), {"A": 1.01, "C": 8.99})
        p = Plan.parse(MIX | dict(stock=3, high=2), LIMITS)
        self.assertEqual(p.values(0), {"A": 33.333333, "C": 66.666667})
        self.assertEqual(p.values(1), {"A": 66.666667, "C": 33.333333})

    def test_channel_limits_apply_to_converted_and_rounded_flows(self):
        p = MIX | dict(stock=8, low=1, high=3, precision=0)
        self.assertEqual(Plan.parse(p, {"A": 38, "C": 87}).high, 38)
        for limits in ({"A": 37.99, "C": 100}, {"A": 100, "C": 86.99}, {"A": 100}):
            with self.subTest(limits=limits), self.assertRaises(ValueError):
                Plan.parse(p, limits)

    def test_invalid_mixtures_and_timing(self):
        for changes in (dict(mode="percentage"), dict(mode=False), dict(mode=None),
                        dict(stock=None), dict(stock=True), dict(stock=float("nan")),
                        dict(stock=101), dict(stock=10**400), dict(low=-1), dict(high=21),
                        dict(background=-1), dict(background=1.01), dict(background=20),
                        dict(background=float("inf")), dict(stock=0), dict(stock=3),
                        dict(low=5), dict(high=0), dict(total=0), dict(total=-5),
                        dict(precision=-1), dict(precision=7), dict(precision=2.0),
                        dict(precision=True), dict(precision="2"), dict(total=1.0000001),
                        dict(total=1.23, precision=1), dict(high=1.01, precision=0),
                        dict(high=1.00000001), dict(interval=2.0001), dict(duration=6.0001),
                        dict(interval=0.25), dict(balance="A"), dict(start_high=1)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                Plan.parse(MIX | changes, LIMITS, real=True)


class ConcentrationRecipeTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.store = RecipeStore(self.folder)

    def test_original_inputs_survive_round_trip_without_commands(self):
        plan = MIX | dict(stock=19.5, background=0.5, precision=2)
        self.store.save(False, "Mix", plan | dict(command="PRIVATE", linked=True))
        self.assertEqual(self.store.list(False), [{"name": "Mix", "plan": plan}])
        loaded = self.store.list(False)[0]["plan"]
        self.assertEqual(Plan.parse(loaded, LIMITS), Plan.parse(plan, LIMITS))
        self.assertNotEqual(Plan.parse(loaded, LIMITS).low, plan["low"])
        self.assertEqual(self.store.list(True), [])

    def test_fixed_preset_preserves_target_and_units(self):
        data = FIXED | dict(interval_unit=60, duration_unit=60)
        self.store.save(False, "Fixed", data)
        for changes in (dict(constant=1), dict(interval_unit=1), dict(low=0), dict(interval=70)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.store.save(False, "Fixed", data | changes, overwrite=True)
        loaded = RecipeStore(self.folder).list(False)[0]["plan"]
        self.assertEqual(loaded, data)
        self.assertTrue(Plan.parse(loaded, LIMITS).constant)

    def test_upgrade_keeps_legacy_files_unchanged(self):
        old = [{"name": "Legacy", "plan": FLOW}]
        for real, mode in ((True, "hardware"), (False, "simulation")):
            with self.subTest(mode=mode):
                legacy = self.folder / f"recipes-{mode}.json"
                upgraded = self.folder / f"recipes-v2-{mode}.json"
                legacy.write_text(json.dumps(old), encoding="utf-8-sig")
                original = legacy.read_bytes()
                self.assertEqual(self.store.list(real), old)
                self.assertFalse(upgraded.exists())
                self.store.save(real, "Mix", MIX)
                expected = [{"name": "Mix", "plan": MIX | dict(precision=6, background=0)}, *old]
                self.assertEqual(json.loads(upgraded.read_text(encoding="utf-8")), expected)
                self.assertEqual(self.store.list(real), expected)
                self.store.delete(real, "Mix")
                self.store.delete(real, "Legacy")
                self.assertEqual(self.store.list(real), [])
                self.assertEqual(legacy.read_bytes(), original)

    def test_invalid_preset_cannot_replace_saved_values(self):
        self.store.save(False, "Good", FLOW)
        for changes in (dict(mode="bad"), dict(stock="20"), dict(stock=True),
                        dict(background="0"), dict(precision=False), dict(background=2),
                        dict(high=1.00000001), dict(total=1.234, precision=2)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.store.save(False, "Good", MIX | changes, overwrite=True)
        self.assertEqual(self.store.list(False), [{"name": "Good", "plan": FLOW}])


if __name__ == "__main__":
    unittest.main()
