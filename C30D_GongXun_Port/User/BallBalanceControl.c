#include "BallBalanceControl.h"

/*
 * Position gain is set from the measured PLANT GAIN, not tuned by feel.
 *
 * The bidirectional probe showed each sustained tilt has an equilibrium
 * position, at a remarkably constant ~3 mm of ball travel per step of tilt
 * (tilt 30->69 mm, 32->95, 36->106, +36->+108). The rail is slightly concave, so
 * this is a position plant, not the velocity/integrator plant the earlier tuning
 * assumed.
 *
 * The tilt that makes the ball REST at the setpoint is therefore error/3, i.e.
 * 0.33 step/mm. The previous 0.70 step/mm was 2.1x that, so every error demanded
 * roughly twice the tilt needed and the ball sailed past the target -- the
 * overshoot was baked into the scale and no amount of friction-floor tuning could
 * remove it. 1/30 per 0.1 mm == 0.333 step/mm.
 */
#define BALL_BALANCE_POSITION_GAIN_NUM       1
#define BALL_BALANCE_POSITION_GAIN_DEN       (BALL_BALANCE_PLANT_MM_PER_STEP*10)
/*
 * Damping 0.50 step per mm/s, raised from 0.35 because the ball still passed the
 * setpoint slightly before correcting itself (rig, 2026-08-01). A small
 * self-correcting overshoot is under-damping, not a structural fault: the loop
 * converges, it just carries too much speed through the target.
 *
 * Damping was chosen over lowering the friction floor, which would also cut the
 * overshoot but at the cost of start authority -- repeated stalls have been the
 * more damaging failure on this rig. Damping is free of that risk because the
 * velocity deadband (5 mm/s) zeroes this term for a resting ball, so a standing
 * start still gets the full floor.
 *
 * History: 0.10 assumed the position term alone settles the ball. True in steady
 * state, but it ignores momentum -- at ~100 mm/s it braked with only 10 steps and
 * the ball ran from -55 mm clear through +50 to +100 mm.
 */
#define BALL_BALANCE_VELOCITY_GAIN_NUM       1
#define BALL_BALANCE_VELOCITY_GAIN_DEN       20

static int32_t BallBalanceControl_Abs(int32_t Value)
{
	return Value<0?-Value:Value;
}

static int32_t BallBalanceControl_Clamp(int32_t Value,
	int32_t Minimum,int32_t Maximum)
{
	if(Value<Minimum)return Minimum;
	if(Value>Maximum)return Maximum;
	return Value;
}

/*
 * Feed-forward: the sustained tilt at which the ball RESTS at the reference.
 *
 * Proportional control alone cannot hold a non-zero position on this plant. Tilt
 * maps to an equilibrium position (~3 mm out per step, probe-measured), so
 * holding the ball at +50 mm needs a standing tilt of about +17 steps -- but a
 * P term commands zero tilt at zero error, and zero tilt has its equilibrium at
 * the rod centre. The two conditions are contradictory, so the ball settles
 * part-way: solving x = 3*Kp*(r-x) with Kp = 1/3 step/mm gives x = r/2. That is
 * the stable stop at ~40 mm short of +50 mm seen on the rig (2026-08-01), and no
 * choice of Kp removes it -- raising Kp just moves the stall point and brings
 * back the overshoot.
 *
 * Supplying the standing tilt directly makes zero error the correct equilibrium,
 * which is what P control needs to converge. Same 1/30 scale as the position
 * gain because both come from the one measured plant gain.
 */
static int32_t BallBalanceControl_FeedForward(int32_t Reference)
{
	return Reference/(BALL_BALANCE_PLANT_MM_PER_STEP*10);
}

static int32_t BallBalanceControl_PositionTerm(int32_t Position)
{
	if(BallBalanceControl_Abs(Position)<=
		BALL_BALANCE_POSITION_DEADBAND)return 0;
	return Position*BALL_BALANCE_POSITION_GAIN_NUM/
		BALL_BALANCE_POSITION_GAIN_DEN;
}

static int32_t BallBalanceControl_VelocityTerm(int32_t Velocity)
{
	if(BallBalanceControl_Abs(Velocity)<=
		BALL_BALANCE_VELOCITY_DEADBAND)return 0;
	return Velocity*BALL_BALANCE_VELOCITY_GAIN_NUM/
		BALL_BALANCE_VELOCITY_GAIN_DEN;
}

/*
 * Core control law shared by every task. Position is the tracking error
 * (x - reference). The command opposes the error/velocity (empirical sign),
 * gets a conditional static-friction floor only while the ball is nearly
 * still, then is clamped to the bench-safe tilt range.
 */
static int32_t BallBalanceControl_Compute(int32_t Position,int32_t Velocity,
	int32_t Reference)
{
	int32_t Effort=BallBalanceControl_PositionTerm(Position)+
		BallBalanceControl_VelocityTerm(Velocity);
	int32_t Target=-Effort*BALL_BALANCE_MOTOR_SIGN+
		BallBalanceControl_FeedForward(Reference);
	/*
	 * Velocity with the noise band removed, used ONLY for the friction-floor
	 * release test. The raw signal must not be used there: a still ball with a
	 * few mm/s of vision noise could read as "closing", which faded the floor
	 * away and left a command far below break-away -- a stalled ball that the
	 * loop believed was already arriving.
	 */
	int32_t QuietV=(BallBalanceControl_Abs(Velocity)<=
		BALL_BALANCE_VELOCITY_DEADBAND)?0:Velocity;

	/*
	 * Static-friction compensation. A raw command below break-away (33 steps
	 * from true level, probe-measured) cannot start the ball at all, so a
	 * displaced but stalled ball would sit there forever. The floor supplies
	 * enough tilt to break stiction.
	 *
	 * The floor FADES OUT with closing speed rather than switching off. Both rig
	 * failures on 2026-07-31 came from a discontinuity here. First a hard "off"
	 * above 4 mm/s dropped the command from 44 to ~14 steps mid-travel, below
	 * break-away, and the ball froze. Simply raising that threshold moved the
	 * cliff instead of removing it. Scaling the floor down as the ball speeds up
	 * keeps every command on the way in at or above break-away, while a ball
	 * with real momentum is progressively released so it is not driven through
	 * the setpoint -- which was the earlier oscillation.
	 */
	if(BallBalanceControl_Abs(Velocity)<BALL_BALANCE_FRICTION_MAX_V_0P1MM_S)
	{
		int32_t Floor=BALL_BALANCE_MIN_EFFECTIVE_STEP;
		int32_t Closing=0;
		int32_t Receding=0;

		/* Closing speed: how fast the ball is moving toward the setpoint. */
		if(Position>0&&QuietV<0)Closing=-QuietV;
		else if(Position<0&&QuietV>0)Closing=QuietV;

		/* Receding: moving AWAY from the setpoint under its own momentum. */
		if(Position>0&&QuietV>0)Receding=QuietV;
		else if(Position<0&&QuietV<0)Receding=-QuietV;

		/*
		 * A receding ball keeps the floor: it is being pushed back toward the
		 * setpoint, which is the one case where a large tilt is unambiguously
		 * right. Releasing it here was tried and is wrong -- with the floor gone,
		 * the position and damping terms cancel over part of the outbound range
		 * and the command fell to zero while the ball was still running away.
		 *
		 * The floor must NOT fade with receding speed the way it fades with
		 * closing speed, because the faster the ball escapes the more tilt it
		 * needs, not less. Only the closing fade below applies.
		 */

		/*
		 * Fade to ZERO by the time damping engages. An earlier attempt faded
		 * only down to break-away, which meant the floor never actually
		 * released: a ball 30 mm short and closing at 35 mm/s had a computed
		 * command of 0 (position and damping in balance) overridden to +42
		 * steps, still accelerating it into the setpoint. That is what overshot
		 * +50 and then oscillated on the long 100 mm leg; the short 50 mm leg
		 * never built enough speed to expose it.
		 *
		 * The fade holds full strength up to FRICTION_HOLD_V so a genuinely
		 * crawling ball keeps break-away authority and cannot freeze a few mm
		 * short, then decays to nothing by FRICTION_FADE_V where the damping
		 * term takes over the approach.
		 */
		if(Closing>BALL_BALANCE_FRICTION_HOLD_V_0P1MM_S)
		{
			int32_t Span=BALL_BALANCE_FRICTION_FADE_V_0P1MM_S-
				BALL_BALANCE_FRICTION_HOLD_V_0P1MM_S;
			int32_t Over=Closing-BALL_BALANCE_FRICTION_HOLD_V_0P1MM_S;

			if(Over>=Span)Floor=0;
			else Floor=Floor*(Span-Over)/Span;
		}

		/*
		 * Soft entry: near the deadband edge, ramp the floor DOWN toward
		 * break-away instead of applying its full value.
		 *
		 * The floor's own equilibrium is MIN_EFFECTIVE_STEP * PLANT_MM_PER_STEP
		 * (150 mm), so applying it to correct a few mm of error hurls the ball
		 * clear across the setpoint -- that was the -45/-55 mm limit cycle. But
		 * ramping down to ZERO is equally wrong: the ball then parks a few mm
		 * short because nothing can break stiction. So the ramp floor is
		 * break-away itself: always enough to move, never more than needed.
		 */
		if(Floor>BALL_BALANCE_BREAKAWAY_STEP&&
		   BALL_BALANCE_FRICTION_RAMP_SPAN>0)
		{
			int32_t Excess=BallBalanceControl_Abs(Position)-
				BALL_BALANCE_POSITION_DEADBAND;

			if(Excess<BALL_BALANCE_FRICTION_RAMP_SPAN)
			{
				int32_t Extra=Floor-BALL_BALANCE_BREAKAWAY_STEP;

				Floor=BALL_BALANCE_BREAKAWAY_STEP+
					Extra*Excess/BALL_BALANCE_FRICTION_RAMP_SPAN;
			}
		}

		/*
		 * While the ball recedes, add the damping term ON TOP of the floor
		 * instead of letting the floor swallow it.
		 *
		 * The floor is applied below as a minimum MAGNITUDE, so on its own it
		 * caps the command: a ball 5 mm past the setpoint got the same tilt at
		 * 40 mm/s as at standstill, and the faster it escaped the less relative
		 * authority it met. Adding the damping magnitude restores "faster escape
		 * gets more tilt" without weakening the stiction floor a stalled ball
		 * depends on.
		 */
		if(Receding>0)
			Floor+=BallBalanceControl_Abs(
				BallBalanceControl_VelocityTerm(QuietV));

		if(Position>BALL_BALANCE_POSITION_DEADBAND&&Target>-Floor)
			Target=-Floor;
		if(Position<-BALL_BALANCE_POSITION_DEADBAND&&Target<Floor)
			Target=Floor;
	}

	/*
	 * Clamp about level, then shift into absolute driver steps. Everything above
	 * reasons in tilt-from-level, which is the frame the measurements are in;
	 * only this last line deals in the driver's absolute coordinate. Clamping
	 * before the shift keeps the reachable tilt symmetric about level rather
	 * than about absolute 0.
	 */
	Target=BallBalanceControl_Clamp(Target,
		-BALL_BALANCE_MAX_NEGATIVE_TILT_STEP,
		BALL_BALANCE_MAX_POSITIVE_TILT_STEP);
	return Target+BALL_BALANCE_LEVEL_TRIM_STEP;
}

void BallBalanceControl_Reset(BallBalanceControlState *State)
{
	if(State==0)return;
	State->integral_0p1mm_ms=0;
}

int32_t BallBalanceControl_Target(int16_t X_0p1mm,
	int16_t V_0p1mm_s,int16_t Reference_0p1mm)
{
	return BallBalanceControl_Compute(
		(int32_t)X_0p1mm-(int32_t)Reference_0p1mm,(int32_t)V_0p1mm_s,
		(int32_t)Reference_0p1mm);
}

int32_t BallBalanceControl_Update(BallBalanceControlState *State,
	int16_t X_0p1mm,int16_t V_0p1mm_s,int16_t Reference_0p1mm,
	uint32_t DeltaMs)
{
	(void)State;    /* integral reserved for a later tuning stage */
	(void)DeltaMs;
	return BallBalanceControl_Compute(
		(int32_t)X_0p1mm-(int32_t)Reference_0p1mm,(int32_t)V_0p1mm_s,
		(int32_t)Reference_0p1mm);
}

int32_t BallBalanceControl_Slew(int32_t Current,int32_t Target)
{
	int32_t Delta=Target-Current;

	Delta=BallBalanceControl_Clamp(Delta,
		-BALL_BALANCE_MAX_STEP_CHANGE,
		BALL_BALANCE_MAX_STEP_CHANGE);
	return Current+Delta;
}
