# FlowLab 1.3 · MES Experiment Control

FlowLab coordinates Alicat mass flow controllers, a two-position valve, and a Bruker FTIR spectrometer for modulation excitation spectroscopy (MES). This standalone Windows version of the [original LabVIEW program](https://github.com/BoqiangTardis/labview-experiment-control) runs without LabVIEW, VI files, or NI-VISA.

**FlowLab starts in Simulation.** Testing so far has been offline. Verify operation with each instrument before using the app for an experiment.

![FlowLab dashboard in Simulation mode](preview.png)

[Fixed concentration](fixed.png) · [Alternating concentrations](mixture.png) · [OPUS command editor](commands.png) · [Translation](translate.png)

## Try a simulated run

1. Double-click **FlowLab-EN.exe** on a 64-bit Windows PC with the Microsoft Edge WebView2 Runtime. Check that **Simulation** appears in the upper right. The chart includes sample history for illustration. Recording begins when the session opens.
2. On the **Dashboard**, keep the default values under **Modulation** and select **View schedule**. Check the two channel setpoints and the final state, then return to the dashboard.
3. Select **Start modulation**. Channel A starts at 20 SCCM and channel C at 80 SCCM. After 10 seconds, A changes to 42 SCCM and C to 58 SCCM. Channel E stays independent. These example values are for simulation only.
4. Select **Stop modulation** to hold the current setpoints. You can edit the settings and start again. Select **Set** in the flow table to inspect readings, set a single channel, or change its calibration gas. The setpoint and measured flow must be zero before you change the calibration.
5. Try the valve and FTIR controls. The default command, `GET_VERSION_EXTENDED`, queries the OPUS version. Starting a scan requires a separate, verified acquisition command.
6. Select **Export CSV** to save a snapshot. Open **Event log** to filter errors or browse previous recordings. **Help** includes a quick guide.

## Set flow rates or concentrations

In **Modulation**, choose **SCCM** to enter low and high flow rates for the modulated channel. Choose **Mix %** to enter the concentration of the same component in each gas and the total flow. Enter 0 if the balance gas contains none of that component.

- **Hold one concentration.** Select **Fixed %** next to **High target**. Enter a single target and the total duration (up to 24 hours). For example, a 5% target at 100 SCCM with 20% stock and 0% balance gives 25 and 75 SCCM. FlowLab sets both flows at startup, runs one segment, and leaves the setpoints in place at the end.
- **Alternate between two concentrations.** Clear **Fixed %**. Enter low and high targets, the switch interval, and the total duration. Check both setpoints in **View schedule**.

The two-level simulation example uses the same stock, balance, and total flow with two decimal places.

| State | Target | Stock flow | Balance flow |
| --- | ---: | ---: | ---: |
| Low | 0% | 0.00 SCCM | 100.00 SCCM |
| High | 5% | 25.00 SCCM | 75.00 SCCM |

Stock flow = total flow × (target % − balance %) ÷ (stock % − balance %). FlowLab rounds the stock flow to the selected precision, then subtracts it from the total to obtain the balance flow.

- Enter 5 for 5%. Use percentages from 0 to 100. The stock concentration must exceed the balance concentration. Each target must fall between them, including the endpoints. For alternating targets, the low must be below the high.
- Choose 0–6 decimal places to match the controllers' resolution. Total flow must be positive and fit that precision. Both channels must stay within their individual limits. For alternating targets, the rounded stock flows must differ.
- Use the same concentration basis, flow units, and reference temperature and pressure for both gases. **FlowLab estimates concentration from these two setpoints alone.** It excludes other streams and does not measure the mixture. Rounding can shift the estimate away from the target.

## Set the timing

For alternating setpoints, enter a **Switch interval** and a **Total duration**. Choose seconds, minutes, or hours independently for each field. Under **Start at**, choose low or high. FlowLab calculates the schedule automatically.

For a 30-minute run with a 10-second interval, FlowLab schedules 180 segments, 90 complete cycles, and 179 switches. Setting the initial flow starts the first segment. There is no extra switch at the end.

In either input mode, the balance setpoint equals the two-channel total minus the modulated setpoint. Other channels stay independent.

### Example with a short final segment

For a 25-second run starting low with a 10-second interval, the last segment lasts 5 seconds.

| Elapsed time | State | A setpoint | C setpoint |
| --- | --- | ---: | ---: |
| 0–10 s | Low | 20 SCCM | 80 SCCM |
| 10–20 s | High | 42 SCCM | 58 SCCM |
| 20–25 s | Low | 20 SCCM | 80 SCCM |

At 25 seconds, A holds 20 SCCM and C holds 80 SCCM. If you set the total duration to 20 seconds instead, the last switch occurs at 10 seconds and the controllers hold 42 and 58 SCCM. If the duration is one interval or less, the starting setpoints hold throughout.

The preview shows up to 16 segments. **View schedule** shows the full schedule across multiple pages, with segment numbers starting at 1. During a run, the dashboard shows the remaining time, estimated finish time, current state, both setpoints, and time until the next switch.

### Reuse a preset

Open **Presets** in the **Modulation** panel, enter a name, and select **Save preset**. Select **Load** to fill the form for a future run. Loading leaves the experiment idle and turns off linked startup. Verify the device IDs, gas sources, and values before starting. Select linked startup again if needed.

Presets exclude COM ports, OPUS commands, linked startup, and hardware write permissions. FlowLab stores up to 100 presets each for **Simulation** and **Hardware** in separate files under `%LOCALAPPDATA%\FlowLab\records\plans`. It asks for confirmation before replacing or deleting a preset. The English and Chinese editions share the same local presets and recordings. A preset you replace or delete in one edition also changes in the other.

Version 1.2 reads older flow presets. The first save or deletion in each mode writes that mode's presets to `recipes-v2-simulation.json` or `recipes-v2-hardware.json`. FlowLab then reads the new file for that mode and leaves the old file intact. Concentration presets retain the original percentages, flow precision, and **Fixed %** selection.

## Edit FTIR commands

In **FTIR spectrometer**, open **Command editor**. Choose `MeasureRepeated` for a series of sample spectra, `MeasureSample` for one sample spectrum, or `MeasureReference` for a background spectrum. You can also query the version with `GET_VERSION` or `GET_VERSION_EXTENDED`, or enter a custom command directly. `REQUEST_MODE` sets command processing to wait for completion before returning a result.

| Acquisition fields | What to enter |
| --- | --- |
| `EXP`, `XPP` | OPUS experiment filename including `.xpm`, and the folder containing it. |
| `NAM`, `PTH` | Output filename and destination folder for spectra. |
| `REP` | Total number of spectra, including the first. |
| `DLR` | Delay in seconds after each acquisition finishes. Time between starts also includes acquisition time. |
| `NSS`, `NSR` | Scans per sample spectrum and per background spectrum, respectively. Leave optional fields blank to use OPUS settings. |

For example, three spectra at four seconds each with a two-second delay take an estimated 3 × 4 + 2 × 2 = 16 seconds. FlowLab saves the estimated seconds per spectrum with the local template and excludes this estimate from the OPUS command. Changing the experiment file, its folder or the scan count in the form clears the estimate. The response timeout defaults to 3,600 seconds and accepts whole seconds from 1 to 86,400. **A timeout ends FlowLab's wait. OPUS may still be acquiring spectra.** Check OPUS before resending.

- Save a command under a name, update it, or delete it. **TXT import** accepts one command per line (UTF-8 recommended, up to 1 MB). It recognizes complete `COMMAND_LINE Function(...)` lines and the version and mode commands above. It skips `curl` examples, notes, and duplicates. Enter other commands manually.
- Both editions share a **local library** of up to 200 commands in `%LOCALAPPDATA%\FlowLab\records\commands\opus-commands.json`. The library is separate from modulation presets. Personal commands stay on your PC and are excluded from the distributed app.
- Selecting, importing, editing, saving, and choosing **Apply to command bar** do not send commands. Review the command bar, then select **Send command** or enable linked startup and select **Start modulation**. Linked startup sends the command once. OPUS handles the full series. Hardware mode requires confirmation.

These controls follow older Bruker manuals for [OPUS parameters](https://shaker.umh.es/Investigacion/OPUS_script/BRUKER_OPUS4_programming.pdf#page=229), [repeated measurements](https://shaker.umh.es/Investigacion/OPUS_script/OPUS_5_BasePackage.pdf#page=104), and [OEM DLL commands](https://shaker.umh.es/Investigacion/OPUS_script/Manual_oem_dll.pdf#page=115). Before using hardware, verify the experiment file, paths, and scan settings in your local OPUS installation. Check that your version supports the command syntax and any fractional seconds in the delay.

## Use another language

Select **Translate** in the top bar and pick one of the languages your version of Microsoft Edge offers (51 in Edge 159). FlowLab remembers the choice. Select **Translate** > **Show English** to switch back.

FlowLab's window cannot use Edge's own translation pop-up, because Microsoft turns that feature off for embedded pages. FlowLab instead runs Edge in the background and uses the translation model built into it. This needs Edge 148 or later.

- **On your computer.** Interface text is translated locally and is not sent to an online service. The first use of a language downloads its model from Microsoft, which can take a few minutes and about 200 MB of disk space. It then works offline. Files are kept in `%LOCALAPPDATA%\FlowLab\translation`, which you can delete while FlowLab is closed.
- **Display only.** Commands, setpoints, presets and CSV files are the same in every language. The translation part has no access to the instruments.
- **Checked.** A translation is shown only if its numbers, units, channel letters, gases and OPUS terms match the English text in the same order. Otherwise that sentence stays in English.
- **Not perfect.** Machine translation can still choose a wrong word. Before a hardware action, the confirmation also shows the English original. Follow the English text if the two differ.

OPUS responses, file names and the exit prompt stay in English.

## Before connecting hardware

**Stopping modulation, locking writes, or closing FlowLab does not shut off the gas supply.** Each controller keeps its last accepted setpoint. FlowLab leaves the valve in place and does not cancel OPUS tasks. Commands already sent may still execute. Follow your laboratory's procedures for independent hardware protection and emergency shutdown.

Have a qualified operator verify each instrument's model, firmware, serial settings, calibration gas, operating limits, full scale, and plumbing. Test each instrument separately under approved conditions before trying linked operation.

| Equipment | Supported configuration |
| --- | --- |
| Alicat flow controllers | Native ASCII polling with unique A–Z addresses on a shared serial line. Default settings are 19,200 baud, 8N1, and no flow control. |
| Two-position valve | Separate port at 9,600 baud, 8N1, with no address prefix. FlowLab queries position with `CP` and selects A or B with `GOA` or `GOB`. Verify that the plumbing matches **A · Pretreatment** and **B · Reaction**. FlowLab leaves the actuator's response mode unchanged. |
| Bruker FTIR | OPUS must run on the same PC with `http://localhost/OpusCommand.htm` enabled. FlowLab sends an encoded command through Windows `curl.exe` and waits for a response until the configured timeout. Check the OPUS response to verify the outcome. Spectrum processing and phase-sensitive detection (PSD) take place outside FlowLab. |

**Alicat compatibility.** FlowLab checks the device's format table for absolute pressure (PSIA), temperature (°C), volumetric flow (CCM), mass flow and setpoint (SCCM), gas ID, and an optional totalizer. Custom columns, SLPM, unsupported status flags, or older firmware may prevent a connection or disable writes.

Hardware writes require a verified MC-series controller with firmware 9v00 or later, mass flow control, a supported calibration gas, and a verified range. FlowLab checks the setpoint immediately after a write. Ramping, limiting, analog input control, or delayed readback can interrupt a run. Changing gas calibration leaves the physical gas source unchanged.

### Connect and verify

1. Close other programs using the same COM ports. In **Devices**, choose the required ports and actual controller IDs. Leave unused equipment unselected. You can use the flow controllers, valve, or OPUS independently.
2. Connect in read-only mode. FlowLab queries serial devices and contacts OPUS only when sending a command. Compare the dashboard readings with the instrument displays.
3. Enter an upper limit for each channel within its approved range. Review the checks and enable writes for this session. Reconnecting clears the simulation settings and write permissions.
4. If you enable linked startup, FlowLab moves the valve to **B · Reaction** if needed and verifies its position. It then starts the timer, sets the initial flows, and sends the current OPUS command once. Polling continues while FlowLab waits for the response.

If communication fails, FlowLab stops automatic writes and revokes hardware write permission. A timeout can mean that a device acted but its reply never arrived. Check both controllers, the valve, OPUS, and the **Event log** before proceeding.

## Timing limits

Enter times in whole milliseconds or larger increments. Both the interval and duration must be at least 0.25 seconds in Simulation or 1 second on hardware. The maximum interval is 24 hours. A run can contain up to 100,000 segments.

Windows scheduling, serial polling, and instrument response introduce delays. FlowLab writes to the two controllers sequentially, applying decreases first. Actual total flow can briefly differ from the target. Readback verifies the setpoint while measured flow may still be settling.

FlowLab cannot guarantee hard real-time operation or exact alignment between switching and spectrum acquisition. Measure timing on your setup before choosing an interval. If a segment is missed, FlowLab stops automatic writes and skips the expired commands. If the final segment ends before FlowLab can send both updates, it aborts the run and reports a timing error.

## Recordings and CSV fields

Each connection opens a UTF-8 CSV under `%LOCALAPPDATA%\FlowLab\records`. File names include `simulation` or `hardware`. Recording continues until the session closes, so check disk space during long runs. The event log displays the latest 500 events.

| Fields | Meaning |
| --- | --- |
| `time_local`, `mode` | Local timestamp with UTC offset and session mode. All readings in one polling cycle share a timestamp taken at the end of that cycle. Use this timestamp only for the polling cycle. Individual readings and spectrum triggers have their own timing. |
| `session_s`, `program_s` | Seconds since connection and since the most recent modulation start. The modulation timer freezes when the run ends. |
| `segment`, `step`, `program_state` | The displayed segment starts at 1. The legacy `step` index starts at 0. Filter `program_state` for `running` to select records during modulation. |
| `duration_s`, `interval_s` | Planned total duration and switch interval in seconds. |
| `valve`, `id`, `gas` | Reported or simulated valve position, controller ID, and calibration gas. |
| Measurements | Column names include the flow, temperature, and pressure units. `totalizer` is in standard cubic centimeters and stays blank when unavailable. |
| `event`, `detail` | Event rows contain a source and message. Measurement rows contain one channel each. The CSV excludes demonstration history, raw OPUS commands, and spectra. |

Version 1.2 appends these columns to the CSV. Concentrations are percentages, so 5 means 5%. Fields stay blank when they do not apply.

| Fields | Meaning |
| --- | --- |
| `input_mode` | `flow` for direct flow entry or `percent` for target concentrations. |
| `stock_pct`, `background_pct` | Concentration of the same component in the stock and balance gases. |
| `low_pct`, `high_pct`, `flow_decimals` | Low and high target concentrations and decimal places used for flow setpoints. In **Fixed %**, both target columns contain the same value. |
| `target_pct`, `calculated_pct` | Current segment target and concentration estimated from the rounded setpoints. |

## Run from source and build

Use Python 3.13 on Windows. Open PowerShell in the source directory and run the following commands.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Run `.\build.ps1` to install dependencies, run offline tests, build `dist\FlowLab-EN.exe`, and check startup in a hidden window. Run `.\.venv\Scripts\python.exe smoke.py` to test the interface with simulated devices and mock ports. Output goes to `build\ui-check`. The icon is included. Regenerating it with `make_icon.py` requires Pillow.

| Files | Purpose |
| --- | --- |
| `app.py`, `ui/` | Windows desktop host, English controls, and plots |
| `controller.py` | Permissions, scheduling, asynchronous FTIR commands, events, and CSV recording |
| `model.py` | Timing validation, segment calculations, concentration conversion, and simulation |
| `recipes.py` | Local preset storage and validation |
| `opus_library.py` | Local command library and TXT import |
| `translator.py` | Background Edge process and local translation cache |
| `alicat.py` | Alicat frame parsing, range checks, and readback |
| `peripherals.py` | Valve and local OPUS communication |
| `tests/` | Mock serial devices and fault tests |

For the translation interface, see the [Microsoft Edge Translator API](https://learn.microsoft.com/microsoft-edge/web-platform/translator-api) and the [differences between Edge and WebView2](https://learn.microsoft.com/microsoft-edge/webview2/concepts/browser-features). For protocol details, see the [Alicat Serial Communications Primer](https://documents.alicat.com/Alicat-Serial-Primer.pdf), [Alicat Serial Communication Tutorial](https://www.alicat.com/support/serial-communication-tutorial/), and [VICI Modular Universal Actuator manual](https://www.vici.com/support/manuals/VICI_MU_Actuator_User_Manual_V2.pdf).
