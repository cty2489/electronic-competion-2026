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
	CHECK(Tilt(20,100,0)==-5);
	CHECK(Tilt(500,0,0)==-BALL_BALANCE_MIN_EFFECTIVE_STEP);
	CHECK(Tilt(-500,0,0)==BALL_BALANCE_MIN_EFFECTIVE_STEP);
	CHECK(Tilt(0,1000,0)==-50);
	CHECK(Tilt(0,-1000,0)==50);
	/* Damping must be strong enough to arrest momentum: at 100 mm/s it opposes
	 * with 50 steps. With only 10 steps the ball ran from -55 mm clear through
	 * +50 to +100 mm on the long leg. */
	CHECK(Tilt(500,-1000,0)==34);
	CHECK(Tilt(-500,1000,0)==-34);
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
	/* Inside the ramp span the floor is between break-away and its full value. */
	CHECK(-Tilt(120,0,0)>=BALL_BALANCE_BREAKAWAY_STEP);
	CHECK(-Tilt(120,0,0)<=BALL_BALANCE_MIN_EFFECTIVE_STEP);
	CHECK(Tilt(-120,0,0)==-Tilt(120,0,0));
	/*
	 * The very first error outside the settle zone must already get the full
	 * floor. The soft-entry ramp used to withhold it here, which together with
	 * the deadband formed a shell where nothing could move the ball -- it parked
	 * 5 mm short of -50 mm (2026-08-01). Accuracy is now bounded by the deadband
	 * alone.
	 */
	/*
	 * At the deadband edge the floor is ramped down to break-away -- enough to
	 * move the ball, but no more. Applying the full floor here aimed the ball
	 * 150 mm away to correct a 3 mm error, which is what produced the -45/-55 mm
	 * limit cycle; ramping to zero instead left it parked short.
	 */
	CHECK(Tilt(BALL_BALANCE_POSITION_DEADBAND+1,0,0)==
		-BALL_BALANCE_BREAKAWAY_STEP);
	CHECK(Tilt(-(BALL_BALANCE_POSITION_DEADBAND+1),0,0)==
		BALL_BALANCE_BREAKAWAY_STEP);
	/* Far out, full authority is restored. */
	CHECK(Tilt(BALL_BALANCE_POSITION_DEADBAND+
		BALL_BALANCE_FRICTION_RAMP_SPAN,0,0)==
		-BALL_BALANCE_MIN_EFFECTIVE_STEP);
	CHECK(Tilt(120,1000,0)==-54);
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
	CHECK(-Tilt(200,-50,0)>=BALL_BALANCE_BREAKAWAY_STEP);
	CHECK(Tilt(-200,50,0)>=BALL_BALANCE_BREAKAWAY_STEP);
	/*
	 * Through the whole crawl the floor stays at or above break-away, which is
	 * what fixed the walk-stall-walk at -35 mm: at the old 8/25 mm/s window a
	 * ball creeping in at 15 mm/s was left holding 29 steps against a break-away
	 * of 36, stalled, and had to start over.
	 */
	CHECK(Tilt(200,-BALL_BALANCE_FRICTION_HOLD_V_0P1MM_S,0)<=
		-BALL_BALANCE_BREAKAWAY_STEP);
	CHECK(Tilt(-200,BALL_BALANCE_FRICTION_HOLD_V_0P1MM_S,0)>=
		BALL_BALANCE_BREAKAWAY_STEP);
	/*
	 * At and past the fade edge the floor is fully released, so the command is no
	 * longer pinned at break-away and damping owns the arrival. This is what
	 * stopped the SHORT leg being driven past its setpoint: with the edge at
	 * 60 mm/s -- above that leg's peak speed -- the floor never released on the
	 * 50 mm outbound run at all.
	 */
	CHECK(-Tilt(200,-BALL_BALANCE_FRICTION_FADE_V_0P1MM_S,0)<
		BALL_BALANCE_BREAKAWAY_STEP);
	CHECK(Tilt(-200,BALL_BALANCE_FRICTION_FADE_V_0P1MM_S,0)<
		BALL_BALANCE_BREAKAWAY_STEP);
	/* Well past it, damping actively brakes an arriving ball. */
	CHECK(Tilt(200,-600,0)>0);
	CHECK(Tilt(-200,600,0)<0);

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
	CHECK(Tilt(500+BALL_BALANCE_POSITION_DEADBAND+1,0,500)<=
		-BALL_BALANCE_BREAKAWAY_STEP);
	CHECK(Tilt(500-BALL_BALANCE_POSITION_DEADBAND-1,0,500)>=
		BALL_BALANCE_BREAKAWAY_STEP);

	/* Update mirrors Target (integral disabled) and never accumulates. */
	BallBalanceControl_Reset(&State);
	Target=BallBalanceControl_Update(&State,281,0,0,100U);
	CHECK(Target==-50+BALL_BALANCE_LEVEL_TRIM_STEP);
	for(Index=1U;Index<50U;Index++)
		Target=BallBalanceControl_Update(&State,281,0,0,100U);
	CHECK(Target==-50+BALL_BALANCE_LEVEL_TRIM_STEP);
	CHECK(State.integral_0p1mm_ms==0);

	BallBalanceControl_Reset(&State);
	Target=BallBalanceControl_Update(&State,-281,0,0,100U);
	CHECK(Target==50+BALL_BALANCE_LEVEL_TRIM_STEP);
	CHECK(State.integral_0p1mm_ms==0);

	BallBalanceControl_Reset(&State);
	Target=BallBalanceControl_Update(&State,780,0,0,100U);
	CHECK(Target==-50+BALL_BALANCE_LEVEL_TRIM_STEP);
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
	CHECK(Tilt(BALL_BALANCE_POSITION_DEADBAND+1,0,0)<=
		-BALL_BALANCE_BREAKAWAY_STEP);
	CHECK(Tilt(-(BALL_BALANCE_POSITION_DEADBAND+1),0,0)>=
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
	 * The sweep starts one unit outside the deadband: with the soft-entry ramp
	 * disabled there is no longer any band where the floor is deliberately
	 * weaker, so the invariant holds everywhere outside the settle zone.
	 */
	for(Error=BALL_BALANCE_POSITION_DEADBAND+1;Error<=1250;Error+=7)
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
	 * The soft-entry ramp must rise monotonically from break-away to the full
	 * floor, and never fall below break-away anywhere -- that lower bound is what
	 * distinguishes it from the version that parked the ball short.
	 */
	for(Error=BALL_BALANCE_POSITION_DEADBAND+1;
		Error<BALL_BALANCE_POSITION_DEADBAND+
			BALL_BALANCE_FRICTION_RAMP_SPAN;Error+=5)
	{
		CHECK(-Tilt((int16_t)Error,0,0)>=BALL_BALANCE_BREAKAWAY_STEP);
		CHECK(-Tilt((int16_t)Error,0,0)<=
			-Tilt((int16_t)(Error+5),0,0));
	}

	/*
	 * Requirement 3 leads with the +x leg, and it would not start at all while
	 * the trim was wrong: the command landed exactly on break-away going +x
	 * while -x had 16 steps of margin. Both directions must clear break-away
	 * from a standing start, by the same margin.
	 */
	CHECK(BallBalanceControl_Target(0,0,500)>BALL_BALANCE_BREAKAWAY_STEP);
	CHECK(BallBalanceControl_Target(0,0,-500)<-BALL_BALANCE_BREAKAWAY_STEP);
	/*
	 * Equal TILT both ways; the absolute commands are deliberately NOT symmetric
	 * because LEVEL_TRIM_STEP biases them toward -x to stop the ball settling
	 * short of the -50 mm hold.
	 */
	CHECK(Tilt(0,0,500)==-Tilt(0,0,-500));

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

	/*
	 * A ball moving AWAY from the setpoint must meet more tilt the faster it
	 * escapes. The friction floor is applied as a minimum magnitude, so on its
	 * own it capped the command and a ball 5 mm past the setpoint met the same
	 * tilt at 40 mm/s as at standstill. Damping is now added on top while
	 * receding, which must stay monotonic in speed.
	 */
	for(Speed=0;Speed<BALL_BALANCE_FRICTION_MAX_V_0P1MM_S-100;Speed+=50)
	{
		CHECK(-Tilt(550,(int16_t)Speed,500)<=
			-Tilt(550,(int16_t)(Speed+50),500));
		CHECK(Tilt(450,(int16_t)(-Speed),500)<=
			Tilt(450,(int16_t)(-(Speed+50)),500));
	}
	/* ...and releasing the floor entirely there is wrong: the position and
	 * damping terms cancel over part of that range, which left zero command
	 * while the ball was still running away. */
	CHECK(Tilt(650,100,500)<=-BALL_BALANCE_BREAKAWAY_STEP);
	CHECK(Tilt(350,-100,500)>=BALL_BALANCE_BREAKAWAY_STEP);

	/* Slew limiter for the moving-car phase. */
	CHECK(BallBalanceControl_Slew(0,50)==BALL_BALANCE_MAX_STEP_CHANGE);
	CHECK(BallBalanceControl_Slew(20,-50)==
		20-BALL_BALANCE_MAX_STEP_CHANGE);
	CHECK(BallBalanceControl_Slew(10,12)==12);

	if(Failures!=0U)return 1;
	puts("ball balance control tests: PASS");
	return 0;
}
