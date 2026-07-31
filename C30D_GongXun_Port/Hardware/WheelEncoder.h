#ifndef __WHEEL_ENCODER_H
#define __WHEEL_ENCODER_H

#include <stdint.h>
#include "DCMotor.h"

void WheelEncoder_Init(void);
void WheelEncoder_ResetAll(void);
int16_t WheelEncoder_ReadDelta(DCMotor_ID Encoder);
void WheelEncoder_ReadAll(int16_t Delta[DCMotor_Count]);

#endif
