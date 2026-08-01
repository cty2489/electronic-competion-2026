#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "TaskMenu.h"

static unsigned Failures;

#define CHECK(condition) do { \
	if(!(condition)) { \
		fprintf(stderr,"%s:%d: %s\n",__FILE__,__LINE__,#condition); \
		Failures++; \
	} \
} while(0)

int main(void)
{
	uint8_t Index;
	uint8_t Seen[TASK_MENU_COUNT];
	uint32_t Held;

	/* Long-press threshold: the boundary itself counts as long. */
	CHECK(TaskMenu_ClassifyPress(0)==TASK_MENU_KEY_SHORT);
	CHECK(TaskMenu_ClassifyPress(TASK_MENU_LONG_PRESS_MS-1U)==
		TASK_MENU_KEY_SHORT);
	CHECK(TaskMenu_ClassifyPress(TASK_MENU_LONG_PRESS_MS)==
		TASK_MENU_KEY_LONG);
	CHECK(TaskMenu_ClassifyPress(TASK_MENU_LONG_PRESS_MS+1U)==
		TASK_MENU_KEY_LONG);
	CHECK(TaskMenu_ClassifyPress(10000U)==TASK_MENU_KEY_LONG);

	/*
	 * The threshold must be reachable by the polling loop, which advances in
	 * whole TASK_MENU_POLL_MS steps -- otherwise a long press could be held
	 * indefinitely and never classify as one.
	 */
	CHECK(TASK_MENU_LONG_PRESS_MS%TASK_MENU_POLL_MS==0U);

	/* Selection wraps after the last entry and never leaves range. */
	CHECK(TaskMenu_NextIndex(0)==1U);
	CHECK(TaskMenu_NextIndex(TASK_MENU_COUNT-1U)==0U);
	for(Index=0U;Index<TASK_MENU_COUNT;Index++)
		CHECK(TaskMenu_NextIndex(Index)<TASK_MENU_COUNT);

	/* Cycling exactly COUNT times visits every entry once and returns home. */
	memset(Seen,0,sizeof(Seen));
	Index=0U;
	for(Held=0;Held<TASK_MENU_COUNT;Held++)
	{
		CHECK(Index<TASK_MENU_COUNT);
		Seen[Index]++;
		Index=TaskMenu_NextIndex(Index);
	}
	CHECK(Index==0U);
	for(Index=0U;Index<TASK_MENU_COUNT;Index++)CHECK(Seen[Index]==1U);

	/*
	 * Titles must exist, be non-empty, and fit the OLED's 16-column line. A
	 * longer string would wrap onto the next line and corrupt the display.
	 */
	for(Index=0U;Index<TASK_MENU_COUNT;Index++)
	{
		const char *Title=TaskMenu_Title(Index);

		CHECK(Title!=0);
		CHECK(strlen(Title)>0U);
		CHECK(strlen(Title)<=16U);
	}

	/* Out-of-range index must not read past the table. */
	CHECK(TaskMenu_Title(TASK_MENU_COUNT)!=0);
	CHECK(TaskMenu_Title(255U)!=0);

	/* Entries must be distinguishable on screen. */
	CHECK(strcmp(TaskMenu_Title(0),TaskMenu_Title(1))!=0);

	if(Failures!=0U)return 1;
	puts("task menu tests: PASS");
	return 0;
}
