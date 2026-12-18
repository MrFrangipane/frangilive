#define main midi_clock_main
#include "midi_clock.c"
#undef main
#include <assert.h>

/* Fake JACK MIDI buffers: the port pointer is the buffer. */
typedef struct {
    unsigned count;
    jack_nframes_t time[512];
    jack_midi_data_t data[512][2];
    size_t size[512];
} fake_buffer_t;

void *jack_port_get_buffer(jack_port_t *port, jack_nframes_t nframes)
{
    (void)nframes;
    return (void *)port;
}

void jack_midi_clear_buffer(void *port_buffer)
{
    ((fake_buffer_t *)port_buffer)->count = 0;
}

int jack_midi_event_write(void *port_buffer, jack_nframes_t time, const jack_midi_data_t *data, size_t data_size)
{
    fake_buffer_t *b = port_buffer;
    assert(data_size <= 2 && b->count < 512);
    assert(!b->count || b->time[b->count - 1] <= time);
    b->time[b->count] = time;
    b->size[b->count] = data_size;
    memcpy(b->data[b->count], data, data_size);
    b->count++;
    return 0;
}

static fake_buffer_t out0, out1;

static midi_clock_t *make_clock(void)
{
    midi_clock_t *c = calloc(1, sizeof(*c));
    assert(c);
    c->queue = jack_ringbuffer_create(QUEUE_COMMANDS * sizeof(command_t));
    assert(c->queue);
    c->outputs = 2;
    c->out[0] = (jack_port_t *)&out0;
    c->out[1] = (jack_port_t *)&out1;
    c->sample_rate = 48000.0;
    c->samples_per_tick = samples_per_tick(c->sample_rate, 120.0);
    return c;
}

static void free_clock(midi_clock_t *c)
{
    jack_ringbuffer_free(c->queue);
    free(c);
}

static const char *command(midi_clock_t *c, const char *text)
{
    char line[LINE_SIZE];
    strcpy(line, text);
    return handle_command(c, line);
}

static unsigned count(const fake_buffer_t *b, jack_midi_data_t status)
{
    unsigned i, n = 0;
    for (i = 0; i < b->count; ++i) n += b->data[i][0] == status;
    return n;
}

static void test_commands(void)
{
    midi_clock_t *c = make_clock();
    const char *invalid[] = {"", "BPM", "BPM 19.9", "BPM 300.1", "BPM nan", "BPM inf", "BPM 120x",
        "BPM 120 1", "START now", "STOP 1", "OUTPUT 2 1 1", "OUTPUT 0 2 1", "OUTPUT 0 1",
        "OUTPUT -0 1 1", "PROGRAM 0 0 1", "PROGRAM 0 17 1", "PROGRAM 0 1 128", "PROGRAM 0 1 1 1",
        "QUIT now", "PLAY"};
    unsigned i;
    for (i = 0; i < sizeof(invalid) / sizeof(invalid[0]); ++i)
        assert(!strcmp(command(c, invalid[i]), "ERR invalid command"));
    assert(!strcmp(command(c, "BPM 20"), "OK"));
    assert(!strcmp(command(c, "BPM 300"), "OK"));
    assert(!strcmp(command(c, "OUTPUT 1 0 1"), "OK"));
    assert(!strcmp(command(c, "PROGRAM 1 16 127"), "OK"));
    assert(!strcmp(command(c, "START"), "OK"));
    assert(!strcmp(command(c, "STOP"), "OK"));
    assert(command(c, "QUIT") == NULL);
    free_clock(c);
}

static void test_clock_and_transport(void)
{
    midi_clock_t *c = make_clock();
    unsigned block, ticks0 = 0, ticks1 = 0;
    assert(!strcmp(command(c, "OUTPUT 0 1 1"), "OK"));
    assert(!strcmp(command(c, "OUTPUT 1 0 1"), "OK"));
    assert(!strcmp(command(c, "START"), "OK"));
    process(128, c);
    /* Start, then the first clock, both at frame 0. */
    assert(out0.count == 2 && out0.data[0][0] == 0xFA && out0.data[1][0] == 0xF8 && out0.time[1] == 0);
    /* Transport only: Start without clock. */
    assert(out1.count == 1 && out1.data[0][0] == 0xFA);
    ticks0 = count(&out0, 0xF8);
    /* 120 BPM at 48 kHz: one tick every 1000 frames, 48 ticks per second. */
    for (block = 1; block < 375; ++block) {
        process(128, c);
        ticks0 += count(&out0, 0xF8);
        ticks1 += count(&out1, 0xF8);
    }
    assert(ticks0 == 48 && ticks1 == 0);
    /* The 49th tick lands exactly one second after Start. */
    process(128, c);
    assert(count(&out0, 0xF8) == 1 && out0.time[0] == 0);
    assert(!strcmp(command(c, "STOP"), "OK"));
    process(128, c);
    assert(out0.count >= 1 && out0.data[0][0] == 0xFC && count(&out1, 0xFC) == 1);
    free_clock(c);
}

static void test_tempo_and_disabled_outputs(void)
{
    midi_clock_t *c = make_clock();
    unsigned block, ticks = 0;
    process(256, c);
    assert(out0.count == 0 && out1.count == 0);
    assert(!strcmp(command(c, "OUTPUT 0 1 0"), "OK"));
    assert(!strcmp(command(c, "BPM 60"), "OK"));
    assert(!strcmp(command(c, "START"), "OK"));
    for (block = 0; block < 375; ++block) {
        process(128, c);
        ticks += count(&out0, 0xF8);
        assert(count(&out0, 0xFA) == 0);
    }
    /* 60 BPM: 24 ticks per second, still running after the tempo change. */
    assert(ticks == 24 || ticks == 25);
    free_clock(c);
}

static void test_program_change(void)
{
    midi_clock_t *c = make_clock();
    assert(!strcmp(command(c, "PROGRAM 1 10 5"), "OK"));
    process(64, c);
    assert(out0.count == 0);
    assert(out1.count == 1 && out1.size[0] == 2 && out1.data[0][0] == 0xC9 && out1.data[0][1] == 5);
    free_clock(c);
}

static void test_queue_full(void)
{
    midi_clock_t *c = make_clock();
    unsigned accepted = 0;
    while (accepted < 100000 && !strcmp(command(c, "STOP"), "OK")) ++accepted;
    assert(accepted >= QUEUE_COMMANDS && accepted < 100000);
    assert(!strcmp(command(c, "STOP"), "ERR busy"));
    process(64, c);
    assert(!strcmp(command(c, "STOP"), "OK"));
    free_clock(c);
}

int main(void)
{
    test_commands();
    test_clock_and_transport();
    test_tempo_and_disabled_outputs();
    test_program_change();
    test_queue_full();
    puts("midi-clock tests passed");
    return 0;
}
