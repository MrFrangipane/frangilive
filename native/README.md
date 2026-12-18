### JACK matrix

On Linux, install a C11 compiler, `make`, `pkg-config`, and JACK development headers (for example `libjack-jackd2-dev`), then run `make -C native`. Start an existing JACK server and run:

```
native/jack-matrix --inputs 8 --outputs 8 --name jack-matrix --fade-ms 5
```

Inputs and outputs are required and range from 1 to 128. The optional name defaults to `jack-matrix`; startup fails if that exact client name is unavailable. The fade defaults to 5 ms (0 selects one sample), with a maximum of 10000 ms. Ports are named `in_0`, `in_1`, ... and `out_0`, `out_1`, ... . Connect external JACK ports to these ports independently. All routes start disabled; enabled inputs are summed without limiting or normalization.

Send newline-terminated ASCII commands on stdin and read one newline-terminated response per command on stdout:

```
SET 0 1 1
OK
SET 0 1 0
OK
QUIT
OK
```

`MATRIX 0,1 2,3,0.5` replaces the entire routing matrix with the listed routes. Each token is `input,output` (gain 1.0) or `input,output,gain`, where gain is a nonnegative finite linear float; `MATRIX` with no routes disables every route. Indices are zero-based, and the last occurrence of a duplicate route wins. An invalid token rejects the whole command without changing the matrix. `SET input output enabled` remains available for individual changes, with enabled equal to 0 or 1, setting that route to gain 0.0 or 1.0. Each accepted command publishes a complete snapshot; the audio callback adopts the latest snapshot at a block boundary, so all changed routes start fading together. Rapid commands can be coalesced before the next block. `OK` acknowledges receipt, not completion of the fade; malformed commands return `ERR invalid command`. Lines exceeding the input buffer (655375 characters before the terminating NUL) return `ERR line too long`. `QUIT` or stdin EOF closes the client. Diagnostics are written to stderr. Routes ramp linearly from their current level at one gain unit per fade interval, so larger changes take proportionally longer.

### MIDI clock

`make -C native` also builds `native/midi-clock`. Start an existing JACK server and run:

```
native/midi-clock --outputs 5 --bpm 120 --name midi-clock
```

Outputs are required and range from 1 to 64; they are JACK MIDI ports named `out_0`, `out_1`, ... . The tempo defaults to 120 BPM and ranges from 20 to 300. Connect each output to a device MIDI input independently. Outputs start silent.

Send newline-terminated ASCII commands on stdin and read one newline-terminated response per command on stdout:

| Command | Effect |
|---|---|
| `BPM 92.5` | Sets the tempo |
| `OUTPUT output clock transport` | `clock` and `transport` are 0 or 1: whether the output sends clock ticks (`F8`) and Start/Stop (`FA`/`FC`) |
| `START` | Sends Start, then the first clock tick, at once |
| `STOP` | Sends Stop |
| `PROGRAM output channel program` | Sends a program change; channel 1-16, program 0-127 |
| `QUIT` | Closes the client (so does stdin EOF) |

Indices are zero-based. Each accepted command returns `OK` once it is queued for the process callback: it is sent at the start of the next JACK period. Malformed commands return `ERR invalid command`; `ERR busy` means the queue is full. The clock ticks 24 times per quarter note, continuously (also while stopped, so devices follow the tempo), on the sample computed from the tempo; a tempo change keeps the position within the current tick.

### Tests

Run the native tests (matrix mixing and fades, MIDI clock timing and commands) with `make -C native test`. They require the JACK development library but not a running JACK server.
