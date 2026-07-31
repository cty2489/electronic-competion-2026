#include "stm32f4xx.h"
#include "BallVision.h"

#define BALL_VISION_RING_SIZE              256U
#define BALL_VISION_RING_MASK              (BALL_VISION_RING_SIZE-1U)
#define BALL_VISION_CANDIDATE_BAD          0U
#define BALL_VISION_CANDIDATE_CONSUMED     1U
#define BALL_VISION_CANDIDATE_PUBLISHED    2U

#if (BALL_VISION_RING_SIZE & BALL_VISION_RING_MASK)
#error BALL_VISION_RING_SIZE must be a power of two
#endif

static volatile uint8_t BallVision_Ring[BALL_VISION_RING_SIZE];
static volatile uint16_t BallVision_RingHead=0;
static volatile uint16_t BallVision_RingTail=0;
static volatile uint32_t BallVision_RxBytes=0;
static volatile uint32_t BallVision_RingOverflows=0;
static uint8_t BallVision_Frame[BALL_VISION_FRAME_SIZE];
static uint8_t BallVision_FrameLength=0;
static BallVisionSample BallVision_Latest;
static volatile uint32_t BallVision_PublishGuard=0;
static volatile uint8_t BallVision_HaveLatest=0;
static uint32_t BallVision_PublishStamp=0;
static BallVisionStats BallVision_Stats;

static uint16_t BallVision_ReadU16(const uint8_t *p)
{
	return (uint16_t)((uint16_t)p[0] | ((uint16_t)p[1]<<8));
}

static int16_t BallVision_ReadI16(const uint8_t *p)
{
	return (int16_t)BallVision_ReadU16(p);
}

uint16_t BallVision_Crc16CcittFalse(const uint8_t *data,uint16_t length)
{
	uint16_t crc=0xFFFFU;
	uint16_t i;
	uint8_t bit;
	if(data==0)return crc;
	for(i=0;i<length;i++)
	{
		crc^=(uint16_t)((uint16_t)data[i]<<8);
		for(bit=0;bit<8;bit++)
		{
			if((crc&0x8000U)!=0U)crc=(uint16_t)((crc<<1)^0x1021U);
			else crc=(uint16_t)(crc<<1);
		}
	}
	return crc;
}

void BallVision_Reset(void)
{
	uint16_t i;
	uint8_t *stats=(uint8_t *)&BallVision_Stats;
	uint8_t *latest=(uint8_t *)&BallVision_Latest;
	BallVision_RingHead=0;
	BallVision_RingTail=0;
	BallVision_RxBytes=0;
	BallVision_RingOverflows=0;
	BallVision_FrameLength=0;
	BallVision_PublishGuard=0;
	BallVision_HaveLatest=0;
	BallVision_PublishStamp=0;
	for(i=0;i<(uint16_t)sizeof(BallVision_Stats);i++)stats[i]=0;
	for(i=0;i<(uint16_t)sizeof(BallVision_Latest);i++)latest[i]=0;
}

void BallVision_RxFeedISR(const uint8_t *data,uint16_t length)
{
	uint16_t i;
	if(data==0)return;
	for(i=0;i<length;i++)
	{
		uint16_t head=BallVision_RingHead;
		uint16_t next=(uint16_t)((head+1U)&BALL_VISION_RING_MASK);
		BallVision_RxBytes++;
		if(next==BallVision_RingTail)
		{
			BallVision_RingOverflows++;
			continue;
		}
		BallVision_Ring[head]=data[i];
		__DMB();
		BallVision_RingHead=next;
	}
}

static void BallVision_ResyncCandidate(void)
{
	uint8_t i,j;
	for(i=1;i+1U<BallVision_FrameLength;i++)
	{
		if(BallVision_Frame[i]==0xAAU && BallVision_Frame[i+1U]==0x55U)
		{
			uint8_t remain=(uint8_t)(BallVision_FrameLength-i);
			for(j=0;j<remain;j++)BallVision_Frame[j]=BallVision_Frame[i+j];
			BallVision_FrameLength=remain;
			return;
		}
	}
	if(BallVision_FrameLength>0U &&
		BallVision_Frame[BallVision_FrameLength-1U]==0xAAU)
	{
		BallVision_Frame[0]=0xAAU;
		BallVision_FrameLength=1U;
	}
	else BallVision_FrameLength=0U;
}

static uint8_t BallVision_FrameSemanticsValid(const BallVisionSample *sample)
{
	if((sample->flags&BALL_VISION_FLAG_RESERVED_MASK)!=0U)return 0;
	if((sample->flags&BALL_VISION_FLAG_VALID)==0U)
	{
		if(sample->x_0p1mm!=BALL_VISION_INVALID_I16)return 0;
		if(sample->v_0p1mm_s!=BALL_VISION_INVALID_I16)return 0;
	}
	else
	{
		if(sample->x_0p1mm==BALL_VISION_INVALID_I16)return 0;
		if(sample->v_0p1mm_s==BALL_VISION_INVALID_I16)return 0;
	}
	return 1;
}

static void BallVision_Publish(const BallVisionSample *sample)
{
	BallVision_PublishGuard++;
	__DMB();
	BallVision_Latest=*sample;
	__DMB();
	BallVision_PublishGuard++;
	BallVision_HaveLatest=1U;
}

static uint8_t BallVision_AcceptCandidate(uint32_t now_ms)
{
	BallVisionSample sample;
	uint16_t received_crc;
	uint16_t calculated_crc;
	BallVision_Stats.candidate_frames++;
	received_crc=BallVision_ReadU16(&BallVision_Frame[8]);
	calculated_crc=BallVision_Crc16CcittFalse(BallVision_Frame,8U);
	if(received_crc!=calculated_crc)
	{
		BallVision_Stats.crc_errors++;
		return BALL_VISION_CANDIDATE_BAD;
	}
	if(BallVision_Frame[2]!=BALL_VISION_PROTOCOL_VERSION)
	{
		BallVision_Stats.version_errors++;
		return BALL_VISION_CANDIDATE_CONSUMED;
	}
	sample.flags=BallVision_Frame[3];
	sample.x_0p1mm=BallVision_ReadI16(&BallVision_Frame[4]);
	sample.v_0p1mm_s=BallVision_ReadI16(&BallVision_Frame[6]);
	sample.rx_ms=now_ms;
	sample.stamp=0;
	if(!BallVision_FrameSemanticsValid(&sample))
	{
		BallVision_Stats.semantic_errors++;
		return BALL_VISION_CANDIDATE_CONSUMED;
	}
	sample.stamp=++BallVision_PublishStamp;
	BallVision_Publish(&sample);
	BallVision_Stats.accepted_frames++;
	return BALL_VISION_CANDIDATE_PUBLISHED;
}

static uint8_t BallVision_ParseByte(uint8_t byte,uint32_t now_ms)
{
	if(BallVision_FrameLength==0U)
	{
		if(byte==0xAAU)
		{
			BallVision_Frame[0]=byte;
			BallVision_FrameLength=1U;
		}
		return 0;
	}
	if(BallVision_FrameLength==1U)
	{
		if(byte==0x55U)
		{
			BallVision_Frame[1]=byte;
			BallVision_FrameLength=2U;
		}
		else if(byte!=0xAAU)BallVision_FrameLength=0U;
		return 0;
	}
	BallVision_Frame[BallVision_FrameLength++]=byte;
	if(BallVision_FrameLength<BALL_VISION_FRAME_SIZE)return 0;
	{
		uint8_t result=BallVision_AcceptCandidate(now_ms);
		if(result!=BALL_VISION_CANDIDATE_BAD)
		{
			BallVision_FrameLength=0U;
			return (result==BALL_VISION_CANDIDATE_PUBLISHED)?1U:0U;
		}
	}
	BallVision_ResyncCandidate();
	return 0;
}

uint16_t BallVision_Process(uint32_t now_ms)
{
	uint16_t published=0;
	while(BallVision_RingTail!=BallVision_RingHead)
	{
		uint16_t tail=BallVision_RingTail;
		uint8_t byte=BallVision_Ring[tail];
		__DMB();
		BallVision_RingTail=(uint16_t)((tail+1U)&BALL_VISION_RING_MASK);
		published=(uint16_t)(published+BallVision_ParseByte(byte,now_ms));
	}
	return published;
}

uint8_t BallVision_CopyLatest(BallVisionSample *out)
{
	uint32_t before,after;
	if(out==0 || !BallVision_HaveLatest)return 0;
	for(;;)
	{
		before=BallVision_PublishGuard;
		if((before&1U)!=0U)continue;
		__DMB();
		*out=BallVision_Latest;
		__DMB();
		after=BallVision_PublishGuard;
		if(before==after && (after&1U)==0U)break;
	}
	return 1;
}

BallVisionReadStatus BallVision_ReadLatest(BallVisionSample *out,
	uint32_t now_ms,uint32_t stale_after_ms)
{
	BallVision_Process(now_ms);
	if(!BallVision_CopyLatest(out))return BALL_VISION_READ_NONE;
	if((uint32_t)(now_ms-out->rx_ms)>stale_after_ms)
		return BALL_VISION_READ_STALE;
	return BALL_VISION_READ_FRESH;
}

uint8_t BallVision_IsMeasurementValid(const BallVisionSample *sample)
{
	if(sample==0)return 0;
	if((sample->flags&BALL_VISION_FLAG_VALID)==0U)return 0;
	if(sample->x_0p1mm==BALL_VISION_INVALID_I16)return 0;
	if(sample->v_0p1mm_s==BALL_VISION_INVALID_I16)return 0;
	return 1;
}

uint8_t BallVision_IsControlReady(const BallVisionSample *sample)
{
	if(!BallVision_IsMeasurementValid(sample))return 0;
	return ((sample->flags&BALL_VISION_FLAG_CAL_OK)!=0U)?1U:0U;
}

void BallVision_GetStats(BallVisionStats *out)
{
	if(out==0)return;
	*out=BallVision_Stats;
	out->rx_bytes=BallVision_RxBytes;
	out->ring_overflows=BallVision_RingOverflows;
}
