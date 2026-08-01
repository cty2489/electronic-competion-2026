#include "TaskMenu.h"

#ifndef TASK_MENU_HOST_TEST
#include "stm32f4xx.h"
#include "stm32f4xx_gpio.h"
#include "stm32f4xx_rcc.h"
#include "Delay.h"
#include "OLED.h"
#include "StepMotor.h"
#include "BallBalanceControl.h"
#include "BallBalanceTest.h"
#include "DCMotorTest.h"
#include "DriveBalanceTest.h"
#endif

/*
 * Menu entries in scoring order. Titles are padded to the OLED's 16-column
 * width so a shorter line never leaves stale characters behind.
 */
static const char *const TaskMenu_Titles[TASK_MENU_COUNT]=
{
	"TEST1 REQ2 LAP  ",
	"TEST2 REQ3 BALL ",
	"TEST3 REQ4 A->B ",
	"TEST4 REQ5 LAP+B",
	"TEST5 REQ6 ANY-P"
};

TaskMenuKey TaskMenu_ClassifyPress(uint32_t HeldMs)
{
	if(HeldMs>=TASK_MENU_LONG_PRESS_MS)return TASK_MENU_KEY_LONG;
	return TASK_MENU_KEY_SHORT;
}

uint8_t TaskMenu_NextIndex(uint8_t Index)
{
	uint8_t Next=(uint8_t)(Index+1U);

	if(Next>=TASK_MENU_COUNT)return 0U;
	return Next;
}

const char *TaskMenu_Title(uint8_t Index)
{
	if(Index>=TASK_MENU_COUNT)return TaskMenu_Titles[0];
	return TaskMenu_Titles[Index];
}

#ifndef TASK_MENU_HOST_TEST

/* Second display line: the requirement's own limits, as a run-time reminder. */
static const char *const TaskMenu_Details[TASK_MENU_COUNT]=
{
	"LAP <=20s 2cm   ",
	"O +50 -50 <=5s  ",
	"A-B <=8s BALL 0 ",
	"LAP <=30s BALL 0",
	"LAP <=30s ANY PT"
};

static void TaskMenu_KeyInit(void)
{
	GPIO_InitTypeDef GPIO_InitStructure;

	RCC_AHB1PeriphClockCmd(RCC_AHB1Periph_GPIOE,ENABLE);
	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_0;
	GPIO_InitStructure.GPIO_Mode=GPIO_Mode_IN;
	GPIO_InitStructure.GPIO_Speed=GPIO_Speed_50MHz;
	GPIO_InitStructure.GPIO_OType=GPIO_OType_PP;
	GPIO_InitStructure.GPIO_PuPd=GPIO_PuPd_UP;
	GPIO_Init(GPIOE,&GPIO_InitStructure);
}

static uint8_t TaskMenu_KeyDown(void)
{
	return (GPIO_ReadInputDataBit(GPIOE,GPIO_Pin_0)==RESET)?1U:0U;
}

/*
 * Blocking key read using the 25 ms debounce / 5 ms poll convention shared by
 * every other task in this tree.
 *
 * A long press returns as soon as the threshold is crossed rather than waiting
 * for release, so the operator gets immediate feedback and knows the task is
 * starting. The remaining hold is then drained so it cannot be misread as a
 * second press by the task that is about to start.
 */
static TaskMenuKey TaskMenu_ReadKey(void)
{
	uint32_t HeldMs=0;

	if(!TaskMenu_KeyDown())
	{
		Delay_ms(TASK_MENU_POLL_MS);
		return TASK_MENU_KEY_NONE;
	}

	Delay_ms(TASK_MENU_DEBOUNCE_MS);
	if(!TaskMenu_KeyDown())return TASK_MENU_KEY_NONE;

	while(TaskMenu_KeyDown())
	{
		if(HeldMs>=TASK_MENU_LONG_PRESS_MS)
		{
			/* Drain the rest of the hold so the task does not see it. */
			while(TaskMenu_KeyDown())Delay_ms(TASK_MENU_POLL_MS);
			Delay_ms(TASK_MENU_DEBOUNCE_MS);
			return TASK_MENU_KEY_LONG;
		}
		Delay_ms(TASK_MENU_POLL_MS);
		HeldMs+=TASK_MENU_POLL_MS;
	}
	Delay_ms(TASK_MENU_DEBOUNCE_MS);
	return TaskMenu_ClassifyPress(HeldMs);
}

static void TaskMenu_Draw(uint8_t Index)
{
	char Line[17];
	uint8_t Column;

	for(Column=0U;Column<16U;Column++)Line[Column]=' ';
	Line[16]='\0';
	Line[0]='<';
	Line[1]=(char)('1'+Index);
	Line[2]='/';
	Line[3]=(char)('0'+TASK_MENU_COUNT);
	Line[4]='>';
	Line[6]='S';Line[7]='=';Line[8]='N';Line[9]='E';Line[10]='X';Line[11]='T';
	Line[13]='L';Line[14]='=';Line[15]='G';

	OLED_ShowString(1,1,(char *)TaskMenu_Titles[Index]);
	OLED_ShowString(2,1,(char *)TaskMenu_Details[Index]);
	OLED_ShowString(3,1,Line);
	OLED_ShowString(4,1,"LONG PRESS = RUN");
}

/*
 * Placeholder for the three driving-plus-balancing requirements. Shows which
 * requirement it maps to and parks: one task per power cycle, so RESET is the
 * way out, same as for a real task.
 */
static void TaskMenu_NotImplemented(uint8_t Index)
{
	OLED_Clear();
	OLED_ShowString(1,1,(char *)TaskMenu_Titles[Index]);
	OLED_ShowString(2,1,(char *)TaskMenu_Details[Index]);
	OLED_ShowString(3,1,"NOT IMPLEMENTED ");
	OLED_ShowString(4,1,"PRESS RESET     ");
	while(1)Delay_ms(50);
}

void TaskMenu_Run(void)
{
	uint8_t Index=0U;

	SystemCoreClockUpdate();
	TaskMenu_KeyInit();
	OLED_Init();
	OLED_Clear();

	/*
	 * Level the platform on STM32 reset, before the menu is drawn -- not inside
	 * each task, which was too late for the operator to place the ball.
	 *
	 * The ZDT driver stays powered across STM32 resets, so its absolute
	 * coordinate frame survives them: commanding absolute
	 * BALL_BALANCE_LEVEL_TRIM_STEP always returns the rail to the same physical
	 * level, and RESET is therefore a reliable way to re-level between runs.
	 *
	 * The frame's origin is wherever the mechanism sat when the DRIVER was last
	 * powered up. If the driver itself is ever power-cycled, level the rail by
	 * hand first -- otherwise the origin shifts and every constant derived from
	 * it (trim, break-away, feed-forward) is wrong, which shows up as one
	 * direction stalling while the other overshoots.
	 *
	 * The ball tasks re-issue this same command at entry; harmless, the platform
	 * is already there.
	 */
	OLED_ShowString(1,1,"LEVELLING...    ");
	StepMotor_Init();
	StepMotor_Enable(BALL_BALANCE_MOTOR_ID);
	Delay_ms(20);
	StepMotor_MoveAbsolute(BALL_BALANCE_MOTOR_ID,
		BALL_BALANCE_LEVEL_TRIM_STEP,
		BALL_BALANCE_MOTOR_SPEED_RPM,BALL_BALANCE_MOTOR_ACC);
	Delay_ms(300);
	OLED_Clear();

	/*
	 * Ignore a key that is already down at power-up (finger still on the
	 * button after RESET) so it cannot be read as an immediate launch.
	 */
	while(TaskMenu_KeyDown())Delay_ms(TASK_MENU_POLL_MS);
	Delay_ms(TASK_MENU_DEBOUNCE_MS);

	TaskMenu_Draw(Index);

	while(1)
	{
		TaskMenuKey Key=TaskMenu_ReadKey();

		if(Key==TASK_MENU_KEY_SHORT)
		{
			Index=TaskMenu_NextIndex(Index);
			TaskMenu_Draw(Index);
		}
		else if(Key==TASK_MENU_KEY_LONG)
		{
			OLED_Clear();
			switch(Index)
			{
			case 0U:
				DCMotorLineTrack_Run();
				break;
			case 1U:
				BallBalanceTest_Run();
				break;
			case 2U:
				DriveBalanceTest_Run();
				break;
			default:
				TaskMenu_NotImplemented(Index);
				break;
			}
			/*
			 * Unreachable with the current tasks: every entry point owns the
			 * CPU until RESET. Kept so a future task that does return cannot
			 * fall through into an undefined state.
			 */
			OLED_Clear();
			TaskMenu_Draw(Index);
		}
	}
}

#endif
