"""One serialized owner for the serial devices. UI refresh never drives the schedule."""
from __future__ import annotations
from collections import deque
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from threading import Event, RLock, Thread
import csv
import os
import re

import time

from serial.tools import list_ports
from alicat import AlicatBus, GASES
from model import Plan, Simulator, number
from peripherals import Valve, opus_command


def ports():
    return sorted(p.device for p in list_ports.comports() if re.fullmatch(r'COM[1-9]\d*', p.device))


def stamp():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


class Recording:
    columns = ("time_local", "mode", "session_s", "program_s", "step", "valve", "id", "gas",
               "setpoint_sccm", "mass_flow_sccm", "volume_ccm", "temperature_C", "pressure_psia",
               "totalizer", "event", "detail", "segment", "program_state", "duration_s", "interval_s",
               "input_mode", "stock_pct", "background_pct", "low_pct", "high_pct", "flow_decimals",
               "target_pct", "calculated_pct")

    def __init__(self, folder, real):
        folder.mkdir(parents=True, exist_ok=True)
        self.mode = "hardware" if real else "simulation"
        self.path = folder / (datetime.now().strftime("%Y%m%d_%H%M%S_%f_") + self.mode + ".csv")
        self.fp = self.path.open("x", encoding="utf-8-sig", newline="")
        self.writer = csv.writer(self.fp)
        self.writer.writerow(self.columns)
        self.fp.flush()

    def write(self, t, elapsed, step, position, rows, event="", detail="", *, plan=None, status="ready"):
        head = [stamp(), self.mode, round(t, 3), elapsed, step, position]
        target_pct = calculated_pct = None
        if plan and plan.mode == "percent" and step is not None:
            target_pct = plan.high_pct if plan.is_high(step) else plan.low_pct
            flow = plan.values(step)[plan.target]
            calculated_pct = round(plan.background + (plan.stock - plan.background) * flow / plan.total, 12)
        mix = ([plan.mode, plan.stock, plan.background, plan.low_pct, plan.high_pct,
                plan.precision, target_pct, calculated_pct] if plan else [None] * 8)
        for d in rows:
            data = [d.get(k) for k in ("id", "gas", "setpoint", "mass_flow", "volumetric_flow",
                                       "temperature", "pressure", "totalizer")]
            self.writer.writerow(head + data + [event, detail, None if step is None else step + 1,
                                                 status, plan.duration if plan else None,
                                                 plan.interval if plan else None] + mix)
        self.fp.flush()

    def close(self):
        self.fp.close()


class Controller:
    def __init__(self, directory=None, clock=time.monotonic):
        self.folder = Path(directory or (Path(os.environ.get("LOCALAPPDATA", Path.home())) / "FlowLab" / "records"))
        self.clock = clock
        self.guard = RLock()
        self.closing, self.cancel = Event(), Event()
        self.thread = None
        self.log = deque(maxlen=500)
        self.history = deque(maxlen=4000)
        self.record = self.bus = self.valve = None
        self.opus_busy = False
        self.generation = 0
        self._connect({})

    def _event(self, source, msg, level="info", code=""):
        if level == "error":
            self.errors += 1
        self.log.appendleft(dict(time=stamp()[11:23], level=level, source=source,
                                 text=str(msg), code=code))
        if self.record:
            self._write([{}], source + (" / " + code if code else ""), str(msg))

    def _write(self, rows, event="", detail=""):
        elapsed = self._elapsed()
        try:
            self.record.write(self.clock() - self.origin, elapsed, self.step, self.position, rows, event, detail,
                              plan=self.plan, status=self.status)
        except OSError as exc:
            failed, self.record = self.record, None
            try:
                failed.close()
            except OSError:
                pass
            self.fault = f"Could not write the CSV file ({exc}). Check the disk and reconnect."
            self._event("Recording", self.fault, "error", "IO")
            if self.real and self.armed:
                self._disarm()

    def _elapsed(self):
        if self.started is None:
            return None
        elapsed = (self.ended if self.ended is not None else self.clock()) - self.started
        return min(self.plan.duration, round(max(0, elapsed), 3))

    def _check_time_window(self):
        if not self.active:
            return
        if self.cancel.is_set() or self.closing.is_set() or not self.armed:
            raise RuntimeError("Modulation was interrupted. Verify both setpoints on the controllers.")
        index = 0 if self.step is None else self.step + 1
        if self.clock() >= self.started + self.plan.end_ms(index) / 1000:
            raise TimeoutError("The segment ended before all writes finished. Further writes were canceled. Verify both setpoints on the controllers.")

    def _release(self):
        for name in ("valve", "bus", "record"):
            resource = getattr(self, name)
            setattr(self, name, None)
            if resource:
                try:
                    resource.close()
                except Exception as exc:
                    self.log.appendleft(dict(time=stamp()[11:23], level="error", source="Shutdown",
                                             text=str(exc), code="IO"))

    def _connect(self, p):
        if self.opus_busy or getattr(self, "active", False):
            raise ValueError("Stop modulation and wait for the FTIR response first.")
        real = p.get("real") is True
        port, valveport = p.get("port", ""), p.get("valveport", "")
        opus = p.get("opus") is True
        ids = p.get("ids", [])
        baud, period = p.get("baud", 19200), p.get("period", 500)
        if real:
            available = ports()
            if not (port or valveport or opus):
                raise ValueError("Select a serial port or enable local OPUS.")
            if any(s and s not in available for s in (port, valveport)) or (port and port == valveport):
                raise ValueError("Refresh the port list. Use separate ports for the flow controllers and the valve.")
            if port and (not ids or len(set(ids)) != len(ids)
                         or not all(re.fullmatch("[A-Z]", k) for k in ids)):
                raise ValueError("Select the IDs of the connected devices.")
            if baud not in (9600, 19200, 38400, 57600, 115200):
                raise ValueError("Unsupported baud rate.")
            period = number(period, "polling interval (ms)", 100, 10000)
        if self.record:
            self._event("System", "Closing this session.")
        self._release()
        self.history.clear()
        self.log.clear()
        self.errors = 0
        self.generation += 1
        self.real = real
        self.origin = self.clock()
        self.status, self.started, self.ended, self.step = "ready", None, None, None
        self.last_poll = self.last_valve = -100
        self.active = self.armed = self.connected = False
        self.plan = None
        self.data, self.limits = {}, {}
        self.position = None
        self.fault, self.response = "", ""
        self.opus = opus if real else True
        self.period = period / 1000 if real else .25
        self.port, self.valveport, self.baud = port, valveport, baud
        self.ids = (ids if port else []) if real else list("ACE")
        self.cancel.clear()
        try:
            self.record = Recording(self.folder, real)
            if real:
                if port:
                    self.bus = AlicatBus(port, baudrate=baud)
                    self.bus.before_setpoint = self._check_time_window
                    for k in self.ids:
                        self.data[k] = self.bus.read(k)
                if valveport:
                    self.valve = Valve(valveport)
                    self.position = self.valve.read()
            else:
                self.bus = Simulator()
                self.limits = {k: 100.0 for k in self.ids}
                self.position = "A"
                self.armed = True
                for i in range(-1200, 0):
                    t = i / 4
                    self.bus.advance(t)
                    self.history.append([t] + [self.bus.devices[k]["mass_flow"] for k in self.ids])
                self.bus.last = 0
            self.connected = True
            self.origin = self.clock()
            self._event("System", "Hardware connected in read-only mode. Control commands are disabled." if real else "Simulation ready. Serial ports and OPUS are disconnected.")
            self._poll()
        except Exception as exc:
            self.fault = f"Connection failed. Devices disconnected. {exc}"
            self.connected = self.armed = False
            self.data.clear()
            self.position = None
            self._release()
            raise

    def _arm(self, p):
        if not self.real or not self.connected or self.armed or not self.record:
            raise ValueError("Cannot enable writes. Check the connection and recording status.")
        limits = {k: number(p.get("limits", {}).get(k), f"the flow limit on {k} (SCCM)", 0.001) for k in self.ids}
        if self.bus:
            self.bus.enable_writes(limits)
        self.fault, self.status = "", "ready"
        self.armed, self.limits = True, limits
        self._event("System", "Hardware control enabled for this session.")

    def _stop(self, reason="Modulation stopped. Devices retain their current setpoints."):
        if self.active:
            self.active = False
            self.ended, self.status = self.clock(), "stopped"
            self._event("Modulation", reason)

    def _disarm(self):
        self._stop()
        if self.real:
            self.armed = False
            self.limits = {}
            if self.bus:
                self.bus.disable_writes()

    def _fail(self, source, exc):
        self._disarm()
        self.fault = f"{source} error ({exc}). Check the devices. Commands already sent will not be reversed automatically."
        self._event(source, self.fault, "error", type(exc).__name__)
        self.status = "fault"

    def _poll(self):
        now = self.clock()
        t = now - self.origin
        if not self.real:
            self.bus.advance(t)
        if self.valve and now - self.last_valve >= 2:
            self.position = self.valve.read()
            self.last_valve = now
        data = {k: self.bus.read(k) for k in self.ids}
        self.data = data
        if data:
            self.history.append([round(self.clock() - self.origin, 3)] + [d["mass_flow"] for d in data.values()])
            if self.record:
                self._write(data.values())
        self.last_poll = now

    def _move(self, position):
        if self.position is None or position not in ("A", "B"):
            raise ValueError("Check the valve connection and target position.")
        self.position = self.valve.move(position) if self.real else position
        self._event("Valve", "Valve reached position " + position + (" · Pretreatment" if position == "A" else " · Reaction"))

    def _check_opus(self, p):
        if not self.opus or self.opus_busy:
            raise ValueError("OPUS is disabled or a previous command is still awaiting a response.")
        cmd = p.get("command", "").strip()
        if not cmd or any(c in cmd for c in "\r\n\0"):
            raise ValueError("Enter a valid OPUS command.")
        return cmd, number(p.get("timeout", 3600), "OPUS timeout (s)", 1, 86400)

    def _send(self, cmd, timeout):
        self._event("FTIR", "Preparing to send the OPUS command.")
        if self.real and not self.armed:
            raise OSError("Writes are locked. The OPUS command was not sent.")
        if self.active and (self.cancel.is_set() or self.closing.is_set() or
                            self.clock() >= self.started + self.plan.duration):
            raise TimeoutError("The linked start expired or was interrupted. The FTIR command was not sent.")
        self.opus_busy = True
        self.response = ""
        real = self.real

        def work():
            try:
                if real:
                    response = opus_command(cmd, timeout)
                else:
                    time.sleep(.35)
                    response = ("[Simulation] OPUS version query successful" if cmd == "GET_VERSION_EXTENDED"
                                else "[Simulation] Command received. Nothing was sent to the spectrometer.")
                with self.guard:
                    self.response = response
                    self._event("FTIR", "Response received. Review the OPUS output.")
            except Exception as exc:
                with self.guard:
                    self.response = str(exc)
                    self._fail("FTIR", exc)
            finally:
                with self.guard:
                    self.opus_busy = False

        Thread(target=work, daemon=True).start()

    def _apply(self, index):
        targets = self.plan.values(index)
        # Serial writes are not atomic. Apply decreases before increases.
        for k in sorted(targets, key=lambda key: targets[key] - self.data[key]["setpoint"]):
            if self.cancel.is_set() or self.closing.is_set() or not self.armed:
                self._stop("Write interrupted. Verify both channel setpoints.")
                return
            self._check_time_window()
            self.data[k] = self.bus.set_setpoint(k, targets[k])
        self.step = index
        level = "High" if self.plan.is_high(index) else "Low"
        if self.plan.mode == "percent":
            target = self.plan.high_pct if self.plan.is_high(index) else self.plan.low_pct
            level = ("Fixed" if self.plan.constant else level) + f" {target:g}%"
        self._event("Modulation", f"Segment {index + 1} · {level} · " +
                    ", ".join(f"{k} = {v:g} SCCM" for k, v in targets.items()))

    def _finish(self):
        if self.step != self.plan.segments - 1:
            raise TimeoutError("Time is up. One or more segments were missed. Their setpoints were not sent.")
        self.active = False
        self.status, self.ended = "done", self.started + self.plan.duration
        self._event("Modulation", f"Modulation completed after {self.plan.duration:g} s. Holding the final setpoints.")

    def _start(self, p):
        plan = Plan.parse(p, self.limits, self.real)
        linked = p.get("linked") is True
        if linked:
            params = self._check_opus(p)
            if self.position is None:
                raise ValueError("Connect a two-position valve to use the linked start.")
        if self.real:
            for index in ((0,) if plan.constant else (0, 1)):
                for k, value in plan.values(index).items():
                    self.bus.check_setpoint(k, value)
            for k in (plan.target, plan.balance):
                self.data[k] = self.bus.read(k)
        if linked and not self.cancel.is_set():
            self._move("B")
        if self.cancel.is_set() or not self.armed:
            return
        if not self.real and self.record:
            self.fault = ""
        self.plan = plan
        self.started, self.ended, self.active, self.status = self.clock(), None, True, "running"
        self.step = None
        if plan.constant:
            self._event("Modulation", f"Fixed {plan.high_pct:g}% · Total duration {plan.duration:g} s")
        else:
            self._event("Modulation", f"Started · Total duration {plan.duration:g} s · Switch interval {plan.interval:g} s · "
                        f"Planned switches {plan.segments - 1}")
        if not self.active:
            raise OSError("Cannot record the experiment. Modulation did not start.")
        self._apply(0)
        if linked and self.active and not self.cancel.is_set():
            if self.clock() >= self.started + plan.duration:
                raise TimeoutError("Time is up. The linked FTIR command was not sent.")
            self._send(*params)

    def _manual(self, action, p):
        k = p.get("id")
        if k not in self.data or k not in self.limits:
            raise ValueError("The device is disconnected or writes are disabled.")
        if action == "set":
            value = number(p.get("value"), "setpoint (SCCM)", 0, self.limits[k])
            self.data[k] = self.bus.set_setpoint(k, value)
            self._event("Alicat", f"Channel {k} set to {value:g} SCCM.")
        else:
            gas = p.get("gas")
            if gas not in GASES:
                raise ValueError("Select a gas from the list.")
            d = self.bus.read(k)
            if d["setpoint"] != 0 or abs(d["mass_flow"]) > .01:
                raise ValueError("Set this channel to 0 and wait until flow reaches zero before changing the calibration gas.")
            self.data[k] = self.bus.set_gas(k, gas)
            self._event("Alicat", f"Calibration gas for channel {k} set to {gas}.")


    def command(self, name, payload=None):
        p = payload or {}
        if p.get("generation") != self.generation:
            return dict(ok=False, message="The connection changed. Try again.")
        if name in ("stop", "lock"):
            self.cancel.set()
        with self.guard:
            try:
                if self.closing.is_set():
                    raise ValueError("FlowLab is closing.")
                if p.get("generation") != self.generation:
                    return dict(ok=False, message="The connection changed. Try again.")
                if name == "connect":
                    self._connect(p)
                elif name == "stop":
                    self._stop()
                elif name == "lock":
                    self._disarm()
                    self._event("System", "Writes locked. FlowLab will not zero the setpoints or switch the valve automatically.")
                elif name == "arm":
                    self._arm(p)
                elif not self.connected or not self.armed:
                    return dict(ok=False, message="Enable writes on the Devices tab first.")
                elif self.active:
                    return dict(ok=False, message="Manual controls are locked during modulation.")
                elif name == "start":
                    self.cancel.clear()
                    self._start(p)
                elif name == "valve":
                    self._move(p.get("position"))
                elif name == "opus":
                    self._send(*self._check_opus(p))
                elif name in ("set", "gas"):
                    self._manual(name, p)
                else:
                    raise ValueError("Unknown action.")
                return dict(ok=True)
            except Exception as exc:
                if name in ("start", "set", "gas", "valve", "arm") and self.real:
                    self._fail("Device control", exc)
                else:
                    self._event("Action", str(exc), "error", type(exc).__name__)
                return dict(ok=False, message=str(exc))

    def tick(self):
        with self.guard:
            if self.closing.is_set() or not self.connected:
                return
            now = self.clock()
            if self.active:
                try:
                    if self.cancel.is_set():
                        self._stop()
                    elif now >= self.started + self.plan.duration:
                        self._finish()
                    elif now >= self.started + self.plan.end_ms(self.step) / 1000:
                        if now >= self.started + self.plan.end_ms(self.step + 1) / 1000:
                            raise TimeoutError("A switch was missed. Modulation stopped without sending the missed setpoints.")
                        self._apply(self.step + 1)
                except Exception as exc:
                    self._fail("Modulation", exc)
            if self.clock() - self.last_poll >= self.period:
                try:
                    self._poll()
                except Exception as exc:
                    self._fail("Polling", exc)
                    self.connected = False
                    self.data.clear()
                    self.position = None
                    for device in (self.bus, self.valve):
                        if device:
                            try:
                                device.close()
                            except Exception:
                                pass
                    self.bus = self.valve = None

    def run(self):
        def worker():
            while not self.closing.wait(.025):
                self.tick()
        self.thread = Thread(target=worker, name="FlowLab-control", daemon=True)
        self.thread.start()

    def view(self, after=None):
        with self.guard:
            start = self.clock() - self.origin - 301
            if after is not None:
                start = max(float(after), start)
            return dict(generation=self.generation, real=self.real, connected=self.connected,
                        armed=self.armed, active=self.active, errors=self.errors,
                        status=self.status, step=self.step, elapsed=self._elapsed(), fault=self.fault,
                        plan=asdict(self.plan) if self.plan else None, time=self.clock() - self.origin,
                        segments=self.plan.segments if self.plan else None,
                        segment=None if self.step is None else self.step + 1,
                        ids=list(self.ids), data=self.data.copy(), limits=self.limits.copy(),
                        gases=list(GASES), port=self.port, valveport=self.valveport, baud=self.baud,
                        position=self.position, opus=self.opus, response=self.response,
                        opus_busy=self.opus_busy, period=self.period, events=list(self.log),
                        file=str(self.record.path) if self.record else "",
                        samples=[row for row in self.history if row[0] > start])

    def export(self, filename, generation):
        with self.guard:
            if self.generation != generation or not self.record:
                raise ValueError("The recording changed. Export it again.")
            src = self.record.path
            dest = Path(filename).with_suffix(".csv")
            if src.resolve() == dest.resolve():
                return str(src)
            if dest.parent.resolve() == self.folder.resolve() and dest.exists():
                raise ValueError("Choose another filename to avoid overwriting an earlier recording.")
            length = src.stat().st_size
        # Read only the flushed prefix, without delaying the control loop.
        with src.open("rb") as stream, dest.open("wb") as target:
            while length:
                block = stream.read(min(length, 1024*1024))
                if not block:
                    raise OSError("Could not read the entire recording.")
                target.write(block)
                length -= len(block)
        return str(dest)

    def close(self):
        self.closing.set()
        self.cancel.set()
        with self.guard:
            self._stop()
            self._release()
        if self.thread:
            self.thread.join(1)

