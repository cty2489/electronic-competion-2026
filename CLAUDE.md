# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working in this repository.

> 项目：2026 全国大学生电子设计竞赛 H 题：车载平衡滚球运动控制系统
> 题目 PDF 位于根目录 `H题_车载平衡滚球运动控制系统(2).pdf`，题面/资源截图位于 `tmp/pdfs/`。
> 本目录不是 git 仓库；`C30D_GongXun_Port/` 和各独立子项目自行管理构建产物。
> 最后按源码核对：2026-07-31。

## 工作区结构

这是一个多子系统工作区。STM32 与 MaixCAM 通过双向 3.3 V UART 连接；当前 MaixCAM 主要发送测量帧，STM32 可返回 `STM32_OK\n`。

| 目录 | 角色 | 说明 |
| --- | --- | --- |
| `C30D_GongXun_Port/` | STM32F407VET6 主控固件 | 当前 `User/main.c` 进入 `BallBalanceTest_Run()`，负责步进滚球闭环；同一树中保留第一问双轮差速循迹基线。先读其 `CLAUDE.md`。 |
| `MaixCamPro_BallBalance/` | MaixCAM-Pro 经典视觉端 | OpenCV/轮廓检测、1-D alpha-beta 跟踪、像素到毫米标定，并通过 UART0 发送 10 字节 v2 遥测；同时提供可选的原始 HTTP JPEG 预览。 |
| `钢制2/` | MaixHub YOLO 检测器 | 包含 `model_298233.cvimodel`、模型配置和 MaixCAM 单文件程序，是与经典视觉端并行的神经网络检测路径；发送相同 v2 协议并将 640×360 相机坐标转换为历史 320×180 杆视图坐标。目录名含非 ASCII 字符，shell 中应加引号。 |
| `MaixCAM_Windows_AutoRecorder/` | Windows 桌面工具 | 接收 MaixCAM 的 HTTP `/stream`，用 FFmpeg/FFplay 预览和分段录制 MP4；源码、测试与 Windows 打包脚本独立维护。 |
| `我的电路板/` | 硬件资料 | STM32F407VET6 主板原理图和资源分配；引脚冲突以此为准。目录名含非 ASCII 字符，shell 中应加引号。 |

## 常用命令

### STM32 固件

在 `C30D_GongXun_Port/` 内执行：

```sh
make clean && make
make size
make list-probes
make flash                         # pyOCD，默认 under-reset
make flash PYOCD_CONNECT=attach   # 未接 NRST 时
make flash-stlink
```

首次使用 pyOCD 可执行：

```sh
python3 -m pip install pyocd
python3 -m pyocd pack install STM32F407VETx
```

主机侧 C 测试在 `C30D_GongXun_Port/tests/` 内执行。它们使用系统 `cc`、`-std=c99 -O2 -Wall -Wextra -Werror`，并覆盖协议解析和滚球控制器：

```sh
cd C30D_GongXun_Port/tests
make test
make /tmp/c30d_ball_vision_tests
/tmp/c30d_ball_vision_tests
make /tmp/c30d_ball_balance_control_tests
/tmp/c30d_ball_balance_control_tests
```

Keil 工程是 `C30D_GongXun_Port/Project.uvprojx`。GCC 与 Keil 的 startup 文件不能同时加入同一个构建目标。新增、删除或改名源文件时，要同步检查 `Makefile`、`Project.uvprojx` 和 `.vscode/c_cpp_properties.json`。

### MaixCAM 经典视觉端

在 `MaixCamPro_BallBalance/` 内执行：

```sh
python3 build_standalone.py
python3 -m unittest discover -s tests -v
python3 -m unittest discover -s tests -p 'test_protocol.py' -v
python3 -m unittest discover -s tests -p 'test_vision_real_frame.py' -v
```

`main.py` 是 `build_standalone.py` 生成的 MaixVision 单文件入口，勿手改；真实源码在 `app_main.py`、`config.py`、`vision.py`、`tracker.py`、`calibration.py` 和 `protocol.py`。改源码后必须重生 `main.py`，`tests.test_standalone` 会检查它是否过期。协议、标定、跟踪和 standalone 测试只需 Python 标准库；视觉、合成图、真实帧和 streaming 测试需要 NumPy/OpenCV。默认板载路径是 `config.py` 的 `backend="opencv"`；`maix_native` 仍是实验性兜底。

### Windows 图传录像器

该子项目的开发和打包必须在 Windows 10/11 x64 上完成；macOS 不能可靠交叉生成 Windows EXE。在 `MaixCAM_Windows_AutoRecorder/` 内：

```text
run_source_windows.bat       # 源码模式运行
build_windows.bat             # 测试、PyInstaller 打包并生成 release/ ZIP
```

脚本会使用 64 位 Python 3.10+、项目内 `.venv-build` 和 PyInstaller。单个测试可在 Windows 命令行运行：

```text
python -m unittest discover -s tests -v
python -m unittest discover -s tests -p 'test_controller.py' -v
```

当前录像器测试模块包括 `test_config`、`test_controller`、`test_discovery`、`test_gui`、`test_media` 和 `test_platform_utils`；用 `python -m unittest discover -s tests -p 'test_<name>.py' -v` 运行单个文件。

## 系统架构与不变量

```text
经典 MaixCAM：camera -> BGR ROI/钢球轮廓 -> alpha-beta tracker -> pixel/mm calibration
              -> UART0 10-byte v2 telemetry; optional raw HTTP JPEG stream
YOLO MaixCAM：640x360 tiled detector -> 320x180 rod-view u -> tracker/calibration -> same telemetry
STM32：UART5 DMA/IDLE -> BallVision validation/freshness -> BallBalanceControl -> StepMotor
```

STM32 负责实时控制、限幅和失效响应；MaixCAM 只测量，不做闭环。`C30D_GongXun_Port/User/main.c` 是当前固件 persona 的唯一入口事实来源：修改它或切换测试入口时，应同步确认构建清单与子目录文档。

两端唯一的跨系统数据契约是 `MaixCamPro_BallBalance/PROTOCOL.md` 定义的固定 10 字节 v2 帧。修改帧头、版本、字段编码、状态位或 CRC 时，必须同步修改：

- MaixCAM：`MaixCamPro_BallBalance/protocol.py`，以及使用相同协议的 `钢制2/main.py`；
- STM32：`C30D_GongXun_Port/Hardware/BallVision.c` / `BallVisionUart.c`；
- 文档：`MaixCamPro_BallBalance/PROTOCOL.md`；
- 相关桌面/主机测试。

### 安全联锁

- `MaixCamPro_BallBalance/config.py` 默认未完成物理标定；未完成最终机械、镜头和光照标定前，不要把校准标志置为有效。丢球必须发送 `-32768` 哨兵，不能用位置 0 代替。
- STM32 消费样本前必须检查 `VALID`、`CAL_OK`、哨兵值和新鲜度。控制环使用 STM32 本地单调时间；约 150 ms 无新帧即失效，滚球测试还会在更长的视觉失效时间后回零。
- 发送端本地的 tracker lock、confidence、raw pixel、seq 和时间戳不会进入 v2 帧；它们被折叠进 `VALID` 判定，STM32 用自己的 `rx_ms` 判断新鲜度。

硬件引脚、时钟、DMA、循迹参数、步进控制边界和烧录纪律以 `C30D_GongXun_Port/CLAUDE.md` 为准；协议字节级规则以 `MaixCamPro_BallBalance/PROTOCOL.md` 为准。未经实车/实机验证，不要把检测、标定、闭环、循迹或停车描述为已稳定；烧录前先做干净构建，且仅在用户要求硬件测试时烧录。
