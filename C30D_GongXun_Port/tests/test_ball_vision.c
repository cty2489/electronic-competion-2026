#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "BallVision.h"

static unsigned Test_Failures=0U;
#define TEST_CHECK(condition) do { \
	if(!(condition)) { \
		fprintf(stderr,"%s:%d: check failed: %s\n", \
			__FILE__,__LINE__,#condition); \
		Test_Failures++; return; \
	} \
} while(0)

static const uint8_t Golden_Canonical[BALL_VISION_FRAME_SIZE]=
{
	0xAA,0x55,0x02,0x03,0x0C,0xFE,0xD2,0x04,0xA9,0x54
};
static const uint8_t Golden_DisplayOnly[BALL_VISION_FRAME_SIZE]=
{
	0xAA,0x55,0x02,0x01,0x7B,0x00,0x38,0xFE,0x0D,0x4A
};
static const uint8_t Golden_Invalid[BALL_VISION_FRAME_SIZE]=
{
	0xAA,0x55,0x02,0x00,0x00,0x80,0x00,0x80,0x09,0x94
};

static void Test_PutI16(uint8_t *p,int16_t value)
{
	uint16_t raw=(uint16_t)value;
	p[0]=(uint8_t)raw;
	p[1]=(uint8_t)(raw>>8);
}

static void Test_PutU16(uint8_t *p,uint16_t value)
{
	p[0]=(uint8_t)value;
	p[1]=(uint8_t)(value>>8);
}

static void Test_RefreshCrc(uint8_t *frame)
{
	Test_PutU16(&frame[8],BallVision_Crc16CcittFalse(frame,8U));
}

static uint16_t Test_FeedBytewise(const uint8_t *data,uint16_t length,
	uint32_t now_ms)
{
	uint16_t i,published=0U;
	for(i=0U;i<length;i++)
	{
		BallVision_RxFeedISR(&data[i],1U);
		published=(uint16_t)(published+BallVision_Process(now_ms));
	}
	return published;
}

static void Test_CrcGoldenVectors(void)
{
	static const uint8_t check[]="123456789";
	TEST_CHECK(BallVision_Crc16CcittFalse(check,9U)==0x29B1U);
	TEST_CHECK(BallVision_Crc16CcittFalse(Golden_Canonical,8U)==0x54A9U);
	TEST_CHECK(BallVision_Crc16CcittFalse(Golden_DisplayOnly,8U)==0x4A0DU);
	TEST_CHECK(BallVision_Crc16CcittFalse(Golden_Invalid,8U)==0x9409U);
}

static void Test_CanonicalBytewiseAndFreshness(void)
{
	BallVisionSample sample;
	BallVisionStats stats;
	BallVision_Reset();
	TEST_CHECK(Test_FeedBytewise(Golden_Canonical,BALL_VISION_FRAME_SIZE,
		100U)==1U);
	TEST_CHECK(BallVision_CopyLatest(&sample)==1U);
	TEST_CHECK(sample.x_0p1mm==-500);
	TEST_CHECK(sample.v_0p1mm_s==1234);
	TEST_CHECK(sample.flags==(BALL_VISION_FLAG_VALID|
		BALL_VISION_FLAG_CAL_OK));
	TEST_CHECK(sample.rx_ms==100U);
	TEST_CHECK(sample.stamp==1U);
	TEST_CHECK(BallVision_IsMeasurementValid(&sample)==1U);
	TEST_CHECK(BallVision_IsControlReady(&sample)==1U);
	TEST_CHECK(BallVision_ReadLatest(&sample,249U,150U)==
		BALL_VISION_READ_FRESH);
	TEST_CHECK(BallVision_ReadLatest(&sample,251U,150U)==
		BALL_VISION_READ_STALE);
	BallVision_GetStats(&stats);
	TEST_CHECK(stats.rx_bytes==BALL_VISION_FRAME_SIZE);
	TEST_CHECK(stats.candidate_frames==1U);
	TEST_CHECK(stats.accepted_frames==1U);
	TEST_CHECK(stats.crc_errors==0U);
}

static void Test_DisplayOnlyAndInvalidFrames(void)
{
	BallVisionSample sample;
	BallVision_Reset();
	BallVision_RxFeedISR(Golden_DisplayOnly,4U);
	TEST_CHECK(BallVision_Process(200U)==0U);
	BallVision_RxFeedISR(&Golden_DisplayOnly[4],BALL_VISION_FRAME_SIZE-4U);
	TEST_CHECK(BallVision_Process(201U)==1U);
	TEST_CHECK(BallVision_CopyLatest(&sample)==1U);
	TEST_CHECK(sample.x_0p1mm==123);
	TEST_CHECK(sample.v_0p1mm_s==-456);
	TEST_CHECK(BallVision_IsMeasurementValid(&sample)==1U);
	TEST_CHECK(BallVision_IsControlReady(&sample)==0U);
	BallVision_RxFeedISR(Golden_Invalid,BALL_VISION_FRAME_SIZE);
	TEST_CHECK(BallVision_Process(202U)==1U);
	TEST_CHECK(BallVision_CopyLatest(&sample)==1U);
	TEST_CHECK(sample.x_0p1mm==BALL_VISION_INVALID_I16);
	TEST_CHECK(sample.v_0p1mm_s==BALL_VISION_INVALID_I16);
	TEST_CHECK(BallVision_IsMeasurementValid(&sample)==0U);
	TEST_CHECK(BallVision_IsControlReady(&sample)==0U);
	TEST_CHECK(sample.stamp==2U);
}

static void Test_EveryValidFramePublishes(void)
{
	uint8_t stream[2U*BALL_VISION_FRAME_SIZE];
	BallVisionSample sample;
	BallVisionStats stats;
	memcpy(stream,Golden_Canonical,BALL_VISION_FRAME_SIZE);
	memcpy(&stream[BALL_VISION_FRAME_SIZE],Golden_Canonical,
		BALL_VISION_FRAME_SIZE);
	BallVision_Reset();
	BallVision_RxFeedISR(stream,(uint16_t)sizeof(stream));
	TEST_CHECK(BallVision_Process(300U)==2U);
	TEST_CHECK(BallVision_CopyLatest(&sample)==1U);
	TEST_CHECK(sample.stamp==2U);
	BallVision_GetStats(&stats);
	TEST_CHECK(stats.accepted_frames==2U);
}

static void Test_CorruptionNoiseAndConcatenation(void)
{
	uint8_t stream[3U+2U*BALL_VISION_FRAME_SIZE];
	uint8_t corrupt[BALL_VISION_FRAME_SIZE];
	BallVisionSample sample;
	BallVisionStats stats;
	uint16_t offset=0U;
	memcpy(corrupt,Golden_Canonical,sizeof(corrupt));
	corrupt[4]^=0x01U;
	stream[offset++]=0x00U; stream[offset++]=0xAAU; stream[offset++]=0x00U;
	memcpy(&stream[offset],corrupt,sizeof(corrupt));
	offset=(uint16_t)(offset+sizeof(corrupt));
	memcpy(&stream[offset],Golden_DisplayOnly,BALL_VISION_FRAME_SIZE);
	offset=(uint16_t)(offset+BALL_VISION_FRAME_SIZE);
	BallVision_Reset();
	BallVision_RxFeedISR(stream,offset);
	TEST_CHECK(BallVision_Process(400U)==1U);
	TEST_CHECK(BallVision_CopyLatest(&sample)==1U);
	TEST_CHECK(sample.x_0p1mm==123);
	BallVision_GetStats(&stats);
	TEST_CHECK(stats.crc_errors==1U);
	TEST_CHECK(stats.accepted_frames==1U);
}

static void Test_TruncatedFrameResynchronizes(void)
{
	uint8_t stream[(BALL_VISION_FRAME_SIZE-1U)+BALL_VISION_FRAME_SIZE];
	BallVisionSample sample;
	BallVisionStats stats;
	memcpy(stream,Golden_Canonical,BALL_VISION_FRAME_SIZE-1U);
	memcpy(&stream[BALL_VISION_FRAME_SIZE-1U],Golden_DisplayOnly,
		BALL_VISION_FRAME_SIZE);
	BallVision_Reset();
	BallVision_RxFeedISR(stream,(uint16_t)sizeof(stream));
	TEST_CHECK(BallVision_Process(500U)==1U);
	TEST_CHECK(BallVision_CopyLatest(&sample)==1U);
	TEST_CHECK(sample.x_0p1mm==123);
	BallVision_GetStats(&stats);
	TEST_CHECK(stats.crc_errors==1U);
	TEST_CHECK(stats.accepted_frames==1U);
}

static void Test_SemanticAndVersionRejection(void)
{
	uint8_t frame[BALL_VISION_FRAME_SIZE];
	BallVisionStats stats;
	BallVision_Reset();
	memcpy(frame,Golden_Canonical,sizeof(frame));
	frame[3]|=0x04U; Test_RefreshCrc(frame);
	BallVision_RxFeedISR(frame,sizeof(frame));
	TEST_CHECK(BallVision_Process(600U)==0U);
	memcpy(frame,Golden_Invalid,sizeof(frame));
	Test_PutI16(&frame[4],0); Test_RefreshCrc(frame);
	BallVision_RxFeedISR(frame,sizeof(frame));
	TEST_CHECK(BallVision_Process(601U)==0U);
	memcpy(frame,Golden_Canonical,sizeof(frame));
	Test_PutI16(&frame[4],BALL_VISION_INVALID_I16); Test_RefreshCrc(frame);
	BallVision_RxFeedISR(frame,sizeof(frame));
	TEST_CHECK(BallVision_Process(602U)==0U);
	memcpy(frame,Golden_Canonical,sizeof(frame));
	frame[2]=1U; Test_RefreshCrc(frame);
	BallVision_RxFeedISR(frame,sizeof(frame));
	TEST_CHECK(BallVision_Process(603U)==0U);
	TEST_CHECK(BallVision_CopyLatest(0)==0U);
	BallVision_GetStats(&stats);
	TEST_CHECK(stats.semantic_errors==3U);
	TEST_CHECK(stats.version_errors==1U);
	TEST_CHECK(stats.accepted_frames==0U);
}

static void Test_RingOverflowRecovers(void)
{
	uint8_t noise[300];
	BallVisionSample sample;
	BallVisionStats stats;
	memset(noise,0,sizeof(noise));
	BallVision_Reset();
	BallVision_RxFeedISR(noise,(uint16_t)sizeof(noise));
	TEST_CHECK(BallVision_Process(700U)==0U);
	BallVision_GetStats(&stats);
	TEST_CHECK(stats.rx_bytes==sizeof(noise));
	TEST_CHECK(stats.ring_overflows>0U);
	BallVision_RxFeedISR(Golden_Canonical,BALL_VISION_FRAME_SIZE);
	TEST_CHECK(BallVision_Process(701U)==1U);
	TEST_CHECK(BallVision_CopyLatest(&sample)==1U);
	TEST_CHECK(sample.x_0p1mm==-500);
}

int main(void)
{
	Test_CrcGoldenVectors();
	Test_CanonicalBytewiseAndFreshness();
	Test_DisplayOnlyAndInvalidFrames();
	Test_EveryValidFramePublishes();
	Test_CorruptionNoiseAndConcatenation();
	Test_TruncatedFrameResynchronizes();
	Test_SemanticAndVersionRejection();
	Test_RingOverflowRecovers();
	if(Test_Failures!=0U)
	{
		fprintf(stderr,"BallVision protocol tests: %u failure(s)\n",Test_Failures);
		return 1;
	}
	puts("BallVision protocol tests: PASS");
	return 0;
}
