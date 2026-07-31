HOST_CC ?= cc
HOST_CFLAGS ?= -std=c99 -O2 -Wall -Wextra -Werror
TEST_BIN ?= /tmp/c30d_ball_vision_tests
CONTROL_TEST_BIN ?= /tmp/c30d_ball_balance_control_tests

.PHONY: test clean

test: $(TEST_BIN) $(CONTROL_TEST_BIN)
	$(TEST_BIN)
	$(CONTROL_TEST_BIN)

$(TEST_BIN): ../Hardware/BallVision.c ../Hardware/BallVision.h \
		test_ball_vision.c stubs/stm32f4xx.h
	$(HOST_CC) $(HOST_CFLAGS) -Istubs -I../Hardware \
		../Hardware/BallVision.c test_ball_vision.c -o $(TEST_BIN)

$(CONTROL_TEST_BIN): ../User/BallBalanceControl.c \
		../User/BallBalanceControl.h test_ball_balance_control.c
	$(HOST_CC) $(HOST_CFLAGS) -I../User \
		../User/BallBalanceControl.c test_ball_balance_control.c \
		-o $(CONTROL_TEST_BIN)

clean:
	rm -f $(TEST_BIN) $(CONTROL_TEST_BIN)
