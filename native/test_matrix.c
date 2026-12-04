#define main matrix_main
#include "matrix.c"
#undef main
#include <assert.h>

void *jack_port_get_buffer(jack_port_t *port, jack_nframes_t nframes)
{
    (void)nframes;
    return (void *)port;
}

static void check(float actual, float expected)
{
    assert(fabsf(actual - expected) < 0.0001f);
}

static int command_matrix(matrix_t *m, char *line)
{
    char *save;
    assert(!strcmp(strtok_r(line, " \t\r\n", &save), "MATRIX"));
    return parse_matrix(m, &save);
}

static void test_gains(matrix_t *m, float *output)
{
    char weighted[] = "MATRIX 0,0,0.5 1,0,2";
    char changed[] = "MATRIX 0,0,1.5 1,0,0.25";
    const char *invalid[] = {"MATRIX 0,0,", "MATRIX 0,0,-1", "MATRIX 0,0,nan",
        "MATRIX 0,0,inf", "MATRIX 0,0,1e999", "MATRIX 0,0,1x",
        "MATRIX 0,0,1,2", "MATRIX 0,0,-1e-999", "MATRIX 0,0,1 1,0,bad"};
    unsigned i;
    assert(command_matrix(m, weighted));
    for (i = 0; i < sizeof(invalid) / sizeof(invalid[0]); ++i) {
        char line[80];
        strcpy(line, invalid[i]);
        assert(!command_matrix(m, line));
    }
    process(4, m); check(output[0], 0.75f); check(output[3], 2.5f);
    process(4, m); check(output[3], 4.5f);
    assert(command_matrix(m, changed));
    process(2, m); check(output[0], 4.25f); check(output[1], 4.0f);
    process(4, m); check(output[0], 3.75f); check(output[3], 2.5f);
    process(4, m); check(output[3], 2.0f);
}

static void test_multiple_outputs(void)
{
    matrix_t *m = calloc(1, sizeof(*m));
    float input[] = {1, 1, 1, 1}, out0[4], out1[4];
    char routes[] = "MATRIX 0,0,0.25 0,1,0.5 0,0,0.75";
    assert(m);
    m->inputs = 1; m->outputs = 2; m->fade_samples = 4;
    m->in[0] = (jack_port_t *)input;
    m->out[0] = (jack_port_t *)out0; m->out[1] = (jack_port_t *)out1;
    m->writer = 0; m->reader = 1; atomic_init(&m->middle, 2);
    assert(command_matrix(m, routes));
    process(4, m); check(out0[3], 0.75f); check(out1[3], 0.5f);
    m->gain[0] = 16777216.0f;
    m->control[0] = 16777220.0f; publish(m);
    process(1, m); assert(m->gain[0] > 16777216.0f);
    free(m);
}

int main(void)
{
    matrix_t *m = calloc(1, sizeof(*m));
    float input0[] = {1, 1, 1, 1}, input1[] = {2, 2, 2, 2}, output[4];
    char both[] = "MATRIX 0,0 1,0", bad[] = "MATRIX 0,0 2,0", empty[] = "MATRIX";
    unsigned value;
    assert(m);
    m->inputs = 2; m->outputs = 1; m->fade_samples = 4;
    m->in[0] = (jack_port_t *)input0; m->in[1] = (jack_port_t *)input1;
    m->out[0] = (jack_port_t *)output;
    m->writer = 0; m->reader = 1; atomic_init(&m->middle, 2);
    process(4, m); check(output[0], 0); check(output[3], 0);
    m->control[0] = 1; publish(m);
    process(2, m); check(output[0], 0.25f); check(output[1], 0.5f);
    m->control[0] = 0; publish(m);
    process(2, m); check(output[0], 0.25f); check(output[1], 0);
    assert(command_matrix(m, both));
    assert(!command_matrix(m, bad));
    process(4, m); check(output[0], 0.75f); check(output[3], 3);
    process(4, m); check(output[0], 3); check(output[3], 3);
    assert(command_matrix(m, empty));
    process(4, m); check(output[0], 2.25f); check(output[3], 0);
    m->control[0] = 1; publish(m);
    m->control[0] = 0; m->control[1] = 1; publish(m);
    process(4, m); check(output[0], 0.5f); check(output[3], 2);
    assert(parse_uint("127", &value, 127) && value == 127);
    assert(!parse_uint("-1", &value, 127));
    assert(!parse_uint("128", &value, 127));
    assert(!parse_uint("1x", &value, 127));
    memset(m->gain, 0, sizeof(m->gain));
    memset(m->target, 0, sizeof(m->target));
    memset(m->control, 0, sizeof(m->control));
    m->writer = 0; m->reader = 1; atomic_store(&m->middle, 2);
    test_gains(m, output);
    test_multiple_outputs();
    free(m);
    puts("matrix tests passed");
    return 0;
}
