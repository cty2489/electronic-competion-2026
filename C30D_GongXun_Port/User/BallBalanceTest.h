#ifndef __BALL_BALANCE_TEST_H
#define __BALL_BALANCE_TEST_H

/*
 * Stepper identity and motion profile for the tilt mechanism. In the header
 * because the boot menu also needs them: it levels the platform at power-up so a
 * ball can be placed before a task is chosen. Keeping one definition avoids the
 * menu and the task drifting apart on ID or speed.
 */
#define BALL_BALANCE_MOTOR_ID             1U
#define BALL_BALANCE_MOTOR_SPEED_RPM      20U
#define BALL_BALANCE_MOTOR_ACC            80U

void BallBalanceTest_Run(void);

#endif
