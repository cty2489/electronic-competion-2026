#include "stm32f4xx.h"
#include "misc.h"
#include "stm32f4xx_dma.h"
#include "stm32f4xx_gpio.h"
#include "stm32f4xx_rcc.h"
#include "stm32f4xx_usart.h"
#include "BallVision.h"
#include "BallVisionUart.h"

#define BALL_VISION_UART_RX_SIZE 128U

static uint8_t BallVisionUart_RxBuffer[BALL_VISION_UART_RX_SIZE];

static void BallVisionUart_RestartDMA(void)
{
	DMA_ClearFlag(DMA1_Stream0,DMA_FLAG_FEIF0|DMA_FLAG_DMEIF0|
		DMA_FLAG_TEIF0|DMA_FLAG_HTIF0|DMA_FLAG_TCIF0);
	DMA_SetCurrDataCounter(DMA1_Stream0,BALL_VISION_UART_RX_SIZE);
	DMA_Cmd(DMA1_Stream0,ENABLE);
}

void BallVisionUart_Init(void)
{
	GPIO_InitTypeDef GPIO_InitStructure;
	USART_InitTypeDef USART_InitStructure;
	DMA_InitTypeDef DMA_InitStructure;
	NVIC_InitTypeDef NVIC_InitStructure;

	BallVision_Reset();

	RCC_AHB1PeriphClockCmd(
		RCC_AHB1Periph_DMA1|RCC_AHB1Periph_GPIOC|
		RCC_AHB1Periph_GPIOD,ENABLE);
	RCC_APB1PeriphClockCmd(RCC_APB1Periph_UART5,ENABLE);

	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_12;
	GPIO_InitStructure.GPIO_Mode=GPIO_Mode_AF;
	GPIO_InitStructure.GPIO_Speed=GPIO_Speed_100MHz;
	GPIO_InitStructure.GPIO_OType=GPIO_OType_PP;
	GPIO_InitStructure.GPIO_PuPd=GPIO_PuPd_UP;
	GPIO_Init(GPIOC,&GPIO_InitStructure);
	GPIO_PinAFConfig(GPIOC,GPIO_PinSource12,GPIO_AF_UART5);

	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_2;
	GPIO_Init(GPIOD,&GPIO_InitStructure);
	GPIO_PinAFConfig(GPIOD,GPIO_PinSource2,GPIO_AF_UART5);

	USART_InitStructure.USART_BaudRate=115200;
	USART_InitStructure.USART_WordLength=USART_WordLength_8b;
	USART_InitStructure.USART_StopBits=USART_StopBits_1;
	USART_InitStructure.USART_Parity=USART_Parity_No;
	USART_InitStructure.USART_HardwareFlowControl=
		USART_HardwareFlowControl_None;
	USART_InitStructure.USART_Mode=USART_Mode_Tx|USART_Mode_Rx;
	USART_Init(UART5,&USART_InitStructure);

	DMA_Cmd(DMA1_Stream0,DISABLE);
	while(DMA_GetCmdStatus(DMA1_Stream0)!=DISABLE);
	DMA_DeInit(DMA1_Stream0);
	while(DMA_GetCmdStatus(DMA1_Stream0)!=DISABLE);

	DMA_InitStructure.DMA_Channel=DMA_Channel_4;
	DMA_InitStructure.DMA_PeripheralBaseAddr=(uint32_t)&UART5->DR;
	DMA_InitStructure.DMA_Memory0BaseAddr=
		(uint32_t)BallVisionUart_RxBuffer;
	DMA_InitStructure.DMA_DIR=DMA_DIR_PeripheralToMemory;
	DMA_InitStructure.DMA_BufferSize=BALL_VISION_UART_RX_SIZE;
	DMA_InitStructure.DMA_PeripheralInc=DMA_PeripheralInc_Disable;
	DMA_InitStructure.DMA_MemoryInc=DMA_MemoryInc_Enable;
	DMA_InitStructure.DMA_PeripheralDataSize=DMA_PeripheralDataSize_Byte;
	DMA_InitStructure.DMA_MemoryDataSize=DMA_MemoryDataSize_Byte;
	DMA_InitStructure.DMA_Mode=DMA_Mode_Normal;
	DMA_InitStructure.DMA_Priority=DMA_Priority_Medium;
	DMA_InitStructure.DMA_FIFOMode=DMA_FIFOMode_Disable;
	DMA_InitStructure.DMA_FIFOThreshold=DMA_FIFOThreshold_1QuarterFull;
	DMA_InitStructure.DMA_MemoryBurst=DMA_MemoryBurst_Single;
	DMA_InitStructure.DMA_PeripheralBurst=DMA_PeripheralBurst_Single;
	DMA_Init(DMA1_Stream0,&DMA_InitStructure);

	USART_ITConfig(UART5,USART_IT_IDLE,ENABLE);
	NVIC_PriorityGroupConfig(NVIC_PriorityGroup_3);
	NVIC_InitStructure.NVIC_IRQChannel=UART5_IRQn;
	NVIC_InitStructure.NVIC_IRQChannelPreemptionPriority=2;
	NVIC_InitStructure.NVIC_IRQChannelSubPriority=0;
	NVIC_InitStructure.NVIC_IRQChannelCmd=ENABLE;
	NVIC_Init(&NVIC_InitStructure);

	BallVisionUart_RestartDMA();
	USART_DMACmd(UART5,USART_DMAReq_Rx,ENABLE);
	USART_Cmd(UART5,ENABLE);
}

void BallVisionUart_SendTestAck(void)
{
	static const uint8_t Ack[]=
		{'S','T','M','3','2','_','O','K','\n'};
	uint8_t Index;

	for(Index=0;Index<(uint8_t)sizeof(Ack);Index++)
	{
		while(USART_GetFlagStatus(UART5,USART_FLAG_TXE)==RESET);
		USART_SendData(UART5,Ack[Index]);
	}
	while(USART_GetFlagStatus(UART5,USART_FLAG_TC)==RESET);
}

void UART5_IRQHandler(void)
{
	uint16_t ReceivedLength;
	volatile uint32_t ClearIdle;

	if(USART_GetITStatus(UART5,USART_IT_IDLE)==RESET)return;

	ClearIdle=UART5->SR;
	ClearIdle=UART5->DR;
	(void)ClearIdle;

	DMA_Cmd(DMA1_Stream0,DISABLE);
	while(DMA_GetCmdStatus(DMA1_Stream0)!=DISABLE);
	ReceivedLength=(uint16_t)(BALL_VISION_UART_RX_SIZE-
		DMA_GetCurrDataCounter(DMA1_Stream0));
	if(ReceivedLength>0U)
		BallVision_RxFeedISR(BallVisionUart_RxBuffer,ReceivedLength);
	BallVisionUart_RestartDMA();
}
