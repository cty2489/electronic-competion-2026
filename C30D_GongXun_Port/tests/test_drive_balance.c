#include <stdint.h>
#include <stdio.h>

#include "DriveBalanceTest.h"

static unsigned Failures;

#define CHECK(condition) do { \
	if(!(condition)) { \
		fprintf(stderr,"%s:%d: %s\n",__FILE__,__LINE__,#condition); \
		Failures++; \
	} \
} while(0)

int main(void)
{
	uint32_t Ms;
	uint32_t Total=DriveBalance_ProfileTotalMs();
	int32_t Previous;

	/*
	 * Requirement 4 allows 8 s from A to B. The ramps are part of that budget,
	 * so the whole profile has to fit -- this is the check that catches someone
	 * lengthening RAMP_MS or CRUISE_MS past the limit.
	 */
	CHECK(Total<=8000U);
	CHECK(Total==(uint32_t)DRIVE_BALANCE_RAMP_MS*2U+DRIVE_BALANCE_CRUISE_MS);

	/* Starts and ends at a standstill. A non-zero start would jerk the ball. */
	CHECK(DriveBalance_ProfileSpeed(0)==0);
	CHECK(DriveBalance_ProfileSpeed(Total)==0);
	CHECK(DriveBalance_ProfileSpeed(Total+1000U)==0);

	/* Ramp up: monotonic, never overshoots the cruise speed. */
	Previous=-1;
	for(Ms=0;Ms<=DRIVE_BALANCE_RAMP_MS;Ms+=10U)
	{
		int32_t Speed=DriveBalance_ProfileSpeed(Ms);

		CHECK(Speed>=Previous);
		CHECK(Speed<=DRIVE_BALANCE_DRIVE_SPEED_MMPS);
		Previous=Speed;
	}
	CHECK(DriveBalance_ProfileSpeed(DRIVE_BALANCE_RAMP_MS)==
		DRIVE_BALANCE_DRIVE_SPEED_MMPS);

	/* Cruise: flat at the target speed. */
	for(Ms=DRIVE_BALANCE_RAMP_MS;
		Ms<(uint32_t)DRIVE_BALANCE_RAMP_MS+DRIVE_BALANCE_CRUISE_MS;Ms+=10U)
		CHECK(DriveBalance_ProfileSpeed(Ms)==
			DRIVE_BALANCE_DRIVE_SPEED_MMPS);

	/* Ramp down: monotonic decrease to zero, never negative. */
	Previous=DRIVE_BALANCE_DRIVE_SPEED_MMPS+1;
	for(Ms=(uint32_t)DRIVE_BALANCE_RAMP_MS+DRIVE_BALANCE_CRUISE_MS;
		Ms<=Total;Ms+=10U)
	{
		int32_t Speed=DriveBalance_ProfileSpeed(Ms);

		CHECK(Speed<=Previous);
		CHECK(Speed>=0);
		Previous=Speed;
	}

	/*
	 * No step change anywhere in the profile. This is the property that keeps
	 * the ball centred -- a jump in wheel speed accelerates the car under the
	 * ball. Bound it to what the ramp slope should produce over 10 ms, plus one
	 * unit for integer division.
	 */
	{
		int32_t MaxStep=(int32_t)(((uint32_t)DRIVE_BALANCE_DRIVE_SPEED_MMPS*
			10U)/DRIVE_BALANCE_RAMP_MS)+1;

		Previous=DriveBalance_ProfileSpeed(0);
		for(Ms=10U;Ms<=Total;Ms+=10U)
		{
			int32_t Speed=DriveBalance_ProfileSpeed(Ms);
			int32_t Delta=Speed-Previous;

			if(Delta<0)Delta=-Delta;
			CHECK(Delta<=MaxStep);
			Previous=Speed;
		}
	}

	/* Phase boundaries line up with the speed profile. */
	CHECK(DriveBalance_ProfileState(0)==DRIVE_BALANCE_RAMP_UP);
	CHECK(DriveBalance_ProfileState(DRIVE_BALANCE_RAMP_MS)==
		DRIVE_BALANCE_CRUISE);
	CHECK(DriveBalance_ProfileState((uint32_t)DRIVE_BALANCE_RAMP_MS+
		DRIVE_BALANCE_CRUISE_MS)==DRIVE_BALANCE_RAMP_DOWN);
	CHECK(DriveBalance_ProfileState(Total)==DRIVE_BALANCE_DONE);
	CHECK(DriveBalance_ProfileState(Total+5000U)==DRIVE_BALANCE_DONE);

	/*
	 * The start gate must be strictly tighter than the scoring tolerance, or the
	 * car could set off with the ball already at the limit and fail on the first
	 * millimetre of travel.
	 */
	CHECK(DRIVE_BALANCE_START_TOL_0P1MM<DRIVE_BALANCE_HOLD_TOL_0P1MM);
	/* And the abort threshold must be looser than the scoring tolerance, so a
	 * merely-failing run still completes rather than aborting mid-course. */
	CHECK(DRIVE_BALANCE_ABORT_X_0P1MM>DRIVE_BALANCE_HOLD_TOL_0P1MM);

	/*
	 * Stepper traffic must stay off the 2 ms wheel-PI tick: StepMotor_Send()
	 * blocks about 1.1 ms, so it may only run on a much slower schedule.
	 */
	CHECK(DRIVE_BALANCE_MOTOR_MS>=10U*DRIVE_BALANCE_SPEED_LOOP_US/1000U);
	CHECK(DRIVE_BALANCE_VISION_MS>=DRIVE_BALANCE_SPEED_LOOP_US/1000U);

	if(Failures!=0U)return 1;
	puts("drive balance tests: PASS");
	return 0;
}
