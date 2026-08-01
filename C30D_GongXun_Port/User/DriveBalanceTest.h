#ifndef __DRIVE_BALANCE_TEST_H
#define __DRIVE_BALANCE_TEST_H

#include <stdint.h>

/*
 * Requirement 4 (menu TEST3): car drives A -> B in <= 8 s while the ball is held
 * within +/-10 mm of the rail centre.
 *
 * B is reached on TIME, not on a track marker, and the run is a straight line
 * with both wheels at equal speed -- no line following, so steering never
 * side-loads the ball.
 *
 * Every tunable here is DELIBERATELY separate from the BALL_BALANCE_* set used
 * by requirement 3. The two duties are opposites -- requirement 3 must travel
 * +/-50 mm, this one must not move at all -- so a value that helps one harms the
 * other. Only the control law itself (BallBalanceControl_Update) is shared.
 */

/*
 * Straight-line wheel speed, mm/s. Cut 200 -> 120 after the first rig run: the
 * launch was visibly harsh and the ball swung well past 10 mm. Peak speed only
 * matters through the acceleration needed to reach it, and the A->B leg has
 * seconds to spare inside the 8 s limit, so speed is the cheapest thing to give
 * up here.
 */
#define DRIVE_BALANCE_DRIVE_SPEED_MMPS   120

/*
 * Cruise duration, ms. NOT computable -- it is the A->B distance divided by the
 * speed above, and must be measured on the actual course. Re-calibrate after any
 * change of venue or drive speed.
 */
#define DRIVE_BALANCE_CRUISE_MS          2000U

/*
 * Linear speed ramp at start and stop, ms. The single most important value for
 * keeping the ball centred, because car acceleration is what displaces it.
 *
 * Raised 800 -> 2500 ms. At 200 mm/s over 800 ms the car accelerated at
 * 250 mm/s^2 and the ball was thrown off at launch (rig, 2026-08-01). The tilt
 * needed to cancel that is small in steady state, but the rail cannot deliver it
 * promptly: vision arrives every ~30-50 ms and stepper commands go out every
 * 50 ms, so roughly 100 ms passes before a disturbance is answered. During a
 * launch the car is still accelerating throughout that window, so the ball
 * accumulates displacement no gain can undo -- the fix has to be a gentler
 * acceleration, not a stronger correction.
 *
 * 120 mm/s over 2500 ms is 48 mm/s^2, about a fifth of the original.
 */
#define DRIVE_BALANCE_RAMP_MS            2500U

/* Ball must stay inside this to score (requirement 4: 1 cm), 0.1 mm units. */
#define DRIVE_BALANCE_HOLD_TOL_0P1MM     100

/* Ball must be resting this close to centre, for this many frames, before the
 * car is allowed to move at all. */
#define DRIVE_BALANCE_START_TOL_0P1MM    60
#define DRIVE_BALANCE_READY_FRAMES       3U

/* Vision staleness before the run is aborted, ms. Same basis as requirement 3,
 * but here it also has to stop a moving car, not just level the rail. */
#define DRIVE_BALANCE_STALE_MS           350U

/* Abandon the run if the ball escapes this far: it cannot be recovered and the
 * car should not keep driving. 0.1 mm units. */
#define DRIVE_BALANCE_ABORT_X_0P1MM      1000

/*
 * Scheduling. The wheel speed PI runs every 2 ms as in the line-track baseline.
 * Stepper commands go out at 50 ms because StepMotor_Send() blocks for ~1.1 ms
 * (13 bytes at 115200 plus DMA/TC waits) -- issuing one every 2 ms would eat
 * over half the speed loop's budget and wreck the wheel PI. See CLAUDE.md 9.1.
 */
#define DRIVE_BALANCE_SPEED_LOOP_US      2000U
#define DRIVE_BALANCE_VISION_MS          10U
/*
 * Stepper command interval, ms. Cut 50 -> 20 to shorten the correction delay
 * that let the ball run at launch. 20 ms is 10 speed-loop ticks, so the ~1.1 ms
 * blocking send still occupies only about 5% of the wheel-PI budget and one tick
 * in ten is lengthened -- acceptable, where doing it every tick was not.
 */
#define DRIVE_BALANCE_MOTOR_MS           20U
#define DRIVE_BALANCE_DISPLAY_MS         200U

typedef enum
{
	DRIVE_BALANCE_WAIT_BALL=0,
	DRIVE_BALANCE_RAMP_UP,
	DRIVE_BALANCE_CRUISE,
	DRIVE_BALANCE_RAMP_DOWN,
	DRIVE_BALANCE_DONE,
	DRIVE_BALANCE_FAULT
}DriveBalanceState;

/*
 * Speed profile: target wheel speed for a given time since the car started
 * moving. Pure function so the host tests can verify the ramp shape and the
 * total-time budget without any STM32 headers.
 */
int32_t DriveBalance_ProfileSpeed(uint32_t ElapsedMs);
uint32_t DriveBalance_ProfileTotalMs(void);
DriveBalanceState DriveBalance_ProfileState(uint32_t ElapsedMs);

void DriveBalanceTest_Run(void);

#endif
