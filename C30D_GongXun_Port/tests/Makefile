HOST_CC ?= cc
HOST_CFLAGS ?= -std=c99 -O2 -Wall -Wextra -Werror
TEST_BIN ?= /tmp/c30d_ball_vision_tests
CONTROL_TEST_BIN ?= /tmp/c30d_ball_balance_control_tests
MENU_TEST_BIN ?= /tmp/c30d_task_menu_tests
DRIVE_TEST_BIN ?= /tmp/c30d_drive_balance_tests

.PHONY: test clean

test: $(TEST_BIN) $(CONTROL_TEST_BIN) $(MENU_TEST_BIN) $(DRIVE_TEST_BIN)
	$(TEST_BIN)
	$(CONTROL_TEST_BIN)
	$(MENU_TEST_BIN)
	$(DRIVE_TEST_BIN)

$(TEST_BIN): ../Hardware/BallVision.c ../Hardware/BallVision.h \
		test_ball_vision.c stubs/stm32f4xx.h
	$(HOST_CC) $(HOST_CFLAGS) -Istubs -I../Hardware \
		../Hardware/BallVision.c test_ball_vision.c -o $(TEST_BIN)

$(CONTROL_TEST_BIN): ../User/BallBalanceControl.c \
		../User/BallBalanceControl.h test_ball_balance_control.c
	$(HOST_CC) $(HOST_CFLAGS) -I../User \
		../User/BallBalanceControl.c test_ball_balance_control.c \
		-o $(CONTROL_TEST_BIN)

# TASK_MENU_HOST_TEST compiles only the portable menu logic, leaving out the
# STM32 GPIO/OLED half of the translation unit.
$(MENU_TEST_BIN): ../User/TaskMenu.c ../User/TaskMenu.h test_task_menu.c
	$(HOST_CC) $(HOST_CFLAGS) -DTASK_MENU_HOST_TEST -I../User \
		../User/TaskMenu.c test_task_menu.c -o $(MENU_TEST_BIN)

# DRIVE_BALANCE_HOST_TEST compiles only the portable speed-profile half.
$(DRIVE_TEST_BIN): ../User/DriveBalanceTest.c ../User/DriveBalanceTest.h \
		test_drive_balance.c
	$(HOST_CC) $(HOST_CFLAGS) -DDRIVE_BALANCE_HOST_TEST -I../User \
		../User/DriveBalanceTest.c test_drive_balance.c -o $(DRIVE_TEST_BIN)

clean:
	rm -f $(TEST_BIN) $(CONTROL_TEST_BIN) $(MENU_TEST_BIN) $(DRIVE_TEST_BIN)
