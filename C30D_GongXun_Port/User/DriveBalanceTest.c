#include "DriveBalanceTest.h"

#ifndef DRIVE_BALANCE_HOST_TEST
#include "stm32f4xx.h"
#include "stm32f4xx_gpio.h"
#include "stm32f4xx_rcc.h"
#include "Delay.h"
#include "OLED.h"
#include "DCMotor.h"
#include "WheelEncoder.h"
#include "BallVision.h"
#include "BallVisionUart.h"
#include "StepMotor.h"
#include "BallBalanceControl.h"
#include "BallBalanceTest.h"
#endif

/*
 * Speed profile, shared by the firmware and the host tests.
 *
 * Trapezoid: linear ramp up, constant cruise, linear ramp down. The ramps are
 * the reason the ball stays put -- see DRIVE_BALANCE_RAMP_MS.
 */
uint32_t DriveBalance_ProfileTotalMs(void)
{
	return (uint32_t)DRIVE_BALANCE_RAMP_MS+DRIVE_BALANCE_CRUISE_MS+
		DRIVE_BALANCE_RAMP_MS;
}

DriveBalanceState DriveBalance_ProfileState(uint32_t ElapsedMs)
{
	if(ElapsedMs<DRIVE_BALANCE_RAMP_MS)return DRIVE_BALANCE_RAMP_UP;
	if(ElapsedMs<(uint32_t)DRIVE_BALANCE_RAMP_MS+DRIVE_BALANCE_CRUISE_MS)
		return DRIVE_BALANCE_CRUISE;
	if(ElapsedMs<DriveBalance_ProfileTotalMs())
		return DRIVE_BALANCE_RAMP_DOWN;
	return DRIVE_BALANCE_DONE;
}

int32_t DriveBalance_ProfileSpeed(uint32_t ElapsedMs)
{
	uint32_t RampDownStart=
		(uint32_t)DRIVE_BALANCE_RAMP_MS+DRIVE_BALANCE_CRUISE_MS;

	if(ElapsedMs<DRIVE_BALANCE_RAMP_MS)
		return (int32_t)((uint32_t)DRIVE_BALANCE_DRIVE_SPEED_MMPS*
			ElapsedMs/DRIVE_BALANCE_RAMP_MS);
	if(ElapsedMs<RampDownStart)return DRIVE_BALANCE_DRIVE_SPEED_MMPS;
	if(ElapsedMs<DriveBalance_ProfileTotalMs())
	{
		uint32_t Remaining=DriveBalance_ProfileTotalMs()-ElapsedMs;

		return (int32_t)((uint32_t)DRIVE_BALANCE_DRIVE_SPEED_MMPS*
			Remaining/DRIVE_BALANCE_RAMP_MS);
	}
	return 0;
}

#ifndef DRIVE_BALANCE_HOST_TEST

/*
 * Wheel speed PI, same structure and constants as the verified line-track
 * baseline. Duplicated rather than shared because those helpers are static
 * inside DCMotorTest.c, and requirement 2's baseline must not be disturbed to
 * expose them.
 */
#define DRIVE_BALANCE_ENCODER_COUNTS_PER_REV 1500.0f
#define DRIVE_BALANCE_WHEEL_CIRCUMFERENCE_M  0.2042035f
#define DRIVE_BALANCE_NOMINAL_PERIOD_S       0.002f
#define DRIVE_BALANCE_FILTER_TIME_S          0.030f
#define DRIVE_BALANCE_PI_KP                  3000.0f
#define DRIVE_BALANCE_PI_KI                  80.0f
#define DRIVE_BALANCE_PWM_STATIC             1200.0f
#define DRIVE_BALANCE_PWM_PER_MPS            8000.0f
#define DRIVE_BALANCE_PI_LIMIT               1800.0f
#define DRIVE_BALANCE_PWM_MAX                7000.0f

/* Left wheel is logical B on physical port B, right is logical C on physical
 * port A with an inverted sign. Same mapping as the line-track task, which is
 * the rig-verified one (CLAUDE.md 5.1). */
#define DRIVE_BALANCE_LEFT_PHYSICAL          DCMotor_B
#define DRIVE_BALANCE_LEFT_SIGN              (1)
#define DRIVE_BALANCE_RIGHT_PHYSICAL         DCMotor_A
#define DRIVE_BALANCE_RIGHT_SIGN             (-1)
#define DRIVE_BALANCE_LEFT_ENCODER           DCMotor_B
#define DRIVE_BALANCE_RIGHT_ENCODER          DCMotor_A

typedef struct
{
	float FilteredSpeed;
	float Integral;
}DriveBalanceSpeedPI;

static DriveBalanceSpeedPI DriveBalance_LeftPI;
static DriveBalanceSpeedPI DriveBalance_RightPI;

static uint32_t DriveBalance_NowMs;
static uint32_t DriveBalance_LastCycle;
static uint32_t DriveBalance_CycleRemainder;
static uint32_t DriveBalance_CyclesPerMs;

static int32_t DriveBalance_Abs(int32_t Value)
{
	return Value<0?-Value:Value;
}

static float DriveBalance_ClampFloat(float Value,float Minimum,float Maximum)
{
	if(Value<Minimum)return Minimum;
	if(Value>Maximum)return Maximum;
	return Value;
}

static void DriveBalance_KeyInit(void)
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

static uint8_t DriveBalance_KeyDown(void)
{
	return (GPIO_ReadInputDataBit(GPIOE,GPIO_Pin_0)==RESET)?1U:0U;
}

static void DriveBalance_WaitKey(void)
{
	while(!DriveBalance_KeyDown())Delay_ms(5);
	Delay_ms(25);
	while(DriveBalance_KeyDown())Delay_ms(5);
	Delay_ms(25);
}

static void DriveBalance_ClockInit(void)
{
	CoreDebug->DEMCR|=CoreDebug_DEMCR_TRCENA_Msk;
	DWT->CYCCNT=0;
	DWT->CTRL|=DWT_CTRL_CYCCNTENA_Msk;
	DriveBalance_NowMs=0;
	DriveBalance_LastCycle=0;
	DriveBalance_CycleRemainder=0;
	DriveBalance_CyclesPerMs=SystemCoreClock/1000U;
}

static uint32_t DriveBalance_ClockReadMs(void)
{
	uint32_t CurrentCycle=DWT->CYCCNT;
	uint32_t Delta=(uint32_t)(CurrentCycle-DriveBalance_LastCycle);

	DriveBalance_LastCycle=CurrentCycle;
	DriveBalance_CycleRemainder+=Delta;
	while(DriveBalance_CycleRemainder>=DriveBalance_CyclesPerMs)
	{
		DriveBalance_CycleRemainder-=DriveBalance_CyclesPerMs;
		DriveBalance_NowMs++;
	}
	return DriveBalance_NowMs;
}

static void DriveBalance_SpeedPIReset(void)
{
	DriveBalance_LeftPI.FilteredSpeed=0.0f;
	DriveBalance_LeftPI.Integral=0.0f;
	DriveBalance_RightPI.FilteredSpeed=0.0f;
	DriveBalance_RightPI.Integral=0.0f;
}

static int32_t DriveBalance_SpeedPICalc(DriveBalanceSpeedPI *State,
	int32_t TargetSpeedMMPS,int16_t EncoderDelta,float SamplePeriodS)
{
	float TargetSpeed;
	float RawSpeed;
	float FilterAlpha;
	float Error;
	float FeedForward;
	float Output;
	uint8_t AllowIntegral;

	if(TargetSpeedMMPS<=0)
	{
		State->FilteredSpeed=0.0f;
		State->Integral=0.0f;
		return 0;
	}
	if(SamplePeriodS<=0.0f)SamplePeriodS=DRIVE_BALANCE_NOMINAL_PERIOD_S;

	TargetSpeed=(float)TargetSpeedMMPS/1000.0f;
	RawSpeed=(float)EncoderDelta*DRIVE_BALANCE_WHEEL_CIRCUMFERENCE_M/
		(DRIVE_BALANCE_ENCODER_COUNTS_PER_REV*SamplePeriodS);
	FilterAlpha=SamplePeriodS/
		(DRIVE_BALANCE_FILTER_TIME_S+SamplePeriodS);
	State->FilteredSpeed+=FilterAlpha*(RawSpeed-State->FilteredSpeed);
	Error=TargetSpeed-State->FilteredSpeed;
	FeedForward=DRIVE_BALANCE_PWM_STATIC+
		DRIVE_BALANCE_PWM_PER_MPS*TargetSpeed;
	Output=FeedForward+DRIVE_BALANCE_PI_KP*Error+State->Integral;

	AllowIntegral=(Output>=0.0f&&Output<=DRIVE_BALANCE_PWM_MAX)||
		(Output>DRIVE_BALANCE_PWM_MAX&&Error<0.0f)||
		(Output<0.0f&&Error>0.0f);
	if(AllowIntegral)
	{
		float IntegralScale=SamplePeriodS/DRIVE_BALANCE_NOMINAL_PERIOD_S;

		IntegralScale=DriveBalance_ClampFloat(IntegralScale,0.25f,5.0f);
		State->Integral+=DRIVE_BALANCE_PI_KI*Error*IntegralScale;
		State->Integral=DriveBalance_ClampFloat(State->Integral,
			-DRIVE_BALANCE_PI_LIMIT,DRIVE_BALANCE_PI_LIMIT);
	}

	Output=FeedForward+DRIVE_BALANCE_PI_KP*Error+State->Integral;
	Output=DriveBalance_ClampFloat(Output,0.0f,DRIVE_BALANCE_PWM_MAX);
	return (int32_t)Output;
}

static void DriveBalance_SetWheels(int32_t LeftPWM,int32_t RightPWM)
{
	DCMotor_SetPWM(DRIVE_BALANCE_LEFT_PHYSICAL,
		DRIVE_BALANCE_LEFT_SIGN*LeftPWM);
	DCMotor_SetPWM(DRIVE_BALANCE_RIGHT_PHYSICAL,
		DRIVE_BALANCE_RIGHT_SIGN*RightPWM);
}

static void DriveBalance_StopWheels(void)
{
	DriveBalance_SetWheels(0,0);
	DCMotor_CoastAll();
	DriveBalance_SpeedPIReset();
}

static void DriveBalance_LevelRail(int32_t *Command)
{
	StepMotor_MoveAbsolute(BALL_BALANCE_MOTOR_ID,
		BALL_BALANCE_LEVEL_TRIM_STEP,
		BALL_BALANCE_MOTOR_SPEED_RPM,BALL_BALANCE_MOTOR_ACC);
	*Command=BALL_BALANCE_LEVEL_TRIM_STEP;
}

static void DriveBalance_FormatX(char *Line,int16_t Value)
{
	uint32_t Magnitude=(uint32_t)DriveBalance_Abs(Value);
	uint8_t Index;

	if(Magnitude>9999U)Magnitude=9999U;
	Line[0]='X';Line[1]=':';
	Line[2]=Value<0?'-':'+';
	Line[3]=(char)('0'+Magnitude/1000U);
	Line[4]=(char)('0'+Magnitude/100U%10U);
	Line[5]=(char)('0'+Magnitude/10U%10U);
	Line[6]='.';
	Line[7]=(char)('0'+Magnitude%10U);
	Line[8]='m';Line[9]='m';
	for(Index=10U;Index<16U;Index++)Line[Index]=' ';
	Line[16]='\0';
}

static void DriveBalance_FormatTime(char *Line,uint32_t Ms)
{
	uint32_t Seconds=Ms/1000U;
	uint32_t Centis=(Ms%1000U)/10U;
	uint8_t Index;

	if(Seconds>99U){Seconds=99U;Centis=99U;}
	Line[0]='T';Line[1]=':';
	Line[2]=(char)('0'+Seconds/10U);
	Line[3]=(char)('0'+Seconds%10U);
	Line[4]='.';
	Line[5]=(char)('0'+Centis/10U);
	Line[6]=(char)('0'+Centis%10U);
	Line[7]=' ';Line[8]='s';
	for(Index=9U;Index<16U;Index++)Line[Index]=' ';
	Line[16]='\0';
}

static const char *DriveBalance_StateText(DriveBalanceState State)
{
	switch(State)
	{
	case DRIVE_BALANCE_RAMP_UP:   return "TEST3 RAMP UP   ";
	case DRIVE_BALANCE_CRUISE:    return "TEST3 CRUISE A-B";
	case DRIVE_BALANCE_RAMP_DOWN: return "TEST3 RAMP DOWN ";
	case DRIVE_BALANCE_DONE:      return "TEST3 REACHED B ";
	case DRIVE_BALANCE_FAULT:     return "TEST3 ABORTED   ";
	default:                      return "TEST3 WAIT BALL ";
	}
}

/*
 * Peak |x| seen while the car was moving. This is the number that decides
 * whether the run scores, so it is shown rather than the instantaneous value
 * alone -- a brief excursion past 10 mm is easy to miss on a live display.
 */
static void DriveBalance_ShowRun(DriveBalanceState State,
	const BallVisionSample *Sample,int16_t PeakX,uint32_t ElapsedMs)
{
	char PositionLine[17];
	char PeakLine[17];
	char TimeLine[17];

	if(Sample!=0)DriveBalance_FormatX(PositionLine,Sample->x_0p1mm);
	else
	{
		uint8_t Index;
		for(Index=0U;Index<16U;Index++)PositionLine[Index]=' ';
		PositionLine[0]='X';PositionLine[1]=':';PositionLine[2]='-';
		PositionLine[16]='\0';
	}
	DriveBalance_FormatX(PeakLine,PeakX);
	PeakLine[0]='P';PeakLine[1]='K';
	DriveBalance_FormatTime(TimeLine,ElapsedMs);

	OLED_ShowString(1,1,(char *)DriveBalance_StateText(State));
	OLED_ShowString(2,1,PositionLine);
	OLED_ShowString(3,1,PeakLine);
	OLED_ShowString(4,1,TimeLine);
}

void DriveBalanceTest_Run(void)
{
	BallVisionSample Sample={0};
	BallVisionReadStatus Status;
	BallBalanceControlState Controller;
	DriveBalanceState State=DRIVE_BALANCE_WAIT_BALL;
	int32_t Command=BALL_BALANCE_LEVEL_TRIM_STEP;
	int32_t StepTarget=BALL_BALANCE_LEVEL_TRIM_STEP;
	int16_t PeakX=0;
	uint32_t LastStamp=0;
	uint32_t LastReadyMs=0;
	uint32_t LastVisionMs=0;
	uint32_t LastMotorMs=0;
	uint32_t LastDisplayMs=0;
	uint32_t LastControlMs=0;
	uint32_t StartMs=0;
	uint32_t ElapsedMs=0;
	uint32_t NextCycle;
	uint32_t PeriodCycles;
	uint32_t PreviousCycle;
	uint8_t ReadyFrames=0;

	BallBalanceControl_Reset(&Controller);
	SystemCoreClockUpdate();
	DriveBalance_KeyInit();
	OLED_Init();
	OLED_Clear();
	OLED_ShowString(1,1,"TEST3 REQ4 A->B ");
	OLED_ShowString(2,1,"BALL AT CENTER  ");
	OLED_ShowString(3,1,"LEVELLING RAIL  ");
	OLED_ShowString(4,1,"PLEASE WAIT     ");

	StepMotor_Init();
	StepMotor_Enable(BALL_BALANCE_MOTOR_ID);
	Delay_ms(20);
	DriveBalance_LevelRail(&Command);
	DCMotor_Init();
	WheelEncoder_Init();
	DriveBalance_SpeedPIReset();
	Delay_ms(300);

	OLED_ShowString(3,1,"PRESS PE0 START ");
	OLED_ShowString(4,1,"PE0 AGAIN =STOP ");
	DriveBalance_WaitKey();

	DriveBalance_ClockInit();
	BallVisionUart_Init();
	WheelEncoder_ResetAll();
	PeriodCycles=SystemCoreClock/(1000000U/DRIVE_BALANCE_SPEED_LOOP_US);
	PreviousCycle=DWT->CYCCNT;
	NextCycle=PreviousCycle+PeriodCycles;

	while(1)
	{
		uint32_t NowMs;
		uint32_t SampleCycles;
		float SamplePeriodS;
		int32_t TargetSpeed;
		int16_t LeftDelta;
		int16_t RightDelta;

		/* 2 ms tick. Nothing blocking may be added to this path. */
		while((int32_t)(DWT->CYCCNT-NextCycle)<0);
		NextCycle+=PeriodCycles;
		{
			uint32_t CurrentCycle=DWT->CYCCNT;
			SampleCycles=(uint32_t)(CurrentCycle-PreviousCycle);
			PreviousCycle=CurrentCycle;
		}
		SamplePeriodS=(float)SampleCycles/(float)SystemCoreClock;
		NowMs=DriveBalance_ClockReadMs();

		/* Manual stop, and the enable switch, both abort immediately. */
		if(DriveBalance_KeyDown()||!DCMotor_EnableSwitchOn())
		{
			DriveBalance_StopWheels();
			DriveBalance_LevelRail(&Command);
			if(State!=DRIVE_BALANCE_DONE)State=DRIVE_BALANCE_FAULT;
			OLED_Clear();
			OLED_ShowString(1,1,(char *)DriveBalance_StateText(State));
			OLED_ShowString(2,1,"WHEELS STOPPED  ");
			OLED_ShowString(3,1,"RAIL LEVELLED   ");
			OLED_ShowString(4,1,"PRESS RESET     ");
			while(1)Delay_ms(50);
		}

		/* Vision + ball control at 10 ms; no stepper traffic here. */
		if((uint32_t)(NowMs-LastVisionMs)>=DRIVE_BALANCE_VISION_MS)
		{
			LastVisionMs=NowMs;
			Status=BallVision_ReadLatest(&Sample,NowMs,
				DRIVE_BALANCE_STALE_MS);
			if(Status==BALL_VISION_READ_FRESH&&Sample.stamp!=LastStamp)
			{
				LastStamp=Sample.stamp;
				if(BallVision_IsControlReady(&Sample))
				{
					LastReadyMs=NowMs;
					if(State==DRIVE_BALANCE_WAIT_BALL)
					{
						if(DriveBalance_Abs(Sample.x_0p1mm)<=
							DRIVE_BALANCE_START_TOL_0P1MM)
						{
							if(ReadyFrames<DRIVE_BALANCE_READY_FRAMES)
								ReadyFrames++;
						}
						else ReadyFrames=0U;

						if(ReadyFrames>=DRIVE_BALANCE_READY_FRAMES)
						{
							State=DRIVE_BALANCE_RAMP_UP;
							StartMs=NowMs;
							LastControlMs=NowMs;
							BallBalanceControl_Reset(&Controller);
						}
					}
					else if(State!=DRIVE_BALANCE_DONE&&
						State!=DRIVE_BALANCE_FAULT)
					{
						if(DriveBalance_Abs(Sample.x_0p1mm)>
							DriveBalance_Abs(PeakX))
							PeakX=Sample.x_0p1mm;

						/* Ball gone too far to recover: stop driving. */
						if(DriveBalance_Abs(Sample.x_0p1mm)>
							DRIVE_BALANCE_ABORT_X_0P1MM)
						{
							DriveBalance_StopWheels();
							DriveBalance_LevelRail(&Command);
							State=DRIVE_BALANCE_FAULT;
						}
					}

					StepTarget=BallBalanceControl_Update(&Controller,
						Sample.x_0p1mm,Sample.v_0p1mm_s,0,
						(uint32_t)(NowMs-LastControlMs));
					LastControlMs=NowMs;
				}
			}
		}

		/*
		 * Vision lost while driving is a stop condition, not something to coast
		 * through: the ball is unobservable and the car is moving.
		 */
		if(State!=DRIVE_BALANCE_WAIT_BALL&&State!=DRIVE_BALANCE_DONE&&
		   State!=DRIVE_BALANCE_FAULT&&
		   (uint32_t)(NowMs-LastReadyMs)>DRIVE_BALANCE_STALE_MS)
		{
			DriveBalance_StopWheels();
			DriveBalance_LevelRail(&Command);
			State=DRIVE_BALANCE_FAULT;
		}

		/* Stepper at 50 ms: the one place a ~1.1 ms block is affordable. */
		if((uint32_t)(NowMs-LastMotorMs)>=DRIVE_BALANCE_MOTOR_MS&&
		   StepTarget!=Command&&State!=DRIVE_BALANCE_FAULT)
		{
			StepMotor_MoveAbsolute(BALL_BALANCE_MOTOR_ID,StepTarget,
				BALL_BALANCE_MOTOR_SPEED_RPM,BALL_BALANCE_MOTOR_ACC);
			Command=StepTarget;
			LastMotorMs=NowMs;
		}

		/* Drive profile. */
		if(State==DRIVE_BALANCE_WAIT_BALL||State==DRIVE_BALANCE_FAULT||
		   State==DRIVE_BALANCE_DONE)
		{
			TargetSpeed=0;
		}
		else
		{
			ElapsedMs=(uint32_t)(NowMs-StartMs);
			State=DriveBalance_ProfileState(ElapsedMs);
			TargetSpeed=DriveBalance_ProfileSpeed(ElapsedMs);
			if(State==DRIVE_BALANCE_DONE)
			{
				DriveBalance_StopWheels();
				TargetSpeed=0;
			}
		}

		if(TargetSpeed>0)
		{
			int32_t LeftPWM;
			int32_t RightPWM;

			LeftDelta=WheelEncoder_ReadDelta(DRIVE_BALANCE_LEFT_ENCODER);
			RightDelta=WheelEncoder_ReadDelta(DRIVE_BALANCE_RIGHT_ENCODER);
			LeftPWM=DriveBalance_SpeedPICalc(&DriveBalance_LeftPI,
				TargetSpeed,(int16_t)(DRIVE_BALANCE_LEFT_SIGN*LeftDelta),
				SamplePeriodS);
			RightPWM=DriveBalance_SpeedPICalc(&DriveBalance_RightPI,
				TargetSpeed,(int16_t)(DRIVE_BALANCE_RIGHT_SIGN*RightDelta),
				SamplePeriodS);
			DriveBalance_SetWheels(LeftPWM,RightPWM);
		}

		if((uint32_t)(NowMs-LastDisplayMs)>=DRIVE_BALANCE_DISPLAY_MS)
		{
			LastDisplayMs=NowMs;
			DriveBalance_ShowRun(State,
				BallVision_IsMeasurementValid(&Sample)?&Sample:0,
				PeakX,ElapsedMs);
		}
	}
}

#endif
