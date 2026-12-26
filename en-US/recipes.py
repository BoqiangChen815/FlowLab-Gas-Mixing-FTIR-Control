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
        raise ValueError("Use 1 to 30 printable characters for the preset name.")
    return value.strip()


def _plan(source: dict, real: bool) -> dict:
    if not isinstance(source, dict):
        raise ValueError("Invalid preset format.")
    # Never merge the source dictionary into a saved record. It can also carry
    # fields used only by the live console, including an OPUS command.
    out = {}
    for key in ("target", "balance"):
        channel = source.get(key)
        if not isinstance(channel, str) or not re.fullmatch("[A-Z]", channel):
            raise ValueError("Each modulation and balance channel ID must be one uppercase letter from A to Z.")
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
            raise ValueError("Enter valid numbers for flow rates, concentrations, switch interval and total duration.")
        out[key] = value
    if type(source.get("start_high")) is not bool:
        raise ValueError("Choose whether to start low or high.")
    out["start_high"] = source["start_high"]
    for key in ("interval_unit", "duration_unit"):
        unit = source.get(key)
        if type(unit) is not int or unit not in (1, 60, 3600):
            raise ValueError("Select seconds, minutes or hours.")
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
            raise ValueError("Choose Simulation or Hardware mode.")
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
            raise ValueError(f"Could not read presets. Check access permissions for {path}.") from exc
        except (ValueError, RecursionError, OverflowError) as exc:
            raise ValueError(f"Invalid preset file format. The original file is unchanged. Check {path}.") from exc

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
            raise ValueError("Could not save presets. Check disk space and folder permissions.") from exc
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
            raise ValueError("Specify whether to overwrite the existing preset.")
        with _LOCK:
            entries = self._read(real)
            kept = [item for item in entries if item["name"] != name]
            if len(kept) != len(entries) and not overwrite:
                raise ValueError("A preset with that name already exists. Confirm replacement or choose a different name.")
            if len(kept) >= _MAX_RECIPES:
                raise ValueError("This mode allows up to 100 presets. Delete an unused preset first.")
            self._write(real, [{"name": name, "plan": _plan(plan, real)}, *kept])

    def delete(self, real: bool, name: str) -> None:
        name = _name(name)
        with _LOCK:
            entries = self._read(real)
            kept = [item for item in entries if item["name"] != name]
            if len(entries) == len(kept):
                raise ValueError("This preset could not be found. It may have been deleted.")
            self._write(real, kept)

