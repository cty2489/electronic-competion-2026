#include <stdint.h>
#include <stdio.h>

#include "BallBalanceControl.h"

static unsigned Failures;

#define CHECK(condition) do { \
	if(!(condition)) { \
		fprintf(stderr,"%s:%d: %s\n",__FILE__,__LINE__,#condition); \
		Failures++; \
	} \
} while(0)

/*
 * Commands are absolute driver steps, but every measured quantity (break-away,
 * authority, symmetry) is a tilt relative to true level. Assert on tilt so the
 * expectations stay readable and need not be rewritten if the mechanical trim
 * is re-measured.
 */
static int32_t Tilt(int16_t X_0p1mm,int16_t V_0p1mm_s,int16_t Reference_0p1mm)
{
	return BallBalanceControl_Target(X_0p1mm,V_0p1mm_s,Reference_0p1mm)-
		BALL_BALANCE_LEVEL_TRIM_STEP;
}

int main(void)
{
	BallBalanceControlState State;
	int32_t Target;
	int32_t Error;
	int32_t Speed;
	uint8_t Index;

	/*
	 * Empirical direction (verified on the rig): the restoring command
	 * OPPOSES the position error and velocity. A ball to the right (+x)
	 * gets a negative command; to the left, a positive command.
	 */
	CHECK(Tilt(0,0,0)==0);
	/* Inside the settle zone but drifting: position is silent, damping is not
	 * (its deadband is only 5 mm/s now, which is what closed the gap that let
	 * the ball coast through the setpoint unopposed). */
	CHECK(Tilt(20,100,0)==-3);
	CHECK(Tilt(500,0,0)==-BALL_BALANCE_MIN_EFFECTIVE_STEP);
	CHECK(Tilt(-500,0,0)==BALL_BALANCE_MIN_EFFECTIVE_STEP);
	CHECK(Tilt(0,1000,0)==-35);
	CHECK(Tilt(0,-1000,0)==35);
	/* Damping must be strong enough to arrest momentum: at 100 mm/s it opposes
	 * with 35 steps, comparable to full position authority. With only 10 steps
	 * the ball ran from -55 mm clear through +50 to +100 mm on the long leg. */
	CHECK(Tilt(500,-1000,0)==19);
	CHECK(Tilt(-500,1000,0)==-19);
	CHECK(Tilt(3000,0,0)==
		-BALL_BALANCE_MAX_NEGATIVE_TILT_STEP);
	CHECK(Tilt(-3000,0,0)==
		BALL_BALANCE_MAX_POSITIVE_TILT_STEP);

	/*
	 * Reference tracking: control acts on (x - reference), not raw x.
	 *
	 * At zero error the tilt is NOT zero -- it is the standing tilt that keeps
	 * the ball resting at that reference (reference/3, from the measured plant
	 * gain). Commanding zero there is what stalled the ball half-way to the
	 * setpoint, because zero tilt has its equilibrium at the rod centre.
	 */
	CHECK(Tilt(0,0,500)==BALL_BALANCE_MIN_EFFECTIVE_STEP);
	CHECK(Tilt(500,0,500)==500/(BALL_BALANCE_PLANT_MM_PER_STEP*10));
	CHECK(Tilt(-500,0,-500)==-(500/(BALL_BALANCE_PLANT_MM_PER_STEP*10)));
	CHECK(Tilt(0,0,0)==0);
	/* 100 mm of error: the position term (100/3 = 33) already exceeds the
	 * friction floor, and the standing tilt for the -50 mm reference (-16) adds
	 * to it. Both terms come from the one measured plant gain. */
	CHECK(Tilt(500,0,-500)==-BALL_BALANCE_MIN_EFFECTIVE_STEP);

	/* Static-friction floor. Just outside the settle zone it is ramped down on
	 * purpose (see the ramp checks below); it reaches full strength once the
	 * ball is far enough out to be genuinely stuck. */
	CHECK(Tilt(120,0,0)==-BALL_BALANCE_MIN_EFFECTIVE_STEP);
	CHECK(Tilt(-120,0,0)==BALL_BALANCE_MIN_EFFECTIVE_STEP);
	CHECK(Tilt(BALL_BALANCE_POSITION_DEADBAND+
		BALL_BALANCE_FRICTION_RAMP_SPAN,0,0)==
		-BALL_BALANCE_MIN_EFFECTIVE_STEP);
	CHECK(Tilt(-(BALL_BALANCE_POSITION_DEADBAND+
		BALL_BALANCE_FRICTION_RAMP_SPAN),0,0)==
		BALL_BALANCE_MIN_EFFECTIVE_STEP);
	CHECK(Tilt(120,1000,0)==-39);
	CHECK(Tilt(610,0,0)==-BALL_BALANCE_MIN_EFFECTIVE_STEP);
	CHECK(Tilt(-610,0,0)==BALL_BALANCE_MIN_EFFECTIVE_STEP);

	/*
	 * The floor must NOT fire at a ball already closing on the setpoint. This
	 * is what broke the limit cycle of 2026-07-31 (ball crossed -50, crossed
	 * +50, then oscillated): the floor used to add full kick in the ball's own
	 * direction of travel, driving it through the target every pass.
	 */
	/* A 5 mm/s crawl is inside the hold window, so it keeps the full floor:
	 * this is the case that must never fall below break-away. */
	CHECK(Tilt(200,-50,0)==-BALL_BALANCE_MIN_EFFECTIVE_STEP);
	CHECK(Tilt(-200,50,0)==BALL_BALANCE_MIN_EFFECTIVE_STEP);
	/* Past the fade window the floor is fully released and damping owns the
	 * approach, which is what stops the +50 mm overshoot. */
	CHECK(Tilt(200,-350,0)==0);
	CHECK(Tilt(-200,350,0)==0);

	/* Deadband: no command inside the settle zone, which is exactly the reach
	 * tolerance -- once the ball counts as arrived, stop pushing it. */
	CHECK(Tilt(30,0,0)==0);
	CHECK(Tilt(-30,0,0)==0);
	CHECK(Tilt(BALL_BALANCE_POSITION_DEADBAND,0,0)==0);
	CHECK(Tilt(-BALL_BALANCE_POSITION_DEADBAND,0,0)==0);
	/* Inside the settle zone the command is the standing tilt, not zero. */
	CHECK(Tilt(530,0,500)==500/(BALL_BALANCE_PLANT_MM_PER_STEP*10));
	CHECK(Tilt(470,0,500)==500/(BALL_BALANCE_PLANT_MM_PER_STEP*10));
	/*
	 * ...but the zone must be strictly SMALLER than the reach tolerance, or the
	 * loop goes quiet exactly at the tolerance edge and the ball parks short of
	 * the setpoint. That is the +40 mm stall of 2026-08-01; 5.9 mm of error must
	 * still command break-away.
	 */
	CHECK(Tilt(559,0,500)<=-BALL_BALANCE_BREAKAWAY_STEP);
	CHECK(Tilt(441,0,500)>=BALL_BALANCE_BREAKAWAY_STEP);

	/* Update mirrors Target (integral disabled) and never accumulates. */
	BallBalanceControl_Reset(&State);
	Target=BallBalanceControl_Update(&State,281,0,0,100U);
	CHECK(Target==-50);
	for(Index=1U;Index<50U;Index++)
		Target=BallBalanceControl_Update(&State,281,0,0,100U);
	CHECK(Target==-50);
	CHECK(State.integral_0p1mm_ms==0);

	BallBalanceControl_Reset(&State);
	Target=BallBalanceControl_Update(&State,-281,0,0,100U);
	CHECK(Target==50);
	CHECK(State.integral_0p1mm_ms==0);

	BallBalanceControl_Reset(&State);
	Target=BallBalanceControl_Update(&State,780,0,0,100U);
	CHECK(Target==-50);
	CHECK(State.integral_0p1mm_ms==0);

	/*
	 * Regression for the rig failure of 2026-07-31: the ball sat still at the
	 * origin under a -50 mm setpoint because the command saturated at 15 steps
	 * while break-away needed 40. Any still-ball error past the deadband must
	 * now command at least break-away, or the ball cannot start rolling.
	 */
	CHECK(Tilt(0,0,-500)<=-BALL_BALANCE_BREAKAWAY_STEP);
	CHECK(Tilt(0,0,500)>=BALL_BALANCE_BREAKAWAY_STEP);
	CHECK(Tilt(-500,0,500)>=BALL_BALANCE_BREAKAWAY_STEP);
	CHECK(Tilt(500,0,-500)<=-BALL_BALANCE_BREAKAWAY_STEP);
	CHECK(Tilt(BALL_BALANCE_POSITION_DEADBAND+
		BALL_BALANCE_FRICTION_RAMP_SPAN,0,0)<=
		-BALL_BALANCE_BREAKAWAY_STEP);
	CHECK(Tilt(-(BALL_BALANCE_POSITION_DEADBAND+
		BALL_BALANCE_FRICTION_RAMP_SPAN),0,0)>=
		BALL_BALANCE_BREAKAWAY_STEP);

	/*
	 * Property test for the stall class of 2026-07-31, which a handful of
	 * point checks kept missing: the ball repeatedly froze part-way to the
	 * setpoint because some command on the approach fell below break-away.
	 *
	 * Sweep every displacement past the floor ramp, at every crawl speed up to
	 * the friction gate, and require that a ball which is still or closing
	 * slowly is always commanded at least break-away. This is what makes
	 * "it can always start moving" a checked invariant instead of a hope.
	 *
	 * The sweep starts past RAMP_SPAN on purpose: inside the ramp the floor is
	 * intentionally weaker than break-away, because a ball 1-2 mm outside the
	 * settle zone is drifting, not stuck, and a break-away kick there would
	 * throw it clear across the setpoint (probe: that tilt moves the ball
	 * 70 mm+). The ramp zone is covered by its own monotonicity check below.
	 */
	for(Error=BALL_BALANCE_POSITION_DEADBAND+
		BALL_BALANCE_FRICTION_RAMP_SPAN;Error<=1250;Error+=7)
	{
		for(Speed=0;Speed<=BALL_BALANCE_FRICTION_HOLD_V_0P1MM_S;Speed+=5)
		{
			/* Ball right of target, still or crawling toward it. */
			CHECK(Tilt((int16_t)Error,
				(int16_t)(-Speed),0)<=-BALL_BALANCE_BREAKAWAY_STEP);
			/* Mirror image on the left. */
			CHECK(Tilt((int16_t)(-Error),
				(int16_t)Speed,0)>=BALL_BALANCE_BREAKAWAY_STEP);
		}
	}

	/*
	 * The floor ramp must rise monotonically and stay under break-away right at
	 * the deadband edge -- that gentle edge is what stopped the hunting at
	 * +50 mm, and a regression here would bring it back.
	 */
	CHECK(-Tilt(BALL_BALANCE_POSITION_DEADBAND+10,0,0)<
		BALL_BALANCE_BREAKAWAY_STEP);
	for(Error=BALL_BALANCE_POSITION_DEADBAND+1;
		Error<BALL_BALANCE_POSITION_DEADBAND+
			BALL_BALANCE_FRICTION_RAMP_SPAN;Error+=5)
		CHECK(-Tilt((int16_t)Error,0,0)<=
			-Tilt((int16_t)(Error+5),0,0));

	/*
	 * Requirement 3 leads with the +x leg, and it would not start at all while
	 * the trim was wrong: the command landed exactly on break-away going +x
	 * while -x had 16 steps of margin. Both directions must clear break-away
	 * from a standing start, by the same margin.
	 */
	CHECK(BallBalanceControl_Target(0,0,500)>BALL_BALANCE_BREAKAWAY_STEP);
	CHECK(BallBalanceControl_Target(0,0,-500)<-BALL_BALANCE_BREAKAWAY_STEP);
	CHECK(BallBalanceControl_Target(0,0,500)==
		-BallBalanceControl_Target(0,0,-500));

	/* The clamp must stay above the floor, or the position term is dead. */
	CHECK(BALL_BALANCE_MAX_POSITIVE_TILT_STEP>
		BALL_BALANCE_MIN_EFFECTIVE_STEP);
	CHECK(BALL_BALANCE_MIN_EFFECTIVE_STEP>BALL_BALANCE_BREAKAWAY_STEP);

	/*
	 * Symmetry: the law must not favour one direction. Compare tilt to tilt --
	 * absolute commands are NOT symmetric about zero, because level itself is
	 * offset from absolute 0 by the mechanical trim.
	 */
	for(Error=-1250;Error<=1250;Error+=13)
		CHECK(Tilt((int16_t)Error,0,0)==-Tilt((int16_t)(-Error),0,0));

	/* Slew limiter for the moving-car phase. */
	CHECK(BallBalanceControl_Slew(0,50)==BALL_BALANCE_MAX_STEP_CHANGE);
	CHECK(BallBalanceControl_Slew(20,-50)==
		20-BALL_BALANCE_MAX_STEP_CHANGE);
	CHECK(BallBalanceControl_Slew(10,12)==12);

	if(Failures!=0U)return 1;
	puts("ball balance control tests: PASS");
	return 0;
}
