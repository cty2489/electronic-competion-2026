# H 题滚球视觉接入说明

## 接线与初始化

```text
MaixCAM-Pro A16 / UART0_TX -> STM32 PD2 / UART5_RX
MaixCAM-Pro A17 / UART0_RX <- STM32 PC12 / UART5_TX
GND                         --- GND
```

两端均为 3.3 V、115200、8N1。启动时调用一次
`BallVisionUart_Init()`；它初始化 UART5 DMA/IDLE 接收和 `BallVision`
解析器。不要复用物流工程 `Camera.c` 的 ASCII 协议；滚球程序发送
`PROTOCOL.md` 定义的固定 10 字节 v2 二进制帧。

帧只传控制器需要的 x、速度和两位状态：`VALID`、`CAL_OK`。STM32 本地
`rx_ms` 负责超时判断，因此不传序号、相机时间戳、原始像素、置信度和处理耗时。

## 控制循环读取

`now_ms` 必须来自 STM32 本地单调毫秒时基。建议每个 5–10 ms 控制周期
调用一次，避免 UART 队列积压：

```c
#include "BallVision.h"
#include "BallVisionUart.h"

BallVisionSample sample;

BallVisionUart_Init();

if(BallVision_ReadLatest(&sample, now_ms, 150U) ==
       BALL_VISION_READ_FRESH &&
   BallVision_IsControlReady(&sample))
{
    float x_mm = 0.1f * sample.x_0p1mm;
    float v_mm_s = 0.1f * sample.v_0p1mm_s;

    /* 输入滚球控制器。 */
}
else
{
    /* 不更新正常闭环，执行回平/限幅/停车等安全策略。 */
}
```

- `BallVision_IsMeasurementValid()`：要求 `VALID=1` 且 x/v 不是哨兵；可用于
  `CAL_OK=0` 时的坐标显示和接线验证。
- `BallVision_IsControlReady()`：在上述条件外再要求 `CAL_OK=1`；只有实物标定
  确认后才允许闭环。
- Maix 端已把锁定、真实检测、预测、饱和和视觉故障折叠进 `VALID`。这些诊断
  不占用 UART 字节。

## 上车前必须验证

1. 中心点对应 `x=0`，左右正负方向与 STM32 目标和电机方向一致。
2. 在杆的负角度、零角度、正角度分别校验像素—毫米残差。
3. 实测从成像到控制执行的端到端延迟；需要时在 STM32 状态预测中补偿。
4. 遮挡、拔线、CRC 错帧、Maix 重启和超过 150 ms 无新帧时均不得继续使用旧位置。
