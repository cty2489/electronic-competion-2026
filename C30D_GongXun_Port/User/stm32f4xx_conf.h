#ifndef __STM32F4XX_CONF_H
#define __STM32F4XX_CONF_H

/* Peripherals used by the current two-wheel line-tracking firmware. */
#include "stm32f4xx_gpio.h"
#include "stm32f4xx_rcc.h"
#include "stm32f4xx_tim.h"
#include "stm32f4xx_dma.h"
#include "stm32f4xx_usart.h"

#ifdef USE_FULL_ASSERT
#define assert_param(expr) \
	((expr) ? (void)0 : assert_failed((uint8_t *)__FILE__,__LINE__))
void assert_failed(uint8_t *file,uint32_t line);
#else
#define assert_param(expr) ((void)0)
#endif

#endif
