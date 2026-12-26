"""VICI 双位阀和本机 Bruker OPUS 的同步接口。仅在工作线程中调用。"""

import math
import os
from pathlib import Path
import re
import subprocess
import threading
import time
from urllib.parse import quote

import serial


# VICI Modular Universal Actuator 手册 §3.8 与附录 D。仅支持无地址的双位阀。
# 兼容 LG0 短回复与 LG1 长回复。不能把 "Position is near to ..." 当成到位。
_POSITION = re.compile(rb'(?:CP|Position is)\s*=?\s*(["\x27]?)([AB])\1', re.I)


class Valve:
    """连接时不发指令，也不修改执行器的 LG、IFM 或工作模式。"""

    def __init__(self, port: str, *, transport=None):
        self._lock = threading.RLock()
        self._serial = transport if transport is not None else serial.Serial(
            port=port, baudrate=9600, bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE, stopbits=serial.STOPBITS_ONE,
            timeout=0.4, write_timeout=0.5, xonxoff=False, rtscts=False,
        )

    def _send(self, data: bytes) -> None:
        if self._serial.write(data) != len(data):
            raise OSError("阀门串口写入不完整，请检查实际阀位。")

    def read(self) -> str:
        with self._lock:
            self._serial.reset_input_buffer()
            self._send(b"CP\r")
            frame = self._serial.read_until(b"\r", size=96)
            if not frame:
                raise TimeoutError("阀门查询超时，请检查端口和 9600 8N1 通信设置。")
            if not frame.endswith(b"\r"):
                raise OSError("阀门返回的报文不完整。")
            position = _POSITION.fullmatch(frame.strip())
            if not position:
                raise OSError(f"未读到确定的 A/B 阀位，设备返回 {frame!r}。")
            return position[2].decode("ascii").upper()

    def move(self, position: str) -> str:
        if position not in ("A", "B"):
            raise ValueError("阀位只能选择 A 或 B。")
        with self._lock:
            # 先确认当前端口能返回双位阀读数。只发送一次绝对位置命令。
            if self.read() == position:
                return position
            self._send(b"GO" + position.encode("ascii") + b"\r")
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                time.sleep(0.1)
                try:
                    if self.read() == position:
                        return position
                except TimeoutError:
                    # 部分执行器在切换期间不回答 CP。
                    continue
            raise TimeoutError(f"未能确认阀门到达 {position} 位，请检查实际阀位。")

    def close(self) -> None:
        with self._lock:
            self._serial.close()


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("mbcs" if os.name == "nt" else "cp1252", errors="replace")


def opus_command(command: str, timeout: float = 30) -> str:
    """通过本机 OpusCommand.htm?<编码后的命令> 发一次请求，保留响应正文。"""
    if not isinstance(command, str) or not command.strip() or any(c in command for c in "\r\n\0"):
        raise ValueError("请输入一行非空 OPUS 命令。")
    if not math.isfinite(timeout) or not 0.001 <= timeout <= 86400:
        raise ValueError("OPUS 超时时间应在 0.001 至 86400 秒之间。")

    # -q 必须放在第一个参数以禁用用户配置。GET 查询通过标准输入传递，
    # 避免长命令超过 Windows 进程命令行长度，也不把 OPUS 指令暴露在参数中。
    curl = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "curl.exe"
    args = [
        str(curl), "-q", "-4", "--http0.9", "--noproxy", "*", "--globoff",
        "--proto", "=http", "--resolve", "localhost:80:127.0.0.1", "--no-location",
        "--max-time", f"{timeout:.3f}", "--silent", "--show-error",
        "--get", "--data-binary", "@-", "--write-out", r"\n%{http_code}",
        "--url", "http://localhost/OpusCommand.htm",
    ]
    try:
        result = subprocess.run(
            args, input=quote(command, safe="").encode("ascii"), capture_output=True,
            shell=False, timeout=timeout + 2, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError("OPUS 等待超时，命令可能仍在执行，请先检查仪器状态。") from exc
    except OSError as exc:
        raise OSError(f"无法启动 Windows 自带的 curl.exe。{exc}") from exc
    if result.returncode == 28:
        raise TimeoutError("OPUS 等待超时，命令可能仍在执行，请先检查仪器状态。")
    if result.returncode:
        detail = _decode(result.stderr).strip()[:500]
        raise OSError(f"无法与本机 OPUS 通信（curl {result.returncode}）。{detail}")

    body, _, status = result.stdout.rpartition(b"\n")
    # 旧 OPUS 的 HTTP/0.9 响应没有状态行，curl 对应的状态码为 000。
    if status != b"000" and not re.fullmatch(rb"2\d\d", status):
        raise OSError(f"OPUS 请求失败，HTTP 状态码 {_decode(status[:3])}。")
    if not body.strip():
        raise OSError("OPUS 返回空响应，无法确认执行结果。")
    return _decode(body)
