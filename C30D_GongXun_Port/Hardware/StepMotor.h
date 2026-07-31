#ifndef __STEP_MOTOR_H
#define __STEP_MOTOR_H

#include <stdint.h>

/* C30D ZDT closed-loop stepper driver on PD5 / USART2_TX, 115200 8N1. */
void StepMotor_Init(void);
void StepMotor_Enable(uint8_t ID);
void StepMotor_ZeroHere(uint8_t ID);
void StepMotor_MoveRelative(uint8_t ID,int32_t Step,
							uint16_t Speed,uint8_t Acc);
void StepMotor_MoveAbsolute(uint8_t ID,int32_t Step,
							uint16_t Speed,uint8_t Acc);
void StepMotor_Stop(uint8_t ID);

#endif
