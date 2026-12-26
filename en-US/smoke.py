"""Windows integration check. Uses only simulator and an in-process WebView2."""
from tempfile import TemporaryDirectory
import time
from pathlib import Path
from unittest.mock import patch
import traceback
from app import Controller, create, webview
from model import Simulator


class MarkedTranslator:
    """Offline stand-in. Marks text, and corrupts one sentence that must be refused."""
    def __init__(self, folder):
        self.code = ""
    def saved(self):
        return self.code
    def remember(self, code):
        self.code = code
    def status(self):
        return dict(state="loading", progress=.5, message="")
    def languages(self):
        return dict(de="available", zh="downloadable")
    def prepare(self, code):
        time.sleep(.3)
    def text(self, code, texts):
        return [t.replace("417", "528") if t.startswith("Compare IDs") else "«" + t + "»" for t in texts]
    def cancel(self):
        pass
    close = cancel



out = Path(__file__).resolve().parent / "build" / "ui-check"
out.mkdir(parents=True, exist_ok=True)


def check():
    from System import Action
    from System.IO import FileStream, FileMode
    from Microsoft.Web.WebView2.Core import CoreWebView2CapturePreviewImageFormat as Format
    window.events.loaded.wait(timeout=12)
    w = window.native.webview
    js = window.evaluate_js

    def snapshot(name):
        time.sleep(.45)
        clipped = js("""Array.from(document.querySelectorAll('button, h2, #phase, #position, .head, .tablewrap, .bar, .pair')).filter(el => el.offsetWidth && el.scrollWidth > el.clientWidth + 2).map(el=>[el.id || el.className,el.innerText.slice(0,45),el.scrollWidth,el.clientWidth])""")
        if clipped:
            print(name, 'check width',clipped)
        assert js("document.documentElement.lang === (translation.language || 'en-US')")
        tasks = []
        stream = FileStream(str(out / (name+".png")), FileMode.Create)
        w.Invoke(Action(lambda: tasks.append(w.CoreWebView2.CapturePreviewAsync(Format.Png, stream))))
        if not tasks[0].Wait(4500):
            print("Delayed capture:", name)
        stream.Close()

    def wait(expr):
        for _ in range(70):
            if js(expr):
                return
            time.sleep(.12)
        raise RuntimeError(expr + " | " + str(js("document.body.innerText.slice(0,700)")))

    try:
        window.events.loaded.wait(timeout=12)
        wait("document.querySelectorAll('#rows tr').length===3")
        print(js("[window.innerWidth,window.innerHeight,document.body.scrollWidth,document.body.scrollHeight]"))
        assert js("document.getElementById('mode').textContent === 'Simulation'")
        assert js("document.querySelector('nav [data-page=home]').textContent === 'Dashboard'")
        snapshot("dashboard")
        wait("document.getElementById('planTitle').textContent.includes('5 switches')")
        js("document.querySelector('#schedule').click()")
        wait("document.querySelectorAll('#stages tbody tr').length===6")
        snapshot("timeline")
        js("document.querySelector('#goBack').click()")
        js("document.getElementById('durationUnit').value='1';document.getElementById('duration').value='25';document.getElementById('duration').dispatchEvent(new Event('input'))")
        wait("document.getElementById('previewNote').textContent.includes('Last 5 s')")
        js("document.getElementById('schedule').click()")
        wait("document.querySelectorAll('#stages tbody tr').length===3")
        assert js("document.querySelector('#stages tbody tr:last-child td:nth-child(3)').textContent")=="00:05"
        snapshot("partial")
        js("document.getElementById('goBack').click();document.querySelector('#first').value='high';document.querySelector('#recipes').click()")
        wait("!!document.getElementById('saveRecipe')")
        js("document.getElementById('recipeName').value='Short run';document.getElementById('saveRecipe').click()")
        wait("!!document.querySelector('[data-load]')")
        snapshot("recipes")
        js("document.querySelector('#close').click();document.querySelector('#linked').click();document.querySelector('#first').value='low';document.querySelector('#duration').value=50;document.querySelector('#recipes').click()")
        wait("document.getElementById('modal').open && !!document.querySelector('[data-load]')")
        js("document.querySelector('[data-load]').click()")
        assert js("document.querySelector('#first').value==='high' && document.querySelector('#duration').value==='25' && !document.querySelector('#linked').checked")
        assert not control.active and control.position=="A"
        js("document.querySelector('#durationUnit').value='3600';document.querySelector('#duration').value='.5';document.querySelector('#first').value='low';document.querySelector('#duration').dispatchEvent(new Event('input'));document.querySelector('#schedule').click();document.querySelector('#lastPage').click()")
        wait("document.querySelector('#stages tbody tr:last-child td').textContent==='180'")
        js("document.querySelector('#goBack').click();document.querySelector('#durationUnit').value='1';document.querySelector('#duration').value='25';document.querySelector('#duration').dispatchEvent(new Event('input'))")
        print("Plan preview, partial segment, stored recipe and unit conversion OK")
        js("document.querySelector('#rows button').click()")
        wait("!!document.querySelector('#newFlow')")
        snapshot("manual")
        js("document.getElementById('newFlow').value='18';document.getElementById('setFlow').click()")
        wait("document.querySelector('#trA td:nth-child(4)').textContent==='18.00'")
        js("document.querySelector('#linked').click();document.querySelector('#interval').value='1';document.querySelector('#duration').value='3.5';document.querySelector('#start').click()")
        wait("document.getElementById('phase').textContent==='Running'")
        wait("document.querySelector('#reply').textContent.includes('version query successful')")
        wait("!document.getElementById('progress').hidden && document.getElementById('remaining').textContent.length>0")
        snapshot("running")
        wait("document.getElementById('phase').textContent==='Complete'")
        assert control.view()["elapsed"] == 3.5
        assert control.position=="B"
        assert control.data["A"]["setpoint"]==42
        js("document.getElementById('toA').click()")
        time.sleep(.5)
        assert control.position=="A"
        js("document.querySelector('#duration').value='25';document.querySelector('#interval').value='10';document.querySelector('#start').click()")
        wait("document.getElementById('phase').textContent==='Running'")
        time.sleep(3.15)
        snapshot("live")
        js("document.getElementById('stop').click()")
        wait("document.getElementById('phase').textContent==='Stopped'")
        for label in ["logs","devices","help","home"]:
            js(f'document.querySelector("nav [data-page={label}]").click()')
            snapshot(label)
        with patch.object(window, "create_file_dialog", return_value=(str(out/"export.csv"),)):
            js("document.getElementById('export').click()")
            time.sleep(.5)
            output = (out/"export.csv").read_text(encoding="utf-8-sig")
            assert "simulation" in output and "Segment 1" in output and "Total duration" in output
            assert not any(0x4E00 <= ord(ch) <= 0x9FFF for ch in output)
        # Verify calculations, local persistence, and a linked run without hardware.
        def input_value(key, value):
            js(f"document.getElementById('{key}').value={value!r};document.getElementById('{key}').dispatchEvent(new Event('input',{{bubbles:true}}))")

        def click(key):
            js(f"document.getElementById('{key}').click()")

        def select_preset(value):
            js(f"document.getElementById('opTemplate').value={value!r};document.getElementById('opTemplate').dispatchEvent(new Event('change'))")

        def editor_open():
            click("editOpus")
            wait("document.getElementById('modal').open && document.getElementById('opEditor') && !document.getElementById('opEditor').inert")

        click("mixPercent")
        wait("document.getElementById('highA').textContent==='25' && document.getElementById('highB').textContent==='75' && document.getElementById('highMix').textContent==='5%'")
        input_value("high", 21)
        assert js("document.getElementById('start').disabled")
        input_value("high", 5)
        wait("document.getElementById('toast').hidden")
        snapshot("mixture")
        click("mixFixed")
        wait("document.getElementById('mixFixed').checked && !document.getElementById('start').disabled")
        assert js("document.getElementById('highA').textContent==='25' && document.getElementById('highB').textContent==='75'")
        snapshot("fixed")
        if js("document.getElementById('linked').checked"):
            click("linked")
        click("start")
        wait("!document.getElementById('progress').hidden")
        assert control.plan.constant and control.plan.segments==1
        assert control.data["A"]["setpoint"]==25 and control.data["C"]["setpoint"]==75
        click("stop")
        wait("!document.getElementById('mixFixed').disabled && !document.getElementById('recipes').disabled")
        click("mixFixed")
        click("recipes")
        wait("!!document.getElementById('saveRecipe')")
        input_value("recipeName","Mix 5%")
        click("saveRecipe")
        wait("Array.from(document.querySelectorAll('.recipe b')).some(x=>x.textContent==='Mix 5%')")
        click("close")
        click("mixFlow")
        assert js("document.getElementById('high').value==='42'")
        click("recipes")
        wait("document.getElementById('modal').open && !!document.querySelector('[data-load]')")
        js("Array.from(document.querySelectorAll('.recipe')).find(x=>x.querySelector('b').textContent==='Mix 5%').querySelector('[data-load]').click()")
        wait("document.getElementById('high').value==='5' && document.getElementById('highA').textContent==='25'")
        click("schedule")
        wait("document.querySelector('#stages tbody tr:nth-child(2) td:nth-child(4)').textContent.includes('5%')")
        click("goBack")
        start_events=len(control.log)
        editor_open()
        select_preset("MeasureRepeated")
        assert js("document.getElementById('opApply').disabled")
        fixture=control.folder / "demo.txt"
        fixture.write_text(r"""GET_VERSION
REQUEST_MODE
COMMAND_LINE MeasureRepeated (0, {EXP='example.xpm', XPP='C:\OPUS\XPM, 1', NAM='Test', REP=3, DLR=0, RES=4})
curl.exe --other
settings ignored
""",encoding="utf-8")
        with patch.object(window, "create_file_dialog",return_value=(str(fixture),)):
            click("opImport")
            wait("document.querySelectorAll('#opTemplate option[value^=user]').length===3")
        select_preset("user2")
        assert js("document.getElementById('opXPP').value.endsWith('XPM, 1')")
        input_value("opREP",0)
        assert js("document.getElementById('opApply').disabled")
        with patch.object(window, "create_file_dialog",return_value=(r"C:\OPUS\XPM\Example.xpm",)):
            click("opPickEXP")
            wait("document.getElementById('opEXP').value==='Example.xpm'")
        with patch.object(window, "create_file_dialog",return_value=(r"D:\Spectra\Run 01",)):
            click("opPickPTH")
            wait("document.getElementById('opPTH').value.endsWith('Run 01')")
        for key,value in [("REP",120),("DLR",2),("NAM","Sample_01"),("Scans",32),("Estimate",8),("Timeout",100)]:
            input_value("op"+key,value)
        assert js("document.getElementById('opTiming').classList.contains('opWarn')")
        input_value("opTimeout",7200)
        input_value("opName","Series 01")
        assert js("document.getElementById('opTiming').textContent.includes('00:19:58')")
        cmd=js("document.getElementById('opRaw').value")
        for token in [r"XPP='C:\OPUS\XPM'",r"PTH='D:\Spectra\Run 01'","REP=120","DLR=2","RES=4","NSS=32","NAM='Sample_01'"]:
            assert token in cmd, cmd
        click("opToggle")
        assert not js("document.getElementById('opRaw').readOnly")
        click("opToggle")
        assert js("document.getElementById('opRaw').value")==cmd
        snapshot("commands")
        click("opSave")
        wait("document.querySelector('#opTemplate option[value=user0]').textContent==='Series 01'")
        select_preset("MeasureReference")
        input_value("opEXP","test.xpm")
        input_value("opScans",8)
        assert "NSR=8" in js("document.getElementById('opRaw').value")
        select_preset("user0")
        assert js("document.getElementById('opEstimate').value==='8'")
        click("opApply")
        assert js("document.getElementById('cmd').value")==cmd
        assert js("document.getElementById('cmd').dataset.timeout==='7200'")
        assert len(control.log)==start_events and not control.active
        input_value("first","high")
        click("linked")
        with patch.object(control, "_send", wraps=control._send) as dispatch:
            click("start")
            wait("document.getElementById('currentLevel').textContent.includes('5%')")
            assert control.data["A"]["setpoint"]==25 and control.data["C"]["setpoint"]==75
            dispatch.assert_called_once_with(cmd,7200)
            click("stop")
            wait("!document.getElementById('editOpus').disabled")
        editor_open()
        select_preset("user0")
        input_value("opREP",12)
        click("opSave")
        click("opYes")
        wait("!document.getElementById('opEditor').inert && document.getElementById('opConfirmation').hidden")
        select_preset("user0")
        assert js("document.getElementById('opREP').value==='12'")
        click("opDelete")
        click("opYes")
        wait("document.querySelectorAll('#opTemplate option[value^=user]').length===3")
        click("close")
        print("Mix, preset restore, OPUS editing, template storage and linked simulation OK")
        window.resize(1070,760)
        time.sleep(2)
        print(js("[window.innerWidth,window.innerHeight,document.body.scrollWidth,document.body.scrollHeight]"))
        snapshot("small")
        editor_open()
        snapshot("small-editor")
        click("close")
        print("Desktop UI, simulation, start, stop, linked command, manual, export OK")
        # Rehearse device selection, re-authorization and operator confirmation.
        with patch("controller.ports",return_value=["COM8","COM9"]), patch("controller.AlicatBus") as fake:
            # The rest runs translated. Data, commands and hardware checks must not change.
            click("translate")
            wait("document.querySelectorAll('.lang').length===2")
            snapshot("languages")
            js("document.querySelector('.lang[data-lang=de]').click()")
            wait("translation.language==='de' && !document.getElementById('modal').open")
            wait("document.getElementById('start').textContent.includes('«')")
            assert control.record and js("document.getElementById('cmd').value")==cmd
            assert js("translation.accept('Change channel A (CO2) from 417 to 528 SCCM?','A (CO2) 417 528 SCCM')")
            for wrong in ("A (CO2) 528 417 SCCM", "C (CO2) 417 528 SCCM", "A (CO) 417 528 SCCM", "A (CO2) 417 528", "A (CO2) 417 528 SLPM"):
                assert js(f"translation.accept('Change channel A (CO2) from 417 to 528 SCCM?',{wrong!r})")=="", wrong
            assert js("translation.accept('Flow is 417 on A and 528 on C.','417 C 528 A')")==""
            mfc = Simulator()
            fake.return_value.read.side_effect = mfc.read
            fake.return_value.set_setpoint.side_effect = mfc.set_setpoint
            js("document.querySelector('nav [data-page=devices]').click()")
            wait("document.querySelector('#port').options.length===3")
            js("document.querySelector('#port').value='COM8';document.querySelector('#connect').click()")
            wait("document.getElementById('mode').textContent.includes('Read-only')")
            assert js("Array.from(document.querySelectorAll('#ids button')).map(b=>b.textContent).join('')")=="ABCDEFGHIJKLMNOPQRSTUVWXYZ"
            assert js("Array.from(document.querySelectorAll('#port option')).map(o=>o.value).join()")==",COM8,COM9"
            snapshot("readonly")
            js("document.getElementById('back').click()")
            wait("document.getElementById('low').value==='' && document.getElementById('start').disabled")
            fake.return_value.set_setpoint.assert_not_called()
            js("document.querySelector('#recipes').click()")
            wait("document.getElementById('modal').open && !!document.getElementById('recipeName')")
            assert not js("!!document.querySelector('[data-load]')")
            js("document.getElementById('close').click()")
            js("document.querySelector('nav [data-page=devices]').click()")
            js("document.querySelectorAll('#limits input').forEach(el=>el.value=90);document.getElementById('ack').click();document.getElementById('arm').click()")
            wait("document.getElementById('mode').textContent.includes('Writes enabled')")
            js("document.querySelector('#rows button').click()")
            assert not js("Array.from(document.querySelectorAll('#newGas option,#target option')).some(o=>(o.value+o.textContent).includes('«'))")
            js("document.getElementById('newFlow').value=17;document.getElementById('setFlow').click()")
            wait("!!document.getElementById('confirmBtn')")
            wait("document.querySelector('#modalBody p').textContent.includes('«')")
            assert "to 17 SCCM?" in js("document.querySelector('.original').textContent")
            assert "«" not in js("document.querySelector('.original').textContent")
            snapshot("confirmation")
            fake.return_value.set_setpoint.assert_not_called()
            js("document.getElementById('confirmBtn').click()")
            wait("document.querySelector('#trA td:nth-child(4)').textContent==='17.00'")
            fake.return_value.set_setpoint.assert_called_once_with("A",17)
            js("document.querySelector('nav [data-page=devices]').click();document.getElementById('lock').click()")
            wait("document.getElementById('mode').textContent.includes('Read-only')")
            js("document.getElementById('demo').click();document.getElementById('confirmBtn').click()")
            wait("document.getElementById('mode').textContent.includes('Simulation')")
            click("translate")
            wait("!!document.getElementById('langOff')")
            click("langOff")
            wait("!translation.language && !document.getElementById('modal').open")
            time.sleep(.5)
            assert not js("document.body.innerHTML.includes('«')")
            assert js("document.querySelector('#help p b').textContent")=="Set"
            print("Translation overlay, refusals, English original and restore OK")
            print("Mocked COM connection, write lock, confirmation and return to simulation OK")
        result.append(True)
    except Exception:
        traceback.print_exc()
    finally:
        control.command("stop",{"generation":control.generation})
        if control.real:
            control.command("connect",{"generation":control.generation,"real":False})
        time.sleep(.5)
        window.destroy()


if __name__ == "__main__":
    result = []
    with TemporaryDirectory() as folder, patch("app.ports",return_value=["COM8","COM9"]), \
            patch("controller.ports",return_value=[]), \
            patch("app.Translator",MarkedTranslator), patch("controller.opus_command") as opus, \
            patch("controller.AlicatBus") as bus, patch("controller.Valve") as valve:
        control = Controller(folder)
        window = create(control,hidden=True)
        control.run()
        webview.start(check,gui="edgechromium")
        control.close()
        for instrument in [opus,bus,valve]:
            instrument.assert_not_called()
    assert result

