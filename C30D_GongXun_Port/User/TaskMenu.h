#ifndef __TASK_MENU_H
#define __TASK_MENU_H

#include <stdint.h>

/*
 * Boot menu for the five scored firmware tasks of problem H.
 *
 * Short press cycles the selection, long press runs it. A task never returns:
 * one task per power cycle, press the board RESET button to come back to the
 * menu. That is deliberate -- it keeps the already-verified task code
 * untouched, and avoids leaving an executor running while the menu redraws.
 */
#define TASK_MENU_COUNT              5U
#define TASK_MENU_LONG_PRESS_MS      800U
#define TASK_MENU_DEBOUNCE_MS        25U
#define TASK_MENU_POLL_MS            5U

typedef enum
{
	TASK_MENU_KEY_NONE=0,
	TASK_MENU_KEY_SHORT,
	TASK_MENU_KEY_LONG
}TaskMenuKey;

/*
 * Pure helpers, split out so the host tests can exercise the menu logic
 * without any STM32 headers.
 *
 * TaskMenu_ClassifyPress: HeldMs is how long the key stayed down after the
 * press debounce. Anything at or past the long-press threshold is LONG.
 * TaskMenu_NextIndex: wraps back to 0 after the last entry.
 */
TaskMenuKey TaskMenu_ClassifyPress(uint32_t HeldMs);
uint8_t TaskMenu_NextIndex(uint8_t Index);
const char *TaskMenu_Title(uint8_t Index);

void TaskMenu_Run(void);

#endif
