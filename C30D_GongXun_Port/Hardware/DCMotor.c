#include "stm32f4xx.h"
#include "stm32f4xx_conf.h"
#include "DCMotor.h"

static void DCMotor_GPIOInit(void)
{
	GPIO_InitTypeDef GPIO_InitStructure;

	RCC_AHB1PeriphClockCmd(RCC_AHB1Periph_GPIOB|RCC_AHB1Periph_GPIOD|RCC_AHB1Periph_GPIOE,ENABLE);

	GPIO_InitStructure.GPIO_Mode=GPIO_Mode_AF;
	GPIO_InitStructure.GPIO_OType=GPIO_OType_PP;
	GPIO_InitStructure.GPIO_PuPd=GPIO_PuPd_UP;
	GPIO_InitStructure.GPIO_Speed=GPIO_Speed_100MHz;

	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_8|GPIO_Pin_9;
	GPIO_Init(GPIOB,&GPIO_InitStructure);
	GPIO_PinAFConfig(GPIOB,GPIO_PinSource8,GPIO_AF_TIM10);
	GPIO_PinAFConfig(GPIOB,GPIO_PinSource9,GPIO_AF_TIM11);

	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_5|GPIO_Pin_6|GPIO_Pin_9|GPIO_Pin_11|GPIO_Pin_13|GPIO_Pin_14;
	GPIO_Init(GPIOE,&GPIO_InitStructure);
	GPIO_PinAFConfig(GPIOE,GPIO_PinSource5,GPIO_AF_TIM9);
	GPIO_PinAFConfig(GPIOE,GPIO_PinSource6,GPIO_AF_TIM9);
	GPIO_PinAFConfig(GPIOE,GPIO_PinSource9,GPIO_AF_TIM1);
	GPIO_PinAFConfig(GPIOE,GPIO_PinSource11,GPIO_AF_TIM1);
	GPIO_PinAFConfig(GPIOE,GPIO_PinSource13,GPIO_AF_TIM1);
	GPIO_PinAFConfig(GPIOE,GPIO_PinSource14,GPIO_AF_TIM1);

	GPIO_InitStructure.GPIO_Mode=GPIO_Mode_IN;
	GPIO_InitStructure.GPIO_PuPd=GPIO_PuPd_UP;
	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_3;
	GPIO_Init(GPIOD,&GPIO_InitStructure);
}

static void DCMotor_TimerInit(void)
{
	TIM_TimeBaseInitTypeDef TIM_TimeBaseInitStructure;
	TIM_OCInitTypeDef TIM_OCInitStructure;

	RCC_APB2PeriphClockCmd(RCC_APB2Periph_TIM1|RCC_APB2Periph_TIM9|
						  RCC_APB2Periph_TIM10|RCC_APB2Periph_TIM11,ENABLE);

	TIM_TimeBaseStructInit(&TIM_TimeBaseInitStructure);
	TIM_TimeBaseInitStructure.TIM_Period=DCMOTOR_PWM_PERIOD;
	TIM_TimeBaseInitStructure.TIM_Prescaler=0;
	TIM_TimeBaseInitStructure.TIM_ClockDivision=TIM_CKD_DIV1;
	TIM_TimeBaseInitStructure.TIM_CounterMode=TIM_CounterMode_Up;
	TIM_TimeBaseInitStructure.TIM_RepetitionCounter=0;
	TIM_TimeBaseInit(TIM1,&TIM_TimeBaseInitStructure);
	TIM_TimeBaseInit(TIM9,&TIM_TimeBaseInitStructure);
	TIM_TimeBaseInit(TIM10,&TIM_TimeBaseInitStructure);
	TIM_TimeBaseInit(TIM11,&TIM_TimeBaseInitStructure);

	TIM_OCStructInit(&TIM_OCInitStructure);
	TIM_OCInitStructure.TIM_OCMode=TIM_OCMode_PWM1;
	TIM_OCInitStructure.TIM_OutputState=TIM_OutputState_Enable;
	TIM_OCInitStructure.TIM_OCPolarity=TIM_OCPolarity_High;
	TIM_OCInitStructure.TIM_Pulse=0;

	TIM_OC1Init(TIM1,&TIM_OCInitStructure);
	TIM_OC2Init(TIM1,&TIM_OCInitStructure);
	TIM_OC3Init(TIM1,&TIM_OCInitStructure);
	TIM_OC4Init(TIM1,&TIM_OCInitStructure);
	TIM_OC1Init(TIM9,&TIM_OCInitStructure);
	TIM_OC2Init(TIM9,&TIM_OCInitStructure);
	TIM_OC1Init(TIM10,&TIM_OCInitStructure);
	TIM_OC1Init(TIM11,&TIM_OCInitStructure);

	TIM_OC1PreloadConfig(TIM1,TIM_OCPreload_Enable);
	TIM_OC2PreloadConfig(TIM1,TIM_OCPreload_Enable);
	TIM_OC3PreloadConfig(TIM1,TIM_OCPreload_Enable);
	TIM_OC4PreloadConfig(TIM1,TIM_OCPreload_Enable);
	TIM_OC1PreloadConfig(TIM9,TIM_OCPreload_Enable);
	TIM_OC2PreloadConfig(TIM9,TIM_OCPreload_Enable);
	TIM_OC1PreloadConfig(TIM10,TIM_OCPreload_Enable);
	TIM_OC1PreloadConfig(TIM11,TIM_OCPreload_Enable);

	TIM_ARRPreloadConfig(TIM1,ENABLE);
	TIM_ARRPreloadConfig(TIM9,ENABLE);
	TIM_ARRPreloadConfig(TIM10,ENABLE);
	TIM_ARRPreloadConfig(TIM11,ENABLE);

	TIM_CtrlPWMOutputs(TIM1,ENABLE);
	TIM_Cmd(TIM1,ENABLE);
	TIM_Cmd(TIM9,ENABLE);
	TIM_Cmd(TIM10,ENABLE);
	TIM_Cmd(TIM11,ENABLE);
}

static uint16_t DCMotor_ClampPWM(int32_t PWM)
{
	if(PWM<0)PWM=-PWM;
	if(PWM>DCMOTOR_PWM_PERIOD)PWM=DCMOTOR_PWM_PERIOD;
	return (uint16_t)PWM;
}

void DCMotor_Init(void)
{
	DCMotor_GPIOInit();
	DCMotor_TimerInit();
	DCMotor_CoastAll();
}

void DCMotor_SetPWM(DCMotor_ID Motor,int32_t PWM)
{
	uint16_t Magnitude;

	if(Motor>=DCMotor_Count)return;
	if(PWM==0)
	{
		DCMotor_Coast(Motor);
		return;
	}

	Magnitude=DCMotor_ClampPWM(PWM);

	switch(Motor)
	{
		case DCMotor_A:
			if(PWM<0)
			{
				TIM11->CCR1=DCMOTOR_PWM_PERIOD;
				TIM10->CCR1=DCMOTOR_PWM_PERIOD-Magnitude;
			}
			else
			{
				TIM10->CCR1=DCMOTOR_PWM_PERIOD;
				TIM11->CCR1=DCMOTOR_PWM_PERIOD-Magnitude;
			}
			break;

		case DCMotor_B:
			if(PWM<0)
			{
				TIM9->CCR1=DCMOTOR_PWM_PERIOD;
				TIM9->CCR2=DCMOTOR_PWM_PERIOD-Magnitude;
			}
			else
			{
				TIM9->CCR2=DCMOTOR_PWM_PERIOD;
				TIM9->CCR1=DCMOTOR_PWM_PERIOD-Magnitude;
			}
			break;

		case DCMotor_C:
			if(PWM<0)
			{
				TIM1->CCR1=DCMOTOR_PWM_PERIOD;
				TIM1->CCR2=DCMOTOR_PWM_PERIOD-Magnitude;
			}
			else
			{
				TIM1->CCR2=DCMOTOR_PWM_PERIOD;
				TIM1->CCR1=DCMOTOR_PWM_PERIOD-Magnitude;
			}
			break;

		case DCMotor_D:
			if(PWM<0)
			{
				TIM1->CCR4=DCMOTOR_PWM_PERIOD;
				TIM1->CCR3=DCMOTOR_PWM_PERIOD-Magnitude;
			}
			else
			{
				TIM1->CCR3=DCMOTOR_PWM_PERIOD;
				TIM1->CCR4=DCMOTOR_PWM_PERIOD-Magnitude;
			}
			break;

		default:
			break;
	}
}

void DCMotor_Brake(DCMotor_ID Motor)
{
	switch(Motor)
	{
		case DCMotor_A:
			TIM10->CCR1=DCMOTOR_PWM_PERIOD;
			TIM11->CCR1=DCMOTOR_PWM_PERIOD;
			break;
		case DCMotor_B:
			TIM9->CCR1=DCMOTOR_PWM_PERIOD;
			TIM9->CCR2=DCMOTOR_PWM_PERIOD;
			break;
		case DCMotor_C:
			TIM1->CCR1=DCMOTOR_PWM_PERIOD;
			TIM1->CCR2=DCMOTOR_PWM_PERIOD;
			break;
		case DCMotor_D:
			TIM1->CCR3=DCMOTOR_PWM_PERIOD;
			TIM1->CCR4=DCMOTOR_PWM_PERIOD;
			break;
		default:
			break;
	}
}

void DCMotor_BrakeAll(void)
{
	DCMotor_Brake(DCMotor_A);
	DCMotor_Brake(DCMotor_B);
	DCMotor_Brake(DCMotor_C);
	DCMotor_Brake(DCMotor_D);
}

void DCMotor_Coast(DCMotor_ID Motor)
{
	switch(Motor)
	{
		case DCMotor_A:
			TIM10->CCR1=0;
			TIM11->CCR1=0;
			break;
		case DCMotor_B:
			TIM9->CCR1=0;
			TIM9->CCR2=0;
			break;
		case DCMotor_C:
			TIM1->CCR1=0;
			TIM1->CCR2=0;
			break;
		case DCMotor_D:
			TIM1->CCR3=0;
			TIM1->CCR4=0;
			break;
		default:
			break;
	}
}

void DCMotor_CoastAll(void)
{
	DCMotor_Coast(DCMotor_A);
	DCMotor_Coast(DCMotor_B);
	DCMotor_Coast(DCMotor_C);
	DCMotor_Coast(DCMotor_D);
}

uint8_t DCMotor_EnableSwitchOn(void)
{
	return GPIO_ReadInputDataBit(GPIOD,GPIO_Pin_3)==SET;
}
