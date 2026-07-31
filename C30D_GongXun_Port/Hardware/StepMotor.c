#include "stm32f4xx.h"
#include "stm32f4xx_dma.h"
#include "stm32f4xx_gpio.h"
#include "stm32f4xx_rcc.h"
#include "stm32f4xx_usart.h"
#include "StepMotor.h"

#define STEP_MOTOR_TX_BUFFER_SIZE	13U
#define STEP_MOTOR_MIN_ID			1U
#define STEP_MOTOR_MAX_ID			6U

static uint8_t StepMotor_TxData[STEP_MOTOR_TX_BUFFER_SIZE];

static uint8_t StepMotor_IDValid(uint8_t ID)
{
	return ID>=STEP_MOTOR_MIN_ID&&ID<=STEP_MOTOR_MAX_ID;
}

/*
 * Commands are infrequent mechanism actions, so waiting about 1 ms for the
 * 115200-baud DMA transfer is preferable to a permanent timer interrupt.
 */
static void StepMotor_Send(uint8_t Length)
{
	DMA_Cmd(DMA1_Stream6,DISABLE);
	while(DMA_GetCmdStatus(DMA1_Stream6)!=DISABLE);
	DMA_ClearFlag(DMA1_Stream6,DMA_FLAG_FEIF6|DMA_FLAG_DMEIF6|
				  DMA_FLAG_TEIF6|DMA_FLAG_HTIF6|DMA_FLAG_TCIF6);
	DMA_SetCurrDataCounter(DMA1_Stream6,Length);
	DMA_Cmd(DMA1_Stream6,ENABLE);

	while(DMA_GetFlagStatus(DMA1_Stream6,DMA_FLAG_TCIF6)==RESET);
	while(USART_GetFlagStatus(USART2,USART_FLAG_TC)==RESET);

	DMA_Cmd(DMA1_Stream6,DISABLE);
	while(DMA_GetCmdStatus(DMA1_Stream6)!=DISABLE);
	DMA_ClearFlag(DMA1_Stream6,DMA_FLAG_FEIF6|DMA_FLAG_DMEIF6|
				  DMA_FLAG_TEIF6|DMA_FLAG_HTIF6|DMA_FLAG_TCIF6);
}

void StepMotor_Init(void)
{
	GPIO_InitTypeDef GPIO_InitStructure;
	USART_InitTypeDef USART_InitStructure;
	DMA_InitTypeDef DMA_InitStructure;

	RCC_AHB1PeriphClockCmd(
		RCC_AHB1Periph_DMA1|RCC_AHB1Periph_GPIOD,ENABLE);
	RCC_APB1PeriphClockCmd(RCC_APB1Periph_USART2,ENABLE);

	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_5;
	GPIO_InitStructure.GPIO_Mode=GPIO_Mode_AF;
	GPIO_InitStructure.GPIO_Speed=GPIO_Speed_100MHz;
	GPIO_InitStructure.GPIO_OType=GPIO_OType_PP;
	GPIO_InitStructure.GPIO_PuPd=GPIO_PuPd_UP;
	GPIO_Init(GPIOD,&GPIO_InitStructure);
	GPIO_PinAFConfig(GPIOD,GPIO_PinSource5,GPIO_AF_USART2);

	USART_InitStructure.USART_BaudRate=115200;
	USART_InitStructure.USART_WordLength=USART_WordLength_8b;
	USART_InitStructure.USART_StopBits=USART_StopBits_1;
	USART_InitStructure.USART_Parity=USART_Parity_No;
	USART_InitStructure.USART_HardwareFlowControl=
		USART_HardwareFlowControl_None;
	USART_InitStructure.USART_Mode=USART_Mode_Tx;
	USART_Init(USART2,&USART_InitStructure);

	DMA_Cmd(DMA1_Stream6,DISABLE);
	while(DMA_GetCmdStatus(DMA1_Stream6)!=DISABLE);
	DMA_DeInit(DMA1_Stream6);
	while(DMA_GetCmdStatus(DMA1_Stream6)!=DISABLE);

	DMA_InitStructure.DMA_Channel=DMA_Channel_4;
	DMA_InitStructure.DMA_PeripheralBaseAddr=(uint32_t)&USART2->DR;
	DMA_InitStructure.DMA_Memory0BaseAddr=(uint32_t)StepMotor_TxData;
	DMA_InitStructure.DMA_DIR=DMA_DIR_MemoryToPeripheral;
	DMA_InitStructure.DMA_BufferSize=1;
	DMA_InitStructure.DMA_PeripheralInc=DMA_PeripheralInc_Disable;
	DMA_InitStructure.DMA_MemoryInc=DMA_MemoryInc_Enable;
	DMA_InitStructure.DMA_PeripheralDataSize=DMA_PeripheralDataSize_Byte;
	DMA_InitStructure.DMA_MemoryDataSize=DMA_MemoryDataSize_Byte;
	DMA_InitStructure.DMA_Mode=DMA_Mode_Normal;
	DMA_InitStructure.DMA_Priority=DMA_Priority_High;
	DMA_InitStructure.DMA_FIFOMode=DMA_FIFOMode_Disable;
	DMA_InitStructure.DMA_FIFOThreshold=DMA_FIFOThreshold_1QuarterFull;
	DMA_InitStructure.DMA_MemoryBurst=DMA_MemoryBurst_Single;
	DMA_InitStructure.DMA_PeripheralBurst=DMA_PeripheralBurst_Single;
	DMA_Init(DMA1_Stream6,&DMA_InitStructure);

	USART_DMACmd(USART2,USART_DMAReq_Tx,ENABLE);
	USART_Cmd(USART2,ENABLE);
}

void StepMotor_Enable(uint8_t ID)
{
	if(!StepMotor_IDValid(ID))return;

	StepMotor_TxData[0]=ID;
	StepMotor_TxData[1]=0xF3;
	StepMotor_TxData[2]=0xAB;
	StepMotor_TxData[3]=0x01;
	StepMotor_TxData[4]=0x00;
	StepMotor_TxData[5]=0x6B;
	StepMotor_Send(6);
}

void StepMotor_ZeroHere(uint8_t ID)
{
	if(!StepMotor_IDValid(ID))return;

	StepMotor_TxData[0]=ID;
	StepMotor_TxData[1]=0x0A;
	StepMotor_TxData[2]=0x6D;
	StepMotor_TxData[3]=0x6B;
	StepMotor_Send(4);
}

static void StepMotor_MovePosition(uint8_t ID,int32_t Step,
	uint16_t Speed,uint8_t Acc,uint8_t Absolute)
{
	uint8_t Direction;
	uint32_t AbsoluteStep;

	if(!StepMotor_IDValid(ID)||Speed==0)return;
	if(!Absolute&&Step==0)return;
	if(Step>0)
	{
		Direction=0;
		AbsoluteStep=(uint32_t)Step;
	}
	else
	{
		Direction=1;
		AbsoluteStep=(uint32_t)(-(int64_t)Step);
	}

	StepMotor_TxData[0]=ID;
	StepMotor_TxData[1]=0xFD;
	StepMotor_TxData[2]=Direction;
	StepMotor_TxData[3]=(uint8_t)(Speed>>8);
	StepMotor_TxData[4]=(uint8_t)Speed;
	StepMotor_TxData[5]=Acc;
	StepMotor_TxData[6]=(uint8_t)(AbsoluteStep>>24);
	StepMotor_TxData[7]=(uint8_t)(AbsoluteStep>>16);
	StepMotor_TxData[8]=(uint8_t)(AbsoluteStep>>8);
	StepMotor_TxData[9]=(uint8_t)AbsoluteStep;
	StepMotor_TxData[10]=Absolute?0x01:0x00;
	StepMotor_TxData[11]=0x00;
	StepMotor_TxData[12]=0x6B;
	StepMotor_Send(13);
}

void StepMotor_MoveRelative(uint8_t ID,int32_t Step,
							uint16_t Speed,uint8_t Acc)
{
	StepMotor_MovePosition(ID,Step,Speed,Acc,0U);
}

void StepMotor_MoveAbsolute(uint8_t ID,int32_t Step,
							uint16_t Speed,uint8_t Acc)
{
	StepMotor_MovePosition(ID,Step,Speed,Acc,1U);
}

void StepMotor_Stop(uint8_t ID)
{
	if(!StepMotor_IDValid(ID))return;

	StepMotor_TxData[0]=ID;
	StepMotor_TxData[1]=0xFE;
	StepMotor_TxData[2]=0x98;
	StepMotor_TxData[3]=0x00;
	StepMotor_TxData[4]=0x6B;
	StepMotor_Send(5);
}
