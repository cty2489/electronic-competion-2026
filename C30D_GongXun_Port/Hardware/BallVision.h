#ifndef __BALL_VISION_H
#define __BALL_VISION_H

#include <stdint.h>

/*
 * MaixCAM-Pro -> STM32 minimal ball-control telemetry.
 *
 * Fixed 10-byte frame, little-endian:
 *   0..1   header              AA 55
 *   2      protocol version    02
 *   3      status              bit0 VALID, bit1 CAL_OK
 *   4..5   ball x              signed, 0.1 mm
 *   6..7   ball velocity       signed, 0.1 mm/s
 *   8..9   CRC-16/CCITT-FALSE over bytes 0..7, little-endian
 *
 * All unused status bits must be zero. An invalid measurement is encoded as
 * VALID=0 and x=v=INT16_MIN. The local rx_ms field supplies frame freshness;
 * no source timestamp or sequence number is transmitted.
 */

#define BALL_VISION_FRAME_SIZE             10U
#define BALL_VISION_PROTOCOL_VERSION       2U
#define BALL_VISION_INVALID_I16            ((int16_t)-32768)

#define BALL_VISION_FLAG_VALID             ((uint8_t)0x01U)
#define BALL_VISION_FLAG_CAL_OK            ((uint8_t)0x02U)
#define BALL_VISION_FLAG_RESERVED_MASK     ((uint8_t)0xFCU)

typedef struct
{
	int16_t x_0p1mm;
	int16_t v_0p1mm_s;
	uint8_t flags;
	uint32_t rx_ms;       /* parse/publish time supplied to BallVision_Process */
	uint32_t stamp;       /* increments for each newly published frame */
}BallVisionSample;

typedef enum
{
	BALL_VISION_READ_NONE=0,
	BALL_VISION_READ_FRESH,
	BALL_VISION_READ_STALE,
}BallVisionReadStatus;

typedef struct
{
	uint32_t rx_bytes;
	uint32_t ring_overflows;
	uint32_t candidate_frames;
	uint32_t accepted_frames;
	uint32_t crc_errors;
	uint32_t version_errors;
	uint32_t semantic_errors;
}BallVisionStats;

void BallVision_Reset(void);
void BallVision_RxFeedISR(const uint8_t *data,uint16_t length);
uint16_t BallVision_Process(uint32_t now_ms);
BallVisionReadStatus BallVision_ReadLatest(BallVisionSample *out,
	uint32_t now_ms,uint32_t stale_after_ms);
uint8_t BallVision_CopyLatest(BallVisionSample *out);
uint8_t BallVision_IsMeasurementValid(const BallVisionSample *sample);
uint8_t BallVision_IsControlReady(const BallVisionSample *sample);
void BallVision_GetStats(BallVisionStats *out);
uint16_t BallVision_Crc16CcittFalse(const uint8_t *data,uint16_t length);

#endif
