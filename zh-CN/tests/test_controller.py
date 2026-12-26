"""Exercise the scheduler with a manual clock. All instrument boundaries are fakes."""
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import time
import unittest
from unittest.mock import call, patch

from controller import Controller
from model import Plan, Simulator


PLAN = dict(target="A", balance="C", low=10, high=40, total=100, interval=2, duration=8)
LIMITS = {"A": 50, "C": 90}


class PlanTest(unittest.TestCase):
    def test_boundaries_and_complement(self):
        p = Plan.parse(PLAN, LIMITS, real=True)
        self.assertEqual(p.segments, 4)
        self.assertEqual([p.index(t) for t in (-1, 0, 1.999, 2, 4, 6, 100)],
                         [0, 0, 0, 1, 2, 3, 3])
        self.assertEqual(p.values(0), {"A": 10, "C": 90})
        self.assertEqual(p.values(1), {"A": 40, "C": 60})
        self.assertEqual(p.values(2), p.values(0))
        decimal = Plan.parse(PLAN | dict(low=0.1, high=0.2, total=0.3), LIMITS)
        self.assertEqual(decimal.values(1), {"A": 0.2, "C": 0.1})

    def test_duration_rounds_up_only_the_number_of_segments(self):
        for seconds, count in ((1, 1), (2, 1), (2.001, 2), (4, 2), (4.5, 3), (60, 30)):
            with self.subTest(seconds=seconds):
                p = Plan.parse(PLAN | dict(duration=seconds), LIMITS, real=True)
                self.assertEqual(p.duration, seconds)
                self.assertEqual(p.segments, count)
                boundaries = [p.end_ms(i) for i in range(count)]
                self.assertEqual(boundaries, [2000 * i for i in range(1, count)] + [round(seconds * 1000)])
                self.assertEqual(p.index(seconds), count - 1)
                self.assertEqual(p.index(seconds + 60), count - 1)

    def test_millisecond_boundaries_are_not_float_division_artifacts(self):
        p = Plan.parse(PLAN | dict(interval=0.3, duration=2.1), LIMITS)
        self.assertEqual(p.segments, 7)
        for index in range(1, 7):
            with self.subTest(index=index):
                self.assertEqual(p.index((index * 300 - 1) / 1000), index - 1)
                self.assertEqual(p.index(index * 300 / 1000), index)

    def test_duration_limits_and_retired_step_parameter(self):
        p = Plan.parse(PLAN | dict(interval=0.25, duration=0.25), LIMITS)
        self.assertEqual(p.segments, 1)
        maximum = Plan.parse(PLAN | dict(interval=0.25, duration=25000), LIMITS)
        self.assertEqual(maximum.segments, 100000)
        for seconds in (.249, 25000.001):
            with self.subTest(seconds=seconds), self.assertRaises(ValueError):
                Plan.parse(PLAN | dict(interval=0.25, duration=seconds), LIMITS)
        old = PLAN.copy()
        old.pop("duration")
        with self.assertRaises(ValueError):
            Plan.parse(old | {"last": 3}, LIMITS)

    def test_invalid_or_unsafe_plan(self):
        for changes in (
            dict(balance="A"), dict(target="Z"), dict(high=10), dict(low=-1),
            dict(high=51), dict(total=101), dict(total=39), dict(duration=0),
            dict(duration=-1), dict(duration=True), dict(duration=None), dict(duration=""),
            dict(duration=.999), dict(duration="nan"), dict(duration=float("inf")),
            dict(duration=1.0001), dict(interval=1.0001), dict(interval="nan"), dict(high=float("inf")),
            dict(interval=0.5), dict(interval=86401), dict(low=None),
            dict(start_high=1), dict(start_high="false"), dict(start_high=None),
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                Plan.parse(PLAN | changes, LIMITS, real=True)
        self.assertEqual(Plan.parse(PLAN | dict(interval=0.25), LIMITS).interval, 0.25)


class ControllerTest(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.now = 0.0
        self.ports = self.enterContext(patch("controller.ports", return_value=["COM8", "COM9"]))
        self.bus_class = self.enterContext(patch("controller.AlicatBus", autospec=True))
        self.valve_class = self.enterContext(patch("controller.Valve", autospec=True))
        self.opus = self.enterContext(patch("controller.opus_command", return_value="OPUS OK"))
        self.bus = self.bus_class.return_value
        self.valve = self.valve_class.return_value
        self.valve.read.return_value = "A"
        self.valve.move.side_effect = lambda pos: pos
        self.mfc = Simulator()
        self.bus.read.side_effect = self.mfc.read
        self.bus.set_setpoint.side_effect = self.mfc.set_setpoint
        self.bus.set_gas.side_effect = self.mfc.set_gas
        self.c = Controller(directory=self.directory, clock=lambda: self.now)
        self.addCleanup(self.c.close)

    def send(self, name, ok=True, **payload):
        result = self.c.command(name, dict(payload, generation=self.c.generation))
        self.assertIs(result["ok"], ok, (name, result))

    def hardware(self, arm=True, **changes):
        p = dict(real=True, port="COM8", valveport="COM9", ids=["A", "C"], opus=True)
        self.send("connect", **(p | changes))
        if arm:
            self.send("arm", limits=LIMITS)

    def tick(self, seconds):
        self.now += seconds
        self.c.tick()

    def wait_opus(self):
        deadline = time.monotonic() + 3
        while self.c.view()["opus_busy"] and time.monotonic() < deadline:
            time.sleep(.005)
        self.assertFalse(self.c.view()["opus_busy"])

    def rows(self):
        with Path(self.c.view()["file"]).open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))

    def test_simulation_isolated_manual_controls(self):
        state = self.c.view()
        self.assertFalse(state["real"])
        self.assertEqual(state["ids"], list("ACE"))
        self.assertTrue(state["connected"])
        self.send("gas", ok=False, id="A", gas="N2")
        self.send("set", ok=False, id="A", value=101)
        self.send("set", id="A", value=0)
        self.tick(10)
        self.send("gas", id="A", gas="N2")
        self.send("valve", position="B")
        self.send("opus", command="GET_VERSION_EXTENDED")
        self.wait_opus()
        state = self.c.view()
        self.assertIn("模拟", state["response"])
        self.assertEqual(state["position"], "B")
        self.assertEqual(state["data"]["A"]["gas"], "N2")
        self.assertGreater(state["data"]["C"]["totalizer"], 0)
        for entry in (self.ports, self.bus_class, self.valve_class, self.opus):
            entry.assert_not_called()

    def test_complete_plan_holds_last_setpoints(self):
        self.send("start", **PLAN)
        self.send("set", ok=False, id="A", value=30)
        for index, flow in enumerate((10, 40, 10, 40)):
            if index:
                self.tick(2)
            state = self.c.view()
            self.assertTrue(state["active"])
            self.assertEqual(state["step"], index)
            self.assertEqual((state["segment"], state["segments"]), (index + 1, 4))
            self.assertEqual(state["data"]["A"]["setpoint"], flow)
            self.assertEqual(state["data"]["C"]["setpoint"], 100 - flow)
            self.assertEqual(state["data"]["E"]["setpoint"], 10)
        self.tick(1.75)
        self.assertTrue(self.c.active)
        self.tick(.25)
        state = self.c.view()
        self.assertEqual((state["status"], state["active"], state["elapsed"]), ("done", False, 8))
        self.assertEqual(state["data"]["A"]["setpoint"], 40)

    def test_exact_multiple_no_extra_write_at_deadline(self):
        self.hardware()
        self.send("start", **(PLAN | dict(duration=60, interval=10)))
        for i in range(1, 6):
            self.tick(10)
            self.assertTrue(self.c.active)
            self.assertEqual(self.c.step, i)
        self.assertEqual(self.bus.set_setpoint.call_count, 12)
        self.tick(10)
        self.tick(60)
        self.assertEqual(self.bus.set_setpoint.call_count, 12)
        self.assertEqual(self.c.status, "done")
        self.assertEqual(self.c.view()["elapsed"], 60)
        self.assertEqual(self.c.data["A"]["setpoint"], 40)
        self.assertEqual(self.c.data["C"]["setpoint"], 60)

    def test_partial_final_segment_runs_until_exact_duration(self):
        self.hardware()
        self.send("start", **(PLAN | dict(duration=4.5)))
        self.tick(2)
        self.tick(2)
        self.assertEqual(self.c.step, 2)
        self.assertEqual(self.c.data["A"]["setpoint"], 10)
        self.tick(.25)
        self.assertTrue(self.c.active)
        self.tick(.25)
        self.assertFalse(self.c.active)
        self.assertEqual(self.c.status, "done")
        self.assertEqual(self.c.view()["elapsed"], 4.5)
        self.assertEqual(self.bus.set_setpoint.call_count, 6)

    def test_duration_up_to_one_interval_never_switches(self):
        self.hardware()
        for seconds in (1, 2):
            with self.subTest(seconds=seconds):
                self.bus.set_setpoint.reset_mock()
                self.send("start", **(PLAN | dict(duration=seconds)))
                self.assertEqual(self.c.view()["elapsed"], 0)
                self.tick(seconds - .25)
                self.assertTrue(self.c.active)
                self.tick(.25)
                self.assertEqual(self.c.status, "done")
                self.assertEqual(self.c.view()["elapsed"], seconds)
                self.assertEqual(self.bus.set_setpoint.call_count, 2)
                self.assertEqual(self.c.data["A"]["setpoint"], 10)
                self.assertEqual(self.c.data["C"]["setpoint"], 90)

    def test_high_first_and_restart_with_low_first(self):
        self.send("start", **PLAN, start_high=True)
        for index, expected in enumerate((40, 10, 40)):
            if index:
                self.tick(2)
            self.assertEqual(self.c.step, index)
            self.assertEqual(self.c.data["A"]["setpoint"], expected)
            self.assertEqual(self.c.data["C"]["setpoint"], 100 - expected)
        self.send("stop")
        self.tick(30)
        self.assertEqual(self.c.view()["elapsed"], 4)
        self.assertEqual(self.c.status, "stopped")
        self.send("start", **PLAN)
        self.assertEqual(self.c.step, 0)
        self.assertEqual(self.c.data["A"]["setpoint"], 10)
        self.assertEqual(self.c.view()["elapsed"], 0)

    def test_delayed_tick_after_last_write_holds_without_catchup(self):
        self.hardware()
        self.send("start", **(PLAN | dict(duration=3.5)))
        self.tick(2.25)
        self.assertEqual(self.c.step, 1)
        self.tick(8)
        self.assertEqual(self.c.status, "done")
        self.assertEqual(self.c.view()["elapsed"], 3.5)
        self.assertEqual(self.c.data["A"]["setpoint"], 40)
        self.assertEqual(self.bus.set_setpoint.call_count, 4)

    def test_skipping_a_short_final_segment_is_a_fault_not_completion(self):
        self.hardware()
        self.send("start", **(PLAN | dict(duration=2.25)))
        self.tick(1.75)
        self.tick(.5)
        self.assertFalse(self.c.active or self.c.armed)
        self.assertEqual(self.c.status, "fault")
        self.assertEqual(self.bus.set_setpoint.call_count, 2)
        self.assertEqual(self.c.data["A"]["setpoint"], 10)

    def test_recording_and_export_snapshot(self):
        self.assertTrue(any(sample[0] < 0 for sample in self.c.view()["samples"]))
        self.send("start", **PLAN)
        self.tick(2)
        self.send("stop")
        rows = self.rows()
        self.assertTrue(all(r["mode"] == "simulation" and float(r["session_s"]) >= 0 for r in rows))
        self.assertTrue(any(r["event"] and r["detail"] for r in rows))
        samples = [r for r in rows if r["id"]]
        self.assertEqual([r["id"] for r in samples], list("ACEACE"))
        self.assertEqual(samples[0]["segment"], "")
        self.assertEqual(samples[3]["step"], "1")
        self.assertEqual(samples[3]["segment"], "2")
        self.assertEqual(samples[3]["program_state"], "running")
        self.assertEqual(float(samples[3]["duration_s"]), 8)
        self.assertEqual(float(samples[3]["interval_s"]), 2)
        self.assertEqual(rows[-1]["program_state"], "stopped")
        self.assertTrue(any(r["step"] == "0" and r["segment"] == "1" for r in rows))
        self.assertFalse(any("第 0 步" in r["detail"] or "第 0 段" in r["detail"] for r in rows))
        self.assertEqual(float(samples[3]["setpoint_sccm"]), 40)
        generation = self.c.generation
        source = Path(self.c.view()["file"])
        copy = Path(self.c.export(self.directory / "snapshot", generation))
        self.assertEqual(copy.read_bytes(), source.read_bytes())
        self.tick(1)
        self.assertLess(copy.stat().st_size, source.stat().st_size)
        self.send("connect", real=False)
        with self.assertRaises(ValueError):
            self.c.export(self.directory / "stale", generation)
        with self.assertRaises(ValueError):
            self.c.export(source, self.c.generation)

    def test_bad_configuration_rejected_before_opening_ports(self):
        for changes in (dict(port="COM3"), dict(valveport="COM8"), dict(ids=[]),
                        dict(ids=["A", "A"]), dict(ids=["1"]), dict(baud=42), dict(period=0)):
            with self.subTest(changes=changes):
                p = dict(real=True, port="COM8", valveport="COM9", ids=["A"])
                self.send("connect", ok=False, **(p | changes))
        self.bus_class.assert_not_called()
        self.valve_class.assert_not_called()
        self.assertFalse(self.c.real)

    def test_initial_valve_failure_releases_both_ports(self):
        self.valve.read.side_effect = OSError("bad valve")
        self.send("connect", ok=False, real=True, port="COM8", valveport="COM9", ids=["A"])
        self.assertFalse(self.c.connected or self.c.armed or self.c.data)
        self.bus.close.assert_called_once()
        self.valve.close.assert_called_once()
        self.bus.set_setpoint.assert_not_called()
        self.valve.move.assert_not_called()
        self.send("connect", real=False)
        self.assertTrue(self.c.connected)
        self.assertFalse(self.c.real)

    def test_valve_only(self):
        self.hardware(port="", opus=False)
        self.bus_class.assert_not_called()
        self.send("valve", position="B")
        self.valve.move.assert_called_once_with("B")
        self.assertEqual(self.c.position, "B")
        self.send("opus", ok=False, command="TEST")
        self.opus.assert_not_called()

    def test_unavailable_linked_device_does_not_start_modulation(self):
        self.hardware(valveport="")
        self.send("start", ok=False, **PLAN, linked=True, command="TEST")
        self.valve_class.assert_not_called()
        self.opus.assert_not_called()
        self.bus.set_setpoint.assert_not_called()

    def test_read_only_and_per_connection_permissions(self):
        self.hardware(arm=False)
        self.assertFalse(self.c.armed)
        self.assertEqual({row["mode"] for row in self.rows()}, {"hardware"})
        self.send("set", ok=False, id="A", value=15)
        self.send("valve", ok=False, position="B")
        self.send("opus", ok=False, command="TEST")
        self.send("start", ok=False, **PLAN)
        self.send("arm", ok=False, limits={"A": 50})
        self.bus.enable_writes.assert_not_called()
        self.bus.set_setpoint.assert_not_called()
        self.valve.move.assert_not_called()
        self.opus.assert_not_called()
        self.send("arm", limits=LIMITS)
        self.bus.enable_writes.assert_called_once_with(LIMITS)
        self.assertEqual((self.c.fault, self.c.status), ("", "ready"))
        self.send("set", id="A", value=15)
        self.send("lock")
        self.send("set", ok=False, id="A", value=16)
        self.bus.set_setpoint.assert_called_once_with("A", 15)
        self.assertFalse(self.c.armed)
        self.assertFalse(self.c.limits)
        self.send("arm", limits=LIMITS)
        self.hardware(arm=False)
        self.assertFalse(self.c.armed)
        self.assertFalse(self.c.limits)

    def test_linked_preflight_and_serial_order(self):
        self.hardware()
        self.send("start", **PLAN, linked=True, command="TEST", timeout=8)
        self.wait_opus()
        self.assertEqual(self.bus.check_setpoint.call_count, 4)
        self.valve.move.assert_called_once_with("B")
        self.opus.assert_called_once_with("TEST", 8)
        self.assertEqual(self.c.view()["response"], "OPUS OK")
        self.tick(2)
        self.assertEqual(self.bus.set_setpoint.call_args_list,
                         [call("A", 10), call("C", 90), call("C", 60), call("A", 40)])
        self.send("stop")
        self.tick(10)
        self.assertEqual(self.bus.set_setpoint.call_count, 4)
        self.assertEqual(self.c.view()["status"], "stopped")
        self.assertEqual(self.c.view()["elapsed"], 2)
        self.assertEqual(self.c.view()["data"]["A"]["setpoint"], 40)

    def test_single_segment_linked_run_sends_opus_once(self):
        self.hardware()
        p = PLAN | dict(duration=1.5, linked=True, command="TEST", timeout=8, start_high=True)
        self.send("start", **p)
        self.wait_opus()
        self.assertEqual((self.c.view()["segment"], self.c.view()["segments"]), (1, 1))
        self.assertEqual(self.c.data["A"]["setpoint"], 40)
        self.assertEqual(self.c.data["C"]["setpoint"], 60)
        self.tick(1.25)
        self.assertTrue(self.c.active)
        self.tick(.25)
        self.tick(10)
        self.assertEqual(self.c.status, "done")
        self.assertEqual(self.bus.set_setpoint.call_count, 2)
        self.valve.move.assert_called_once_with("B")
        self.opus.assert_called_once_with("TEST", 8)
        self.assertEqual(self.rows()[-1]["program_state"], "done")

    def test_deadline_during_first_readback_prevents_second_write_and_opus(self):
        self.hardware()

        def slow_readback(k, value):
            response = self.mfc.set_setpoint(k, value)
            self.now += 1.25
            return response

        self.bus.set_setpoint.side_effect = slow_readback
        p = PLAN | dict(duration=1, linked=True, command="TEST")
        self.send("start", ok=False, **p)
        self.tick(5)
        self.assertFalse(self.c.active or self.c.armed)
        self.assertEqual(self.c.status, "fault")
        self.bus.set_setpoint.assert_called_once_with("A", 10)
        self.assertEqual(self.c.data["C"]["setpoint"], 80)
        self.opus.assert_not_called()

    def test_deadline_during_last_readback_prevents_late_opus(self):
        self.hardware()

        def slow_readback(k, value):
            response = self.mfc.set_setpoint(k, value)
            if k == "C":
                self.now += 1
            return response

        self.bus.set_setpoint.side_effect = slow_readback
        self.send("start", ok=False, **(PLAN | dict(duration=1, linked=True, command="TEST")))
        self.tick(2)
        self.assertFalse(self.c.active or self.c.armed)
        self.assertEqual(self.bus.set_setpoint.call_count, 2)
        self.opus.assert_not_called()

    def test_expired_segment_during_device_preflight_blocks_serial_commit(self):
        self.hardware()
        self.send("start", **(PLAN | dict(duration=2.25)))

        committed = []

        def delayed_preflight(k, value):
            self.now += .25
            self.bus.before_setpoint()
            committed.append((k, value))
            return self.mfc.set_setpoint(k, value)

        self.bus.set_setpoint.side_effect = delayed_preflight
        self.tick(2)
        self.assertFalse(self.c.active or self.c.armed)
        self.assertEqual(self.c.status, "fault")
        self.assertEqual(self.bus.set_setpoint.call_count, 3)
        self.assertEqual(committed, [])
        self.assertTrue(any(event["code"] == "TimeoutError" for event in self.c.log))
        self.assertEqual(self.c.data["A"]["setpoint"], 10)
        self.assertEqual(self.c.data["C"]["setpoint"], 90)

    def test_lock_during_final_segment_remains_stopped_after_deadline(self):
        self.hardware()
        self.send("start", **(PLAN | dict(duration=2.5)))
        self.tick(2.25)
        self.assertEqual(self.c.view()["segment"], 2)
        self.assertTrue(self.c.active)
        self.send("lock")
        self.tick(5)
        self.assertFalse(self.c.active or self.c.armed)
        self.assertEqual(self.c.status, "stopped")
        self.assertEqual(self.c.view()["elapsed"], 2.25)
        self.send("set", ok=False, id="A", value=20)
        self.send("set", ok=False, id="C", value=20)
        self.assertEqual(self.bus.set_setpoint.call_count, 4)

    def test_preflight_failure_blocks_all_actions(self):
        self.hardware()
        self.bus.check_setpoint.side_effect = [None, None, None, ValueError("precision")]
        self.send("start", ok=False, **PLAN, linked=True, command="TEST")
        self.bus.set_setpoint.assert_not_called()
        self.valve.move.assert_not_called()
        self.opus.assert_not_called()
        self.assertFalse(self.c.armed)

    def test_lock_between_serial_writes(self):
        self.hardware()

        def cancel_after_first(k, value):
            # Simulate the cancellation flag set by the UI while the first readback is pending.
            self.c.cancel.set()
            return self.mfc.set_setpoint(k, value)

        self.bus.set_setpoint.side_effect = cancel_after_first
        self.send("start", **PLAN, linked=True, command="TEST")
        self.assertFalse(self.c.active)
        self.bus.set_setpoint.assert_called_once_with("A", 10)
        self.opus.assert_not_called()

    def test_partial_failure_does_not_repeat_or_reverse_writes(self):
        self.hardware()

        def fail_balance(k, value):
            if k == "C":
                raise TimeoutError("no ack")
            return self.mfc.set_setpoint(k, value)

        self.bus.set_setpoint.side_effect = fail_balance
        self.send("start", ok=False, **PLAN, linked=True, command="TEST")
        self.tick(5)
        self.assertEqual(self.bus.set_setpoint.call_args_list, [call("A", 10), call("C", 90)])
        self.assertFalse(self.c.active or self.c.armed)
        self.assertEqual(self.c.status, "fault")
        self.assertTrue(any("no ack" in r["detail"] for r in self.rows()))
        self.opus.assert_not_called()

    def test_skipped_deadline_never_replays_steps(self):
        self.hardware()
        self.send("start", **PLAN)
        self.tick(4)
        self.assertFalse(self.c.active or self.c.armed)
        self.assertEqual(self.c.status, "fault")
        self.assertEqual(self.bus.set_setpoint.call_count, 2)
        self.assertTrue(self.c.errors)

    def test_poll_failure_disarms_and_disconnects(self):
        self.hardware()
        self.send("start", **PLAN)
        self.bus.read.side_effect = OSError("port lost")
        self.tick(0.5)
        self.assertFalse(self.c.connected or self.c.active or self.c.armed)
        self.assertFalse(self.c.data)
        self.bus.close.assert_called_once()
        self.valve.close.assert_called_once()
        self.assertIn("port lost", self.c.fault)

    def test_csv_failure_disarms(self):
        self.hardware()
        self.send("start", **PLAN)
        with patch.object(self.c.record, "write", side_effect=OSError("disk full")):
            self.tick(.5)
        self.assertIsNone(self.c.record)
        self.assertFalse(self.c.active or self.c.armed)
        self.send("arm", ok=False, limits=LIMITS)
        self.assertTrue(any("disk full" in e["text"] for e in self.c.log))

    def test_logging_failure_before_opus_prevents_command(self):
        self.hardware()
        with patch.object(self.c.record, "write", side_effect=OSError("disk full")):
            self.send("opus", ok=False, command="TEST")
        self.assertFalse(self.c.opus_busy or self.c.armed)
        self.opus.assert_not_called()

    def test_busy_opus_and_failure(self):
        self.hardware()
        release = Event()

        def simulated_timeout(*args):
            release.wait(2)
            raise TimeoutError("scan timeout")

        self.opus.side_effect = simulated_timeout
        self.send("opus", command="TEST")
        try:
            self.send("opus", ok=False, command="SECOND")
            self.send("connect", ok=False, real=False)
        finally:
            release.set()
            self.wait_opus()
        self.opus.assert_called_once()
        self.assertFalse(self.c.armed)
        self.assertIn("scan timeout", self.c.view()["response"])

    def test_delayed_previous_session_commands_cannot_interrupt_current_plan(self):
        delayed = dict(generation=self.c.generation, id="A", value=10)
        self.hardware()
        self.send("start", **PLAN)
        for name in ("stop", "lock", "set"):
            with self.subTest(name=name):
                self.assertFalse(self.c.command(name, delayed)["ok"])
                self.c.tick()
                self.assertTrue(self.c.active and self.c.armed)


if __name__ == "__main__":
    unittest.main()
