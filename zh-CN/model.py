"""MES step plan and a self-contained three-channel simulator."""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP, localcontext
import math


def number(raw, label, minimum=0, maximum=1e8):
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"请填写{label}") from None
    if isinstance(raw, bool) or not math.isfinite(value) or not minimum <= value <= maximum:
        raise ValueError(f"{label}必须在 {minimum:g} 和 {maximum:g} 之间")
    return value


def _mix_flows(low, high, stock, background, total, precision, *, constant=False):
    """Convert concentration targets to stock-gas SCCM at the chosen resolution."""
    if type(precision) is not int or not 0 <= precision <= 6:
        raise ValueError("流量小数位数须为 0 至 6 之间的整数")
    if stock <= background:
        raise ValueError("原料气浓度必须高于平衡气中同一组分的浓度")
    if constant:
        if not background <= low == high <= stock:
            raise ValueError("恒定模式只接受一个目标浓度，须在平衡气浓度和原料气浓度之间（含两端）")
    elif not background <= low < high <= stock:
        raise ValueError("请保证平衡气浓度 ≤ 目标低浓度 < 目标高浓度 ≤ 原料气浓度")
    if total <= 0:
        raise ValueError("两路总流量必须大于 0")

    # Convert decimal input without importing the float's binary approximation.
    total, stock, background = (Decimal(str(x)) for x in (total, stock, background))
    quantum = Decimal(1).scaleb(-precision)
    if total != total.quantize(quantum):
        raise ValueError(f"两路总流量最多保留 {precision} 位小数，也可提高流量精度")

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
        raise ValueError("目标低浓度和高浓度换算后流量相同，请提高流量精度或增大浓度差")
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
            raise ValueError("请选择两台不同且已启用写入的控制器")
        mode = p.get("mode", "flow")
        constant = p.get("constant", False)
        if type(constant) is not bool or (constant and mode != "percent"):
            raise ValueError("恒定选项须为布尔值，且仅适用于浓度输入模式")
        total = number(p.get("total"), "两路总流量")
        stock = background = low_pct = high_pct = precision = None
        if mode == "percent":
            stock = number(p.get("stock"), "原料气浓度（%）", 0, 100)
            background = number(p.get("background", 0), "平衡气浓度（%）", 0, 100)
            low_pct = number(p.get("low"), "目标低浓度（%）", 0, 100)
            high_pct = number(p.get("high"), "目标高浓度（%）", 0, 100)
            precision = p.get("precision", 6)
            low, high = _mix_flows(low_pct, high_pct, stock, background, total, precision,
                                   constant=constant)
        elif mode == "flow":
            low = number(p.get("low"), "低值")
            high = number(p.get("high"), "高值")
        else:
            raise ValueError("请选择流量或浓度输入模式")
        minimum = 1 if real else 0.25
        if constant:
            duration = number(p.get("duration"), "恒定浓度总时长（秒）", minimum, 86400)
            interval = number(p.get("interval"), "恒定浓度总时长（秒）", minimum, 86400)
        else:
            interval = number(p.get("interval"), "切换间隔（秒）", minimum, 86400)
            duration = number(p.get("duration"), "总时长（秒）", minimum, 86400 * 100000)
        if any(round(value, 3) != value for value in (interval, duration)):
            raise ValueError("总时长和切换间隔需要精确到整毫秒")
        start_high = p.get("start_high", False)
        if type(start_high) is not bool:
            raise ValueError("请选择低值或高值开始")
        if constant:
            if not start_high or interval != duration or p.get("interval_unit") != p.get("duration_unit"):
                raise ValueError("恒定浓度方案应从目标浓度开始，并且只有一个时段。请核对总时长和单位")
        elif not low < high <= total:
            raise ValueError("请保证低值 < 高值 ≤ 两路总流量")
        plan = cls(target, balance, low, high, total, interval, duration, start_high,
                   mode=mode, stock=stock, background=background, low_pct=low_pct,
                   high_pct=high_pct, precision=precision, constant=constant)
        if high > limits[target] or plan._balance_flow(low) > limits[balance]:
            raise ValueError(f"设定超出上限，请核对 {target} 路高值和 {balance} 路最大补偿量")
        if plan.segments > 100000:
            raise ValueError("调制超过 100000 段，请缩短总时长或加大切换间隔")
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

