#ifndef __DC_MOTOR_H
#define __DC_MOTOR_H

#include <stdint.h>

typedef enum
{
	DCMotor_A=0,
	DCMotor_B,
	DCMotor_C,
	DCMotor_D,
	DCMotor_Count
}DCMotor_ID;

#define DCMOTOR_PWM_PERIOD	16799

void DCMotor_Init(void);
void DCMotor_SetPWM(DCMotor_ID Motor,int32_t PWM);
void DCMotor_Brake(DCMotor_ID Motor);
void DCMotor_BrakeAll(void);
void DCMotor_Coast(DCMotor_ID Motor);
void DCMotor_CoastAll(void);
uint8_t DCMotor_EnableSwitchOn(void);

#endif
