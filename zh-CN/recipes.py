"""Local modulation presets. No device handles or operational permissions are persisted."""
from __future__ import annotations

from contextlib import suppress
import json
import math
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from threading import Lock

from model import Plan


_LOCK = Lock()  # Serialize read/modify/write across desktop API threads.
_MAX_RECIPES = 100


def _name(value: str) -> str:
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 30 or not value.strip().isprintable():
        raise ValueError("方案名称应为 1 至 30 个可显示的字符")
    return value.strip()


def _plan(source: dict, real: bool) -> dict:
    if not isinstance(source, dict):
        raise ValueError("方案参数格式不正确")
    # Never merge the source dictionary into a saved record. It can also carry
    # fields used only by the live console, including an OPUS command.
    out = {}
    for key in ("target", "balance"):
        channel = source.get(key)
        if not isinstance(channel, str) or not re.fullmatch("[A-Z]", channel):
            raise ValueError("调制通道和平衡通道必须是 A 至 Z 的单个大写字母")
        out[key] = channel
    for key in ("mode", "constant"):
        if key in source:
            out[key] = source[key]
    keys = ("low", "high", "total", "interval", "duration")
    if out.get("mode") == "percent":
        keys += ("stock", "background")
        out["precision"] = source.get("precision", 6)
    for key in keys:
        value = source.get(key, 0) if key == "background" else source.get(key)
        if type(value) not in (int, float) or not 0 <= value <= 1e12 or not math.isfinite(value):
            raise ValueError("流量、浓度、切换间隔和总时长必须是有效数字")
        out[key] = value
    if type(source.get("start_high")) is not bool:
        raise ValueError("请选择从低值或高值开始")
    out["start_high"] = source["start_high"]
    for key in ("interval_unit", "duration_unit"):
        unit = source.get(key)
        if type(unit) is not int or unit not in (1, 60, 3600):
            raise ValueError("时间单位只能选择秒、分钟或小时")
        out[key] = unit

    # Values are always seconds. Unit choices only affect how they are displayed.
    # A saved recipe confers no authority to write to an instrument.
    Plan.parse(out, {out["target"]: 1e8, out["balance"]: 1e8}, real)
    return out


class RecipeStore:
    def __init__(self, folder: Path):
        self.folder = Path(folder)

    def _path(self, real: bool, *, legacy: bool = False) -> Path:
        if type(real) is not bool:
            raise ValueError("请选择模拟模式或真机模式")
        prefix = "recipes" if legacy else "recipes-v2"
        return self.folder / (prefix + ("-hardware.json" if real else "-simulation.json"))

    def _read(self, real: bool) -> list[dict]:
        # Older apps interpret low/high only as SCCM. Import their entries on
        # first use but always write to a separate file that they cannot read.
        path = self._path(real)
        if not path.exists():
            path = self._path(real, legacy=True)
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(raw, list) or len(raw) > _MAX_RECIPES:
                raise ValueError
            entries, seen = [], set()
            for item in raw:
                if not isinstance(item, dict):
                    raise ValueError
                name = _name(item.get("name"))
                if name in seen:
                    raise ValueError
                seen.add(name)
                entries.append({"name": name, "plan": _plan(item.get("plan"), real)})
            return entries
        except FileNotFoundError:
            return []
        except OSError as exc:
            raise ValueError(f"无法读取常用方案，请检查 {path} 的访问权限") from exc
        except (ValueError, RecursionError, OverflowError) as exc:
            raise ValueError(f"常用方案文件格式异常，已保留原文件。请检查 {path}") from exc

    def _write(self, real: bool, entries: list[dict]) -> None:
        path = self._path(real)
        tmp = None
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile("w", dir=self.folder, prefix=path.stem + "-",
                                    suffix=".tmp", encoding="utf-8", delete=False) as f:
                tmp = Path(f.name)
                json.dump(entries, f, ensure_ascii=False, allow_nan=False, indent=2)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except (OSError, ValueError) as exc:
            raise ValueError("无法保存常用方案，请检查磁盘空间和目录权限") from exc
        finally:
            if tmp is not None:
                with suppress(OSError):
                    tmp.unlink(missing_ok=True)

    def list(self, real: bool) -> list[dict]:
        with _LOCK:
            return self._read(real)

    def save(self, real: bool, name: str, plan: dict, overwrite: bool = False) -> None:
        name = _name(name)
        if type(overwrite) is not bool:
            raise ValueError("请明确选择是否覆盖同名方案")
        with _LOCK:
            entries = self._read(real)
            kept = [item for item in entries if item["name"] != name]
            if len(kept) != len(entries) and not overwrite:
                raise ValueError("已有同名方案，请先确认覆盖或换一个名称")
            if len(kept) >= _MAX_RECIPES:
                raise ValueError("本模式最多保存 100 个方案，请先删除不需要的方案")
            self._write(real, [{"name": name, "plan": _plan(plan, real)}, *kept])

    def delete(self, real: bool, name: str) -> None:
        name = _name(name)
        with _LOCK:
            entries = self._read(real)
            kept = [item for item in entries if item["name"] != name]
            if len(entries) == len(kept):
                raise ValueError("该方案不存在或已被删除")
            self._write(real, kept)

