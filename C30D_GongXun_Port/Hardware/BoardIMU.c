#include "stm32f4xx.h"
#include "stm32f4xx_conf.h"
#include "Delay.h"
#include "BoardIMU.h"

#define BOARD_IMU_ADDRESS_AD0_LOW		0xD0U
#define BOARD_IMU_ADDRESS_AD0_HIGH		0xD2U
#define BOARD_IMU_WHO_AM_I				0x00U
#define BOARD_IMU_WHO_AM_I_VALUE		0xEAU
#define BOARD_IMU_PWR_MGMT_1			0x06U
#define BOARD_IMU_PWR_MGMT_2			0x07U
#define BOARD_IMU_GYRO_ZOUT_H			0x37U
#define BOARD_IMU_REG_BANK_SEL			0x7FU
#define BOARD_IMU_BANK_0				0x00U
#define BOARD_IMU_BANK_2				0x20U
#define BOARD_IMU_GYRO_SMPLRT_DIV		0x00U
#define BOARD_IMU_GYRO_CONFIG_1			0x01U
#define BOARD_IMU_GYRO_CONFIG_500DPS	0x33U
#define BOARD_IMU_GYRO_LSB_PER_DPS		65.5f
#define BOARD_IMU_CALIBRATION_SAMPLES	64U
/* Installed-car calibration: one physical 360-degree lap measured 177 deg. */
#define BOARD_IMU_YAW_INSTALL_SCALE		2.034f

float BoardIMU_YawDeg;
float BoardIMU_YawRateDPS;

static int32_t BoardIMU_GyroZOffset;
static uint8_t BoardIMU_Ready;
static uint8_t BoardIMU_Address=BOARD_IMU_ADDRESS_AD0_LOW;

static void BoardIMU_SCL(uint8_t High)
{
	if(High)GPIO_SetBits(GPIOB,GPIO_Pin_10);
	else GPIO_ResetBits(GPIOB,GPIO_Pin_10);
}

static void BoardIMU_SDA(uint8_t High)
{
	if(High)GPIO_SetBits(GPIOB,GPIO_Pin_11);
	else GPIO_ResetBits(GPIOB,GPIO_Pin_11);
}

static uint8_t BoardIMU_ReadSDA(void)
{
	return GPIO_ReadInputDataBit(GPIOB,GPIO_Pin_11);
}

static void BoardIMU_SDAOutput(void)
{
	GPIOB->MODER&=~(3U<<(11U*2U));
	GPIOB->MODER|=1U<<(11U*2U);
}

static void BoardIMU_SDAInput(void)
{
	GPIOB->MODER&=~(3U<<(11U*2U));
}

static void BoardIMU_I2CStart(void)
{
	BoardIMU_SDAOutput();
	BoardIMU_SDA(1);
	BoardIMU_SCL(1);
	Delay_us(2);
	BoardIMU_SDA(0);
	Delay_us(2);
	BoardIMU_SCL(0);
}

static void BoardIMU_I2CStop(void)
{
	BoardIMU_SDAOutput();
	BoardIMU_SCL(0);
	BoardIMU_SDA(0);
	Delay_us(2);
	BoardIMU_SCL(1);
	Delay_us(2);
	BoardIMU_SDA(1);
	Delay_us(2);
}

static void BoardIMU_I2CWriteByte(uint8_t Data)
{
	uint8_t Bit;

	BoardIMU_SDAOutput();
	for(Bit=0;Bit<8;Bit++)
	{
		BoardIMU_SCL(0);
		BoardIMU_SDA((Data&0x80U)!=0);
		Delay_us(1);
		BoardIMU_SCL(1);
		Delay_us(2);
		Data<<=1;
	}
	BoardIMU_SCL(0);
}

static uint8_t BoardIMU_I2CWaitAck(void)
{
	uint8_t Timeout=50;
	uint8_t Ack;

	BoardIMU_SDAInput();
	BoardIMU_SCL(0);
	Delay_us(1);
	BoardIMU_SCL(1);
	while(BoardIMU_ReadSDA()!=0U&&Timeout>0U)
	{
		Timeout--;
		Delay_us(1);
	}
	Ack=BoardIMU_ReadSDA()==0U;
	BoardIMU_SCL(0);
	BoardIMU_SDAOutput();
	BoardIMU_SDA(1);
	return Ack;
}

static uint8_t BoardIMU_I2CReadByte(uint8_t SendAck)
{
	uint8_t Bit;
	uint8_t Data=0;

	BoardIMU_SDAInput();
	for(Bit=0;Bit<8;Bit++)
	{
		BoardIMU_SCL(0);
		Delay_us(1);
		BoardIMU_SCL(1);
		Data=(uint8_t)(Data<<1);
		if(BoardIMU_ReadSDA())Data|=1U;
		Delay_us(1);
	}
	BoardIMU_SCL(0);
	BoardIMU_SDAOutput();
	BoardIMU_SDA(SendAck?0:1);
	Delay_us(1);
	BoardIMU_SCL(1);
	Delay_us(2);
	BoardIMU_SCL(0);
	BoardIMU_SDA(1);
	return Data;
}

static uint8_t BoardIMU_WriteRegister(uint8_t Register,uint8_t Value)
{
	BoardIMU_I2CStart();
	BoardIMU_I2CWriteByte(BoardIMU_Address);
	if(!BoardIMU_I2CWaitAck())
	{
		BoardIMU_I2CStop();
		return 0;
	}
	BoardIMU_I2CWriteByte(Register);
	if(!BoardIMU_I2CWaitAck())
	{
		BoardIMU_I2CStop();
		return 0;
	}
	BoardIMU_I2CWriteByte(Value);
	if(!BoardIMU_I2CWaitAck())
	{
		BoardIMU_I2CStop();
		return 0;
	}
	BoardIMU_I2CStop();
	return 1;
}

static uint8_t BoardIMU_ReadRegisters(uint8_t Register,uint8_t *Data,
									  uint8_t Length)
{
	uint8_t Index;

	BoardIMU_I2CStart();
	BoardIMU_I2CWriteByte(BoardIMU_Address);
	if(!BoardIMU_I2CWaitAck())
	{
		BoardIMU_I2CStop();
		return 0;
	}
	BoardIMU_I2CWriteByte(Register);
	if(!BoardIMU_I2CWaitAck())
	{
		BoardIMU_I2CStop();
		return 0;
	}
	BoardIMU_I2CStart();
	BoardIMU_I2CWriteByte(BoardIMU_Address|1U);
	if(!BoardIMU_I2CWaitAck())
	{
		BoardIMU_I2CStop();
		return 0;
	}
	for(Index=0;Index<Length;Index++)
		Data[Index]=BoardIMU_I2CReadByte(Index+1U<Length);
	BoardIMU_I2CStop();
	return 1;
}

static uint8_t BoardIMU_ReadRegister(uint8_t Register,uint8_t *Value)
{
	return BoardIMU_ReadRegisters(Register,Value,1);
}

static uint8_t BoardIMU_ReadGyroZ(int16_t *GyroZ)
{
	uint8_t Data[2];

	if(!BoardIMU_ReadRegisters(BOARD_IMU_GYRO_ZOUT_H,Data,2))return 0;
	*GyroZ=(int16_t)(((uint16_t)Data[0]<<8)|Data[1]);
	return 1;
}

static void BoardIMU_GPIOInit(void)
{
	GPIO_InitTypeDef GPIO_InitStructure;

	RCC_AHB1PeriphClockCmd(RCC_AHB1Periph_GPIOB,ENABLE);
	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_10|GPIO_Pin_11;
	GPIO_InitStructure.GPIO_Mode=GPIO_Mode_OUT;
	GPIO_InitStructure.GPIO_OType=GPIO_OType_OD;
	GPIO_InitStructure.GPIO_PuPd=GPIO_PuPd_NOPULL;
	GPIO_InitStructure.GPIO_Speed=GPIO_Speed_100MHz;
	GPIO_Init(GPIOB,&GPIO_InitStructure);
	BoardIMU_SCL(1);
	BoardIMU_SDA(1);
}

static uint8_t BoardIMU_I2CBusRecover(void)
{
	uint8_t Pulse;

	BoardIMU_SDAOutput();
	BoardIMU_SDA(1);
	BoardIMU_SCL(1);
	Delay_us(5);
	if(BoardIMU_ReadSDA()==0U)
	{
		for(Pulse=0;Pulse<9;Pulse++)
		{
			BoardIMU_SCL(0);
			Delay_us(5);
			BoardIMU_SCL(1);
			Delay_us(5);
		}
	}
	BoardIMU_I2CStop();
	return BoardIMU_ReadSDA()!=0U;
}

uint8_t BoardIMU_Init(void)
{
	uint8_t DeviceID=0;
	uint8_t Success;

	BoardIMU_Ready=0;
	BoardIMU_YawDeg=0.0f;
	BoardIMU_YawRateDPS=0.0f;
	BoardIMU_GPIOInit();
	Delay_ms(10);
	if(!BoardIMU_I2CBusRecover())return 0;

	/*
	 * Board revisions strap AD0 differently. Probe both legal addresses and
	 * explicitly select bank 0 in case the MCU reset without powering the IMU.
	 */
	BoardIMU_Address=BOARD_IMU_ADDRESS_AD0_LOW;
	Success=BoardIMU_WriteRegister(
		BOARD_IMU_REG_BANK_SEL,BOARD_IMU_BANK_0);
	Success&=BoardIMU_ReadRegister(BOARD_IMU_WHO_AM_I,&DeviceID);
	if(!Success||DeviceID!=BOARD_IMU_WHO_AM_I_VALUE)
	{
		BoardIMU_Address=BOARD_IMU_ADDRESS_AD0_HIGH;
		Success=BoardIMU_WriteRegister(
			BOARD_IMU_REG_BANK_SEL,BOARD_IMU_BANK_0);
		Success&=BoardIMU_ReadRegister(BOARD_IMU_WHO_AM_I,&DeviceID);
	}
	if(!Success||DeviceID!=BOARD_IMU_WHO_AM_I_VALUE)return 0;

	/* Reset to a known state, then wake all axes using the internal PLL. */
	Success=BoardIMU_WriteRegister(BOARD_IMU_PWR_MGMT_1,0x80U);
	Delay_ms(100);
	Success&=BoardIMU_WriteRegister(
		BOARD_IMU_REG_BANK_SEL,BOARD_IMU_BANK_0);
	Success&=BoardIMU_WriteRegister(BOARD_IMU_PWR_MGMT_1,0x01U);
	Success&=BoardIMU_WriteRegister(BOARD_IMU_PWR_MGMT_2,0x00U);
	Delay_ms(10);
	Success&=BoardIMU_WriteRegister(
		BOARD_IMU_REG_BANK_SEL,BOARD_IMU_BANK_2);
	Success&=BoardIMU_WriteRegister(BOARD_IMU_GYRO_SMPLRT_DIV,0x07U);
	Success&=BoardIMU_WriteRegister(
		BOARD_IMU_GYRO_CONFIG_1,BOARD_IMU_GYRO_CONFIG_500DPS);
	Success&=BoardIMU_WriteRegister(
		BOARD_IMU_REG_BANK_SEL,BOARD_IMU_BANK_0);
	if(!Success)return 0;

	BoardIMU_Ready=1;
	return 1;
}

uint8_t BoardIMU_Calibrate(void)
{
	uint8_t Sample;
	int16_t GyroZ;
	int64_t Sum=0;

	if(!BoardIMU_Ready)return 0;
	for(Sample=0;Sample<BOARD_IMU_CALIBRATION_SAMPLES;Sample++)
	{
		if(!BoardIMU_ReadGyroZ(&GyroZ))
		{
			BoardIMU_Ready=0;
			return 0;
		}
		Sum+=GyroZ;
		Delay_ms(8);
	}
	BoardIMU_GyroZOffset=(int32_t)(
		Sum/(int64_t)BOARD_IMU_CALIBRATION_SAMPLES);
	BoardIMU_YawDeg=0.0f;
	BoardIMU_YawRateDPS=0.0f;
	return 1;
}

uint8_t BoardIMU_Update(float SamplePeriodS)
{
	int16_t GyroZ;

	if(!BoardIMU_Ready)return 0;
	if(!BoardIMU_ReadGyroZ(&GyroZ))
	{
		BoardIMU_Ready=0;
		return 0;
	}
	if(SamplePeriodS<=0.0f||SamplePeriodS>0.20f)
	{
		BoardIMU_Ready=0;
		return 0;
	}
	BoardIMU_YawRateDPS=
		(float)((int32_t)GyroZ-BoardIMU_GyroZOffset)/
		BOARD_IMU_GYRO_LSB_PER_DPS;
	BoardIMU_YawDeg+=BoardIMU_YawRateDPS*SamplePeriodS*
		BOARD_IMU_YAW_INSTALL_SCALE;
	return 1;
}

uint8_t BoardIMU_IsReady(void)
{
	return BoardIMU_Ready;
}
