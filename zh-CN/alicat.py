"""Alicat MC 系列，ASCII 轮询，独立 A–Z 地址，8N1 无流控。

只接受 ??D* 标明的标准质量流量控制器帧。写入需要固件 9v00+
及操作者核定的 SCCM 上限。核验的是控制器的设定值，不代表已达到该流量。
协议参考 https://documents.alicat.com/Alicat-Serial-Primer.pdf
第 8、11–12、15、17、19、26–31 页。
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import math
import re
import threading

import serial


# 常用校准曲线的出厂编号。切换前还要核对具体仪表的 ??G* 列表。
GASES = {
    "Air": 0, "Ar": 1, "CH4": 2, "CO": 3, "CO2": 4, "C2H6": 5,
    "H2": 6, "He": 7, "N2": 8, "N2O": 9, "Ne": 10, "O2": 11,
    "C3H8": 12, "Kr": 17, "Xe": 18,
}


def _unit(unit):
    if not isinstance(unit, str) or not re.fullmatch("[A-Z]", unit):
        raise ValueError("每台 Alicat 必须使用 A 到 Z 的单个大写字母。")
    return unit


def _number(value):
    if re.fullmatch(r"[+-]?\d{1,12}(?:\.\d{1,12})?", value, re.ASCII):
        return float(value)
    raise OSError(f"Alicat 数值格式异常（{value!r}）。")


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
    # ??D* 每行按帧中出现顺序列出统计量编号、字段宽度及单位。
    # 701 和 702 是仅出错或有状态标记时才会出现的附加列。
    fields = {}
    flags = set()
    for i, row in enumerate(rows):
        if len(row) < 4 or row[1] != f"D{i:02d}":
            raise OSError(f"{unit} 的 ??D* 表不完整。")
        if i == 0 and row[2].startswith("ID"):
            continue
        if not re.fullmatch(r"\d{1,3}", row[2]):
            raise OSError(f"{unit} 的 ??D* 表格式无法识别。")
        code = int(row[2])
        if code in (701, 702):
            flags.add(row[-1])
        elif flags or code in fields:
            raise OSError(f"{unit} 的数据列重复或顺序不支持。")
        else:
            fields[code] = row
    if list(fields) not in ([700, 2, 3, 4, 5, 37, 703], [700, 2, 3, 4, 5, 37, 9, 703]):
        raise OSError(f"{unit} 不是标准质量流量控制帧。请核对 ??D*、控制变量及附加列。")
    for code, number, labels in ((2, 10, ("PSIA",)), (3, 2, ("C", "\x60C", "°C")),
                                 (4, 12, ("CCM",)), (5, 12, ("SCCM",)), (37, 12, ("SCCM",))):
        row = fields[code]
        if not row[-3].isdigit() or int(row[-3]) != number or row[-1] not in labels:
            raise OSError(f"{unit} 单位不匹配。仅支持 PSIA、°C、CCM 和 SCCM。")
    width = re.fullmatch(r"\d+/(\d)", fields[37][-4])
    if not width:
        raise OSError(f"{unit} 的设定值精度无法确认。")
    factor = None
    if 9 in fields:
        row = fields[9]
        if row[-3].lstrip("0") == "4" and row[-1] == "SL":
            factor = 1000.0
        elif (row[-3].lstrip("0"), row[-1]) in (("3", "SmL"), ("6", "Scm3"),
                                                 ("6", "Scm³"), ("6", "SCC")):
            factor = 1.0
        else:
            raise OSError(f"{unit} 的累积量单位不支持。")
    return _Layout(int(width[1]), factor, frozenset(flags))


def _frame(unit, text, layout):
    values = text.split()
    count = 7 if layout.total_factor is None else 8
    if (len(values) != count or values[0] != unit or values[-1] in layout.status_codes
            or not re.fullmatch(r"(?=.*[A-Za-z])[A-Za-z0-9_-]{1,8}", values[-1])):
        raise OSError(f"{unit} 返回状态标记或非标准数据帧，请检查仪表。原始值 {text!r}")
    pressure, temp, volume, mass, setpoint = map(_number, values[1:6])
    total = None if count == 7 else _number(values[6]) * layout.total_factor
    return dict(id=unit, pressure=pressure, temperature=temp, volumetric_flow=volume,
                mass_flow=mass, setpoint=setpoint, totalizer=total, gas=values[-1], raw=text)


class AlicatBus:
    """同一串口的所有操作按顺序执行。关闭或出错时撤销权限，不发送复位指令。"""

    def __init__(self, port, baudrate=19200, timeout=0.5, *, transport=None):
        if not _finite(timeout) or timeout == 0:
            raise ValueError("请设置有限的正超时时间。")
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
                raise OSError("Alicat 串口已关闭。")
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
            # 设备可能只收到一部分命令。断开以免下一次轮询被拼到该命令后。
            self.close()
            raise
        if count != len(data):
            self.close()
            raise OSError(f"{unit} 串口写入不完整。请检查设备实际状态后再连接。")

    def _line(self, unit, allow_end=False):
        reply = self._serial.read_until(b"\r", size=256).removeprefix(b"\n")
        if not reply:
            if allow_end:
                return ""
            raise TimeoutError(f"{unit} 未响应，请检查串口、波特率、地址及轮询模式。")
        if not reply.endswith(b"\r"):
            raise OSError(f"{unit} 返回的报文不完整。")
        text = reply[:-1].decode("latin-1").strip()
        if (not text.startswith(unit + " ") or "?" in text
                or any(ord(char) < 32 for char in text)):
            raise OSError(f"{unit} 返回地址不符或命令不受支持（{text!r}）。")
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
                raise OSError(f"{unit} 的 ??{tag}* 表格式异常。")
            rows.append(row)
        raise OSError(f"{unit} 的 ??{tag}* 表过长。")

    def _poll(self, unit):
        if unit not in self._layouts:
            self._layouts[unit] = _layout(unit, self._table(unit, "D"))
        return _frame(unit, self._query(unit), self._layouts[unit])

    def read(self, unit):
        with self._transaction():
            data = self._poll(_unit(unit))
            if unit in self._permits and data["gas"] != self._permits[unit].gas:
                raise OSError(f"{unit} 的气体校准已发生外部变化，请重新核对。")
            return data

    def _range(self, unit, modern):
        # LR 不附参数只读当前环路。37 是质量流量设定值，12 是 SCCM。
        fields = self._query(unit, "LR").split()
        if (len(fields) != (6 if modern else 4) or fields[1].lstrip("0") != "37"
                or fields[2].lstrip("0") != "12" or fields[3] != "SCCM"):
            raise OSError(f"{unit} 必须处于质量流量控制模式，设定值单位须为 SCCM。")
        if modern and self._query(unit, "LSS").split() != [unit, "S"]:
            raise OSError(f"{unit} 设定值来源不是串口/面板。")
        scale = self._query(unit, "FPF 5").split()
        if len(scale) != 4 or scale[2].lstrip("0") != "12" or scale[3] != "SCCM":
            raise OSError(f"{unit} 满量程单位不是 SCCM。")
        maximum = _number(scale[1])
        if modern:
            return max(0, _number(fields[4])), min(maximum, _number(fields[5]))
        return 0, maximum

    def enable_writes(self, limits):
        """对全部指定通道执行只读核验，全部通过后同时授权。"""
        with self._transaction():
            self._permits.clear()
            if not limits or any(not _finite(v) or v == 0 for v in limits.values()):
                raise ValueError("每个写入通道都需要经核对的正流量上限（SCCM）。")
            permits = {}
            for unit, limit in limits.items():
                _unit(unit)
                info = {row[1]: " ".join(row[2:]) for row in self._table(unit, "M")}
                version = re.match(r"Software Revision (\d+)v(\d+)", info.get("M09", ""))
                if (not info.get("M00", "").upper().startswith("ALICAT SCIENTIFIC")
                        or not re.match(r"Model Number MC[A-Z]*-", info.get("M04", ""))
                        or not version or int(version[1]) < 9):
                    raise OSError(f"{unit} 无法确认 MC 系列及 9v00 以上固件，仅支持读取。")
                modern = (int(version[1]), int(version[2])) >= (10, 5)
                self._layouts.pop(unit, None)
                data = self._poll(unit)
                low, high = self._range(unit, modern)
                if not low <= limit <= high:
                    raise ValueError(f"{unit} 写入上限必须在 {low:g} 至 {high:g} SCCM 范围内。")
                if data["gas"] not in GASES:
                    raise OSError(f"{unit} 的当前气体校准不在支持列表中。")
                permits[unit] = _Permit(low, limit, modern, data["gas"])
            self._permits = permits

    def _permit(self, unit):
        if _unit(unit) not in self._permits:
            raise PermissionError(f"{unit} 为只读。请先核对量程并启用写入。")
        return self._permits[unit]

    def check_setpoint(self, unit, value):
        with self._lock:
            permit = self._permit(unit)
            if not _finite(value) or not permit.low <= value <= permit.high:
                raise ValueError(f"{unit} 设定值须在 {permit.low:g} 至 {permit.high:g} SCCM 之间。")
            places = self._layouts[unit].decimals
            if round(value, places) != value:
                raise ValueError(f"{unit} 设定值最多允许 {places} 位小数。")

    def _preflight(self, unit):
        permit = self._permit(unit)
        low, high = self._range(unit, permit.modern)
        if low > permit.low or high < permit.high:
            raise OSError(f"{unit} 的可用量程已变更，请重新核对。")
        return self.read(unit)

    def set_setpoint(self, unit, value):
        with self._transaction():
            self.check_setpoint(unit, value)
            self._preflight(unit)
            # LS 明确指定 SCCM。对响应和另一次独立轮询都做核验，不重试写入。
            target = f"{value:.{self._layouts[unit].decimals}f}"
            # Recheck timing after the serial preflight, before committing the change.
            if self.before_setpoint:
                self.before_setpoint()
            ack = self._query(unit, f"LS {target} 12").split()
            if (len(ack) != 5 or ack[3].lstrip("0") != "12" or ack[4] != "SCCM"
                    or _number(ack[1]) != value or _number(ack[2]) != value):
                raise OSError(f"{unit} 未确认设定，可能存在斜坡、限幅或通信问题。请检查实际值。")
            result = self.read(unit)
            if result["setpoint"] != value:
                raise OSError(f"{unit} 设定回读不一致，请检查实际值。")
            return result

    def set_gas(self, unit, gas):
        """仅切换控制器气体校准。新固件 GS 的 0 参数保留上电设置。"""
        with self._transaction():
            permit = self._permit(unit)
            if gas not in GASES:
                raise ValueError("不支持该气体校准。")
            code = GASES[gas]
            rows = self._table(unit, "G")
            if [row[2] for row in rows if int(row[1][1:]) == code] != [gas]:
                raise OSError(f"{unit} 未确认安装 {gas} 校准。")
            before = self._preflight(unit)
            if any(before[k] != 0 for k in ("setpoint", "mass_flow", "volumetric_flow")):
                raise ValueError(f"{unit} 须先确认零流量和零设定，再切换气体校准。")
            if permit.modern:
                ack = self._query(unit, f"GS {code} 0").split()
                if len(ack) < 3 or ack[1].zfill(3) != f"{code:03d}" or ack[2] != gas:
                    raise OSError(f"{unit} 未确认气体校准。")
            else:
                ack = _frame(unit, self._query(unit, f"G{code}"), self._layouts[unit])
                if ack["gas"] != gas or ack["setpoint"] != 0:
                    raise OSError(f"{unit} 未确认气体校准。")
            permit.gas = gas
            result = self.read(unit)
            if result["setpoint"] != 0:
                raise OSError(f"{unit} 切换校准后设定值非零。请检查仪表。")
            return result

    def disable_writes(self):
        with self._lock:
            self._permits.clear()

    def close(self):
        with self._lock:
            self.disable_writes()
            self._closed = True
            self._serial.close()
