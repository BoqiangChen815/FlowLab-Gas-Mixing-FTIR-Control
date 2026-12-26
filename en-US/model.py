"""MES step plan and a self-contained three-channel simulator."""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP, localcontext
import math


def number(raw, label, minimum=0, maximum=1e8):
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"Enter a number for {label}.") from None
    if isinstance(raw, bool) or not math.isfinite(value) or not minimum <= value <= maximum:
        raise ValueError(f"The value for {label} must be between {minimum:g} and {maximum:g}.")
    return value


def _mix_flows(low, high, stock, background, total, precision, *, constant=False):
    """Convert concentration targets to stock-gas SCCM at the chosen resolution."""
    if type(precision) is not int or not 0 <= precision <= 6:
        raise ValueError("Set flow precision to a whole number from 0 to 6.")
    if stock <= background:
        raise ValueError("Stock concentration must exceed the concentration in the balance gas.")
    if constant:
        if not background <= low == high <= stock:
            raise ValueError("Use one fixed target between the balance and stock concentrations, inclusive.")
    elif not background <= low < high <= stock:
        raise ValueError("Use balance concentration ≤ low target < high target ≤ stock concentration.")
    if total <= 0:
        raise ValueError("Total flow must be greater than zero.")

    # Convert decimal input without importing the float's binary approximation.
    total, stock, background = (Decimal(str(x)) for x in (total, stock, background))
    quantum = Decimal(1).scaleb(-precision)
    if total != total.quantize(quantum):
        raise ValueError(f"Use at most {precision} decimal places for total flow or increase the flow precision.")

    def setpoint(pct):
        flow = total * (Decimal(str(pct)) - background) / (stock - background)
        return float(flow.quantize(quantum, rounding=ROUND_HALF_UP))

    with localcontext() as context:
        context.prec = 56
        low_flow = setpoint(low)
        if constant:
            return low_flow, low_flow
        high_flow = setpoint(high)
    if low_flow == high_flow:
        raise ValueError("Both targets round to the same flow. Increase the precision or widen the concentration range.")
    return low_flow, high_flow


@dataclass(frozen=True)
class Plan:
    target: str
    balance: str
    low: float
    high: float
    total: float
    interval: float
    duration: float
    start_high: bool = False
    # low/high above always represent actual setpoints in SCCM.
    mode: str = "flow"
    stock: float | None = None
    background: float | None = None
    low_pct: float | None = None
    high_pct: float | None = None
    precision: int | None = None
    constant: bool = False

    @property
    def interval_ms(self):
        return round(self.interval * 1000)

    @property
    def duration_ms(self):
        return round(self.duration * 1000)

    @property
    def segments(self):
        # The deadline itself is outside the plan. It never starts a new segment.
        return (self.duration_ms + self.interval_ms - 1) // self.interval_ms

    def is_high(self, index):
        return self.start_high != bool(index % 2)

    def end_ms(self, index):
        return min((index + 1) * self.interval_ms, self.duration_ms)

    @classmethod
    def parse(cls, p, limits, real=False):
        target, balance = p.get("target"), p.get("balance")
        if target == balance or not all(k in limits for k in (target, balance)):
            raise ValueError("Select two different controllers with writes enabled.")
        mode = p.get("mode", "flow")
        constant = p.get("constant", False)
        if type(constant) is not bool or (constant and mode != "percent"):
            raise ValueError("Fixed mode requires a boolean flag and is available only for concentration input.")
        total = number(p.get("total"), "total flow across both channels")
        stock = background = low_pct = high_pct = precision = None
        if mode == "percent":
            stock = number(p.get("stock"), "stock concentration (%)", 0, 100)
            background = number(p.get("background", 0), "concentration in the balance gas (%)", 0, 100)
            low_pct = number(p.get("low"), "low target concentration (%)", 0, 100)
            high_pct = number(p.get("high"), "high target concentration (%)", 0, 100)
            precision = p.get("precision", 6)
            low, high = _mix_flows(low_pct, high_pct, stock, background, total, precision,
                                   constant=constant)
        elif mode == "flow":
            low = number(p.get("low"), "low flow")
            high = number(p.get("high"), "high flow")
        else:
            raise ValueError("Choose flow or concentration input.")
        minimum = 1 if real else 0.25
        if constant:
            duration = number(p.get("duration"), "fixed duration (s)", minimum, 86400)
            interval = number(p.get("interval"), "fixed duration (s)", minimum, 86400)
        else:
            interval = number(p.get("interval"), "switch interval (s)", minimum, 86400)
            duration = number(p.get("duration"), "total duration (s)", minimum, 86400 * 100000)
        if any(round(value, 3) != value for value in (interval, duration)):
            raise ValueError("Use whole milliseconds for the total duration and switch interval.")
        start_high = p.get("start_high", False)
        if type(start_high) is not bool:
            raise ValueError("Choose whether to start low or high.")
        if constant:
            if not start_high or interval != duration or p.get("interval_unit") != p.get("duration_unit"):
                raise ValueError("A fixed concentration must use a single segment. Check the start setting, duration and units.")
        elif not low < high <= total:
            raise ValueError("Low flow must be below high flow. High flow cannot exceed the total flow.")
        plan = cls(target, balance, low, high, total, interval, duration, start_high,
                   mode=mode, stock=stock, background=background, low_pct=low_pct,
                   high_pct=high_pct, precision=precision, constant=constant)
        if high > limits[target] or plan._balance_flow(low) > limits[balance]:
            raise ValueError(f"Flow limit exceeded. Check the high flow on {target} and the maximum balance flow on {balance}.")
        if plan.segments > 100000:
            raise ValueError("The plan exceeds 100,000 segments. Shorten the total duration or increase the switch interval.")
        return plan

    def _balance_flow(self, value):
        # Complement the rounded setpoint, never round two independent ratios.
        return round(self.total - value, self.precision if self.precision is not None else 9)

    def values(self, step):
        value = self.high if self.is_high(step) else self.low
        return {self.target: value, self.balance: self._balance_flow(value)}

    def index(self, elapsed):
        elapsed_ns = round(max(0, elapsed) * 1_000_000_000)
        return min(self.segments - 1, elapsed_ns // (self.interval_ms * 1_000_000))


class Simulator:
    """Pre-roll demonstrates a previous modulation, never included in the CSV."""
    def __init__(self):
        self.devices = {}
        self.last = -300.0
        for k, gas, flow in (("A", "CO2", 20), ("C", "N2", 80), ("E", "Ar", 10)):
            self.devices[k] = dict(id=k, gas=gas, mass_flow=flow, setpoint=flow, totalizer=0.0,
                                   raw="", temperature=23.5, pressure=14.7, volumetric_flow=flow)
        self.position = "A"

    def advance(self, t):
        dt = max(0, t - self.last)
        self.last = t
        for n, (key, d) in enumerate(self.devices.items()):
            if t < 0 and key != "E":
                active = 20 if math.floor((t + 6) / 10) % 2 == 0 else 42
                d["setpoint"] = active if key == "A" else 100 - active
            x = t + n * 31.7
            noise = 0.25 * math.sin(x * 1.9) + 0.23 * math.cos(x * 5.1) + 0.34 * math.sin(x * 7.7)
            flow = d["mass_flow"] + (d["setpoint"] - d["mass_flow"]) * (1 - math.exp(-dt / 0.51))
            flow = max(0, flow + (noise if d["setpoint"] else 0) * min(1, dt * 4))
            d.update(mass_flow=round(flow, 3), pressure=round(14.82 + math.cos(x/6) * .04, 3),
                     temperature=round(23.5 + n*.31 + math.sin(x/13)*.2, 2),
                     volumetric_flow=round(flow * 1.035, 3))
            if t > 0:
                d["totalizer"] += flow * dt / 60

    def read(self, k):
        return self.devices[k].copy()

    def set_setpoint(self, k, value):
        self.devices[k]["setpoint"] = value
        return self.read(k)

    def set_gas(self, k, gas):
        self.devices[k]["gas"] = gas
        return self.read(k)

    def close(self):
        pass

