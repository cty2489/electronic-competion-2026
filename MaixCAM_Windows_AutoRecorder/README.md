# MaixCAM Windows 自动图传录像

这是一个面向 **Windows 10/11 x64** 的便携式桌面程序，用于接收 MaixCAM-Pro 的 HTTP 图传并自动保存在本地。当前修复版为 **v1.0.3**。

当前默认适配参数：

- 图传地址：`http://<MaixCAM-IP>:8000/stream`
- 原始画面：约 `320×180 / 10 fps`
- 实时预览：FFplay 独立窗口（录像时读取本机中继）
- 本地录像：H.264 / MP4
- 自动分段：每 5 分钟一段
- 自动恢复：热点断开、设备重启或 IP 改变后重新扫描

## 1. 最快使用方法

> 建议先用“源码模式”实测图传，再生成 EXE。当前目录可以直接复制到 Windows。

### 第一步：复制目录

把整个 `MaixCAM_Windows_AutoRecorder` 文件夹复制到 Windows 的普通可写目录，例如：

```text
D:\MaixCAM_AutoRecorder_Source
```

不要放在 `C:\Program Files` 等需要管理员权限的目录，因为程序需要在自身目录写入配置、状态和日志。

### 第二步：安装 Python

安装 **64 位 Python 3.10 或更高版本**，推荐 Python 3.12 或 3.13。安装时勾选：

```text
Add python.exe to PATH
```

Python 仅用于源码测试和构建。生成便携版以后，运行 EXE 的电脑不再需要 Python。

### 第三步：连接手机热点

1. 手机开启热点；
2. MaixCAM-Pro 连接该热点；
3. Windows 电脑也连接同一个热点；
4. 确认 MaixCAM 上的图传程序已经运行；
5. 如果已知设备 IP，可先在浏览器访问：

```text
http://设备IP:8000/stream
```

看到画面后请关闭浏览器页面，避免长期占用一个图传客户端连接。

### 第四步：先直接测试

双击：

```text
run_source_windows.bat
```

第一次运行会下载 Windows x64 版 FFmpeg/FFplay，然后启动程序。程序会自动扫描设备，不需要给手机热点设置固定 IP。

### 第五步：生成 Windows 便携版

源码模式确认正常后，双击：

```text
build_windows.bat
```

脚本会自动完成：

1. 检查 Windows、64 位 Python；
2. 下载并验证 FFmpeg、FFplay 和 `libx264`；
3. 创建项目内独立构建环境；
4. 安装 PyInstaller；
5. 执行全部单元测试；
6. 生成便携目录和 ZIP。

构建结果：

```text
release\MaixCAM_AutoRecorder_Windows_x64\
release\MaixCAM_AutoRecorder_Windows_x64.zip
```

启动文件：

```text
release\MaixCAM_AutoRecorder_Windows_x64\MaixCAM_AutoRecorder.exe
```

以后可只复制整个便携目录或 ZIP 到其他 Windows 10/11 x64 电脑，目标电脑无需安装 Python。

## 2. 程序如何工作

运行流程如下：

```text
检查 FFmpeg
→ 查找有效网络接口
→ 优先验证手动 IP 和上次成功 IP
→ 扫描当前热点网段的 TCP 8000
→ 验证 /stream 确实返回 JPEG 图传
→ FFmpeg 建立唯一一条 MaixCAM 长连接
→ 一路输出 H.264 / MP4 分段录像
→ 另一路输出 H.264 / MPEG-TS 到本机 UDP 127.0.0.1:23888
→ FFplay 读取本机中继并显示实时画面
→ 持续监控录像进程和磁盘空间
→ 断线后结束当前会话并重新发现设备
```

手机热点关闭再开启后，Windows 和 MaixCAM 的 IP 地址都可能变化，这是正常现象。本程序每次重连都会重新读取网卡并扫描，因此通常不需要固定 IP。

## 3. 录像保存位置

配置留空时，Windows 默认顺序为：

1. 如果存在 D 盘：`D:\MaixCAM_Record`
2. 否则：`%USERPROFILE%\Videos\MaixCAM_Record`

目录结构示例：

```text
D:\MaixCAM_Record\
└── 2026-07-31\
    └── Session_143512\
        ├── session.json
        ├── MaixCAM_000.mp4
        ├── MaixCAM_001.mp4
        └── MaixCAM_002.mp4
```

每次重新连接或暂停后恢复录像，都会创建新的 `Session` 目录，不覆盖旧录像。断线前最后一段可能不足 5 分钟，这是正常情况。

## 4. 界面按钮

- **暂停录像**：安全结束当前 MP4；若预览已打开，会自动切换为 MaixCAM 直连；
- **恢复录像**：先结束预览直连，再创建新 Session，并自动切回本机录像中继；
- **打开/重新打开预览**：用户关闭 FFplay 窗口后可再次打开；
- **打开录像目录**：打开当前配置对应的保存位置；
- **设置**：修改保存目录、分段时长、录像 fps、最低剩余空间、备用 IP、自动预览；
- **退出**：安全结束 FFmpeg 当前文件并关闭预览。

**关闭 FFplay 预览窗口不会停止录像。关闭主程序才会停止自动录像。**

## 5. 配置文件

`config.json` 与 EXE 放在同一目录。正常使用建议通过界面的“设置”修改。

主要字段：

| 字段 | 默认值 | 含义 |
|---|---:|---|
| `stream_port` | 8000 | MaixCAM 图传端口 |
| `stream_path` | `/stream` | 图传路径 |
| `manual_ip` | 空 | 自动扫描失败时的备用设备 IP |
| `recording_dir` | 空 | 空表示使用 Windows 默认录像目录 |
| `segment_minutes` | 5 | 每个 MP4 的分钟数 |
| `output_fps` | 10 | 输出录像帧率 |
| `auto_open_preview` | true | 每次连接后自动打开预览 |
| `ffmpeg_io_timeout_seconds` | 5 | 图传无数据时的 I/O 超时 |
| `min_free_gb` | 2 | 低于该剩余空间时暂停录像 |

正在录像时修改分段时长或帧率，不会改动已经启动的 FFmpeg 进程；下一次新 Session 应用新参数。

## 6. 日志和诊断

源码目录或便携目录中的日志：

```text
logs\app.log
logs\ffmpeg_*.log
logs\ffplay_*.log
```

源码目录中还可以双击：

```text
diagnose_windows.bat
test_preview_windows.bat
```

`diagnose_windows.bat` 会显示：

- FFmpeg/FFplay 是否找到；
- Windows 网卡、IPv4、网关和优先级；
- 一次 MaixCAM 自动发现结果。

`test_preview_windows.bat` 提供两个前台诊断：

1. 主程序保持录像、关闭其 FFplay 窗口后，测试本机 UDP/MPEG-TS 中继；
2. 主程序暂停录像并关闭其 FFplay 窗口后，输入 MaixCAM 实际 IP，测试板端 `/stream` 直连。

脚本不会隐藏 FFplay 错误输出，便于区分本机中继问题和板端直连问题。

发生故障时，优先保留 `logs` 整个目录，不要只截图界面。

## 7. 常见问题

### 一直显示“未发现 MaixCAM”

依次检查：

1. Windows 和 MaixCAM 是否真的连接同一个手机热点；
2. MaixCAM 图传程序是否正在运行；
3. 浏览器能否访问 `http://设备IP:8000/stream`；
4. 手机是否开启了“客户端隔离/AP 隔离”；如果有，请关闭；
5. 暂时断开 VPN、Tailscale、ZeroTier、VMware、Hyper-V 等虚拟网络；
6. 如果 Windows 防火墙询问权限，允许该程序访问“专用网络”；
7. 在设置里填写一次已知的设备 IP 作为备用地址。

### 点击“打开/重新打开预览”但没有画面窗口

请先确认主窗口标题显示 **v1.0.3**。不要把新文件直接覆盖到旧目录里混用，建议把旧目录移走后完整解压新版。

v1.0.3 已把录像和预览改成“单板端连接 + 本机中继”：

```text
MaixCAM /stream
       ↓ 唯一一条板端连接
FFmpeg
  ├─ H.264 / MP4 分段录像
  └─ H.264 / MPEG-TS → UDP 127.0.0.1:23888 → FFplay 实时窗口
```

这样即使 MaixCAM 图传服务只允许一个长连接，录像和实时预览也可以同时工作。录像暂停时，预览会自动切换为 MaixCAM 直连；恢复录像前，程序会先关闭这条直连，再切回本机中继。

先执行：

1. 关闭所有浏览器 `/stream` 页面和旧 FFplay 窗口；
2. 确认主窗口是 `v1.0.3`；
3. 等待界面显示“正在实时预览并分段录像”；
4. 若仍无画面，双击 `test_preview_windows.bat`。

诊断脚本中：

- 选择 `1`：主程序保持录像，只关闭其 FFplay 窗口；该项直接测试本机中继；
- 选择 `2`：先在主程序暂停录像并关闭其 FFplay 窗口，再输入 MaixCAM 实际 IP；该项测试板端直连。

如果选项 `1` 仍无画面，请保存：

```text
logs\app.log
logs\ffmpeg_*.log
logs\ffplay_*.log
```

重点查看最新 FFmpeg 日志是否出现第二路 `libx264`、`mpegts` 或 `udp://127.0.0.1:23888` 输出错误。

### 浏览器有画面、录像也正常，但实时预览仍为空

这正是 v1.0.3 针对的场景：浏览器证明板端 `/stream` 正常，录像证明 FFmpeg 能接收；预览应从 FFmpeg 的本机中继读取，而不再额外占用 MaixCAM 客户端。请确认没有运行旧版 `v1.0.2`，并按上一节先测试诊断菜单选项 `1`。

浏览器本身仍会占用一条板端连接，因此完成验证后应关闭页面。

### 热点重启后程序一直恢复不了

先再次用浏览器验证 `/stream`：

- 如果浏览器能打开，程序应继续自动扫描；可查看 `logs\app.log` 和 FFmpeg 日志；
- 如果浏览器也打不开，问题在 MaixCAM 板端图传服务，而不是 Windows IP 扫描。请先重启 MaixCAM 上的应用或设备。

当前 MaixCAM streamer 在连续写入错误后存在停止服务的可能。Windows 程序能够重新连接仍在运行的服务，但无法从电脑端重新启动板内已经退出的 streamer。真实热点断线测试后，如能稳定复现，应再给 MaixCAM 板端程序增加 streamer 自动重启机制。

### 出现 Windows SmartScreen 提示

本项目在本机通过 PyInstaller 生成，没有商业代码签名证书，因此 Windows 可能显示“未知发布者”。确认文件是你自己从本项目构建后，可选择“更多信息”再运行。不要运行来源不明的同名 EXE。

### 磁盘空间不足

程序默认在剩余空间低于 2 GB 时安全停止录像，但保留图传预览和自动检测。释放空间后，程序会定期重试并创建新 Session。

### 强制断电后的最后一个 MP4 无法播放

正常点击“退出”会让 FFmpeg写完 MP4 尾部信息。电脑突然断电、强制结束进程或直接拔掉正在写入的磁盘时，最后一个正在写入的 MP4 仍可能损坏；之前已经结束的分段通常不受影响。

## 8. 已完成的本机验证与边界

截至 **2026-07-31**，当前源码已在 macOS ARM64 上完成：

- Python 语法编译；
- 30 项配置、发现、单实例、控制状态、预览来源切换、设置保存、磁盘保护和媒体命令单元测试；
- 本机 FFmpeg/FFplay 可用性检查；
- Tkinter 主窗口创建、刷新和销毁冒烟验证；
- 使用本地模拟 MJPEG 图传连续录制约 9 秒，实际生成 3 个完整的 3 秒 MP4，并在安全退出时写入 1 个约 0.6 秒尾段；通过 FFprobe 确认均为 `H.264 / 320×180 / 10 fps`。

但 PyInstaller 不是 Windows 交叉编译器，macOS 不能直接、可靠地产出 Windows EXE。因此以下项目必须在目标 Windows 10/11 x64 电脑上完成：

- 执行 `build_windows.bat`；
- 启动生成的 EXE；
- 连接真实 MaixCAM 和手机热点；
- 完成热点断开、IP 改变、设备重启和长时间录像测试。

请按 `WINDOWS_TEST_CHECKLIST.md` 验收。

## 9. 第三方组件

- FFmpeg / FFplay：BtbN Windows x64 GPL build；
- H.264 编码器：`libx264`；
- Windows 打包：PyInstaller。

许可证与来源说明见 `THIRD_PARTY_NOTICES.txt`。
