"""Translate interface text with the on-device model built into Microsoft Edge.

WebView2 turns Edge's own translation feature off, so a hidden Edge process with
its own profile does the work. It is driven through inherited pipes, without a
network port, and has no access to the controller or any instrument.
"""
from concurrent.futures import Future, TimeoutError as FutureTimeout
from pathlib import Path
import itertools
import json
import os
import subprocess
import threading
import time

# Candidates only. Edge reports which of these its installed version supports.
LANGUAGES = ("ar bg bn cs cy da de el es et fa fi fr gu he hi hr hu id is it ja kn ko lt lv ml mr ms "
             "nb nl no pa pl pt pt-PT ro ru sk sl sr sv sw ta te th tr uk ur vi zh zh-Hant").split()
ENGINE = """<!doctype html><html lang="en"><meta charset="utf-8"><title>FlowLab translation</title><script>
const ready = {}; let progress = 0;
async function languages(codes) {
  if (!("Translator" in self)) return null;
  const found = await Promise.all(codes.map(async (code) => {
    try { return [code, await Translator.availability({ sourceLanguage: "en", targetLanguage: code })]; }
    catch { return [code, "unavailable"]; }
  }));
  return Object.fromEntries(found.filter(([, state]) => state !== "unavailable"));
}
async function prepare(code) {
  if (!ready[code]) {
    progress = 0;
    ready[code] = await Translator.create({ sourceLanguage: "en", targetLanguage: code,
      monitor(m) { m.addEventListener("downloadprogress", (e) => { progress = e.loaded; }); } });
  }
  return true;
}
async function run(code, texts) {
  await prepare(code);
  const out = [];
  for (const text of texts) out.push(await ready[code].translate(text));
  return out;
}
</script></html>"""
IDLE_SECONDS = 90
STALL_SECONDS = 180


def find_edge():
    import winreg
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            path = winreg.QueryValue(root, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe")
            if path and Path(path.strip('"')).is_file():
                return path.strip('"')
        except OSError:
            pass
    for name in ("ProgramFiles(x86)", "ProgramFiles"):
        path = Path(os.environ.get(name, "")) / "Microsoft/Edge/Application/msedge.exe"
        if path.is_file():
            return str(path)
    raise RuntimeError("Microsoft Edge was not found on this computer.")


class EdgeProcess:
    """One hidden Edge page, controlled over a private pair of pipes."""

    def __init__(self, folder):
        import msvcrt
        folder.mkdir(parents=True, exist_ok=True)
        page = folder / "engine.html"
        page.write_text(ENGINE, encoding="utf-8")
        edge_in, self._out = os.pipe()
        self._in, edge_out = os.pipe()
        handles = [msvcrt.get_osfhandle(edge_in), msvcrt.get_osfhandle(edge_out)]
        try:
            for handle in handles:
                os.set_handle_inheritable(handle, True)
            startup = subprocess.STARTUPINFO()
            startup.lpAttributeList = {"handle_list": handles}
            self.process = subprocess.Popen(
                [find_edge(), "--headless=new", "--remote-debugging-pipe",
                 "--remote-debugging-io-pipes=%d,%d" % tuple(handles),
                 "--user-data-dir=" + str(folder / "profile"), "--no-first-run",
                 "--no-default-browser-check", "--disable-extensions", "--disable-sync",
                 "--disable-gpu", "--mute-audio", "about:blank"],
                startupinfo=startup, close_fds=True, creationflags=subprocess.CREATE_NO_WINDOW)
        except BaseException:
            os.close(self._out)
            os.close(self._in)
            raise
        finally:
            os.close(edge_in)
            os.close(edge_out)
        self._ids = itertools.count(1)
        self._waiting = {}
        self._guard = threading.Lock()
        self._session = None
        self._closed = False
        threading.Thread(target=self._read, daemon=True).start()
        try:
            target = self._command("Target.createTarget", url=page.as_uri())["targetId"]
            self._session = self._command("Target.attachToTarget", targetId=target, flatten=True)["sessionId"]
            for _ in range(80):
                if self.call("typeof run === 'function'"):
                    return
                time.sleep(.1)
            raise RuntimeError("Microsoft Edge did not open the translation page.")
        except BaseException:
            self.close()
            raise

    def _read(self):
        data = b""
        try:
            while chunk := os.read(self._in, 65536):
                *messages, data = (data + chunk).split(b"\0")
                for raw in messages:
                    reply = json.loads(raw)
                    waiting = self._waiting.pop(reply.get("id"), None)
                    if waiting:
                        waiting.set_result(reply)
        except (OSError, ValueError):
            pass
        os.close(self._in)
        self._closed = True
        for key in list(self._waiting):
            waiting = self._waiting.pop(key, None)
            if waiting:
                waiting.set_exception(RuntimeError("Microsoft Edge closed the translation process."))

    def _send(self, method, params):
        if self._closed:
            raise RuntimeError("Microsoft Edge closed the translation process.")
        message = dict(id=next(self._ids), method=method, params=params)
        if self._session:
            message["sessionId"] = self._session
        future = self._waiting[message["id"]] = Future()
        data = json.dumps(message).encode() + b"\0"
        with self._guard:
            while data:
                data = data[os.write(self._out, data):]
        return future

    @staticmethod
    def _result(reply):
        if "error" in reply:
            raise RuntimeError(reply["error"].get("message", "Microsoft Edge rejected the request."))
        return reply["result"]

    def _command(self, method, **params):
        return self._result(self._send(method, params).result(30))

    def start(self, expression):
        # userGesture lets Edge download a language the user picked in FlowLab.
        return self._send("Runtime.evaluate", dict(expression=expression, awaitPromise=True,
                                                   returnByValue=True, userGesture=True))

    def finish(self, future, timeout):
        result = self._result(future.result(timeout))
        if "exceptionDetails" in result:
            detail = result["exceptionDetails"]
            text = detail.get("exception", {}).get("description") or detail.get("text", "Unknown error")
            raise RuntimeError(text.splitlines()[0])
        return result["result"].get("value")

    def call(self, expression, timeout=30):
        return self.finish(self.start(expression), timeout)

    @property
    def alive(self):
        return not self._closed and self.process.poll() is None

    def close(self):
        """Closing the pipe makes Edge exit. The kill covers an unresponsive process."""
        self._closed = True
        with self._guard:
            if self._out is not None:
                try:
                    os.close(self._out)
                except OSError:
                    pass
                self._out = None
        try:
            self.process.wait(5)
        except subprocess.TimeoutExpired:
            self.process.kill()


class Translator:
    def __init__(self, folder, engine=EdgeProcess):
        self._folder = Path(folder)
        self._make = engine
        self._engine = None
        self._use = threading.RLock()
        self._memory = {}
        self._timer = None
        self._ended = False
        self._status = dict(state="idle", progress=0, message="")

    def saved(self):
        try:
            value = json.loads((self._folder / "language.json").read_text(encoding="utf-8"))["language"]
            return value if value in LANGUAGES else ""
        except (OSError, ValueError, KeyError, TypeError):
            return ""

    def remember(self, code):
        if code and code not in LANGUAGES:
            raise ValueError("Unknown language.")
        self._write("language.json", dict(language=code))

    def status(self):
        return dict(self._status)

    def _write(self, name, data):
        path = self._folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".tmp")
        part.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(part, path)

    def _cache(self, code):
        if code not in LANGUAGES:
            raise ValueError("Unknown language.")
        if code not in self._memory:
            try:
                data = json.loads((self._folder / "cache" / (code + ".json")).read_text(encoding="utf-8"))
                data = {k: v for k, v in data.items() if isinstance(v, str)}
            except (OSError, ValueError, AttributeError):
                data = {}
            self._memory[code] = data
        return self._memory[code]

    def _edge(self):
        if self._ended:
            raise RuntimeError("FlowLab is closing.")
        if not self._engine or not self._engine.alive:
            self._status = dict(state="starting", progress=0, message="")
            self._engine = self._make(self._folder)
        self._rest()
        return self._engine

    def _rest(self):
        if self._timer:
            self._timer.cancel()
        self._timer = threading.Timer(IDLE_SECONDS, self._sleep)
        self._timer.daemon = True
        self._timer.start()

    def _sleep(self):
        if self._use.acquire(blocking=False):
            try:
                self._stop()
            finally:
                self._use.release()
        else:
            self._rest()

    def _stop(self):
        engine, self._engine = self._engine, None
        if engine:
            engine.close()

    def languages(self):
        with self._use:
            found = self._edge().call("languages(%s)" % json.dumps(LANGUAGES), 60)
            self._status = dict(state="idle", progress=0, message="")
        if not found:
            raise RuntimeError("This version of Microsoft Edge has no built-in translator. Update Edge to version 148 or later.")
        return found

    def prepare(self, code):
        """Load a language. The first use downloads it from Microsoft."""
        self._cache(code)
        with self._use:
            engine = self._edge()
            self._status = dict(state="loading", progress=0, message="")
            task = engine.start("prepare(%s)" % json.dumps(code))
            seen, since = 0, time.monotonic()
            while True:
                try:
                    engine.finish(task, .5)
                    break
                except FutureTimeout:
                    progress = engine.call("progress") or 0
                    if progress != seen:
                        seen, since = progress, time.monotonic()
                    elif time.monotonic() - since > STALL_SECONDS:
                        self._stop()
                        raise RuntimeError("The language download stalled. Check the internet connection and try again.") from None
                    self._status = dict(state="loading", progress=progress, message="")
            self._rest()
            self._status = dict(state="ready", progress=1, message="")

    def text(self, code, texts):
        cache = self._cache(code)
        if not isinstance(texts, list) or len(texts) > 200 or not all(isinstance(t, str) and len(t) <= 4000 for t in texts):
            raise ValueError("Invalid text.")
        missing = [t for t in dict.fromkeys(texts) if t not in cache]
        if missing:
            with self._use:
                missing = [t for t in missing if t not in cache]
                if missing:
                    found = self._edge().call("run(%s,%s)" % (json.dumps(code), json.dumps(missing)), 120)
                    if len(cache) + len(missing) > 5000:
                        cache.clear()
                    cache.update(zip(missing, found))
                    self._write("cache/" + code + ".json", cache)
                    self._status = dict(state="ready", progress=1, message="")
                    self._rest()
        return [cache.get(t, "") for t in texts]

    def cancel(self):
        """Stop a download without waiting for the call that started it."""
        self._stop()
        self._status = dict(state="idle", progress=0, message="")

    def close(self):
        self._ended = True
        if self._timer:
            self._timer.cancel()
        self._stop()
