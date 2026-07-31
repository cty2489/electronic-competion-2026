# C30D H 题项目上下文

> 最后核对：2026-07-31  
> 适用工程：`C30D_GongXun_Port`

Claude Code 接手本工程时先读本文件。若说明与源码不一致，以当前源码为准，并在修改源码后同步更新本文。

## 0. 当前 MaixCAM 滚球闭环入口

`User/main.c` 当前调用 `BallBalanceTest_Run()`，运行 MaixCAM 视觉滚球与步进
电机闭环：

1. 上电使能 ID 1，先相对移动 `+119` 步完成机械调平，再把该位置设为驱动器零点；
2. OLED 持续显示 `PID ABS V1 READY`，按下并松开 PE0 后启动 UART5；
3. 收到连续 3 帧 CRC、版本、语义及 `CAL_OK` 均有效的视觉帧后进入闭环；
4. 控制器使用保守的视觉 PID：位置比例、视觉速度阻尼、近中心限幅积分和抗饱和；
5. 运行目标采用相对上述零点的绝对位置命令，最大倾斜 `±22` 步、每次最多变化
   `3` 步、命令最小分辨率 `1` 步；
6. 视觉超过 350 ms 不可用时清除积分，并用绝对位置命令回到零位。

双向接线为 `Maix A16/TX -> STM32 PD2/RX`、`STM32 PC12/TX -> Maix A17/RX`
并共地，115200、8N1。步进驱动器为 ID 1，STM32 `PD5/USART2_TX` 接驱动器
`RX`。

## 1. 已保留的第一问循迹基线

这是 STM32F407VET6 上已验证的 H 题第一问循迹基线。机械和控制方案为：

- 普通双轮差速底盘，不是麦克纳姆轮；
- 左驱动轮为应用逻辑 B，右驱动轮为应用逻辑 C；
- 七路灰度负责循迹，并用终点侧的两路灰度触发停车；
- 左右编码器在正常运行中只用于约 500 Hz 的独立轮速 PI；
- 终点触发后对左右驱动轮主动刹车；
- 运行和停车结果页只显示 `TIME:xx.xx s`。

当前固件明确没有：

- 陀螺仪参与控制或停车；
- 编码器里程累计；
- 里程或转角停车门槛；
- `DIST`、`YAW` 或姿态显示；
- 上电后按时间屏蔽终点；
- 终点多次连续确认状态机。

唯一的终点抗抖是每路灰度最近 3 帧的多数表决。

## 2. 程序入口和状态流程

步进测试结束并恢复循迹入口后，`User/main.c` 应只调用：

```c
DCMotorLineTrack_Run();
```

正式循迹代码仍位于历史命名的 `User/DCMotorTest.c/.h`。它已不包含旧四电机测试入口。

初始化顺序：

1. PE0 启动/人工急停按键；
2. 七路灰度 GPIO；
3. OLED；
4. 直流电机 PWM；
5. 四路板载编码器定时器。

随后循环执行：

```text
待机提示 -> 按键启动 -> 循迹 -> 终点/丢线/人工停止 -> 再次待机
```

待机页可以显示任务、七路原始电平和启动提示。待机文字不是控制协议，允许后续调整，但不得把旧的陀螺仪、里程或姿态状态恢复到运行页。

启动时：

- PD3 电机使能必须为高；
- PE0 按下为低，经过 25 ms 消抖，松开后等待 100 ms；
- 程序取 5 个灰度样本，每个样本间隔 2 ms，用于判断黑线有效电平；
- 随后清零 DWT 周期计数器并开始计时。

## 3. 控制周期

当前 HSE 和 HSI 两条时钟路径都配置为 168 MHz：

- 电机速度内环：2 ms，约 500 Hz；
- 七路灰度原始采样：每 2 ms 一帧；
- 灰度转向外环：每 5 次内环执行一次，即 10 ms、约 100 Hz；
- OLED 时间：每 1000 ms 更新一次。

调度使用 Cortex-M4 DWT `CYCCNT`。不要在 2 ms 或 10 ms 控制路径加入 OLED 全屏刷新、长延时、串口等待或动态内存。

当前循迹稳定性调参为：

```text
直线速度 520 mm/s，弯道速度 340 mm/s，单轮上限 620 mm/s
Kp 110，Kd 80，最大修正量 260 mm/s
误差滤波 alpha 0.45，D 项滤波 alpha 0.25
中心死区 0.22，差速目标每 10 ms 最多变化 40 mm/s
```

其中较快的误差响应和差速回正用于减少越过中心后仍保留旧转向量造成的左右往复；中心死区只减弱线附近的小修正，不降低最大过弯能力。未经新一轮实车反馈，不要同时改动这些参数和轮速 PI。

## 4. 灰度循迹与终点停车

### 4.1 引脚顺序

从车头看，数组严格按右到左排列：

```text
PC11, PA7, PC5, PC3, PC2, PC1, PC0
```

| 索引 | 车头位置 | 引脚 | 权重 |
| ---: | --- | --- | ---: |
| 0 | 最右 | PC11 | +3000 |
| 1 | 右二 | PA7 | +2000 |
| 2 | 右三 | PC5 | +1000 |
| 3 | 中间 | PC3 | 0 |
| 4 | 左三 | PC2 | -1000 |
| 5 | 左二 | PC1 | -2000 |
| 6 | 最左 | PC0 | -3000 |

正误差表示黑线位于车体右侧。待机字符串 `R:xxxxxxx:L` 与表中顺序一致。

### 4.2 三帧多数滤波

程序保存最近 3 帧原始灰度。每一路的稳定电平为：

```text
(frame0 & frame1) | (frame0 & frame2) | (frame1 & frame2)
```

因此某一路在最近 3 帧中至少有 2 帧为黑，才会在本次 2 ms 采样中被认为是黑。转向误差仍只在 10 ms 外环中更新。

若噪声产生多个分离的黑色组，循迹误差选择最接近上次有效误差的连续组，不跨多个区域求平均。5 路及以上为黑时进入宽线策略并降低基础速度，但终点判断优先于宽线循迹处理。

### 4.3 唯一的终点条件

终点掩码为：

```c
LINE_TRACK_FINISH_PC0_PC1_MASK = (1U << 5) | (1U << 6)
LINE_TRACK_FINISH_PC1_PC2_MASK = (1U << 4) | (1U << 5)
```

按最新实车方向纠正，三帧多数滤波后的以下任意一种组合成立即停车：

- `PC0`（索引 6）与 `PC1`（索引 5）同时为黑；
- `PC1`（索引 5）与 `PC2`（索引 4）同时为黑。

每次 2 ms 灰度采样后都会检查这三路；一旦任意一组相邻两路同时有效，程序立即退出行驶循环并主动刹车。没有里程门槛、角度门槛、最短运行时间或额外连续确认。若出现提前停车，应先检查赛道是否让这三路中的相邻两路同时压黑、传感器高度和电平稳定性，不能去调整不存在的里程或陀螺仪参数。

### 4.4 丢线与人工停止

- 丢线前 3 个外环周期保持最后转向；
- 之后根据最后误差用外轮 170、内轮 40 的目标速度找线；
- 连续丢线达到 30 个外环周期时主动刹车；
- 若最后有效误差为 0，搜索阶段会直接滑行停；
- PE0 在运行中按下，或 PD3 使能变低时，立即清目标、清 PI、关闭 PWM并滑行，不走终点主动刹车流程。

## 5. 双轮电机与编码器

### 5.1 逻辑轮映射

当前实车映射必须保留：

```text
logical A -> physical C, forward sign +1
logical B -> physical B, forward sign +1
logical C -> physical A, forward sign -1
logical D -> physical D, forward sign -1
```

当前实际驱动：

| 车体位置 | 应用逻辑轮 | 物理驱动 | PWM | 物理编码器 |
| --- | --- | --- | --- | --- |
| 左驱动轮 | B | B | PE5/PE6，TIM9 | PB4/PB5，TIM3 |
| 右驱动轮 | C | A | PB8/PB9，TIM10/TIM11 | PA15/PB3，TIM2 |

逻辑 A、D 的目标和 PWM保持为 0。不要把逻辑右轮 C 直接发送到物理通道 C，也不要因左右编码器原始符号不同而删除当前方向修正。

### 5.2 编码器用途

行驶过程中不累计左右总脉冲，不计算位置或一圈距离。每次约 2 ms 读取并清零编码器增量，仅用于左右轮速度 PI。

速度换算参数：

```text
1500 counts/rev
轮周长 0.2042035 m
```

这两个值用于瞬时轮速估算，不代表固件正在做里程计。

每个驱动轮的速度 PI 参数：

| 参数 | 当前值 |
| --- | ---: |
| 名义周期 | 2 ms |
| 速度低通时间常数 | 30 ms |
| Kp | 3000 |
| Ki | 80 |
| 前馈静态 PWM | 1200 |
| 前馈斜率 | 8000 PWM/(m/s) |
| 积分限幅 | ±1800 |
| 输出限幅 | 0..7000 |

主动刹车阶段会读取短时编码器增量来判断轮子是否已经稳定停下，但不累计里程，也不参与终点触发：

- 最短刹车 40 ms；
- 最长刹车 150 ms；
- 左右增量均不超过 1 count，连续 5 次才提前结束；
- 结束后恢复滑行。

## 6. OLED 与计时

开始运行时先清屏，只在第 1 行显示：

```text
TIME:00.00s
```

运行中每秒更新一次。终点或丢线主动刹车后仍只显示最终：

```text
TIME:xx.xx s
```

最终时间包含主动刹车耗时。程序等待 PE0 后才回到待机。OLED 不显示距离、角度、陀螺仪状态或故障文字。

人工按键急停或关闭使能开关属于立即滑行停，随后返回待机，不保留结果页。

## 7. 系统时钟

2026-07-30 已修复“实际 32 秒、OLED 显示 16 秒”的时钟错误。旧配置把 PLL_N 写成 168、PLL_Q 写成 4，8 MHz HSE 和 16 MHz HSI 回退路径实际都只生成 84 MHz，而软件仍按 168 MHz 计算。

当前配置为：

```text
HSE：8 MHz / 8 × 336 / 2 = 168 MHz，PLL48 = 48 MHz
HSI：16 MHz / 16 × 336 / 2 = 168 MHz，PLL48 标称 48 MHz
```

`DCMotorLineTrack_Run()` 初始化的第一步调用 `SystemCoreClockUpdate()`，从 RCC 寄存器同步 `SystemCoreClock`。因此 2 ms 调度、500 Hz 轮速 PI、DWT 时间显示和 `Delay_us()` 现在使用一致的 168 MHz 时基。

HSI 精度不适合需要精确 48 MHz 的 USB 功能；当前固件未使用片上 USB，不受影响。若比赛中再次出现所有时间和速度同时成倍异常，应先检查烧录固件和时钟配置，不要先调 PI 或循迹参数。

Keil 工程 XML 中的 `CLOCK(12000000)` 是旧元数据，不是当前板载 HSE 真值，不得据此把晶振改成 12 MHz。

## 8. 调试接口警告

编码器使用的 `PA15`、`PB3`、`PB4` 与完整 JTAG 的 `JTDI`、`JTDO/SWO`、`NJTRST` 冲突。

调试和烧录必须使用普通 SWD：

- SWDIO：PA13；
- SWCLK：PA14；
- 不启用完整 JTAG；
- 不启用占用 PB3 的 SWO/Trace。

否则左右轮编码器可能缺相、无计数或速度 PI异常。

## 9. 当前构建边界

GCC 当前编译：

- CMSIS/system 与 F407 GCC startup；
- StdPeriph `GPIO`、`RCC`、`TIM`、`DMA`、`USART`；
- `System/Delay.c`、`System/syscalls.c`；
- `Hardware/DCMotor.c`；
- `Hardware/OLED.c`；
- `Hardware/StepMotor.c`；
- `Hardware/WheelEncoder.c`；
- `User/main.c`；
- `User/DCMotorTest.c`；
- `User/StepMotorTest.c`；
- `User/stm32f4xx_it.c`。

`Hardware/BoardIMU.c/.h` 源文件仍保留在目录中，但不在 `Makefile` 或 `Project.uvprojx` 的当前构建清单中，不会进入固件。除非用户明确更换方案，否则不要重新加入。

当前临时视觉联调固件已编译 `Hardware/BallVision*` 和 `User/BallVisionTest.c`；
接入方法见 `BALL_VISION_INTEGRATION.md`。恢复第一问循迹入口时，视觉文件可以
继续保留在构建中但不会被入口调用。

### 9.1 工创赛步进电机复用基线

当前机构步进电机实现以同板卡工程中的已验证串口驱动为基线：

```text
/Users/chentianyuan/Desktop/工创赛-物流搬运/C30D_GongXun_Port/Hardware/StepMotor.c
/Users/chentianyuan/Desktop/工创赛-物流搬运/C30D_GongXun_Port/Hardware/StepMotor.h
```

它控制的是张大头串口闭环步进驱动器，不是普通 `STEP/DIR` 驱动。原驱动：

- `PD5 / USART2_TX`，115200 baud，主控单向连接驱动器 RX；
- `DMA1_Stream6 / Channel 4` 发送；
- 原工程用 `TIM6_DAC_IRQHandler()` 调用 `StepMotor_Callack()`；
- 位置模式接口为 `StepMotor_SetPositionNow(ID, Step, Speed, Acc)`；
- 多机同步接口为 `StepMotor_SetPositionSync()` 后调用 `StepMotor_SyncMove()`。

当前本地 `Hardware/StepMotor.c/.h` 已接入 `PD5`、`USART2` 和
`DMA1_Stream6`，只保留单电机按需使能、立即相对/绝对位置和停止命令。滚球
闭环上电调平使用一次相对位置命令，设零后运行阶段只使用绝对位置命令。它不配置
TIM6、不注册中断，也不一次使能 ID 1～6，测试哪个 ID 才会使能哪个 ID。视觉接收使用的 `DMA1_Stream0` 和未来视觉发送可能使用的
`DMA1_Stream7` 均不冲突。

不能把原工程的持续 TIM6 轮询原样开启：原工程 PLL 实际约为 84 MHz，而本工程已修正为真实 168 MHz；同一组 TIM6 分频参数会快一倍。同时原回调会在中断中等待 DMA/USART 完成，并周期性发送同步帧，可能打断当前 2 ms 轮速 PI。H 题机构应采用按需位置命令并让 TIM6 持续轮询保持关闭；滚球闭环优先用设零后的绝对位置目标，避免相对命令累计误差。正式接入前必须确认驱动器 ID、正方向、目标步数、速度、加速度以及是否有归零/限位。

### 9.2 工创赛视觉串口复用基线

H 题使用的视觉硬件、线束和 STM32 串口与工创赛物流搬运工程的
`Hardware/Camera.c/.h` 是同一套，只有 MaixCAM-Pro 程序和上层协议不同：

- `MaixCAM-Pro A16 / UART0_TX -> STM32 PD2 / UART5_RX`；
- `MaixCAM-Pro A17 / UART0_RX <- STM32 PC12 / UART5_TX`；
- 3.3 V、115200 baud、8N1；
- `UART5_RX` 使用 `DMA1_Stream0 / Channel 4` 和 `UART5` 空闲中断；
- 工创赛发送端使用 `DMA1_Stream7 / Channel 4`，需要双向命令时仍复用它。

当前 MaixCAM-Pro 滚球程序只连续发送固定 10 字节 v2 二进制最小遥测帧，没有读取 STM32
命令，因此 `BallVisionUart.c` 有意只启用 `PD2/UART5_RX`。以后若滚球视觉需要
STM32 下发命令，应在原 `PC12/UART5_TX` 与 `DMA1_Stream7` 上补充发送，不能另换
UART。

只能复用工创赛 `Camera.c` 的硬件映射和 UART/DMA 传输思路，不能复用其二维码、
物料、色环 ASCII 解析和 `MODE,...` 命令。H 题上层必须使用
`BallVision.c/.h` 的帧头、版本、CRC、序号和数据有效性校验。视觉
`DMA1_Stream0`、可选发送 `DMA1_Stream7` 与步进电机 `DMA1_Stream6` 不冲突。
当前临时视觉联调固件已编译视觉模块；正式整车接入前仍需完成物理标定。

当前临时视觉联调入口不会在上电时启动 UART5：OLED 先显示 `PRESS PE0 /
UART IS OFF / NO TX`，按下并松开 PE0 后才调用 `BallVisionUart_Init()`。随后必须
收到连续 3 帧 CRC/版本/语义正确的 MaixCAM 帧，STM32 才发送且只
发送一次 `STM32_OK\n`，不要求滚球进入 `LOCKED`，之后不重复回发。成功页显示
`TEST SUCCESS / RX DATA OK / ACK SENT`。

## 10. GCC、Keil 与烧录

GCC/macOS：

```sh
make clean && make
make size
```

输出：

- `build/C30D_GongXun_Port.elf`
- `build/C30D_GongXun_Port.hex`
- `build/C30D_GongXun_Port.bin`
- `build/C30D_GongXun_Port.map`

CMSIS-DAP：

```sh
make list-probes
make flash
```

默认 pyOCD 参数为 `stm32f407vetx`、100 kHz、`under-reset`。未连接 NRST 时可临时使用：

```sh
make flash PYOCD_CONNECT=attach
```

ST-LINK：

```sh
make flash-stlink
```

工程入口：

- GCC：`Makefile`
- Keil：`Project.uvprojx`
- GCC startup：`Start/startup_stm32f40_41xxx_gcc.S`
- Keil startup：`Start/startup_stm32f40_41xxx.s`
- GCC linker script：`STM32F407VE_FLASH.ld`

两份 startup 不能加入同一个构建目标。

当前构建产物尺寸：

```text
text = 10180 B
data = 12 B
bss  = 2660 B
bin  = 10192 B
```

## 11. Claude Code 修改约束

1. 新增、删除或改名源文件时，必须同步更新 `Makefile` 和 `Project.uvprojx`。
2. 改 include 目录时，同时检查 `.vscode/c_cpp_properties.json`。
3. 当前终点条件为滤波后的 `PC0+PC1` 或 `PC1+PC2` 同时为黑。
4. 不得把旧的 ICM/Yaw、里程累计、距离停车、`DIST/YAW` OLED 页面重新描述为当前功能。
5. 编码器在行驶控制中只用于左右轮速度 PI，不得在未获用户明确要求时恢复里程停车。
6. 当前映射 `{C,B,A,D}` 和方向 `{+,+,-,-}` 是实车验证值，修改前必须重新做轮位测试。
7. 每次只改一个可验证问题，编译通过后再烧录和实车测试。
8. 未经实车验证，不得声称转弯、循迹或停车已经稳定。
9. 修改控制周期时必须同步重新评估离散 Kd、速度 PI和时间显示。
10. 烧录前先执行干净构建；烧录是硬件写操作，仅在用户要求测试时执行。
