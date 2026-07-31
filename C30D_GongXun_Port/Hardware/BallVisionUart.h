#ifndef __BALL_VISION_UART_H
#define __BALL_VISION_UART_H

/*
 * Shared C30D camera UART, 115200 8N1.
 * Current H-task telemetry uses PD2/UART5_RX only; PC12/UART5_TX is reserved.
 */
void BallVisionUart_Init(void);
void BallVisionUart_SendTestAck(void);

#endif
