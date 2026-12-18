#define _POSIX_C_SOURCE 200809L
#include <jack/jack.h>
#include <jack/midiport.h>
#include <jack/ringbuffer.h>
#include <errno.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MAX_OUTPUTS 64
#define TICKS_PER_BEAT 24
#define MIN_BPM 20.0
#define MAX_BPM 300.0
#define QUEUE_COMMANDS 256
#define LINE_SIZE 256

enum { CMD_TEMPO, CMD_START, CMD_STOP, CMD_OUTPUT, CMD_PROGRAM };

/* Fixed-size message from the control thread to the process callback. */
typedef struct {
    int type;
    unsigned output, a, b;
    double samples_per_tick;
} command_t;

typedef struct {
    jack_client_t *client;
    jack_ringbuffer_t *queue;
    unsigned outputs;
    jack_port_t *out[MAX_OUTPUTS];
    double sample_rate;
    /* Owned by the process callback once the client is active. */
    double samples_per_tick, next_tick;
    unsigned char clock[MAX_OUTPUTS], transport[MAX_OUTPUTS];
} midi_clock_t;

static double samples_per_tick(double sample_rate, double bpm)
{
    return sample_rate * 60.0 / (bpm * TICKS_PER_BEAT);
}

static void apply(midi_clock_t *c, const command_t *cmd, void **buffers)
{
    jack_midi_data_t data[2];
    unsigned o;
    switch (cmd->type) {
    case CMD_TEMPO:
        /* Keep the phase within the current tick so tempo changes do not skip or double a tick. */
        c->next_tick *= cmd->samples_per_tick / c->samples_per_tick;
        c->samples_per_tick = cmd->samples_per_tick;
        break;
    case CMD_START:
    case CMD_STOP:
        data[0] = cmd->type == CMD_START ? 0xFA : 0xFC;
        for (o = 0; o < c->outputs; ++o)
            if (c->transport[o]) jack_midi_event_write(buffers[o], 0, data, 1);
        /* The first clock after Start marks the first beat: send it right away. */
        if (cmd->type == CMD_START) c->next_tick = 0.0;
        break;
    case CMD_OUTPUT:
        c->clock[cmd->output] = (unsigned char)cmd->a;
        c->transport[cmd->output] = (unsigned char)cmd->b;
        break;
    case CMD_PROGRAM:
        data[0] = (jack_midi_data_t)(0xC0 | (cmd->a - 1));
        data[1] = (jack_midi_data_t)cmd->b;
        jack_midi_event_write(buffers[cmd->output], 0, data, 2);
        break;
    }
}

static int process(jack_nframes_t nframes, void *arg)
{
    static const jack_midi_data_t tick = 0xF8;
    midi_clock_t *c = arg;
    void *buffers[MAX_OUTPUTS];
    command_t cmd;
    unsigned o;
    for (o = 0; o < c->outputs; ++o) {
        buffers[o] = jack_port_get_buffer(c->out[o], nframes);
        jack_midi_clear_buffer(buffers[o]);
    }
    /* Commands land at frame 0, before this block's clock ticks (events must be time-ordered). */
    while (jack_ringbuffer_read_space(c->queue) >= sizeof(cmd)) {
        jack_ringbuffer_read(c->queue, (char *)&cmd, sizeof(cmd));
        apply(c, &cmd, buffers);
    }
    /* The clock runs continuously so that devices follow the tempo while stopped too. */
    while (c->next_tick < nframes) {
        jack_nframes_t frame = (jack_nframes_t)c->next_tick;
        for (o = 0; o < c->outputs; ++o)
            if (c->clock[o]) jack_midi_event_write(buffers[o], frame, &tick, 1);
        c->next_tick += c->samples_per_tick;
    }
    c->next_tick -= nframes;
    return 0;
}

static int parse_uint(const char *s, unsigned *out, unsigned max)
{
    char *end;
    unsigned long value;
    if (!*s || *s == '-' || *s == '+') return 0;
    value = strtoul(s, &end, 10);
    if (*end || value > max) return 0;
    *out = (unsigned)value;
    return 1;
}

static int parse_bpm(const char *s, double *bpm)
{
    char *end;
    double value;
    errno = 0;
    value = strtod(s, &end);
    if (end == s || *end || errno || !isfinite(value) || value < MIN_BPM || value > MAX_BPM) return 0;
    *bpm = value;
    return 1;
}

static int queue_command(midi_clock_t *c, const command_t *cmd)
{
    if (jack_ringbuffer_write_space(c->queue) < sizeof(*cmd)) return 0;
    jack_ringbuffer_write(c->queue, (const char *)cmd, sizeof(*cmd));
    return 1;
}

/* Returns the response line, or NULL for QUIT. */
static const char *handle_command(midi_clock_t *c, char *line)
{
    char *save, *command = strtok_r(line, " \t\r\n", &save), *args[4];
    unsigned n = 0;
    double bpm;
    command_t cmd;
    memset(&cmd, 0, sizeof(cmd));
    if (!command) return "ERR invalid command";
    while (n < 4 && (args[n] = strtok_r(NULL, " \t\r\n", &save))) ++n;
    if (!strcmp(command, "QUIT") && n == 0) return NULL;
    if (!strcmp(command, "BPM") && n == 1 && parse_bpm(args[0], &bpm)) {
        cmd.type = CMD_TEMPO;
        cmd.samples_per_tick = samples_per_tick(c->sample_rate, bpm);
    } else if (!strcmp(command, "START") && n == 0) {
        cmd.type = CMD_START;
    } else if (!strcmp(command, "STOP") && n == 0) {
        cmd.type = CMD_STOP;
    } else if (!strcmp(command, "OUTPUT") && n == 3 && parse_uint(args[0], &cmd.output, c->outputs - 1) &&
               parse_uint(args[1], &cmd.a, 1) && parse_uint(args[2], &cmd.b, 1)) {
        cmd.type = CMD_OUTPUT;
    } else if (!strcmp(command, "PROGRAM") && n == 3 && parse_uint(args[0], &cmd.output, c->outputs - 1) &&
               parse_uint(args[1], &cmd.a, 16) && cmd.a >= 1 && parse_uint(args[2], &cmd.b, 127)) {
        cmd.type = CMD_PROGRAM;
    } else {
        return "ERR invalid command";
    }
    return queue_command(c, &cmd) ? "OK" : "ERR busy";
}

int main(int argc, char **argv)
{
    midi_clock_t *c = calloc(1, sizeof(*c));
    const char *name = "midi-clock";
    char port_name[32], line[LINE_SIZE];
    double bpm = 120.0;
    unsigned i;
    int status = 1;
    if (!c) return 1;
    for (i = 1; i < (unsigned)argc; ++i) {
        const char *option = argv[i];
        if (++i >= (unsigned)argc) goto usage;
        if (!strcmp(option, "--outputs")) {
            if (!parse_uint(argv[i], &c->outputs, MAX_OUTPUTS) || !c->outputs) goto usage;
        } else if (!strcmp(option, "--bpm")) {
            if (!parse_bpm(argv[i], &bpm)) goto usage;
        } else if (!strcmp(option, "--name")) name = argv[i];
        else goto usage;
    }
    if (!c->outputs) goto usage;
    c->queue = jack_ringbuffer_create(QUEUE_COMMANDS * sizeof(command_t));
    if (!c->queue) { fprintf(stderr, "cannot allocate command queue\n"); goto done; }
    c->client = jack_client_open(name, JackNoStartServer | JackUseExactName, NULL);
    if (!c->client) { fprintf(stderr, "cannot open JACK client\n"); goto done; }
    c->sample_rate = jack_get_sample_rate(c->client);
    c->samples_per_tick = samples_per_tick(c->sample_rate, bpm);
    for (i = 0; i < c->outputs; ++i) {
        snprintf(port_name, sizeof(port_name), "out_%u", i);
        c->out[i] = jack_port_register(c->client, port_name, JACK_DEFAULT_MIDI_TYPE, JackPortIsOutput, 0);
        if (!c->out[i]) goto jack_error;
    }
    if (jack_set_process_callback(c->client, process, c) || jack_activate(c->client)) goto jack_error;
    while (fgets(line, sizeof(line), stdin)) {
        const char *response;
        if (!strchr(line, '\n') && !feof(stdin)) {
            int ch;
            while ((ch = getchar()) != '\n' && ch != EOF) {}
            puts("ERR line too long"); fflush(stdout); continue;
        }
        response = handle_command(c, line);
        puts(response ? response : "OK");
        fflush(stdout);
        if (!response) break;
    }
    status = 0;
    jack_deactivate(c->client);
    goto done;
jack_error:
    fprintf(stderr, "cannot register JACK ports or activate client\n");
    goto done;
usage:
    fprintf(stderr, "usage: midi-clock --outputs N [--bpm BPM] [--name NAME]\n");
done:
    if (c->client) jack_client_close(c->client);
    if (c->queue) jack_ringbuffer_free(c->queue);
    free(c);
    return status;
}
