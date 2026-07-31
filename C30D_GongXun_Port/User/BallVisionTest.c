#include "stm32f4xx.h"
#include "stm32f4xx_gpio.h"
#include "stm32f4xx_rcc.h"
#include "Delay.h"
#include "OLED.h"
#include "BallVision.h"
#include "BallVisionUart.h"
#include "StepMotor.h"
#include "BallBalanceControl.h"
#include "BallVisionTest.h"

#define BALL_VISION_TEST_STALE_MS	250U
#define BALL_VISION_TEST_POLL_MS		5U
#define BALL_VISION_TEST_GOOD_FRAMES	3U
#define BALL_POSITION_MOTOR_ID		1U
#define BALL_POSITION_MOTOR_SPEED_RPM	20U
#define BALL_POSITION_MOTOR_ACC		80U
#define BALL_POSITION_LEVEL_STEP		115
#define BALL_CONTROL_DIRECTION_LEVEL_STEP	119

static uint32_t BallVisionTest_NowMs;
static uint32_t BallVisionTest_LastCycle;
static uint32_t BallVisionTest_CycleRemainder;
static uint32_t BallVisionTest_CyclesPerMs;

static void BallVisionTest_KeyInit(void)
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

static void BallVisionTest_WaitKey(void)
{
	while(GPIO_ReadInputDataBit(GPIOE,GPIO_Pin_0)!=RESET)Delay_ms(5);
	Delay_ms(25);
	while(GPIO_ReadInputDataBit(GPIOE,GPIO_Pin_0)==RESET)Delay_ms(5);
	Delay_ms(25);
}

static void BallVisionTest_ClockInit(void)
{
	CoreDebug->DEMCR|=CoreDebug_DEMCR_TRCENA_Msk;
	DWT->CYCCNT=0;
	DWT->CTRL|=DWT_CTRL_CYCCNTENA_Msk;
	BallVisionTest_NowMs=0;
	BallVisionTest_LastCycle=0;
	BallVisionTest_CycleRemainder=0;
	BallVisionTest_CyclesPerMs=SystemCoreClock/1000U;
}

static uint32_t BallVisionTest_ClockReadMs(void)
{
	uint32_t CurrentCycle=DWT->CYCCNT;
	uint32_t Delta=(uint32_t)(CurrentCycle-BallVisionTest_LastCycle);

	BallVisionTest_LastCycle=CurrentCycle;
	BallVisionTest_CycleRemainder+=Delta;
	while(BallVisionTest_CycleRemainder>=BallVisionTest_CyclesPerMs)
	{
		BallVisionTest_CycleRemainder-=BallVisionTest_CyclesPerMs;
		BallVisionTest_NowMs++;
	}
	return BallVisionTest_NowMs;
}

static void BallVisionTest_ShowWaiting(void)
{
	OLED_ShowString(1,1,"MAIXCAM TEST");
	OLED_ShowString(2,1,"PRESS PE0   ");
	OLED_ShowString(3,1,"UART IS OFF ");
	OLED_ShowString(4,1,"NO TX       ");
}

static void BallVisionTest_ShowRunning(void)
{
	OLED_ShowString(1,1,"MAIXCAM TEST");
	OLED_ShowString(2,1,"WAITING...  ");
	OLED_ShowString(3,1,"WAIT FRAMES ");
	OLED_ShowString(4,1,"UART CHECK  ");
}

static void BallVisionTest_ShowSuccess(void)
{
	OLED_ShowString(1,1,"MAIXCAM TEST");
	OLED_ShowString(2,1,"TEST SUCCESS");
	OLED_ShowString(3,1,"RX DATA OK  ");
	OLED_ShowString(4,1,"ACK SENT    ");
}

static int32_t BallPositionMeasure_Abs(int32_t Value)
{
	return Value<0?-Value:Value;
}

static void BallPositionMeasure_Show(const BallVisionSample *Sample,
	BallVisionReadStatus Status)
{
	char PositionLine[17]="X:----.-mm      ";

	OLED_ShowString(1,1,"POSITION CHECK  ");
	if(Status==BALL_VISION_READ_FRESH&&
	   BallVision_IsMeasurementValid(Sample))
	{
		uint32_t Magnitude=(uint32_t)BallPositionMeasure_Abs(
			Sample->x_0p1mm);

		if(Magnitude>9999U)Magnitude=9999U;
		PositionLine[2]=Sample->x_0p1mm<0?'-':'+';
		PositionLine[3]=(char)('0'+Magnitude/1000U);
		PositionLine[4]=(char)('0'+Magnitude/100U%10U);
		PositionLine[5]=(char)('0'+Magnitude/10U%10U);
		PositionLine[6]='.';
		PositionLine[7]=(char)('0'+Magnitude%10U);
		OLED_ShowString(4,1,"READ X VALUE    ");
	}
	else OLED_ShowString(4,1,"WAIT BALL LOCK  ");
	OLED_ShowString(2,1,PositionLine);
	OLED_ShowString(3,1,"PUT 0,+5,-5 CM  ");
}

static void BallControlDirection_Format(char *Line,char Prefix,
	int32_t Value,const char *Unit)
{
	uint32_t Magnitude=(uint32_t)BallPositionMeasure_Abs(Value);

	if(Magnitude>9999U)Magnitude=9999U;
	Line[0]=Prefix;Line[1]=':';Line[2]=Value<0?'-':'+';
	Line[3]=(char)('0'+Magnitude/1000U);
	Line[4]=(char)('0'+Magnitude/100U%10U);
	Line[5]=(char)('0'+Magnitude/10U%10U);
	Line[6]='.';Line[7]=(char)('0'+Magnitude%10U);
	Line[8]=Unit[0];Line[9]=Unit[1];
	Line[10]=' ';Line[11]=' ';Line[12]=' ';Line[13]=' ';
	Line[14]=' ';Line[15]=' ';Line[16]='\0';
}

static void BallControlDirection_Show(const BallVisionSample *Sample,
	BallVisionReadStatus Status)
{
	char PositionLine[17]="X:----.-mm      ";
	char VelocityLine[17]="V:----.-mm      ";
	char TargetLine[17]="T:----.-st      ";

	if(Status==BALL_VISION_READ_FRESH&&
	   BallVision_IsControlReady(Sample))
	{
		int32_t Target=BallBalanceControl_Target(
			Sample->x_0p1mm,Sample->v_0p1mm_s,0);
		BallControlDirection_Format(PositionLine,'X',
			Sample->x_0p1mm,"mm");
		BallControlDirection_Format(VelocityLine,'V',
			Sample->v_0p1mm_s,"mm");
		BallControlDirection_Format(TargetLine,'T',Target*10,"st");
	}
	OLED_ShowString(1,1,"NO MOTOR CONTROL");
	OLED_ShowString(2,1,PositionLine);
	OLED_ShowString(3,1,VelocityLine);
	OLED_ShowString(4,1,TargetLine);
}

void BallControlDirectionTest_Run(void)
{
	BallVisionSample Sample={0};
	BallVisionReadStatus Status=BALL_VISION_READ_NONE;
	uint32_t LastDisplayMs=0;

	SystemCoreClockUpdate();
	BallVisionTest_KeyInit();
	OLED_Init();
	OLED_Clear();
	OLED_ShowString(1,1,"CONTROL DIR TEST");
	OLED_ShowString(2,1,"LEVEL 119 STEP  ");
	OLED_ShowString(3,1,"REMOVE BALL     ");
	OLED_ShowString(4,1,"PLEASE WAIT     ");
	Delay_ms(500);
	StepMotor_Init();
	StepMotor_Enable(BALL_POSITION_MOTOR_ID);
	Delay_ms(20);
	StepMotor_MoveRelative(BALL_POSITION_MOTOR_ID,
		BALL_CONTROL_DIRECTION_LEVEL_STEP,BALL_POSITION_MOTOR_SPEED_RPM,
		BALL_POSITION_MOTOR_ACC);
	Delay_ms(300);
	StepMotor_ZeroHere(BALL_POSITION_MOTOR_ID);
	Delay_ms(20);

	OLED_ShowString(1,1,"CONTROL DIR TEST");
	OLED_ShowString(2,1,"PLACE BALL NOW  ");
	OLED_ShowString(3,1,"PRESS PE0       ");
	OLED_ShowString(4,1,"NO MOTOR CONTROL");
	BallVisionTest_WaitKey();
	BallVisionTest_ClockInit();
	BallVisionUart_Init();
	BallControlDirection_Show(&Sample,Status);

	while(1)
	{
		uint32_t NowMs=BallVisionTest_ClockReadMs();

		Status=BallVision_ReadLatest(
			&Sample,NowMs,BALL_VISION_TEST_STALE_MS);
		if((uint32_t)(NowMs-LastDisplayMs)>=100U)
		{
			LastDisplayMs=NowMs;
			BallControlDirection_Show(&Sample,Status);
		}
		Delay_ms(BALL_VISION_TEST_POLL_MS);
	}
}

void BallVisionTest_Run(void)
{
	BallVisionSample Sample={0};
	BallVisionReadStatus Status=BALL_VISION_READ_NONE;
	uint32_t LastStamp=0;
	uint8_t GoodFrames=0;
	uint8_t AckSent=0;

	SystemCoreClockUpdate();
	BallVisionTest_KeyInit();
	OLED_Init();
	OLED_Clear();
	BallVisionTest_ShowWaiting();

	BallVisionTest_WaitKey();
	BallVisionTest_ShowRunning();
	BallVisionTest_ClockInit();
	BallVisionUart_Init();

	while(1)
	{
		uint32_t NowMs=BallVisionTest_ClockReadMs();

		Status=BallVision_ReadLatest(
			&Sample,NowMs,BALL_VISION_TEST_STALE_MS);
		if(!AckSent&&Status==BALL_VISION_READ_FRESH&&
		   Sample.stamp!=LastStamp)
		{
			LastStamp=Sample.stamp;
			if(GoodFrames<BALL_VISION_TEST_GOOD_FRAMES)GoodFrames++;

			if(GoodFrames>=BALL_VISION_TEST_GOOD_FRAMES)
			{
				BallVisionUart_SendTestAck();
				AckSent=1;
				BallVisionTest_ShowSuccess();
			}
		}
		Delay_ms(BALL_VISION_TEST_POLL_MS);
	}
}

void BallPositionMeasure_Run(void)
{
	BallVisionSample Sample={0};
	BallVisionReadStatus Status=BALL_VISION_READ_NONE;
	uint32_t LastDisplayMs=0;

	SystemCoreClockUpdate();
	BallVisionTest_KeyInit();
	OLED_Init();
	OLED_Clear();
	OLED_ShowString(1,1,"POSITION CHECK  ");
	OLED_ShowString(2,1,"POWER ON LEVEL  ");
	OLED_ShowString(3,1,"CCW 115 STEP    ");
	OLED_ShowString(4,1,"PLEASE WAIT     ");
	Delay_ms(500);
	StepMotor_Init();
	StepMotor_Enable(BALL_POSITION_MOTOR_ID);
	Delay_ms(20);
	StepMotor_MoveRelative(BALL_POSITION_MOTOR_ID,
		BALL_POSITION_LEVEL_STEP,BALL_POSITION_MOTOR_SPEED_RPM,
		BALL_POSITION_MOTOR_ACC);
	Delay_ms(300);
	StepMotor_ZeroHere(BALL_POSITION_MOTOR_ID);
	Delay_ms(20);

	OLED_ShowString(2,1,"PRESS PE0       ");
	OLED_ShowString(3,1,"NO AUTO CONTROL ");
	OLED_ShowString(4,1,"MEASURE ONLY    ");
	BallVisionTest_WaitKey();
	BallVisionTest_ClockInit();
	BallVisionUart_Init();
	BallPositionMeasure_Show(&Sample,Status);

	while(1)
	{
		uint32_t NowMs=BallVisionTest_ClockReadMs();

		Status=BallVision_ReadLatest(
			&Sample,NowMs,BALL_VISION_TEST_STALE_MS);
		if((uint32_t)(NowMs-LastDisplayMs)>=100U)
		{
			LastDisplayMs=NowMs;
			BallPositionMeasure_Show(&Sample,Status);
		}
		Delay_ms(BALL_VISION_TEST_POLL_MS);
	}
}
