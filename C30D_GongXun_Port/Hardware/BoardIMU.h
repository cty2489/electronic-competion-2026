#ifndef __BOARD_IMU_H
#define __BOARD_IMU_H

#include <stdint.h>

extern float BoardIMU_YawDeg;
extern float BoardIMU_YawRateDPS;

uint8_t BoardIMU_Init(void);
uint8_t BoardIMU_Calibrate(void);
uint8_t BoardIMU_Update(float SamplePeriodS);
uint8_t BoardIMU_IsReady(void);

#endif
