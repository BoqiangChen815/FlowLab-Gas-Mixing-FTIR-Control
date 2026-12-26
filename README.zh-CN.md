# FlowLab · 一键联动气体调制与原位红外采谱

[English](README.md) · **简体中文**

填写想要的气体浓度，FlowLab 会算出每台质量流量控制器的流量，按时间自动切换，并启动红外连续采谱。它是独立的 Windows 软件，不需要安装 LabVIEW。

软件为多相催化中的调制激发光谱（MES）实验开发，也适合其他需要两路配气或在两种组成之间切换的实验。

![FlowLab 模拟模式控制台，包含实时流量、浓度调制、FTIR 和切换阀](zh-CN/preview.png)

## 下载

| 版本 | Windows 10/11，64 位 | 使用说明 |
| --- | --- | --- |
| 简体中文 | [**FlowLab-1.2-ZH-Windows-x64.zip**](https://github.com/BoqiangTardis/FlowLab-Operando-FTIR/releases/download/v1.3.0/FlowLab-1.2-ZH-Windows-x64.zip) | [阅读说明](zh-CN/README.md) |
| English | [**FlowLab-1.3-EN-Windows-x64.zip**](https://github.com/BoqiangTardis/FlowLab-Operando-FTIR/releases/download/v1.3.0/FlowLab-1.3-EN-Windows-x64.zip) | [Read the guide](en-US/README.md) |

解压后双击 `.exe` 即可运行。**没有仪器也能试用：** 软件启动后默认进入模拟模式，带有三路虚拟流量控制器、切换阀和 FTIR。

软件没有代码签名，首次运行时 Windows SmartScreen 可能弹出提示。运行还需要 Microsoft Edge WebView2 运行时，多数 Windows 10 和 11 电脑已自带。

## 主要功能

- **按百分比配气。** 填写原料气浓度、目标浓度和总流量。例如用 20% 的原料气配 5%，总流量 100 SCCM，软件会设为 25 和 75 SCCM。
- **恒定或调制。** 可以保持一个浓度，也可以按设定间隔在两个浓度之间切换。启动前能查看完整时间表。
- **用表单生成 OPUS 命令。** 填写实验文件、光谱文件名、保存目录、采集张数、间隔和扫描次数即可。命令可存为模板，也可从文本文件导入。
- **一键联动。** 可以同时切换阀门、启动流量程序并发送 FTIR 命令。
- **多语言界面。** 英文版可用 Microsoft Edge 内置的模型把界面翻译成 51 种语言，翻译在本机完成。中文版界面本身就是中文，没有这项功能。
- **自动记录。** 流量、设定值、压力、温度、阀位和事件都写入 CSV 文件。

| 按百分比配气 | OPUS 命令编辑器 |
| --- | --- |
| ![目标浓度自动换算为两路流量](zh-CN/mixture.png) | ![用表单生成 Bruker OPUS 采集命令](zh-CN/commands.png) |

## 支持的设备

| 设备 | 接口 |
| --- | --- |
| Alicat MC 系列质量流量控制器，固件 9v00 或更高 | 串口，原生 ASCII 轮询 |
| VICI 类双位阀执行器 | 串口，`CP` / `GOA` / `GOB` 命令 |
| Bruker FTIR，OPUS 装在同一台电脑上 | OPUS 本机 HTTP 命令页面 |

每种设备都可以单独使用。具体要求见[使用说明](zh-CN/README.md#连接真实设备之前)。

## 连接真实仪器前请先阅读

- **软件还没有在真实仪器上测试过。** 离线测试全部通过（英文版 1.3 共 111 项，中文版 1.2 共 101 项），但用的都是模拟设备。正式实验前，请用安全气体逐台验证。
- **停止调制或关闭软件不会关闭气源。** 控制器会保持最后一次的设定。请使用独立的硬件保护，并遵守实验室安全规程。
- 机器翻译可能出错。真机操作的确认框会同时显示英文原文，请以英文为准。
- 浓度由流量设定值推算，软件不会实测混合气浓度。

## 反馈

如果你在自己的装置上试用过，欢迎[提交 issue](https://github.com/BoqiangTardis/FlowLab-Operando-FTIR/issues)，写明仪器型号、固件版本和实际情况。目前最需要的就是真实仪器上的反馈。

## 源代码

`zh-CN/` 和 `en-US/` 各包含对应语言的完整源码和测试。软件使用 Python 3.13 编写，界面基于 pywebview。构建步骤见[使用说明](zh-CN/README.md#构建与测试)。

FlowLab 由更早的 [LabVIEW 程序](https://github.com/BoqiangTardis/labview-experiment-control)发展而来，那里还有 MES 的背景介绍和参考文献。

## 许可证

FlowLab 采用 [MIT 许可证](LICENSE)。你可以自由使用、修改和分享，只需保留版权声明。

本项目为独立开发，与 Alicat Scientific、Bruker 和 VICI 没有隶属或授权关系。随软件打包的第三方组件沿用各自的许可证，见 [THIRD-PARTY-NOTICES.txt](THIRD-PARTY-NOTICES.txt)。
