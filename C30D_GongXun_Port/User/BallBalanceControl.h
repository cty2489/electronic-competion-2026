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
/*
 * -6 rather than the measured 0: a deliberate bias toward -x. The stiction band
 * probe read symmetric (+/-30 holds, +/-36 rolls), but the rig is not: the ball
 * kept settling at -40/-45 mm short of the -50 mm hold while the +x leg had
 * authority to spare (2026-08-01). Went -3 first, which helped but not enough.
 *
 * Every command shifts this many steps negative, so -x moves gain that much
 * authority and +x moves lose it. This is the single number to adjust when the
 * two legs need trading off; push it further negative if -50 mm still falls
 * short, back toward 0 if +50 mm starts under-reaching.
 */
#define BALL_BALANCE_LEVEL_TRIM_STEP         (-6)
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
 * Settle zone, and the accuracy floor of the whole loop.
 *
 * Widened 3 -> 6 mm because of a hard physical limit, not by preference: the
 * smallest tilt that can start the ball is break-away (36 steps), whose
 * equilibrium is 36 * PLANT_MM_PER_STEP = 108 mm away. So ANY correction that
 * moves the ball at all aims it 108 mm off, and for errors of a few mm the ball
 * must cross the setpoint before the next vision frame can react. That is the
 * -45/-55 mm hunting: not a tuning error, but the loop trying to correct errors
 * smaller than its own minimum controllable step.
 *
 * Declining to act inside 6 mm is therefore strictly better than hunting: the
 * ball parks where stiction holds it. Still well inside the +/-10 mm required by
 * requirement 3, but the margin is thin -- to do better, reduce mechanical
 * friction so break-away falls. At 15 steps the minimum controllable move is
 * 45 mm and this whole trade-off largely disappears.
 *
 * MUST stay below BALL_BALANCE_REACH_TOL_0P1MM (100). Setting the two equal made
 * the position term vanish exactly at the tolerance edge, parking the ball
 * 10 mm short while the state machine latched "arrived".
 */
#define BALL_BALANCE_POSITION_DEADBAND       60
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
 * The fade must not drop the command below break-away anywhere in the crawling
 * range, or the ball stalls, stiction hands the full floor back, and it starts
 * again -- the walk-stall-walk seen at -35 mm on 2026-08-01. With the previous
 * 8/25 mm/s window a ball crawling in at 15 mm/s was left holding 29 steps
 * against a break-away of 36.
 *
 * Window is 20 -> 35 mm/s, narrowed from 20/60.
 *
 * 20/60 fixed the stall but broke the SHORT leg, and the asymmetry is the clue:
 * requirement 3 travels 50 mm outbound (from the origin) but 100 mm on the
 * return, so the outbound leg peaks at a much lower speed. A fade edge at
 * 60 mm/s sat above that peak entirely, so the short leg kept full break-away
 * tilt all the way in and was driven past the setpoint, while the fast return
 * leg had already crossed the edge and behaved as before.
 *
 * The fade edge must therefore sit BELOW the slow leg's peak speed, while HOLD_V
 * stays above the crawl speeds where a stalled ball needs full authority. That
 * is what this narrower window does: the floor still carries a creeping ball,
 * but any ball with real speed is handed to the damping term.
 */
#define BALL_BALANCE_FRICTION_HOLD_V_0P1MM_S 200
#define BALL_BALANCE_FRICTION_FADE_V_0P1MM_S 350
/*
 * Outer gate: above this closing speed the floor is disabled outright. Kept
 * above FADE_V so the linear fade, not this gate, shapes the command.
 */
#define BALL_BALANCE_FRICTION_MAX_V_0P1MM_S  500
/*
 * Error span over which the friction floor ramps from break-away up to its full
 * value, measured outward from the edge of the deadband.
 *
 * The ramp now starts AT break-away rather than at zero, which is what makes it
 * safe to enable. Both previous settings were wrong in opposite ways:
 *
 *   span 30, ramping from 0  -- a ball 4 mm out got less than break-away and
 *     simply parked there (the ball settling at -45 mm short of -50 mm).
 *   span 0, no ramp at all   -- a ball 4 mm out got the full 50-step floor,
 *     whose equilibrium is 150 mm away, so the correction for a 4 mm error threw
 *     the ball right across the setpoint: the -45/-55 mm limit cycle.
 *
 * Ramping between break-away and the floor satisfies both: every error outside
 * the deadband commands enough tilt to move the ball, but a nearly-arrived ball
 * gets the gentlest tilt that can still move it. 15 mm to reach full authority.
 */
#define BALL_BALANCE_FRICTION_RAMP_SPAN      150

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
