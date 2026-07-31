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
 * Negative steps tilt toward -x, matching task 1's first leg.
 *
 * Fine sweep in 2-step increments. The first probe jumped 30 -> 40, so all it
 * established was that break-away lies somewhere in (30,40]; every controller
 * constant since has been derived from the pessimistic end of that interval,
 * and the ball kept alternating between stalling and overshooting because the
 * "can start" and "will not overshoot" bounds are only a few steps apart. This
 * resolves break-away to within 2 steps so those bounds stop overlapping.
 */
static const int16_t StepMotorTest_Ramp[]=
	{28,30,32,34,36,38,40,42,44,48};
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
	uint8_t Pass;

	SystemCoreClockUpdate();
	StepMotorTest_KeyInit();
	OLED_Init();

	OLED_Clear();
	OLED_ShowString(1,1,"PROBE 28-48 BIDI");
	OLED_ShowString(2,1,"PASS1 -X PASS2+X");
	OLED_ShowString(3,1,"LEVEL = ABS 0   ");
	OLED_ShowString(4,1,"PRESS PE0       ");

	StepMotor_Init();
	StepMotor_Enable(ID);
	Delay_ms(20);
	StepMotor_MoveAbsolute(ID,0,
		STEP_MOTOR_TEST_SPEED_RPM,STEP_MOTOR_TEST_ACC);
	Delay_ms(20);
	StepMotorTest_WaitKey();

	/*
	 * Both directions, because the rig behaves asymmetrically: the -x leg
	 * reaches its setpoint while the +x leg overshoots or stalls. If break-away
	 * differs between directions (a slightly out-of-level base, one-sided
	 * linkage backlash, uneven rail wear all do this), then symmetric
	 * controller constants must fail on one side whatever their value. Pass 1
	 * tilts toward -x, pass 2 toward +x.
	 */
	for(Pass=0U;Pass<2U;Pass++)
	{
		for(Index=0U;Index<(uint8_t)STEP_MOTOR_TEST_RAMP_COUNT;Index++)
		{
			int16_t Magnitude=StepMotorTest_Ramp[Index];
			int16_t Step=(Pass==0U)?(int16_t)(-Magnitude):Magnitude;

			/*
			 * Level first, and hold there while the ball is re-centred.
			 * Without this the platform stays tilted from the previous step,
			 * so the ball starts creeping before the next tilt is applied and
			 * the reading is contaminated -- every step would look like it
			 * rolled.
			 */
			OLED_ShowString(1,1,"LEVEL - RECENTER");
			OLED_ShowString(3,1,"PE0 WHEN READY  ");
			StepMotorTest_ShowIndex(Index,
				(uint8_t)STEP_MOTOR_TEST_RAMP_COUNT);
			StepMotor_MoveAbsolute(ID,0,
				STEP_MOTOR_TEST_SPEED_RPM,STEP_MOTOR_TEST_ACC);
			StepMotorTest_ShowStep(Step);
			StepMotorTest_WaitKey();

			OLED_ShowString(1,1,(Pass==0U)?
				"TILT TOWARD -X  ":"TILT TOWARD +X  ");
			OLED_ShowString(3,1,"ROLLING ?       ");
			StepMotor_MoveAbsolute(ID,Step,
				STEP_MOTOR_TEST_SPEED_RPM,STEP_MOTOR_TEST_ACC);
			StepMotorTest_WaitKey();
		}

		if(Pass==0U)
		{
			StepMotor_MoveAbsolute(ID,0,
				STEP_MOTOR_TEST_SPEED_RPM,STEP_MOTOR_TEST_ACC);
			OLED_ShowString(1,1,"PASS 1 (-X) END ");
			OLED_ShowString(2,1,"NOW +X DIRECTION");
			OLED_ShowString(3,1,"NOTE -X RESULT  ");
			OLED_ShowString(4,1,"PE0 TO GO ON    ");
			StepMotorTest_WaitKey();
		}
	}

	StepMotor_MoveAbsolute(ID,0,
		STEP_MOTOR_TEST_SPEED_RPM,STEP_MOTOR_TEST_ACC);
	Delay_ms(500);
	StepMotor_Stop(ID);
	OLED_ShowString(1,1,"PROBE DONE      ");
	OLED_ShowString(2,1,"MOTOR AT ZERO   ");
	OLED_ShowString(3,1,"NOTE BOTH DIRS  ");
	OLED_ShowString(4,1,"-X AND +X STEP  ");

	while(1)Delay_ms(50);
}
