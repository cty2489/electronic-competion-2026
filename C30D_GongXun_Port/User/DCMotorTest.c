#include "stm32f4xx.h"
#include "stm32f4xx_conf.h"
#include "Delay.h"
#include "OLED.h"
#include "DCMotor.h"
#include "WheelEncoder.h"
#include "DCMotorTest.h"

#define LINE_TRACK_SENSOR_COUNT		7
#define LINE_TRACK_LEFT_DRIVE_WHEEL	DCMotor_B
#define LINE_TRACK_RIGHT_DRIVE_WHEEL	DCMotor_C
#define LINE_TRACK_SPEED_LOOP_US		2000
#define LINE_TRACK_OUTER_LOOP_DIVIDER	5
#define LINE_TRACK_BASE_SPEED			520
#define LINE_TRACK_CURVE_SPEED			340
#define LINE_TRACK_MIN_WHEEL_SPEED		0
#define LINE_TRACK_MAX_WHEEL_SPEED		620
#define LINE_TRACK_STEER_KP				110.0f
#define LINE_TRACK_STEER_KD				80.0f
#define LINE_TRACK_ERROR_FILTER_ALPHA	0.45f
#define LINE_TRACK_D_FILTER_ALPHA		0.25f
#define LINE_TRACK_CENTER_DEADBAND		0.22f
#define LINE_TRACK_D_DEADBAND			0.03f
#define LINE_TRACK_MAX_CORRECTION		260.0f
#define LINE_TRACK_COMMON_ACCEL_STEP	5.0f
#define LINE_TRACK_COMMON_DECEL_STEP	12.0f
#define LINE_TRACK_STEER_SLEW_STEP		40.0f
#define LINE_TRACK_LOST_HOLD_CYCLES		3
#define LINE_TRACK_LOST_STOP_CYCLES		30
#define LINE_TRACK_SEARCH_OUTER_SPEED	170
#define LINE_TRACK_SEARCH_INNER_SPEED	40
#define LINE_TRACK_WIDE_ACTIVE_COUNT		5
#define LINE_TRACK_FINISH_PC0_PC1_MASK	((uint8_t)((1U<<5)|(1U<<6)))
#define LINE_TRACK_FINISH_PC1_PC2_MASK	((uint8_t)((1U<<4)|(1U<<5)))
#define LINE_TRACK_TIME_DISPLAY_MS		1000U
#define LINE_TRACK_BRAKE_MIN_MS			40U
#define LINE_TRACK_BRAKE_MAX_MS			150U
#define LINE_TRACK_BRAKE_STABLE_SAMPLES	5U
#define LINE_TRACK_BRAKE_STOP_COUNTS		1U

/* GMR scale used only by the wheel-speed PI; no odometry is accumulated. */
#define LINE_TRACK_ENCODER_COUNTS_PER_REV	1500.0f
#define LINE_TRACK_WHEEL_CIRCUMFERENCE_M		0.2042035f
#define LINE_TRACK_SPEED_NOMINAL_PERIOD_S	0.002f
#define LINE_TRACK_SPEED_FILTER_TIME_S		0.030f
#define LINE_TRACK_SPEED_PI_KP				3000.0f
#define LINE_TRACK_SPEED_PI_KI				80.0f
#define LINE_TRACK_SPEED_PWM_STATIC			1200.0f
#define LINE_TRACK_SPEED_PWM_PER_MPS			8000.0f
#define LINE_TRACK_SPEED_PI_LIMIT			1800.0f
#define LINE_TRACK_SPEED_PWM_MAX			7000.0f

typedef struct
{
	float FilteredSpeed;
	float Integral;
}LineTrack_SpeedPIState;

typedef struct
{
	float CommonSpeed;
	float DifferentialSpeed;
	int32_t LeftSpeed;
	int32_t RightSpeed;
}LineTrack_TargetState;

/*
 * Confirmed chassis wiring, viewed from above with the vehicle nose forward:
 * logical A/left rear  -> physical port C
 * logical B/left front -> physical port B
 * logical C/right front-> physical port A
 * logical D/right rear -> physical port D
 */
static const DCMotor_ID DCMotorTest_LogicalToPhysical[DCMotor_Count]=
{
	DCMotor_C,DCMotor_B,DCMotor_A,DCMotor_D
};
static const int8_t DCMotorTest_LogicalForwardSign[DCMotor_Count]={1,1,-1,-1};
static LineTrack_SpeedPIState LineTrack_SpeedPI[DCMotor_Count];

/*
 * Seven digital grayscale inputs, viewed from the vehicle nose:
 * right -> PC11, PA7, PC5, PC3, PC2, PC1, PC0 -> left.
 * Positive position error means that the line is to the right.
 */
static GPIO_TypeDef * const LineTrack_SensorPort[LINE_TRACK_SENSOR_COUNT]=
{
	GPIOC,GPIOA,GPIOC,GPIOC,GPIOC,GPIOC,GPIOC
};
static const uint16_t LineTrack_SensorPin[LINE_TRACK_SENSOR_COUNT]=
{
	GPIO_Pin_11,GPIO_Pin_7,GPIO_Pin_5,GPIO_Pin_3,
	GPIO_Pin_2,GPIO_Pin_1,GPIO_Pin_0
};
static const int16_t LineTrack_SensorWeight[LINE_TRACK_SENSOR_COUNT]=
{
	3000,2000,1000,0,-1000,-2000,-3000
};
static uint8_t LineTrack_SensorHistory[3][LINE_TRACK_SENSOR_COUNT];
static uint8_t LineTrack_SensorHistoryIndex;
static LineTrack_TargetState LineTrack_Target;

static void DCMotorTest_KeyInit(void)
{
	GPIO_InitTypeDef GPIO_InitStructure;

	RCC_AHB1PeriphClockCmd(RCC_AHB1Periph_GPIOE,ENABLE);
	GPIO_InitStructure.GPIO_Mode=GPIO_Mode_IN;
	GPIO_InitStructure.GPIO_OType=GPIO_OType_PP;
	GPIO_InitStructure.GPIO_PuPd=GPIO_PuPd_UP;
	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_0;
	GPIO_InitStructure.GPIO_Speed=GPIO_Speed_50MHz;
	GPIO_Init(GPIOE,&GPIO_InitStructure);
}

static void DCMotorTest_WaitKey(void)
{
	while(GPIO_ReadInputDataBit(GPIOE,GPIO_Pin_0)!=RESET)Delay_ms(5);
	Delay_ms(25);
	while(GPIO_ReadInputDataBit(GPIOE,GPIO_Pin_0)==RESET)Delay_ms(5);
	Delay_ms(25);
}

static uint32_t DCMotorTest_Abs32(int32_t Value)
{
	if(Value<0)return (uint32_t)(-Value);
	return (uint32_t)Value;
}

static void DCMotorTest_SetLogicalPWM(DCMotor_ID LogicalWheel,int32_t PWM)
{
	DCMotor_SetPWM(
		DCMotorTest_LogicalToPhysical[LogicalWheel],
		DCMotorTest_LogicalForwardSign[LogicalWheel]*PWM);
}

static void LineTrack_GPIOInit(void)
{
	GPIO_InitTypeDef GPIO_InitStructure;

	RCC_AHB1PeriphClockCmd(RCC_AHB1Periph_GPIOA|RCC_AHB1Periph_GPIOC,ENABLE);
	GPIO_InitStructure.GPIO_Mode=GPIO_Mode_IN;
	GPIO_InitStructure.GPIO_OType=GPIO_OType_PP;
	GPIO_InitStructure.GPIO_PuPd=GPIO_PuPd_UP;
	GPIO_InitStructure.GPIO_Speed=GPIO_Speed_50MHz;

	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_7;
	GPIO_Init(GPIOA,&GPIO_InitStructure);
	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_11|GPIO_Pin_5|GPIO_Pin_3|
							   GPIO_Pin_2|GPIO_Pin_1|GPIO_Pin_0;
	GPIO_Init(GPIOC,&GPIO_InitStructure);
}

static void LineTrack_ReadRaw(uint8_t Raw[LINE_TRACK_SENSOR_COUNT])
{
	uint8_t Index;

	for(Index=0;Index<LINE_TRACK_SENSOR_COUNT;Index++)
	{
		Raw[Index]=GPIO_ReadInputDataBit(LineTrack_SensorPort[Index],
									   LineTrack_SensorPin[Index]);
	}
}

static uint8_t LineTrack_DetectActiveLevel(
	const uint8_t Raw[LINE_TRACK_SENSOR_COUNT])
{
	uint8_t Index;
	uint8_t HighCount=0;

	for(Index=0;Index<LINE_TRACK_SENSOR_COUNT;Index++)HighCount+=Raw[Index];

	/*
	 * Start with the middle sensor(s) over a narrow black line. The minority
	 * electrical level is therefore the black-line level.
	 */
	return HighCount<=LINE_TRACK_SENSOR_COUNT/2?SET:RESET;
}

static uint8_t LineTrack_DetectActiveLevelStable(void)
{
	uint8_t Raw[LINE_TRACK_SENSOR_COUNT];
	uint8_t HighVotes[LINE_TRACK_SENSOR_COUNT]={0,0,0,0,0,0,0};
	uint8_t StableRaw[LINE_TRACK_SENSOR_COUNT];
	uint8_t Sample;
	uint8_t Index;

	for(Sample=0;Sample<5;Sample++)
	{
		LineTrack_ReadRaw(Raw);
		for(Index=0;Index<LINE_TRACK_SENSOR_COUNT;Index++)
			HighVotes[Index]+=Raw[Index];
		if(Sample<4)Delay_ms(2);
	}
	for(Index=0;Index<LINE_TRACK_SENSOR_COUNT;Index++)
		StableRaw[Index]=HighVotes[Index]>=3?SET:RESET;
	if(StableRaw[2]==StableRaw[3]&&StableRaw[3]==StableRaw[4])
		return StableRaw[3];
	return LineTrack_DetectActiveLevel(StableRaw);
}

static void LineTrack_SensorFilterReset(void)
{
	uint8_t Raw[LINE_TRACK_SENSOR_COUNT];
	uint8_t Frame;
	uint8_t Index;

	LineTrack_ReadRaw(Raw);
	for(Frame=0;Frame<3;Frame++)
	{
		for(Index=0;Index<LINE_TRACK_SENSOR_COUNT;Index++)
			LineTrack_SensorHistory[Frame][Index]=Raw[Index];
	}
	LineTrack_SensorHistoryIndex=0;
}

static void LineTrack_SensorFilterSample(void)
{
	LineTrack_SensorHistoryIndex++;
	if(LineTrack_SensorHistoryIndex>=3)LineTrack_SensorHistoryIndex=0;
	LineTrack_ReadRaw(LineTrack_SensorHistory[LineTrack_SensorHistoryIndex]);
}

static uint8_t LineTrack_FinishDetected(uint8_t ActiveLevel)
{
	uint8_t Index;
	uint8_t ActiveMask=0;

	for(Index=4;Index<LINE_TRACK_SENSOR_COUNT;Index++)
	{
		uint8_t Level=
			(LineTrack_SensorHistory[0][Index]&
			 LineTrack_SensorHistory[1][Index])|
			(LineTrack_SensorHistory[0][Index]&
			 LineTrack_SensorHistory[2][Index])|
			(LineTrack_SensorHistory[1][Index]&
			 LineTrack_SensorHistory[2][Index]);

		if(Level==ActiveLevel)ActiveMask|=(uint8_t)(1U<<Index);
	}
	return
		((ActiveMask&LINE_TRACK_FINISH_PC0_PC1_MASK)==
		 LINE_TRACK_FINISH_PC0_PC1_MASK)||
		((ActiveMask&LINE_TRACK_FINISH_PC1_PC2_MASK)==
		 LINE_TRACK_FINISH_PC1_PC2_MASK);
}

static uint8_t LineTrack_ReadFilteredError(uint8_t ActiveLevel,
										   int32_t ReferenceError,
										   int32_t *Error,
										   uint8_t *WideLine,
										   uint8_t *ActiveMask)
{
	uint8_t Active[LINE_TRACK_SENSOR_COUNT];
	uint8_t Index;
	uint8_t ActiveCount=0;
	uint32_t BestDistance=0xFFFFFFFFU;
	int32_t BestError=ReferenceError;

	*ActiveMask=0;
	for(Index=0;Index<LINE_TRACK_SENSOR_COUNT;Index++)
	{
		uint8_t Level=
			(LineTrack_SensorHistory[0][Index]&
			 LineTrack_SensorHistory[1][Index])|
			(LineTrack_SensorHistory[0][Index]&
			 LineTrack_SensorHistory[2][Index])|
			(LineTrack_SensorHistory[1][Index]&
			 LineTrack_SensorHistory[2][Index]);

		Active[Index]=(Level==ActiveLevel);
		ActiveCount+=Active[Index];
		if(Active[Index])*ActiveMask|=(uint8_t)(1U<<Index);
	}

	if(ActiveCount==0)
	{
		*WideLine=0;
		return 0;
	}
	if(ActiveCount>=LINE_TRACK_WIDE_ACTIVE_COUNT)
	{
		*Error=ReferenceError;
		*WideLine=1;
		return ActiveCount;
	}

	/*
	 * If noise creates separated active groups, follow the contiguous group
	 * nearest the last valid line position instead of averaging across them.
	 */
	Index=0;
	while(Index<LINE_TRACK_SENSOR_COUNT)
	{
		int32_t Sum=0;
		uint8_t Count=0;
		int32_t Candidate;
		uint32_t Distance;

		while(Index<LINE_TRACK_SENSOR_COUNT&&!Active[Index])Index++;
		while(Index<LINE_TRACK_SENSOR_COUNT&&Active[Index])
		{
			Sum+=LineTrack_SensorWeight[Index];
			Count++;
			Index++;
		}
		if(Count==0)continue;

		Candidate=Sum/Count;
		Distance=DCMotorTest_Abs32(Candidate-ReferenceError);
		if(Distance<BestDistance)
		{
			BestDistance=Distance;
			BestError=Candidate;
		}
	}

	*Error=BestError;
	*WideLine=0;
	return ActiveCount;
}

static int32_t LineTrack_Clamp(int32_t Value,int32_t Minimum,int32_t Maximum)
{
	if(Value<Minimum)return Minimum;
	if(Value>Maximum)return Maximum;
	return Value;
}

static float LineTrack_ClampFloat(float Value,float Minimum,float Maximum)
{
	if(Value<Minimum)return Minimum;
	if(Value>Maximum)return Maximum;
	return Value;
}

static void LineTrack_SpeedPIReset(void)
{
	uint8_t Wheel;

	for(Wheel=0;Wheel<DCMotor_Count;Wheel++)
	{
		LineTrack_SpeedPI[Wheel].FilteredSpeed=0.0f;
		LineTrack_SpeedPI[Wheel].Integral=0.0f;
	}
}

static void LineTrack_TargetReset(void)
{
	LineTrack_Target.CommonSpeed=0.0f;
	LineTrack_Target.DifferentialSpeed=0.0f;
	LineTrack_Target.LeftSpeed=0;
	LineTrack_Target.RightSpeed=0;
}

static float LineTrack_Slew(float Value,float Target,
							float IncreaseStep,float DecreaseStep)
{
	float Delta=Target-Value;

	if(Delta>IncreaseStep)return Value+IncreaseStep;
	if(Delta<-DecreaseStep)return Value-DecreaseStep;
	return Target;
}

static void LineTrack_UpdateTargets(int32_t LeftSpeedMMPS,
									int32_t RightSpeedMMPS)
{
	float DesiredCommon;
	float DesiredDifferential;
	float Left;
	float Right;

	LeftSpeedMMPS=LineTrack_Clamp(
		LeftSpeedMMPS,0,LINE_TRACK_MAX_WHEEL_SPEED);
	RightSpeedMMPS=LineTrack_Clamp(
		RightSpeedMMPS,0,LINE_TRACK_MAX_WHEEL_SPEED);
	DesiredCommon=((float)LeftSpeedMMPS+(float)RightSpeedMMPS)*0.5f;
	DesiredDifferential=((float)LeftSpeedMMPS-(float)RightSpeedMMPS)*0.5f;

	LineTrack_Target.CommonSpeed=LineTrack_Slew(
		LineTrack_Target.CommonSpeed,DesiredCommon,
		LINE_TRACK_COMMON_ACCEL_STEP,LINE_TRACK_COMMON_DECEL_STEP);
	LineTrack_Target.DifferentialSpeed=LineTrack_Slew(
		LineTrack_Target.DifferentialSpeed,DesiredDifferential,
		LINE_TRACK_STEER_SLEW_STEP,LINE_TRACK_STEER_SLEW_STEP);
	{
		float MaximumDifferential=LineTrack_Target.CommonSpeed-
			(float)LINE_TRACK_MIN_WHEEL_SPEED;

		if(MaximumDifferential<0.0f)MaximumDifferential=0.0f;
		LineTrack_Target.DifferentialSpeed=LineTrack_ClampFloat(
			LineTrack_Target.DifferentialSpeed,-MaximumDifferential,
			MaximumDifferential);
	}

	Left=LineTrack_ClampFloat(
		LineTrack_Target.CommonSpeed+LineTrack_Target.DifferentialSpeed,
		0.0f,(float)LINE_TRACK_MAX_WHEEL_SPEED);
	Right=LineTrack_ClampFloat(
		LineTrack_Target.CommonSpeed-LineTrack_Target.DifferentialSpeed,
		0.0f,(float)LINE_TRACK_MAX_WHEEL_SPEED);
	LineTrack_Target.LeftSpeed=(int32_t)(Left+0.5f);
	LineTrack_Target.RightSpeed=(int32_t)(Right+0.5f);
}

static void LineTrack_UpdateForwardTargets(int32_t LeftSpeedMMPS,
										   int32_t RightSpeedMMPS)
{
	LeftSpeedMMPS=LineTrack_Clamp(
		LeftSpeedMMPS,LINE_TRACK_MIN_WHEEL_SPEED,
		LINE_TRACK_MAX_WHEEL_SPEED);
	RightSpeedMMPS=LineTrack_Clamp(
		RightSpeedMMPS,LINE_TRACK_MIN_WHEEL_SPEED,
		LINE_TRACK_MAX_WHEEL_SPEED);
	LineTrack_UpdateTargets(LeftSpeedMMPS,RightSpeedMMPS);
}

static int32_t LineTrack_SpeedPICalc(DCMotor_ID Wheel,
									 int32_t TargetSpeedMMPS,
									 int16_t EncoderDelta,
									 float SamplePeriodS)
{
	LineTrack_SpeedPIState *State=&LineTrack_SpeedPI[Wheel];
	float TargetSpeed;
	float RawSpeed;
	float FilterAlpha;
	float Error;
	float FeedForward;
	float Output;
	float IntegralScale;
	uint8_t AllowIntegral;

	if(TargetSpeedMMPS<=0)
	{
		State->FilteredSpeed=0.0f;
		State->Integral=0.0f;
		return 0;
	}

	if(SamplePeriodS<=0.0f)
		SamplePeriodS=LINE_TRACK_SPEED_NOMINAL_PERIOD_S;
	TargetSpeed=(float)TargetSpeedMMPS/1000.0f;
	RawSpeed=(float)EncoderDelta*LINE_TRACK_WHEEL_CIRCUMFERENCE_M/
		(LINE_TRACK_ENCODER_COUNTS_PER_REV*SamplePeriodS);
	FilterAlpha=SamplePeriodS/
		(LINE_TRACK_SPEED_FILTER_TIME_S+SamplePeriodS);
	State->FilteredSpeed+=FilterAlpha*
		(RawSpeed-State->FilteredSpeed);
	Error=TargetSpeed-State->FilteredSpeed;
	FeedForward=LINE_TRACK_SPEED_PWM_STATIC+
		LINE_TRACK_SPEED_PWM_PER_MPS*TargetSpeed;
	Output=FeedForward+LINE_TRACK_SPEED_PI_KP*Error+State->Integral;

	AllowIntegral=(Output>=0.0f&&Output<=LINE_TRACK_SPEED_PWM_MAX)||
				  (Output>LINE_TRACK_SPEED_PWM_MAX&&Error<0.0f)||
				  (Output<0.0f&&Error>0.0f);
	if(AllowIntegral)
	{
		IntegralScale=SamplePeriodS/
			LINE_TRACK_SPEED_NOMINAL_PERIOD_S;
		IntegralScale=LineTrack_ClampFloat(IntegralScale,0.25f,5.0f);
		State->Integral+=LINE_TRACK_SPEED_PI_KI*Error*IntegralScale;
		State->Integral=LineTrack_ClampFloat(
			State->Integral,-LINE_TRACK_SPEED_PI_LIMIT,
			LINE_TRACK_SPEED_PI_LIMIT);
	}

	Output=FeedForward+LINE_TRACK_SPEED_PI_KP*Error+State->Integral;
	Output=LineTrack_ClampFloat(
		Output,0.0f,LINE_TRACK_SPEED_PWM_MAX);
	return (int32_t)(Output+0.5f);
}

static void LineTrack_SpeedControlStep(uint32_t SampleCycles)
{
	int16_t PhysicalDelta[DCMotor_Count];
	uint8_t Wheel;
	float SamplePeriodS=(float)SampleCycles/(float)SystemCoreClock;

	WheelEncoder_ReadAll(PhysicalDelta);
	for(Wheel=0;Wheel<DCMotor_Count;Wheel++)
	{
		int16_t LogicalDelta;
		int32_t TargetSpeed;
		int32_t PWM;

		if(Wheel==LINE_TRACK_LEFT_DRIVE_WHEEL)
		{
			TargetSpeed=LineTrack_Target.LeftSpeed;
		}
		else if(Wheel==LINE_TRACK_RIGHT_DRIVE_WHEEL)
		{
			TargetSpeed=LineTrack_Target.RightSpeed;
		}
		else
		{
			LineTrack_SpeedPI[Wheel].FilteredSpeed=0.0f;
			LineTrack_SpeedPI[Wheel].Integral=0.0f;
			DCMotorTest_SetLogicalPWM((DCMotor_ID)Wheel,0);
			continue;
		}

		LogicalDelta=DCMotorTest_LogicalForwardSign[Wheel]*
			PhysicalDelta[DCMotorTest_LogicalToPhysical[Wheel]];
		PWM=LineTrack_SpeedPICalc(
			(DCMotor_ID)Wheel,TargetSpeed,
			(int16_t)DCMotorTest_Abs32(LogicalDelta),SamplePeriodS);
		DCMotorTest_SetLogicalPWM((DCMotor_ID)Wheel,PWM);
	}
}

static void LineTrack_ImmediateStop(void)
{
	LineTrack_TargetReset();
	LineTrack_SpeedPIReset();
	DCMotor_CoastAll();
	WheelEncoder_ResetAll();
}

static uint32_t LineTrack_BrakeStop(void)
{
	uint32_t StartCycle=DWT->CYCCNT;
	uint16_t ElapsedMs=0;
	uint8_t StableSamples=0;

	LineTrack_TargetReset();
	LineTrack_SpeedPIReset();
	DCMotor_CoastAll();
	DCMotor_Brake(
		DCMotorTest_LogicalToPhysical[LINE_TRACK_LEFT_DRIVE_WHEEL]);
	DCMotor_Brake(
		DCMotorTest_LogicalToPhysical[LINE_TRACK_RIGHT_DRIVE_WHEEL]);
	WheelEncoder_ResetAll();

	while(ElapsedMs<LINE_TRACK_BRAKE_MAX_MS&&DCMotor_EnableSwitchOn())
	{
		int16_t PhysicalDelta[DCMotor_Count];
		int16_t LeftDelta;
		int16_t RightDelta;

		Delay_ms(2);
		ElapsedMs+=2;
		WheelEncoder_ReadAll(PhysicalDelta);
		LeftDelta=PhysicalDelta[
			DCMotorTest_LogicalToPhysical[LINE_TRACK_LEFT_DRIVE_WHEEL]];
		RightDelta=PhysicalDelta[
			DCMotorTest_LogicalToPhysical[LINE_TRACK_RIGHT_DRIVE_WHEEL]];

		if(ElapsedMs>=LINE_TRACK_BRAKE_MIN_MS&&
		   DCMotorTest_Abs32(LeftDelta)<=LINE_TRACK_BRAKE_STOP_COUNTS&&
		   DCMotorTest_Abs32(RightDelta)<=LINE_TRACK_BRAKE_STOP_COUNTS)
		{
			StableSamples++;
			if(StableSamples>=LINE_TRACK_BRAKE_STABLE_SAMPLES)break;
		}
		else StableSamples=0;
	}

	DCMotor_CoastAll();
	WheelEncoder_ResetAll();
	return (uint32_t)(DWT->CYCCNT-StartCycle);
}

static void LineTrack_ClockInit(void)
{
	CoreDebug->DEMCR|=CoreDebug_DEMCR_TRCENA_Msk;
	DWT->CYCCNT=0;
	DWT->CTRL|=DWT_CTRL_CYCCNTENA_Msk;
}

static uint32_t LineTrack_WaitNextSpeedTick(uint32_t NextCycle)
{
	uint32_t PeriodCycles=SystemCoreClock/
		(1000000U/LINE_TRACK_SPEED_LOOP_US);
	int32_t Lateness;

	while((int32_t)(DWT->CYCCNT-NextCycle)<0);
	Lateness=(int32_t)(DWT->CYCCNT-NextCycle);
	if(Lateness>(int32_t)PeriodCycles)
		return DWT->CYCCNT+PeriodCycles;
	return NextCycle+PeriodCycles;
}

static uint8_t LineTrack_WaitStart(uint32_t *StartCycle)
{
	uint8_t Raw[LINE_TRACK_SENSOR_COUNT];
	char SensorLine[]="R:0000000:L     ";

	while(1)
	{
		uint8_t Index;

		LineTrack_ReadRaw(Raw);
		for(Index=0;Index<LINE_TRACK_SENSOR_COUNT;Index++)
		{
			SensorLine[2+Index]=Raw[Index]?'1':'0';
		}
		OLED_ShowString(1,1,"TASK1 A LAP     ");
		OLED_ShowString(2,1,"L2 BLACK = STOP ");
		OLED_ShowString(3,1,SensorLine);
		OLED_ShowString(4,1,"PRESS KEY START ");

		if(GPIO_ReadInputDataBit(GPIOE,GPIO_Pin_0)==RESET)
		{
			Delay_ms(25);
			if(GPIO_ReadInputDataBit(GPIOE,GPIO_Pin_0)==RESET)
			{
				if(DCMotor_EnableSwitchOn())
				{
					while(GPIO_ReadInputDataBit(GPIOE,GPIO_Pin_0)==RESET)
						Delay_ms(5);
					Delay_ms(100);
					{
						uint8_t ActiveLevel=
							LineTrack_DetectActiveLevelStable();

						LineTrack_ClockInit();
						*StartCycle=DWT->CYCCNT;
						return ActiveLevel;
					}
				}
				while(GPIO_ReadInputDataBit(GPIOE,GPIO_Pin_0)==RESET)Delay_ms(5);
				Delay_ms(25);
				OLED_ShowString(4,1,"ENABLE SW OFF   ");
				Delay_ms(500);
			}
		}
		Delay_ms(25);
	}
}

static float LineTrack_AbsFloat(float Value)
{
	return Value<0.0f?-Value:Value;
}

static float LineTrack_Deadband(float Value,float Deadband)
{
	if(Value>Deadband)return Value-Deadband;
	if(Value<-Deadband)return Value+Deadband;
	return 0.0f;
}

static void LineTrack_FormatTime(uint64_t ElapsedCycles,char TimeLine[17])
{
	uint32_t Centiseconds=(uint32_t)(
		(ElapsedCycles*100U)/(uint64_t)SystemCoreClock);

	if(Centiseconds>9999U)Centiseconds=9999U;
	TimeLine[5]=(char)('0'+Centiseconds/1000U%10U);
	TimeLine[6]=(char)('0'+Centiseconds/100U%10U);
	TimeLine[8]=(char)('0'+Centiseconds/10U%10U);
	TimeLine[9]=(char)('0'+Centiseconds%10U);
}

static void LineTrack_ShowTime(uint64_t ElapsedCycles)
{
	char TimeLine[]="TIME:00.00s     ";

	LineTrack_FormatTime(ElapsedCycles,TimeLine);
	OLED_ShowString(1,1,TimeLine);
}

static void LineTrack_WaitStopped(uint64_t ElapsedCycles)
{
	LineTrack_ShowTime(ElapsedCycles);
	DCMotorTest_WaitKey();
}

static void LineTrack_Control(uint8_t ActiveLevel,uint32_t StartCycle)
{
	int32_t LastValidError=0;
	float FilteredError=0.0f;
	float FilteredDerivative=0.0f;
	uint16_t LostCycles=0;
	uint8_t OuterLoopDivider=0;
	uint8_t LapComplete=0;
	uint8_t LineLost=0;
	uint32_t NextCycle;
	uint32_t PeriodCycles;
	uint32_t PreviousCycle;
	uint32_t SampleCycles;
	uint64_t ElapsedCycles;
	uint64_t NextTimeDisplayCycles=
		(uint64_t)SystemCoreClock*LINE_TRACK_TIME_DISPLAY_MS/1000U;

	LineTrack_SpeedPIReset();
	LineTrack_TargetReset();
	WheelEncoder_ResetAll();
	LineTrack_SensorFilterReset();
	OLED_Clean();
	LineTrack_ShowTime(0);
	PeriodCycles=SystemCoreClock/(1000000U/LINE_TRACK_SPEED_LOOP_US);
	PreviousCycle=DWT->CYCCNT;
	ElapsedCycles=(uint32_t)(PreviousCycle-StartCycle);
	NextCycle=PreviousCycle+PeriodCycles;

	while(1)
	{
		if(!DCMotor_EnableSwitchOn())
		{
			LineTrack_ImmediateStop();
			break;
		}
		if(GPIO_ReadInputDataBit(GPIOE,GPIO_Pin_0)==RESET)
		{
			/* Remove PWM before debounce/release handling: this is an E-stop. */
			LineTrack_ImmediateStop();
			Delay_ms(25);
			while(GPIO_ReadInputDataBit(GPIOE,GPIO_Pin_0)==RESET)Delay_ms(5);
			Delay_ms(25);
			break;
		}

		NextCycle=LineTrack_WaitNextSpeedTick(NextCycle);
		{
			uint32_t CurrentCycle=DWT->CYCCNT;
			SampleCycles=(uint32_t)(CurrentCycle-PreviousCycle);
			ElapsedCycles+=SampleCycles;
			PreviousCycle=CurrentCycle;
		}
		if(!DCMotor_EnableSwitchOn())continue;
		if(GPIO_ReadInputDataBit(GPIOE,GPIO_Pin_0)==RESET)continue;

		LineTrack_SensorFilterSample();
		if(LineTrack_FinishDetected(ActiveLevel))
		{
			LapComplete=1;
			break;
		}
		OuterLoopDivider++;
		if(OuterLoopDivider>=LINE_TRACK_OUTER_LOOP_DIVIDER)
		{
			int32_t Error=LastValidError;
			uint8_t WideLine=0;
			uint8_t ActiveMask=0;
			uint8_t ActiveCount;

			OuterLoopDivider=0;
			ActiveCount=LineTrack_ReadFilteredError(
				ActiveLevel,LastValidError,&Error,&WideLine,&ActiveMask);

			if(ActiveCount>0)
			{
				float RawError=(float)Error/1000.0f;
				float NewFilteredError=FilteredError+
					LINE_TRACK_ERROR_FILTER_ALPHA*
					(RawError-FilteredError);
				float RawDerivative=NewFilteredError-FilteredError;
				float Severity;
				float SpeedRange;
				float BaseSpeed;
				float SteeringError;
				float SteeringDerivative;
				float Correction;

				FilteredDerivative+=LINE_TRACK_D_FILTER_ALPHA*
					(RawDerivative-FilteredDerivative);
				FilteredError=NewFilteredError;
				if(!WideLine)LastValidError=Error;
				LostCycles=0;

				Severity=0.7f*LineTrack_AbsFloat(FilteredError)/3.0f+
					0.3f*LineTrack_AbsFloat(FilteredDerivative)/0.5f;
				Severity=LineTrack_ClampFloat(Severity,0.0f,1.0f);
				SpeedRange=(float)(LINE_TRACK_BASE_SPEED-
					LINE_TRACK_CURVE_SPEED);
				BaseSpeed=(float)LINE_TRACK_CURVE_SPEED+
					SpeedRange*(1.0f-Severity)*(1.0f-Severity);
				if(WideLine)BaseSpeed=(float)LINE_TRACK_CURVE_SPEED;

				SteeringError=LineTrack_Deadband(
					FilteredError,LINE_TRACK_CENTER_DEADBAND);
				SteeringDerivative=LineTrack_Deadband(
					FilteredDerivative,LINE_TRACK_D_DEADBAND);
				Correction=LINE_TRACK_STEER_KP*SteeringError+
					LINE_TRACK_STEER_KD*SteeringDerivative;
				Correction=LineTrack_ClampFloat(
					Correction,-LINE_TRACK_MAX_CORRECTION,
					LINE_TRACK_MAX_CORRECTION);
				LineTrack_UpdateForwardTargets(
					(int32_t)(BaseSpeed+Correction),
					(int32_t)(BaseSpeed-Correction));
			}
			else
			{
				LostCycles++;
				FilteredDerivative*=0.70f;
				if(LostCycles<=LINE_TRACK_LOST_HOLD_CYCLES)
				{
					float Correction=LineTrack_ClampFloat(
						LINE_TRACK_STEER_KP*LineTrack_Deadband(
							FilteredError,LINE_TRACK_CENTER_DEADBAND),
						-LINE_TRACK_MAX_CORRECTION,
						LINE_TRACK_MAX_CORRECTION);
					LineTrack_UpdateForwardTargets(
						(int32_t)((float)LINE_TRACK_CURVE_SPEED+Correction),
						(int32_t)((float)LINE_TRACK_CURVE_SPEED-Correction));
				}
				else if(LostCycles<LINE_TRACK_LOST_STOP_CYCLES)
				{
					if(LastValidError>0)
					{
						LineTrack_UpdateForwardTargets(
							LINE_TRACK_SEARCH_OUTER_SPEED,
							LINE_TRACK_SEARCH_INNER_SPEED);
					}
					else if(LastValidError<0)
					{
						LineTrack_UpdateForwardTargets(
							LINE_TRACK_SEARCH_INNER_SPEED,
							LINE_TRACK_SEARCH_OUTER_SPEED);
						}
						else LineTrack_ImmediateStop();
					}
					else
					{
						/* A long line loss is latched; require a new key start. */
						LineTrack_ImmediateStop();
						LineLost=1;
						break;
					}
			}
		}

		LineTrack_SpeedControlStep(SampleCycles);
		if(ElapsedCycles>=NextTimeDisplayCycles)
		{
			LineTrack_ShowTime(ElapsedCycles);
			do
			{
				NextTimeDisplayCycles+=
					(uint64_t)SystemCoreClock*
					LINE_TRACK_TIME_DISPLAY_MS/1000U;
			}while(NextTimeDisplayCycles<=ElapsedCycles);
		}
	}
	if(LapComplete)
	{
		ElapsedCycles+=LineTrack_BrakeStop();
		LineTrack_WaitStopped(ElapsedCycles);
	}
	else if(LineLost)
	{
		ElapsedCycles+=LineTrack_BrakeStop();
		LineTrack_WaitStopped(ElapsedCycles);
	}
	else LineTrack_ImmediateStop();
}

void DCMotorLineTrack_Run(void)
{
	SystemCoreClockUpdate();
	DCMotorTest_KeyInit();
	LineTrack_GPIOInit();
	OLED_Init();
	DCMotor_Init();
	WheelEncoder_Init();

	while(1)
	{
		uint32_t StartCycle;
		uint8_t ActiveLevel=LineTrack_WaitStart(&StartCycle);
		LineTrack_Control(ActiveLevel,StartCycle);
		DCMotor_CoastAll();
		Delay_ms(100);
	}
}
