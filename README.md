# Automatic FTIR data collection for heterogeneous catalysis (FlowLab)

**English** · [简体中文](README.zh-CN.md)

Type the gas concentration you want. FlowLab works out the flow for each mass flow controller, runs the timed switching, and starts your FTIR series. It is a standalone Windows app, so you do not need LabVIEW.

It was built for modulation excitation spectroscopy (MES) in heterogeneous catalysis, and also suits other experiments that mix two gases or step between two compositions.

![FlowLab dashboard with live flow, modulation settings, FTIR and valve controls, in Simulation mode](en-US/preview.png)

## Download

| Edition | Windows 10/11, 64-bit | User guide |
| --- | --- | --- |
| English | [**FlowLab-1.3-EN-Windows-x64.zip**](https://github.com/BoqiangTardis/FlowLab-Operando-FTIR/releases/download/v1.3.0/FlowLab-1.3-EN-Windows-x64.zip) | [Read the guide](en-US/README.md) |
| 简体中文 | [**FlowLab-1.2-ZH-Windows-x64.zip**](https://github.com/BoqiangTardis/FlowLab-Operando-FTIR/releases/download/v1.3.0/FlowLab-1.2-ZH-Windows-x64.zip) | [阅读说明](zh-CN/README.md) |

Extract the ZIP and double-click the `.exe`. **No instruments are needed to try it:** FlowLab starts in Simulation with three virtual flow controllers, a valve and an FTIR.

The app is not code-signed, so Windows SmartScreen may show a warning the first time. It also needs the Microsoft Edge WebView2 Runtime, which most Windows 10 and 11 PCs already have.

## What it does

- **Mix by percentage.** Enter the stock concentration, target and total flow. For 5% from a 20% stock at 100 SCCM, FlowLab sets 25 and 75 SCCM.
- **Hold or modulate.** Keep one concentration, or alternate between two at a set interval. The full schedule is shown before you start.
- **Build OPUS commands from a form.** Set the experiment file, sample name, save folder, number of spectra, delay and scans. Save commands as templates or import them from a text file.
- **Start together.** One click can switch the valve, start the flow program and send the FTIR command.
- **Use your own language.** The English edition can translate its interface into 51 languages with the model built into Microsoft Edge. Translation runs on your computer.
- **Record everything.** Flow, setpoint, pressure, temperature, valve position and events go to a CSV file.

| Mix by percentage | OPUS command editor | 51 languages |
| --- | --- | --- |
| ![Target concentration converted to two flow setpoints](en-US/mixture.png) | ![Form for building Bruker OPUS measurement commands](en-US/commands.png) | ![Language picker that translates the interface with Microsoft Edge](en-US/translate.png) |

## Supported equipment

| Equipment | Interface |
| --- | --- |
| Alicat MC-series mass flow controllers, firmware 9v00 or later | Serial, native ASCII polling |
| VICI-style two-position valve actuator | Serial, `CP` / `GOA` / `GOB` commands |
| Bruker FTIR with OPUS on the same PC | OPUS local HTTP command page |

You can use any of these on its own. See the [guide](en-US/README.md#before-connecting-hardware) for exact requirements.

## Read this before connecting real instruments

- **FlowLab has not been tested on real instruments yet.** Its offline tests all pass (111 for the English 1.3 edition, 101 for the Chinese 1.2 edition), but they use simulated devices. Check every instrument separately, with safe gases, before an experiment.
- **Stopping a run or closing FlowLab does not shut off the gas.** Controllers keep their last setpoint. Use independent hardware protection and your lab's own safety procedures.
- Machine translation can be wrong. Hardware confirmations also show the English original, which takes priority.
- FlowLab calculates concentration from the flow setpoints. It does not measure the mixture.

## Feedback

Tried it with your own setup? Please [open an issue](https://github.com/BoqiangTardis/FlowLab-Operando-FTIR/issues) with the instrument model, firmware version and what happened. Reports from real hardware are the most useful contribution right now.

## Source code

`en-US/` and `zh-CN/` each hold a complete copy of the source and tests for that language. FlowLab is written in Python 3.13 with a pywebview interface. Build steps are in the [guide](en-US/README.md#run-from-source-and-build).

FlowLab grew out of an earlier [LabVIEW program](https://github.com/BoqiangTardis/labview-experiment-control), which also has background on MES and references.

## License

FlowLab is released under the [MIT License](LICENSE). You may use, change and share it, as long as you keep the copyright notice.

This is an independent project. It is not affiliated with or endorsed by Alicat Scientific, Bruker or VICI. Bundled components keep their own licenses, listed in [THIRD-PARTY-NOTICES.txt](THIRD-PARTY-NOTICES.txt).
