#include "stm32f4xx.h"
#include "stm32f4xx_gpio.h"
#include "stm32f4xx_rcc.h"
#include "Delay.h"
#include "OLED.h"
#include "BallVision.h"
#include "BallVisionUart.h"
#include "StepMotor.h"
#include "BallBalanceControl.h"
#include "BallBalanceTest.h"

/*
 * Requirement 3 (stationary car): drive the ball O -> +50 mm, turn back, then
 * settle at -50 mm. Limits are 5 s total and 10 mm max error at each setpoint.
 *
 * The order is +50 first as the problem statement specifies; it also puts the
 * final hold on the better-performing side (rig 2026-08-01: the -50 mm leg
 * settled within ~0.2 mm, the +50 mm leg within ~5 mm).
 *
 * Absolute 0 is NOT level -- see BALL_BALANCE_LEVEL_TRIM_STEP. Timing runs from
 * the first setpoint move until the ball first reaches -50 within +/-10 mm.
 */
/* Motor ID and profile now live in BallBalanceTest.h, shared with the menu. */
#define BALL_BALANCE_CONTROL_READY_FRAMES 3U
#define BALL_BALANCE_STALE_MS             350U
#define BALL_BALANCE_SAFE_X_0P1MM         1400
/* First leg target, then the final hold target. */
#define BALL_BALANCE_REF_FIRST_0P1MM      (500)
#define BALL_BALANCE_REF_FINAL_0P1MM      (-500)
#define BALL_BALANCE_REACH_TOL_0P1MM      100
#define BALL_BALANCE_CENTER_TOL_0P1MM     100
#define BALL_BALANCE_POLL_MS              5U
#define BALL_BALANCE_DISPLAY_MS           100U
#define BALL_BALANCE_MOTOR_COMMAND_INTERVAL_MS 50U

typedef enum
{
	BALL_BALANCE_WAIT_CENTER=0,
	BALL_BALANCE_GO_FIRST,
	BALL_BALANCE_GO_FINAL,
	BALL_BALANCE_HOLD_FINAL
}BallBalanceState;

static uint32_t BallBalance_NowMs;
static uint32_t BallBalance_LastCycle;
static uint32_t BallBalance_CycleRemainder;
static uint32_t BallBalance_CyclesPerMs;

static int32_t BallBalance_Abs(int32_t Value)
{
	return Value<0?-Value:Value;
}

static void BallBalance_KeyInit(void)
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

static void BallBalance_WaitKey(void)
{
	while(GPIO_ReadInputDataBit(GPIOE,GPIO_Pin_0)!=RESET)Delay_ms(5);
	Delay_ms(25);
	while(GPIO_ReadInputDataBit(GPIOE,GPIO_Pin_0)==RESET)Delay_ms(5);
	Delay_ms(25);
}

static void BallBalance_ClockInit(void)
{
	CoreDebug->DEMCR|=CoreDebug_DEMCR_TRCENA_Msk;
	DWT->CYCCNT=0;
	DWT->CTRL|=DWT_CTRL_CYCCNTENA_Msk;
	BallBalance_NowMs=0;
	BallBalance_LastCycle=0;
	BallBalance_CycleRemainder=0;
	BallBalance_CyclesPerMs=SystemCoreClock/1000U;
}

static uint32_t BallBalance_ClockReadMs(void)
{
	uint32_t CurrentCycle=DWT->CYCCNT;
	uint32_t Delta=(uint32_t)(CurrentCycle-BallBalance_LastCycle);

	BallBalance_LastCycle=CurrentCycle;
	BallBalance_CycleRemainder+=Delta;
	while(BallBalance_CycleRemainder>=BallBalance_CyclesPerMs)
	{
		BallBalance_CycleRemainder-=BallBalance_CyclesPerMs;
		BallBalance_NowMs++;
	}
	return BallBalance_NowMs;
}

static void BallBalance_FormatPosition(char *Line,int16_t Value)
{
	uint32_t Magnitude=(uint32_t)BallBalance_Abs(Value);

	if(Magnitude>9999U)Magnitude=9999U;
	Line[0]='X';Line[1]=':';
	Line[2]=Value<0?'-':'+';
	Line[3]=(char)('0'+Magnitude/1000U);
	Line[4]=(char)('0'+Magnitude/100U%10U);
	Line[5]=(char)('0'+Magnitude/10U%10U);
	Line[6]='.';
	Line[7]=(char)('0'+Magnitude%10U);
	Line[8]='m';Line[9]='m';
	Line[10]=' ';Line[11]=' ';Line[12]=' ';
	Line[13]=' ';Line[14]=' ';Line[15]=' ';
	Line[16]='\0';
}

static void BallBalance_FormatStep(char *Line,int32_t Value)
{
	uint32_t Magnitude=(uint32_t)BallBalance_Abs(Value);

	if(Magnitude>999U)Magnitude=999U;
	Line[0]='C';Line[1]='M';Line[2]='D';Line[3]=':';
	Line[4]=Value<0?'-':'+';
	Line[5]=(char)('0'+Magnitude/100U);
	Line[6]=(char)('0'+Magnitude/10U%10U);
	Line[7]=(char)('0'+Magnitude%10U);
	Line[8]=' ';Line[9]='S';Line[10]='T';Line[11]='P';
	Line[12]=' ';Line[13]=' ';Line[14]=' ';Line[15]=' ';
	Line[16]='\0';
}

static void BallBalance_FormatTime(char *Line,uint32_t Ms)
{
	uint32_t Seconds=Ms/1000U;
	uint32_t Centis=(Ms%1000U)/10U;

	if(Seconds>99U){Seconds=99U;Centis=99U;}
	Line[0]='T';Line[1]=':';
	Line[2]=(char)('0'+Seconds/10U);
	Line[3]=(char)('0'+Seconds%10U);
	Line[4]='.';
	Line[5]=(char)('0'+Centis/10U);
	Line[6]=(char)('0'+Centis%10U);
	Line[7]=' ';Line[8]='s';
	Line[9]=' ';Line[10]=' ';Line[11]=' ';Line[12]=' ';
	Line[13]=' ';Line[14]=' ';Line[15]=' ';
	Line[16]='\0';
}

static const char *BallBalance_PhaseText(BallBalanceState State)
{
	switch(State)
	{
	case BALL_BALANCE_GO_FIRST:  return "GO +50 mm       ";
	case BALL_BALANCE_GO_FINAL:  return "GO -50 mm       ";
	case BALL_BALANCE_HOLD_FINAL: return "HOLD -50 mm     ";
	default:                   return "WAIT BALL AT 0  ";
	}
}

static void BallBalance_ShowReady(void)
{
	OLED_ShowString(1,1,"TASK1 0 -50 +50 ");
	OLED_ShowString(2,1,"LEVEL = TRIMMED ");
	OLED_ShowString(3,1,"PLACE BALL AT 0 ");
	OLED_ShowString(4,1,"PRESS PE0       ");
}

static void BallBalance_ShowRun(BallBalanceState State,
	const BallVisionSample *Sample,int32_t Command,
	uint8_t HaveTime,uint32_t ElapsedMs)
{
	char PositionLine[17];
	char CommandLine[17];
	char LastLine[17];

	if(Sample!=0)BallBalance_FormatPosition(PositionLine,Sample->x_0p1mm);
	else
	{
		uint8_t Index;
		for(Index=0U;Index<16U;Index++)PositionLine[Index]=' ';
		PositionLine[0]='X';PositionLine[1]=':';PositionLine[2]='-';
		PositionLine[16]='\0';
	}
	BallBalance_FormatStep(CommandLine,Command);
	if(HaveTime)BallBalance_FormatTime(LastLine,ElapsedMs);

	OLED_ShowString(1,1,BallBalance_PhaseText(State));
	OLED_ShowString(2,1,PositionLine);
	OLED_ShowString(3,1,CommandLine);
	OLED_ShowString(4,1,HaveTime?LastLine:"PE0 = STOP/LEVEL");
}

static void BallBalance_ReturnLevel(int32_t *Command)
{
	/* True level is the trim, not absolute 0: the platform leans toward +x at
	 * absolute 0 (see BALL_BALANCE_LEVEL_TRIM_STEP). Parking at absolute 0
	 * would leave the rig tilted and let the ball creep away. */
	StepMotor_MoveAbsolute(BALL_BALANCE_MOTOR_ID,
		BALL_BALANCE_LEVEL_TRIM_STEP,
		BALL_BALANCE_MOTOR_SPEED_RPM,BALL_BALANCE_MOTOR_ACC);
	*Command=BALL_BALANCE_LEVEL_TRIM_STEP;
}

void BallBalanceTest_Run(void)
{
	BallVisionSample Sample={0};
	BallVisionReadStatus Status;
	BallBalanceState State=BALL_BALANCE_WAIT_CENTER;
	BallBalanceControlState Controller;
	int16_t Reference=0;
	/* Matches the level move issued during init, so the first control cycle
	 * compares against what the driver was actually told. */
	int32_t Command=BALL_BALANCE_LEVEL_TRIM_STEP;
	uint32_t LastStamp=0;
	uint32_t LastReadyMs=0;
	uint32_t LastDisplayMs=0;
	uint32_t LastMotorCommandMs=0;
	uint32_t LastControlMs=0;
	uint32_t SeqStartMs=0;
	uint32_t ElapsedMs=0;
	uint8_t HaveElapsed=0;
	uint8_t ReadyFrames=0;
	uint8_t AckSent=0;

	BallBalanceControl_Reset(&Controller);
	SystemCoreClockUpdate();
	BallBalance_KeyInit();
	OLED_Init();
	OLED_Clear();
	OLED_ShowString(1,1,"TASK1 0 -50 +50 ");
	OLED_ShowString(2,1,"STEPPER ENABLE  ");
	OLED_ShowString(3,1,"LEVEL = TRIMMED ");
	OLED_ShowString(4,1,"PLEASE WAIT     ");
	Delay_ms(300);
	StepMotor_Init();
	StepMotor_Enable(BALL_BALANCE_MOTOR_ID);
	Delay_ms(20);
	/* Move to measured level, which is offset from the driver's absolute 0. */
	StepMotor_MoveAbsolute(BALL_BALANCE_MOTOR_ID,
		BALL_BALANCE_LEVEL_TRIM_STEP,
		BALL_BALANCE_MOTOR_SPEED_RPM,BALL_BALANCE_MOTOR_ACC);
	Delay_ms(20);
	BallBalance_ShowReady();
	BallBalance_WaitKey();

	BallBalance_ClockInit();
	BallVisionUart_Init();
	BallBalance_ShowRun(State,0,Command,HaveElapsed,ElapsedMs);

	while(1)
	{
		uint32_t NowMs=BallBalance_ClockReadMs();

		if(GPIO_ReadInputDataBit(GPIOE,GPIO_Pin_0)==RESET)
		{
			Delay_ms(25);
			if(GPIO_ReadInputDataBit(GPIOE,GPIO_Pin_0)==RESET)
			{
				BallBalance_ReturnLevel(&Command);
				OLED_ShowString(1,1,"CONTROL STOPPED ");
				OLED_ShowString(2,1,"MOTOR AT ZERO   ");
				OLED_ShowString(3,1,"POWER CYCLE TO  ");
				OLED_ShowString(4,1,"RUN AGAIN       ");
				while(1)Delay_ms(50);
			}
		}

		Status=BallVision_ReadLatest(
			&Sample,NowMs,BALL_BALANCE_STALE_MS);
		if(Status==BALL_VISION_READ_FRESH&&Sample.stamp!=LastStamp)
		{
			LastStamp=Sample.stamp;
			if(!AckSent)
			{
				BallVisionUart_SendTestAck();
				AckSent=1U;
			}
			if(BallVision_IsControlReady(&Sample)&&
			   BallBalance_Abs(Sample.x_0p1mm)<=BALL_BALANCE_SAFE_X_0P1MM)
			{
				LastReadyMs=NowMs;
				if(State==BALL_BALANCE_WAIT_CENTER)
				{
					if(BallBalance_Abs(Sample.x_0p1mm)<=
						BALL_BALANCE_CENTER_TOL_0P1MM)
					{
						if(ReadyFrames<BALL_BALANCE_CONTROL_READY_FRAMES)
							ReadyFrames++;
					}
					else ReadyFrames=0U;

					if(ReadyFrames>=BALL_BALANCE_CONTROL_READY_FRAMES)
					{
						State=BALL_BALANCE_GO_FIRST;
						Reference=BALL_BALANCE_REF_FIRST_0P1MM;
						BallBalanceControl_Reset(&Controller);
						SeqStartMs=NowMs;
						LastControlMs=NowMs;
					}
				}
				else
				{
					int32_t Target=BallBalanceControl_Update(&Controller,
						Sample.x_0p1mm,Sample.v_0p1mm_s,Reference,
						(uint32_t)(NowMs-LastControlMs));
					int32_t Error=(int32_t)Sample.x_0p1mm-(int32_t)Reference;
					LastControlMs=NowMs;

					if((uint32_t)(NowMs-LastMotorCommandMs)>=
						BALL_BALANCE_MOTOR_COMMAND_INTERVAL_MS&&
					   Target!=Command)
					{
						StepMotor_MoveAbsolute(
							BALL_BALANCE_MOTOR_ID,Target,
							BALL_BALANCE_MOTOR_SPEED_RPM,
							BALL_BALANCE_MOTOR_ACC);
						Command=Target;
						LastMotorCommandMs=NowMs;
					}

					if(BallBalance_Abs(Error)<=BALL_BALANCE_REACH_TOL_0P1MM)
					{
						if(State==BALL_BALANCE_GO_FIRST)
						{
							State=BALL_BALANCE_GO_FINAL;
							Reference=BALL_BALANCE_REF_FINAL_0P1MM;
						}
						else if(State==BALL_BALANCE_GO_FINAL)
						{
							if(!HaveElapsed)
							{
								ElapsedMs=(uint32_t)(NowMs-SeqStartMs);
								HaveElapsed=1U;
							}
							State=BALL_BALANCE_HOLD_FINAL;
						}
					}
				}
			}
			else if(State==BALL_BALANCE_WAIT_CENTER)
			{
				ReadyFrames=0U;
			}
		}

		if(State!=BALL_BALANCE_WAIT_CENTER&&
		   (uint32_t)(NowMs-LastReadyMs)>BALL_BALANCE_STALE_MS)
		{
			BallBalance_ReturnLevel(&Command);
			State=BALL_BALANCE_WAIT_CENTER;
			ReadyFrames=0U;
		}

		if((uint32_t)(NowMs-LastDisplayMs)>=BALL_BALANCE_DISPLAY_MS)
		{
			LastDisplayMs=NowMs;
			BallBalance_ShowRun(State,
				(Status!=BALL_VISION_READ_NONE&&
				 BallVision_IsMeasurementValid(&Sample))?&Sample:0,
				Command,HaveElapsed,ElapsedMs);
		}
		Delay_ms(BALL_BALANCE_POLL_MS);
	}
}
