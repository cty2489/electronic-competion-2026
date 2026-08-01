#ifndef __BALL_BALANCE_CONTROL_H
#define __BALL_BALANCE_CONTROL_H

#include <stdint.h>

/*
 * Vision outer loop -> stepper absolute-position target (steps about the
 * driver's power-on level, where absolute 0 == level).
 *
 * Direction verified on the rig (2026): a NEGATIVE absolute command raises
 * the right end and drives the ball toward -x; a POSITIVE command raises the
 * left end and drives the ball toward +x. The restoring command therefore
 * OPPOSES both the position error and the measured velocity:
 *
 *     command = -( Kp*(x - reference) + Kd*v )   [then friction floor + clamp]
 *
 * x/reference are 0.1 mm, v is 0.1 mm/s. The controller is reference-aware so
 * the same law serves task 1 (moving setpoint) and the arbitrary-hold task.
 */
/*
 * Mechanical level trim, in absolute driver steps.
 *
 * ZERO: absolute 0 IS true level, measured 2026-08-01 by sweeping absolute
 * commands outward from 0 in both directions and recording where a ball at rest
 * starts to roll. The stiction band came out symmetric -- +/-30 holds, +/-36
 * rolls -- so its midpoint, i.e. true level, is 0.
 *
 * This supersedes -8, which came from a probe whose +x ramp began at 28 with the
 * ball already rolling; 28 was only an upper bound on break-away, so the
 * midpoint derived from it was biased negative. That bias is what broke
 * requirement 3 once the +x leg went first: it shifted every command 8 steps
 * negative, leaving the +x start at only +36 absolute -- exactly at break-away,
 * so the ball would not start -- while -x got +16 steps of margin at -52.
 *
 * Kept as a named constant rather than deleted: the trim is a property of the
 * mechanism and will be non-zero again after any re-seating. Re-measure with
 * StepMotorTest_Run() whenever the mechanics are disturbed.
 */
#define BALL_BALANCE_LEVEL_TRIM_STEP         (0)
/*
 * Measured plant gain: mm of resting ball travel per step of tilt from level.
 * From the probe's sustained-tilt equilibria -- tilt 30 -> 69 mm, 32 -> 95,
 * 36 -> 106, +36 -> +108 -- i.e. ~3 mm/step, consistent to about 5%.
 *
 * This one number sets both the position gain (its reciprocal) and the
 * feed-forward standing tilt, so re-measuring the mechanism means changing it
 * here only. It is in the header because it is a physical property of the rig,
 * not a tuning knob.
 */
#define BALL_BALANCE_PLANT_MM_PER_STEP       3
#define BALL_BALANCE_MOTOR_SIGN              (1)
/*
 * Tilt authority. Raised 50 -> 60 so the clamp sits clear of the friction floor
 * (50): with the two equal, every command outside the deadband was pinned at the
 * clamp and the position term had no room to act at all.
 */
#define BALL_BALANCE_MAX_NEGATIVE_TILT_STEP  60
#define BALL_BALANCE_MAX_POSITIVE_TILT_STEP  60
#define BALL_BALANCE_MAX_STEP_CHANGE         18
/*
 * Settle zone MUST stay well inside BALL_BALANCE_REACH_TOL_0P1MM (100). Setting
 * the two equal was a mistake: at 10 mm short of the setpoint the position term
 * vanished, so the controller quit pushing exactly at the tolerance edge and the
 * ball parked there -- observed on 2026-08-01 as reaching only +40 mm on the way
 * to +50 mm, and the state machine latched "arrived" at the same instant. 3 mm
 * leaves the loop 7 mm of authority to work with before arrival latches.
 */
#define BALL_BALANCE_POSITION_DEADBAND       30
/*
 * Velocity deadband cut 20 -> 5 mm/s. At 20 it left a dead gap that drove the
 * +50 mm hunting: inside the position deadband the position term is 0 by design,
 * so damping is the only term left, and it too was silent below 20 mm/s. A ball
 * drifting through the setpoint at 15 mm/s therefore met zero command, coasted
 * out the far side, and was hit with the full friction floor -- a tilt that
 * probe data shows relocates the ball 70 mm or more. Damping must stay awake
 * inside the settle zone; 5 mm/s is just above vision velocity noise.
 */
#define BALL_BALANCE_VELOCITY_DEADBAND       50
/*
 * Break-away from true level, measured symmetric in both directions: +/-30 holds
 * a resting ball, +/-36 rolls it, so break-away lies in (30,36]. Using the upper
 * end because it is the magnitude actually observed to roll.
 */
#define BALL_BALANCE_BREAKAWAY_STEP          36
/*
 * Friction floor at ~1.4x break-away.
 *
 * Sized to reproduce the command magnitude that empirically worked: before the
 * trim was corrected, the -x leg was commanded 52 absolute and reached its
 * setpoint within ~0.2 mm, while the +x leg at 36 could not start. With the trim
 * now 0 both directions receive this value, so both get the authority that only
 * -x used to have. Stiction also varies along the rod -- the ball has stalled
 * part-way at lower floors -- so margin over the centre-of-rod measurement is
 * needed rather than optional.
 *
 * The floor is still a pulse, released by FRICTION_FADE_V once the ball rolls,
 * so this magnitude is applied only to break stiction, not held all the way in.
 */
#define BALL_BALANCE_MIN_EFFECTIVE_STEP      50
/*
 * Friction-floor fade window, in closing speed. Full floor at or below HOLD_V;
 * zero at or above FADE_V, where damping owns the approach.
 *
 * The floor is a KICK, not a bias, and this window is why.
 *
 * The plant makes these two facts unavoidable: break-away needs >=33 steps, and
 * a sustained 33 steps parks the ball ~99 mm out. So the smallest tilt that can
 * start the ball is already too large to hold for any error under 100 mm -- hold
 * it and the ball must overshoot. The floor therefore has to be released as soon
 * as the ball is genuinely moving, handing control to the (now correctly scaled)
 * position term, which asks only error/3 steps and has a matching equilibrium.
 *
 * Hold to 8 mm/s so a crawling ball keeps break-away authority, then release by
 * 25 mm/s. An earlier 5/20 window failed only because Kp was 2.1x too high at
 * the time, so what the floor handed over was still an overshooting command.
 */
#define BALL_BALANCE_FRICTION_HOLD_V_0P1MM_S 80
#define BALL_BALANCE_FRICTION_FADE_V_0P1MM_S 250
/*
 * Outer gate: above this closing speed the floor is disabled outright. Kept
 * above FADE_V so the linear fade, not this gate, shapes the command.
 */
#define BALL_BALANCE_FRICTION_MAX_V_0P1MM_S  500
/*
 * Error span over which the friction floor ramps in past the deadband. Keeps a
 * marginally-displaced ball from getting a break-away kick that would move it
 * far more than its own error.
 *
 * Cut 10 -> 3 mm. At 10 mm the ramp opened a no-response band: a ball parked
 * 10-20 mm out got a floor below break-away and simply sat there, then crossing
 * 20 mm handed it the full floor at once -- a 100 mm move to correct a 20 mm
 * error, straight into the opposite overshoot. Reaching full authority by 6 mm
 * of error keeps the correction available while the error is still small.
 */
#define BALL_BALANCE_FRICTION_RAMP_SPAN      30

typedef struct
{
	int32_t integral_0p1mm_ms;   /* reserved; unused while integral disabled */
}BallBalanceControlState;

void BallBalanceControl_Reset(BallBalanceControlState *State);
int32_t BallBalanceControl_Target(int16_t X_0p1mm,
	int16_t V_0p1mm_s,int16_t Reference_0p1mm);
int32_t BallBalanceControl_Update(BallBalanceControlState *State,
	int16_t X_0p1mm,int16_t V_0p1mm_s,int16_t Reference_0p1mm,
	uint32_t DeltaMs);
int32_t BallBalanceControl_Slew(int32_t Current,int32_t Target);

#endif
