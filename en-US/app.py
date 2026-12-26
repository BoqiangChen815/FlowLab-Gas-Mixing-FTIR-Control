"""Windows desktop host. All UI resources are embedded, no HTTP listener."""
from pathlib import Path
import ctypes
import os
import sys
import tempfile
import time
import webview
from controller import Controller, ports
from recipes import RecipeStore
from opus_library import CommandLibrary
from translator import Translator

ROOT = Path(__file__).resolve().parent


class Bridge:
    def __init__(self, control):
        self._control = control
        self._window = None
        self._recipes = RecipeStore(control.folder / "plans")
        self._commands = CommandLibrary(control.folder / "commands")
        # Language files are large. Keep them beside the records, not inside.
        home = control.folder.parent if control.folder.name == "records" else control.folder
        self._translator = Translator(home / "translation")

    def state(self, after=None):
        return self._control.view(after)

    def action(self, name, payload):
        return self._control.command(name, payload)

    def recipes(self, operation, payload):
        control = self._control
        try:
            with control.guard:
                if payload.get("generation") != control.generation or control.active:
                    raise ValueError("The connection or run status changed. Reopen Presets.")
                real = control.real
                if operation == "save":
                    self._recipes.save(real, payload.get("name"), payload.get("plan"),
                                       overwrite=payload.get("overwrite") is True)
                elif operation == "delete":
                    self._recipes.delete(real, payload.get("name"))
                elif operation != "list":
                    raise ValueError("Unknown preset action.")
                return dict(ok=True, items=self._recipes.list(real))
        except Exception as exc:
            return dict(ok=False, message=f"Preset operation failed. {exc}")

    def opus_editor(self, action, data=None):
        """Local template operations and file pickers never submit a command."""
        data = data or {}
        try:
            library = self._commands
            count = 0
            if action in ("experiment", "folder", "import"):
                if action == "folder":
                    files = self._window.create_file_dialog(webview.FileDialog.FOLDER)
                else:
                    kind = "OPUS experiments (*.xpm)" if action == "experiment" else "Command files (*.txt)"
                    files = self._window.create_file_dialog(webview.FileDialog.OPEN, file_types=(kind,))
                if not files:
                    return dict(ok=True, canceled=True)
                path = Path(files[0])
                if action == "folder":
                    return dict(ok=True, folder=str(path))
                if action == "experiment":
                    return dict(ok=True, folder=str(path.parent), file=path.name)
                count = library.import_file(path)
            elif action == "save":
                library.save(data.get("name"), data.get("command"), data.get("timeout", 3600),
                             overwrite=data.get("overwrite") is True, estimate=data.get("estimate"))
            elif action == "delete":
                library.delete(data.get("name"))
            elif action != "list":
                raise ValueError("Unknown command library action.")
            return dict(ok=True, items=library.list(), count=count)
        except Exception as exc:
            return dict(ok=False, message=f"Command editor operation failed. {exc}")

    def translate(self, action, data):
        """Display text only. Nothing here can reach the controller or an instrument."""
        translator = self._translator
        try:
            code = data.get("language", "")
            if action == "saved":
                return dict(ok=True, language=translator.saved())
            if action == "status":
                return dict(ok=True, **translator.status())
            if action == "languages":
                return dict(ok=True, languages=translator.languages())
            if action == "prepare":
                translator.prepare(code)
                translator.remember(code)
                return dict(ok=True)
            if action == "text":
                return dict(ok=True, texts=translator.text(code, data.get("texts")))
            if action == "off":
                translator.remember("")
                translator.cancel()
                return dict(ok=True)
            raise ValueError("Unknown translation action.")
        except Exception as exc:
            return dict(ok=False, message=f"Translation is unavailable. {exc}")

    def ports(self):
        return ports()

    def folder(self):
        try:
            os.startfile(str(self._control.folder))
            return ""
        except OSError as exc:
            return str(exc)

    def export_csv(self):
        control = self._control
        with control.guard:
            if not control.record:
                return dict(ok=False, message="This session has no records to export.")
            filename = control.record.path.name
            generation = control.generation
        try:
            files = self._window.create_file_dialog(webview.FileDialog.SAVE,
                    save_filename=filename, file_types=("CSV files (*.csv)",))
            if not files:
                return dict(ok=True)
            dest = Path(files[0])
            if dest.suffix.lower() != ".csv":
                return dict(ok=False, message="Use the .csv file extension.")
            control.export(dest, generation)
            return dict(ok=True, message=f"Exported to {dest}")
        except Exception as exc:
            return dict(ok=False, message=f"Export failed. {exc}")


def page():
    def load(filename):
        return (ROOT / "ui" / filename).read_text(encoding="utf-8")
    styles = "\n".join(load(name) for name in ("style.css", "mix.css", "opus.css", "translate.css"))
    scripts = "\n".join(load(name) for name in ("app.js", "mix.js", "opus.js", "timing.js", "translate.js"))
    return load("index.html").replace("/*STYLE*/", styles).replace("/*SCRIPT*/", scripts)


def create(control, hidden=False):
    webview.settings["ALLOW_FILE_URLS"] = False
    bridge = Bridge(control)
    win = webview.create_window("FlowLab 1.3  ·  MES Experiment Control", html=page(),
                    js_api=bridge, width=1360, height=915, min_size=(990, 680),
                    hidden=hidden, text_select=True, background_color="#F2F5FA",
                    localization={"global.quitConfirmation":
                      "Exit FlowLab? Automatic writes will stop. The gas supply and valve position will stay unchanged, and any OPUS acquisition may continue."})
    bridge._window = win

    def closing():
        win.confirm_close = control.real or control.active or control.opus_busy

    def restrict_navigation():
        # Only the bundled document can use this window's instrument bridge.
        from System import Action
        native = win.native.webview

        def cancel_navigation(sender, args):
            args.Cancel = True

        def bind():
            native.NavigationStarting += cancel_navigation

        native.Invoke(Action(bind))

    win.events.loaded += restrict_navigation
    win.events.closing += closing
    win.events.closed += control.close
    win.events.closed += bridge._translator.close
    return win


def packaged_check():
    """Exercise the frozen desktop host without touching any instruments."""
    passed = []
    with tempfile.TemporaryDirectory() as folder:
        control = Controller(folder)
        window = create(control, hidden=True)

        def check():
            try:
                for _ in range(40):
                    if window.events.loaded.wait(.25):
                        if window.evaluate_js("document.getElementById('editOpus').onclick && document.getElementById('mixPercent') && document.getElementById('translate').onclick && document.querySelectorAll('#rows tr').length === 3 && document.getElementById('mode').textContent.includes('Simulation')"):
                            passed.append(True)
                            break
                        time.sleep(.2)
            finally:
                window.destroy()

        control.run()
        webview.start(check, gui="edgechromium", icon=str(ROOT / "ui" / "flowlab.ico"))
        control.close()
    return 0 if passed else 1


def main():
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("FlowLab.MES.control.EN")
    control = Controller()
    try:
        create(control)
        control.run()
        webview.start(gui="edgechromium", icon=str(ROOT / "ui" / "flowlab.ico"))
    finally:
        control.close()


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        sys.exit(packaged_check())
    try:
        main()
    except Exception as exc:
        ctypes.windll.user32.MessageBoxW(None, f"FlowLab could not start. Check the WebView2 Runtime and the local records folder.\n{exc}",
                                       "FlowLab", 16)
        raise

