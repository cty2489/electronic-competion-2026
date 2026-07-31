#include "stm32f4xx.h"
#include "stm32f4xx_conf.h"
#include "WheelEncoder.h"

static void WheelEncoder_ConfigureTimer(TIM_TypeDef *TIMx)
{
	TIM_TimeBaseInitTypeDef TIM_TimeBaseInitStructure;
	TIM_ICInitTypeDef TIM_ICInitStructure;

	TIM_TimeBaseStructInit(&TIM_TimeBaseInitStructure);
	TIM_TimeBaseInitStructure.TIM_Prescaler=0;
	TIM_TimeBaseInitStructure.TIM_Period=0xFFFF;
	TIM_TimeBaseInitStructure.TIM_ClockDivision=TIM_CKD_DIV1;
	TIM_TimeBaseInitStructure.TIM_CounterMode=TIM_CounterMode_Up;
	TIM_TimeBaseInit(TIMx,&TIM_TimeBaseInitStructure);

	TIM_EncoderInterfaceConfig(TIMx,TIM_EncoderMode_TI12,TIM_ICPolarity_Rising,TIM_ICPolarity_Rising);

	TIM_ICStructInit(&TIM_ICInitStructure);
	TIM_ICInitStructure.TIM_ICFilter=4;
	TIM_ICInitStructure.TIM_Channel=TIM_Channel_1;
	TIM_ICInit(TIMx,&TIM_ICInitStructure);
	TIM_ICInitStructure.TIM_Channel=TIM_Channel_2;
	TIM_ICInit(TIMx,&TIM_ICInitStructure);

	TIM_SetCounter(TIMx,0);
	TIM_Cmd(TIMx,ENABLE);
}

void WheelEncoder_Init(void)
{
	GPIO_InitTypeDef GPIO_InitStructure;

	RCC_APB1PeriphClockCmd(RCC_APB1Periph_TIM2|RCC_APB1Periph_TIM3|
						  RCC_APB1Periph_TIM4|RCC_APB1Periph_TIM5,ENABLE);
	RCC_AHB1PeriphClockCmd(RCC_AHB1Periph_GPIOA|RCC_AHB1Periph_GPIOB,ENABLE);

	GPIO_InitStructure.GPIO_Mode=GPIO_Mode_AF;
	GPIO_InitStructure.GPIO_OType=GPIO_OType_PP;
	GPIO_InitStructure.GPIO_PuPd=GPIO_PuPd_UP;
	GPIO_InitStructure.GPIO_Speed=GPIO_Speed_100MHz;

	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_15;
	GPIO_Init(GPIOA,&GPIO_InitStructure);
	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_3|GPIO_Pin_4|GPIO_Pin_5|GPIO_Pin_6|GPIO_Pin_7;
	GPIO_Init(GPIOB,&GPIO_InitStructure);
	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_0|GPIO_Pin_1;
	GPIO_Init(GPIOA,&GPIO_InitStructure);

	GPIO_PinAFConfig(GPIOA,GPIO_PinSource15,GPIO_AF_TIM2);
	GPIO_PinAFConfig(GPIOB,GPIO_PinSource3,GPIO_AF_TIM2);
	GPIO_PinAFConfig(GPIOB,GPIO_PinSource4,GPIO_AF_TIM3);
	GPIO_PinAFConfig(GPIOB,GPIO_PinSource5,GPIO_AF_TIM3);
	GPIO_PinAFConfig(GPIOB,GPIO_PinSource6,GPIO_AF_TIM4);
	GPIO_PinAFConfig(GPIOB,GPIO_PinSource7,GPIO_AF_TIM4);
	GPIO_PinAFConfig(GPIOA,GPIO_PinSource0,GPIO_AF_TIM5);
	GPIO_PinAFConfig(GPIOA,GPIO_PinSource1,GPIO_AF_TIM5);

	WheelEncoder_ConfigureTimer(TIM2);
	WheelEncoder_ConfigureTimer(TIM3);
	WheelEncoder_ConfigureTimer(TIM4);
	WheelEncoder_ConfigureTimer(TIM5);
}

void WheelEncoder_ResetAll(void)
{
	TIM_SetCounter(TIM2,0);
	TIM_SetCounter(TIM3,0);
	TIM_SetCounter(TIM4,0);
	TIM_SetCounter(TIM5,0);
}

int16_t WheelEncoder_ReadDelta(DCMotor_ID Encoder)
{
	int16_t Delta;
	TIM_TypeDef *TIMx;

	switch(Encoder)
	{
		case DCMotor_A:TIMx=TIM2;break;
		case DCMotor_B:TIMx=TIM3;break;
		case DCMotor_C:TIMx=TIM4;break;
		case DCMotor_D:TIMx=TIM5;break;
		default:return 0;
	}

	Delta=(int16_t)TIM_GetCounter(TIMx);
	TIM_SetCounter(TIMx,0);
	return Delta;
}

void WheelEncoder_ReadAll(int16_t Delta[DCMotor_Count])
{
	Delta[DCMotor_A]=WheelEncoder_ReadDelta(DCMotor_A);
	Delta[DCMotor_B]=WheelEncoder_ReadDelta(DCMotor_B);
	Delta[DCMotor_C]=WheelEncoder_ReadDelta(DCMotor_C);
	Delta[DCMotor_D]=WheelEncoder_ReadDelta(DCMotor_D);
}
