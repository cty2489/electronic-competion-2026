#ifndef TEST_STUB_STM32F4XX_H
#define TEST_STUB_STM32F4XX_H

/*
 * BallVision.c only needs the Cortex memory barrier from stm32f4xx.h.
 * Host tests are single-threaded, so a compiler barrier is sufficient.
 */
#if defined(__GNUC__) || defined(__clang__)
#define __DMB() __asm__ volatile("" ::: "memory")
#else
#define __DMB() ((void)0)
#endif

#endif
