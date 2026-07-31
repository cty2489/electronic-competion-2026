# C30D 当前工程说明

完整硬件映射、控制算法和修改约束见 `CLAUDE.md`。接手工程时应先读该文件。

## 当前固件

目标芯片：STM32F407VETx。

当前 `User/main.c` 运行并已烧录 MaixCAM 双向 UART 测试：

- 上电不初始化 UART5、不发送数据，等待 PE0；
- 按下并松开 PE0 后才开始接收；
- 连续 3 帧 CRC、版本和语义正确时只回发一次 `STM32_OK\n`，不要求锁球；
- STM32 成功页显示 `TEST SUCCESS / RX DATA OK / ACK SENT`；
- 不初始化直流电机或步进电机。

接线为 `Maix A16/TX -> STM32 PD2/RX`、`STM32 PC12/TX -> Maix A17/RX`
并共地。

实车已确认驱动器地址为 ID 1，`+400/-400` 往返正常。正确接线为
`STM32 PD5/USART2_TX -> 驱动器 RX` 并共地；首次无动作是 TX/RX 接反造成的。

已经验证并保留的 H 题第一问双轮差速循迹基线为：

- 左驱动轮为逻辑 B，右驱动轮为逻辑 C；
- 七路灰度用于循迹；
- 每 2 ms 检查最近 3 帧多数滤波后的终点侧三路；`PC0+PC1` 或 `PC1+PC2` 任意一组相邻两路同时为黑时立即主动刹车；
- 编码器在正常行驶中只用于约 500 Hz 的左右轮速度 PI；
- 不使用陀螺仪；
- 不累计里程，不按里程或角度停车；
- OLED 运行和停车结果只显示 `TIME:xx.xx s`，待机时可显示启动提示。

`Hardware/BoardIMU.c/.h` 仍保留在目录中，但未加入当前 `Makefile` 或 `Project.uvprojx`，不会进入固件。

## macOS 编译

在本目录执行：

```sh
make clean && make
make size
```

输出位于 `build/`：

- `C30D_GongXun_Port.elf`
- `C30D_GongXun_Port.hex`
- `C30D_GongXun_Port.bin`
- `C30D_GongXun_Port.map`

当前视觉测试构建尺寸：

```text
text = 7392 B
data = 12 B
bss  = 3124 B
bin  = 7404 B
```

## CMSIS-DAP 烧录

首次使用时安装 pyOCD 和芯片包：

```sh
python3 -m pip install pyocd
python3 -m pyocd pack install STM32F407VETx
```

查看探针并烧录：

```sh
make list-probes
make flash
```

默认参数为 `stm32f407vetx`、100 kHz、`under-reset`。未连接 NRST 时可临时使用：

```sh
make flash PYOCD_CONNECT=attach
```

ST-LINK：

```sh
make flash-stlink
```

## Keil 与工程同步

- GCC/macOS：`Makefile`
- Keil：`Project.uvprojx`
- 链接脚本：`STM32F407VE_FLASH.ld`
- GCC 启动文件：`Start/startup_stm32f40_41xxx_gcc.S`
- Keil 启动文件：`Start/startup_stm32f40_41xxx.s`
- newlib 接口：`System/syscalls.c`

新增、删除或改名任何源文件时，必须同时更新 `Makefile` 和 `Project.uvprojx`。GCC 与 Keil 的两份启动文件不能加入同一个目标。

## 时钟和调试注意

系统时钟已配置为 HSE `8/8×336/2=168 MHz`；HSE 起振失败时，HSI 回退也使用 `16/16×336/2=168 MHz`。程序启动后调用 `SystemCoreClockUpdate()` 同步软件时基。旧版 PLL_N=168 导致实际 84 MHz、OLED 时间慢一倍的问题已于 2026-07-30 修复。

HSI 的精度不适合需要精确 48 MHz 的 USB 功能；当前固件未使用片上 USB，不受影响。若再次出现整体时间或速度成倍异常，先检查烧录固件和时钟配置，不要先调 PI。

编码器占用 `PA15/PB3/PB4`，与完整 JTAG 冲突。烧录和调试应使用 SWD，不启用完整 JTAG，也不启用占用 PB3 的 SWO/Trace。

## 保留但未启用的接口

滚球视觉接口保留在：

- `Hardware/BallVision.c/.h`
- `Hardware/BallVisionUart.c/.h`

当前第一问固件没有编译这些文件。后续接入方式见 `BALL_VISION_INTEGRATION.md`。

视觉硬件和接线与工创赛物流搬运 `C30D_GongXun_Port/Hardware/Camera.c` 相同：
`PC12/UART5_TX`、`PD2/UART5_RX`、115200 baud；接收沿用
`DMA1_Stream0/Channel 4 + UART5 IDLE`。当前 MaixCAM-Pro 滚球程序只发送
10 字节 v2 二进制遥测，因此 STM32 暂时只开 RX；不能沿用工创赛的二维码/物料
ASCII 解析。若以后需要下发命令，仍启用原 `PC12/UART5_TX`，不另换串口。

当前 `Hardware/StepMotor.c/.h` 依据工创赛物流搬运同名驱动的协议和硬件映射
精简而来。它使用 `PD5/USART2_TX`、`DMA1_Stream6` 控制张大头串口闭环步进，
不是普通 `STEP/DIR`；只按需发送使能、相对位置和停止帧，不配置 TIM6，也不会
一次使能所有 ID。详细约束见 `CLAUDE.md` 9.1。

当前临时视觉联调固件上电不初始化 UART5，也不发送任何数据。按下并松开 PE0
后才接收 MaixCAM 数据；连续 3 帧 CRC、版本和语义正确时仅回发一次
`STM32_OK\n`，不要求滚球锁定，也不周期重复发送。
