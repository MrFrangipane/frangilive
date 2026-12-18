CC ?= cc
CFLAGS ?= -O2 -std=c11 -Wall -Wextra -Wpedantic
JACK_CFLAGS := $(shell pkg-config --cflags jack)
JACK_LIBS := $(shell pkg-config --libs jack)

all: jack-matrix midi-clock

jack-matrix: matrix.c
	$(CC) $(CFLAGS) $(JACK_CFLAGS) -o $@ $< $(JACK_LIBS) -lm

midi-clock: midi_clock.c
	$(CC) $(CFLAGS) $(JACK_CFLAGS) -o $@ $< $(JACK_LIBS) -lm

test-matrix: test_matrix.c matrix.c
	$(CC) $(CFLAGS) $(JACK_CFLAGS) -o $@ test_matrix.c $(JACK_LIBS) -lm

test-midi-clock: test_midi_clock.c midi_clock.c
	$(CC) $(CFLAGS) $(JACK_CFLAGS) -o $@ test_midi_clock.c $(JACK_LIBS) -lm

test: test-matrix test-midi-clock
	./test-matrix
	./test-midi-clock

clean:
	rm -f jack-matrix midi-clock test-matrix test-midi-clock

.PHONY: all clean test
