"""Local OPUS command templates shared by both desktop editions. No device I/O."""
from __future__ import annotations

from contextlib import contextmanager, suppress
import json
import os
from pathlib import Path
import re
from sys import float_info
from tempfile import NamedTemporaryFile
from threading import Lock

if os.name == "nt":
    import msvcrt
else:
    import fcntl

_LOCK = Lock()
_MAX_ITEMS = 200
_MAX_IMPORT = 1024 * 1024
_MAX_JSON = 8 * 1024 * 1024
# TXT files can also contain notes, shell examples, or settings. Only extract
# recognized complete OPUS lines. Other single-line commands can be saved by hand.
_BARE = {"GET_VERSION", "GET_VERSION_EXTENDED", "REQUEST_MODE"}
_FUNCTION = re.compile(r"COMMAND_LINE[ \t]+([a-z][a-z0-9_]*)[ \t]*\(.*\)[ \t]*;?", re.I | re.ASCII)


def _unique_fields(pairs):
    # JSON normally discards all but the last occurrence of a repeated key.
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError
    return values


def _name(value: str) -> str:
    if not isinstance(value, str) or not value.isprintable() or not 1 <= len(value.strip()) <= 64:
        raise ValueError("Enter a name with 1 to 64 printable characters.")
    return value.strip()


def _entry(name: str, command: str, timeout: int, estimate: float | int | None = None) -> dict:
    if (not isinstance(command, str) or not command.replace("\t", " ").isprintable()
            or not 1 <= len(command.strip()) <= 8192):
        raise ValueError("Enter a single OPUS command of up to 8,192 characters.")
    if type(timeout) is not int or not 1 <= timeout <= 86400:
        raise ValueError("Enter a whole number of seconds from 1 to 86,400 for the timeout.")
    entry = dict(name=_name(name), command=command.strip(), timeout=timeout)
    if estimate is not None:
        # This is a local duration estimate, never part of the OPUS command.
        if type(estimate) not in (int, float) or not 0 < estimate <= float_info.max:
            raise ValueError("Enter a positive, finite estimate in seconds per spectrum.")
        entry["estimate"] = estimate
    return entry


def _import_lines(path: Path):
    try:
        with path.open("rb") as src:
            data = src.read(_MAX_IMPORT + 1)
        if len(data) > _MAX_IMPORT:
            raise ValueError("Select a command text file no larger than 1 MB.")
        encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        text = data.decode(encoding)
    except UnicodeError as exc:
        raise ValueError("Save the command file as UTF-8 and try again.") from exc
    except OSError as exc:
        raise ValueError("Cannot read the command file. Check the path and permissions.") from exc
    for line in text.splitlines():
        cmd = line.strip()
        if cmd.upper() in _BARE:
            yield cmd.upper(), cmd
        elif match := _FUNCTION.fullmatch(cmd):
            yield match[1][:64], cmd


class CommandLibrary:
    def __init__(self, folder: Path):
        self.path = Path(folder) / "opus-commands.json"

    @contextmanager
    def _locked(self):
        # Serialize bridge threads and both executables. Lock a stable sibling
        # file since the JSON file itself is replaced atomically on every edit.
        with _LOCK:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.with_suffix(".lock").open("a+b") as handle:
                    handle.seek(0)
                    if os.name == "nt":
                        msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                    else:
                        fcntl.flock(handle, fcntl.LOCK_EX)
                    try:
                        yield
                    finally:
                        if os.name == "nt":
                            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                        else:
                            fcntl.flock(handle, fcntl.LOCK_UN)
            except OSError as exc:
                raise ValueError(f"Cannot access the command library at {self.path}. Check disk space and permissions, then retry.") from exc

    def _read(self) -> list[dict]:
        try:
            with self.path.open("rb") as src:
                data = src.read(_MAX_JSON + 1)
            if len(data) > _MAX_JSON:
                raise ValueError
            items = json.loads(data.decode("utf-8-sig"), object_pairs_hook=_unique_fields)
            if not isinstance(items, list) or len(items) > _MAX_ITEMS:
                raise ValueError
            seen = set()
            for item in items:
                if (not isinstance(item, dict) or set(item) - {"estimate"} != {"name", "command", "timeout"}
                        or _entry(**item) != item or item["name"] in seen):
                    raise ValueError
                seen.add(item["name"])
            return items
        except FileNotFoundError:
            return []
        except (ValueError, RecursionError, OverflowError) as exc:
            raise ValueError(f"The command library is invalid. The original file is unchanged. Check {self.path}.") from exc

    def _write(self, items: list[dict]) -> None:
        if len(items) > _MAX_ITEMS:
            raise ValueError("The library holds up to 200 commands. Remove unused commands first.")
        tmp = None
        try:
            with NamedTemporaryFile("w", dir=self.path.parent, prefix=self.path.stem + "-",
                                    suffix=".tmp", encoding="utf-8", delete=False) as fp:
                tmp = Path(fp.name)
                json.dump(items, fp, ensure_ascii=False, allow_nan=False, indent=2)
                fp.write("\n")
                fp.flush()
                os.fsync(fp.fileno())
            os.replace(tmp, self.path)
        finally:
            if tmp is not None:
                with suppress(OSError):
                    tmp.unlink(missing_ok=True)

    def list(self) -> list[dict]:
        with self._locked():
            return self._read()

    def save(self, name: str, command: str, timeout: int = 3600, overwrite: bool = False,
             estimate: float | int | None = None) -> None:
        entry = _entry(name, command, timeout, estimate)
        if type(overwrite) is not bool:
            raise ValueError("Choose whether to replace the existing command.")
        with self._locked():
            items = self._read()
            kept = [item for item in items if item["name"] != entry["name"]]
            if len(kept) != len(items) and not overwrite:
                raise ValueError("This name already exists. Confirm replacement or enter another name.")
            self._write([entry, *kept])

    def delete(self, name: str) -> None:
        name = _name(name)
        with self._locked():
            items = self._read()
            kept = [item for item in items if item["name"] != name]
            if len(kept) == len(items):
                raise ValueError("This command no longer exists.")
            self._write(kept)

    def import_file(self, path: Path) -> int:
        # Read the selected file before acquiring the write lock, even on slow shares.
        incoming = list(_import_lines(Path(path)))
        with self._locked():
            items = self._read()
            commands = {item["command"] for item in items}
            names = {item["name"] for item in items}
            additions = []
            for base, command in incoming:
                if command in commands:
                    continue
                name, index = base, 1
                while name in names:
                    index += 1
                    suffix = f" ({index})"
                    name = base[:64 - len(suffix)] + suffix
                additions.append(_entry(name, command, 3600))
                names.add(name)
                commands.add(command)
                if len(items) + len(additions) > _MAX_ITEMS:
                    raise ValueError("Import would exceed the 200-command limit. No commands were added.")
            if additions:
                self._write([*additions, *items])
            return len(additions)
