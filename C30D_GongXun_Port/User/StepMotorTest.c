#include "stm32f4xx.h"
#include "stm32f4xx_gpio.h"
#include "stm32f4xx_rcc.h"
#include "Delay.h"
#include "OLED.h"
#include "StepMotor.h"
#include "StepMotorTest.h"

/*
 * Stiction / tilt-authority probe.
 *
 * Why this exists: with the ball at the origin and a -50 mm setpoint, the
 * controller already saturates at -15 steps (BALL_BALANCE_MAX_NEGATIVE_TILT_
 * STEP) yet the ball does not roll. That says +/-15 steps is not enough tilt to
 * break stiction, not that the control logic is wrong. This probe measures the
 * real break-away step count so the limit and the friction floor can be set
 * from data instead of guessed.
 *
 * Deliberately NOT calling StepMotor_ZeroHere(): BallBalanceTest_Run() treats
 * the driver's power-on level as absolute 0, so keeping the same frame here
 * makes the measured threshold directly reusable as a controller step limit.
 *
 * Procedure: place the ball at the rod centre, press PE0 to apply the next
 * (larger) tilt, and watch. The first magnitude that makes the ball roll on its
 * own is the break-away threshold. Re-centre the ball between presses. Power
 * cycle to abort.
 */
#define STEP_MOTOR_TEST_ID           1U
#define STEP_MOTOR_TEST_SPEED_RPM    20U
#define STEP_MOTOR_TEST_ACC          80U

/*
 * Absolute driver positions to test, ALTERNATING OUTWARD from 0 in growing
 * magnitude.
 *
 * What is being measured is the STICTION BAND: the contiguous span of absolute
 * commands in which a ball at rest stays at rest. Its midpoint is true level
 * (BALL_BALANCE_LEVEL_TRIM_STEP) and its half-width is break-away
 * (BALL_BALANCE_BREAKAWAY_STEP). Both had been derived from a probe whose +x
 * ramp started at 28 -- already past break-away -- so 28 was only an upper bound
 * and every constant downstream of it rested on a guess. Requirement 3 now leads
 * with the +x leg and will not start at all, which is that error surfacing.
 *
 * Growing outward from 0 rather than sweeping in from an extreme keeps the tilt
 * no larger than the measurement needs: the first magnitude that rolls the ball
 * in each direction IS that edge of the band, and nothing beyond it is applied.
 * A sweep starting at -60 would fling the ball to the rail end on its first few
 * readings for no information gained.
 *
 * The sign convention makes no assumption about where level sits -- if level is
 * offset far enough, small commands of BOTH signs can lie on the same side of it
 * and roll the ball the same way. That is a valid reading, not a fault; record
 * the direction seen at every step and the band falls out of the data.
 */
static const int16_t StepMotorTest_Ramp[]=
	{-6,6,-12,12,-18,18,-24,24,-30,30,
	 -36,36,-44,44,-52,52,-60,60};
#define STEP_MOTOR_TEST_RAMP_COUNT \
	(sizeof(StepMotorTest_Ramp)/sizeof(StepMotorTest_Ramp[0]))

static void StepMotorTest_KeyInit(void)
{
	GPIO_InitTypeDef GPIO_InitStructure;

	RCC_AHB1PeriphClockCmd(RCC_AHB1Periph_GPIOE,ENABLE);
	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_0;
	GPIO_InitStructure.GPIO_Mode=GPIO_Mode_IN;
	GPIO_InitStructure.GPIO_Speed=GPIO_Speed_50MHz;
	GPIO_InitStructure.GPIO_OType=GPIO_OType_PP;
	GPIO_InitStructure.GPIO_PuPd=GPIO_PuPd_UP;
	GPIO_Init(GPIOE,&GPIO_InitStructure);
}

static void StepMotorTest_WaitKey(void)
{
	while(GPIO_ReadInputDataBit(GPIOE,GPIO_Pin_0)!=RESET)Delay_ms(5);
	Delay_ms(25);
	while(GPIO_ReadInputDataBit(GPIOE,GPIO_Pin_0)==RESET)Delay_ms(5);
	Delay_ms(25);
}

static void StepMotorTest_ShowStep(int16_t Step)
{
	char Line[17];
	uint16_t Magnitude=(uint16_t)(Step<0?-Step:Step);

	Line[0]='S';Line[1]='T';Line[2]='E';Line[3]='P';Line[4]=':';
	Line[5]=Step<0?'-':'+';
	Line[6]=(char)('0'+Magnitude/100U%10U);
	Line[7]=(char)('0'+Magnitude/10U%10U);
	Line[8]=(char)('0'+Magnitude%10U);
	Line[9]=' ';Line[10]='S';Line[11]='T';Line[12]='P';
	Line[13]=' ';Line[14]=' ';Line[15]=' ';
	Line[16]='\0';
	OLED_ShowString(2,1,Line);
}

static void StepMotorTest_ShowIndex(uint8_t Index,uint8_t Total)
{
	char Line[17];

	Line[0]='N';Line[1]='O';Line[2]='.';
	Line[3]=(char)('0'+(Index+1U)/10U);
	Line[4]=(char)('0'+(Index+1U)%10U);
	Line[5]='/';
	Line[6]=(char)('0'+Total/10U);
	Line[7]=(char)('0'+Total%10U);
	Line[8]=' ';Line[9]='P';Line[10]='E';Line[11]='0';
	Line[12]='=';Line[13]='N';Line[14]='X';Line[15]='T';
	Line[16]='\0';
	OLED_ShowString(4,1,Line);
}

void StepMotorTest_Run(void)
{
	const uint8_t ID=STEP_MOTOR_TEST_ID;
	uint8_t Index;

	SystemCoreClockUpdate();
	StepMotorTest_KeyInit();
	OLED_Init();

	OLED_Clear();
	OLED_ShowString(1,1,"STICTION BAND   ");
	OLED_ShowString(2,1,"+/-6 OUT TO +/-60");
	OLED_ShowString(3,1,"NOTE -X/HOLD/+X ");
	OLED_ShowString(4,1,"PRESS PE0       ");

	StepMotor_Init();
	StepMotor_Enable(ID);
	Delay_ms(20);
	StepMotor_MoveAbsolute(ID,0,
		STEP_MOTOR_TEST_SPEED_RPM,STEP_MOTOR_TEST_ACC);
	Delay_ms(20);
	StepMotorTest_WaitKey();

	/*
	 * Return to absolute 0 before every reading so the ball is released from
	 * rest. 0 is not true level, but it is known to sit inside the stiction band
	 * -- the balance task relies on the ball holding still near the origin long
	 * enough to latch three consecutive frames -- so the ball stays where it is
	 * placed. If it will NOT stay at 0, that is itself the finding: it means
	 * level is offset by more than break-away, and the sweep should be re-based.
	 */
	for(Index=0U;Index<(uint8_t)STEP_MOTOR_TEST_RAMP_COUNT;Index++)
	{
		int16_t Step=StepMotorTest_Ramp[Index];

		StepMotor_MoveAbsolute(ID,0,
			STEP_MOTOR_TEST_SPEED_RPM,STEP_MOTOR_TEST_ACC);
		OLED_ShowString(1,1,"LEVEL - RECENTER");
		StepMotorTest_ShowStep(Step);
		OLED_ShowString(3,1,"NEXT TILT ABOVE ");
		StepMotorTest_ShowIndex(Index,
			(uint8_t)STEP_MOTOR_TEST_RAMP_COUNT);
		StepMotorTest_WaitKey();

		StepMotor_MoveAbsolute(ID,Step,
			STEP_MOTOR_TEST_SPEED_RPM,STEP_MOTOR_TEST_ACC);
		OLED_ShowString(1,1,"TILT APPLIED    ");
		OLED_ShowString(3,1,"-X / HOLD / +X ?");
		StepMotorTest_WaitKey();
	}

	StepMotor_MoveAbsolute(ID,0,
		STEP_MOTOR_TEST_SPEED_RPM,STEP_MOTOR_TEST_ACC);
	Delay_ms(500);
	StepMotor_Stop(ID);
	OLED_ShowString(1,1,"PROBE DONE      ");
	OLED_ShowString(2,1,"BAND MIDPOINT   ");
	OLED_ShowString(3,1,"= TRUE LEVEL    ");
	OLED_ShowString(4,1,"HALFWIDTH=BRKAWY");

	while(1)Delay_ms(50);
}
