# Architecture

Frangilive is a PySide6 application that drives two small native JACK clients written in C. Python owns the model, persistence and UI; the native processes do the realtime work (audio mixing, MIDI clock) and are controlled over a line-based stdin/stdout protocol.

```
ui (PySide6 widgets)
  │
  ▼
FrangiliveApp (frangilive/app.py): facade, the UI's only API
  │
  ▼
application: ManageConnections · ManageCues · ManageMidiClock · ManageAudioEngine
  │                                  │
  ▼ mutates                          ▼ calls
domain: LiveState, Patch,          interfaces: AudioRouterGateway, AudioEngineGateway,
        Project, CueList,                      MidiClockGateway, DeviceRepository, ProjectRepository
        MidiClock, DeviceLibrary
                                     ▲ implemented by
                                   infrastructure: Jack* | Mock* | Json*
                                     │
                                     │ stdin/stdout, one line per command
                     ┌───────────────┴───────────────┐
                     ▼                               ▼
             native/jack-matrix              native/midi-clock
             (audio routing matrix)          (clock, transport, program changes)
```

## Bounded contexts

Each top-level package under `frangilive/` is a bounded context with its own model:

| Context | Responsibility | Key types |
|---|---|---|
| `devices` | The rig: devices, their audio ports (JACK port names, mono or stereo) and MIDI inputs (JACK port name patterns). Read-only at runtime. | `DeviceLibrary`, `Device`, `AudioPort`, `MidiPort` |
| `patcher` | The audio patch: connections between device ports, with a level in dB. `Patch` is immutable and keeps its invariants: an acyclic device graph, and at most one connection per pair of ports (`AudioConnection.key`). | `Patch`, `AudioConnection`, `ManageConnectionsUseCase` |
| `live` | What plays now, as last sent to the outputs: the patch, the live tempo, the transport, the last program per device channel. Runtime only, never persisted. | `LiveState`, `ProgramSent` |
| `audio` | The audio engine (JACK server, Overwitch) and the router that turns connections into matrix routes. No domain of its own: interfaces and gateways only. `JackAudioSystem` composes `JackServer` (aplay detection, `jack_control`), `OverwitchService` (systemd user unit) and `JackMatrixRouter`. | `AudioRouterGateway`, `AudioEngineGateway`, `JackAudioSystem` |
| `midi` | The project-wide MIDI master clock: tempo, which devices receive clock/transport, their channel, program changes. | `MidiClock`, `MidiClockTarget`, `ManageMidiClockUseCase` |
| `project` | What a show saves: the cue list, the MIDI clock setup and the default ports chosen per device, persisted together in `project.json`. | `Project`, `PortDefaults`, `ProjectRepository`, `JsonProjectRepository` |
| `cues` | The cue list: ordered cues of typed actions (patch, tempo, program change), live/standby positions, recall, capture. Orchestrates `patcher` and `midi`, and turns the live state into actions (`live_actions()`). | `CueList`, `Cue`, `CueAction`, `ManageCuesUseCase` |
| `ui` | PySide6 widgets: Audio (patch) and MIDI (clock) contexts, both a `GraphCanvas` on a model; the Cue (editor) context, the transport bar, the cue sidebar. | `MainWidget`, `GraphCanvas`, `CueSidebar` |

Dependencies point from `project` to `cues`, `midi` and `devices`, from `cues` to `patcher`, `midi`, `live` and `devices`, and from everything to `devices`. `live` holds a `Patch`, so its domain depends on `patcher`'s; the application layers of `patcher`, `midi` and `cues` depend on `live`. Nothing depends on `ui`.

`frangilive/jack/` is not a context: it holds the infrastructure the JACK adapters share (`native_binary()`, `NativeLineProcess`, `PortWiringWorker`), used only by `JackMatrixRouter` and `JackMidiClock`.

## Layers

Inside a context, packages follow the same layering (not every context has every layer):

- **`domain/`**: plain dataclasses and rules, no I/O and no Qt. Mutable entities (`Cue`, `CueList`, `MidiClock`, `LiveState`) and frozen value objects (`AudioPort`, `MidiPort`, `AudioConnection`, `Patch`, actions, snapshots).
- **`application/`**: use cases (`Manage*UseCase`). They mutate the domain and call gateways, keeping both in step (for example `ManageConnectionsUseCase` builds the new `Patch`, sends its matrix routes, and only then makes it live). The use cases share one `LiveState`, owned by `FrangiliveApp`, and change it only once their gateway accepted the change.
- **`interfaces/`**: abstract gateways and repositories (`ABC`s) that the application layer depends on.
- **`infrastructure/`**: implementations. `Jack*` talk to JACK and the native processes (Linux only), `Mock*` log and record calls (other platforms, tests), `Json*` read and write files.

## Composition root

`frangilive/bootstrap.py` is the composition root, the only module that picks infrastructure. `frangilive/ui/__main__.py` (`python -m frangilive.ui`, also the PyInstaller entry point) calls it, then builds the Qt window:

1. `default_config()` returns a frozen `AppConfig`: the audio interface (`"Fireface"`, 128 frames, USB, ALSA driver), the project file (`project.json`, relative to the working directory), and the gateways from `select_adapters()`: `JackAudioSystem` + `JackMidiClock` on Linux, `MockAudioSystem` + `MockMidiClock` elsewhere. One audio system plays both the router and the engine.
2. `build_app(config)` builds `FrangiliveApp` with `JsonDeviceRepository` (reads the generated `frangilive/resources/devices.json`) and `JsonProjectRepository(config.project_file)`, and registers a save at exit. It starts nothing and recalls no cue.
3. `start_app(app, config)` runs the startup sequence: start the audio engine, clear the matrix, start the MIDI clock, then recall the live cue. This is the only recall at startup, because program changes sent before the outputs run are dropped.
4. `__main__` creates the `QApplication`, loads the theme, shows `MainWidget` (fullscreen on Linux, 1024×600 window elsewhere), and also saves the project on quit.

`FrangiliveApp` takes every collaborator as a required argument and imports no infrastructure.

`FrangiliveApp` (`frangilive/app.py`) wires the use cases together and is the only API the UI uses. Its use cases and mutable domain objects are private. The UI reads state through read-only views (`live`, a `LiveStateView` of what plays now: `patch`, the immutable live `Patch`, the live tempo `bpm`, `playing`, `programs` and `last_program()`; `cues`, a `CueListView` with positions and cues but no mutators; `live_actions()`; `midi_clock`, the saved clock setup; `device_library`) and changes it through commands (`connect`, `set_connection_ports`, `go`, `save_live_cue`, `set_midi_bpm`, and so on). `connect` takes device and port names; `disconnect`, `set_connection_ports` and `set_connection_level` take a connection of the patch, found by its ports, so one read before a level change still designates it. The UI imports no `application` or `infrastructure` module. The app saves the project as soon as the MIDI clock setup or a default port changes, because they are not part of any cue; cue edits are saved on quit (and by `save_project`). Default ports (`default_input`, `default_output`, `set_default_input`, `set_default_output`) are the project's choice over the rig's (`Device` is read-only).

### Change events

The app announces changes with four `frangilive.events.Event`s: plain-Python observers, no Qt, no payload. Each is emitted once a command has succeeded, never on a refused one (an existing connection, an invalid channel, GO at the end of the list):

| Event | Emitted by |
|---|---|
| `patch_changed` | `connect`, `disconnect`, `set_connection_ports`, `set_connection_level`, `empty_patch` |
| `clock_changed` | MIDI clock setup changes, `set_midi_bpm`, transport start/stop, program changes |
| `cues_changed` | Cue and action edits, `create_cue`, `save_live_cue`, `delete_cue`, `select_cue` (standby) |
| `live_changed` | `create_cue` (the new cue is live) |

A fire or a recall (`go`, `jump_to_cue`, previous, first, `recall_live_cue`, `load_project`, deleting the live cue) emits all four. Default port changes emit nothing: nothing is drawn from them. Subscribers run synchronously; one that raises is logged and the others still run (tests turn that log into a failure, see `tests/conftest.py`).

Widgets subscribe themselves with `frangilive/ui/app_events.subscribe(widget, events, callback)`, which unsubscribes when the widget is destroyed. A graph canvas follows its model's `changed` event: `patch_changed` for the audio patch, `clock_changed` for the MIDI clock. The transport bar follows `clock_changed`, the cue sidebar (`CueSidebar`) all four (the modified marker compares the live state with the live cue), and the cue editor `cues_changed`, except during its own edits: it updates its rows itself, so a stepper that is auto-repeating keeps its row. `MainWidget` wires only UI state: the context buttons, edit mode and "open this action's editor".

### Cue sidebar

`CueSidebar` (`ui/cues/cue_sidebar.py`) is the only part of the sidebar that talks to the app: it subscribes to the events, and turns each signal of its parts into one app call. The parts are passive: they show what they are given and emit signals.

| Part | Shows | Emits |
|---|---|---|
| `CueListWidget` (`cue_list_view.py`) | The cue rows, through `show_cues(cue_list, modified)`; the row roles and delegate live there too | `rowTapped(row)` (moves standby), `rowHeld(row)` (fires it) |
| `HoldGesture` (`ui/widgets/`) | The hold progress, through the list's hold role | `held(target)` after a second's press without moving |
| `CaptureDialog` (`capture_dialog.py`) | A toggle per state key, for Save or New | `confirmed(mode, keys)` |
| `CueEditBar` (`cue_edit_bar.py`) | New, Save, Delete Cue, Empty Patch (edit mode only) | One signal per button |
| `PlaybackBar` (`playback_bar.py`) | First (edit mode only), Previous, GO | One signal per button, on press |

### Graph canvas

`frangilive/ui/graph/` is a touch graph editor that knows nothing of devices, patches or clocks. `GraphCanvas(model)` draws a `GraphModel`'s nodes on a ring (and in its centre) and its edges as arrows, and edits them through the model: drag to connect default ports, hold to choose a port, tap a wire to select it, double-tap or right-click a node for its menu. A model gives `GraphNode`s (key, label, icon, enabled, placement, caption) and `GraphEdge`s (an opaque key, and the node and port names at each end), the ports of each node and their defaults, `can_connect`, `connect` (returns the new edge's key, which the canvas selects), `disconnect(key)`, and a `changed` event.

| Model | Nodes | Edges, and their key |
|---|---|---|
| `AudioPatchModel` (`ui/patcher/`) | A node per device | A connection, keyed by `AudioConnection.key`; `connection(key)` gives it back to the wire panel |
| `MidiClockModel` (`ui/midi/`) | Devices (faded without MIDI), and the clock in the centre, captioned with the tempo and transport | A clock target, keyed by its device name |

`GraphContextWidget` lays out [ wire panel | canvas ]; each context's `WirePanel` subclass follows the canvas's `wireChanged` and edits the selected edge through the app. `tests/test_graph_canvas.py` drives the canvas from a fake model, and checks that the package imports nothing outside `frangilive.ui` and `frangilive.events`.

Tests build `FrangiliveApp` with `tests/app_fixtures.make_app()`: mocks, the fixed device library (`tests/device_fixtures.py`) and an in-memory project repository, unless a test passes its own (for example a `JsonProjectRepository` on a temporary file). They call `recall_live_cue()` themselves where startup matters.

## Native processes

Both live in `native/` (C11, JACK; see [native/README.md](native/README.md) for the full reference) and are built with `make -C native`. `NativeLineProcess.spawn` starts them from `native_binary(name)` (`frangilive/jack/native_binaries.py`), the one place that resolves `<root>/native/<binary>`: `<root>` is the repository from source, `sys._MEIPASS` in the PyInstaller bundle (the release adds both binaries under `native/`).

### Protocol

Both use the same protocol:

- Python writes one newline-terminated ASCII command to stdin, flushes, and reads exactly one response line from stdout. Calls are synchronous: `NativeLineProcess` serialises them with a lock.
- `OK` acknowledges the command; anything else (`ERR invalid command`, `ERR busy`, `ERR line too long`, or EOF if the process died) makes the gateway raise `RuntimeError`.
- The first command doubles as a readiness handshake: its `OK` means the JACK ports are registered.
- `QUIT` or closing stdin ends the process. On stop, the gateway closes stdin and waits up to 3 s before killing it.
- Diagnostics go to stderr, which is inherited (it ends up in the app's console).

### `jack-matrix`: audio routing

`JackMatrixRouter.configure_ports` numbers every distinct JACK port in the device library: sources (device outputs) become matrix inputs `in_N`, targets (device inputs) become outputs `out_N`, at most 128 of each. Once started, a `PortWiringWorker` connects each physical port to its matrix port every second, so devices that appear later (USB, Overwitch) get wired; it logs each connection once when it goes missing and once when it is restored.

A patch change is sent as one atomic `MATRIX in,out[,gain] ...` command listing every route; the gain is linear, converted from the connection's `level_db`. `SET in out 0|1` toggles a single route. The matrix fades changed routes (5 ms by default) at a block boundary, so a cue change is click-free and all routes switch together. Stereo/mono expansion (L→L/R→R, L+R→mono, mono→both) happens in `ManageConnectionsUseCase` before the gateway sees the routes.

### `midi-clock`: MIDI clock

`ManageMidiClockUseCase` collects the distinct MIDI port patterns of the library (for example `Elektron Digitakt MIDI`, `Fireface*Port 1`); `JackMidiClock` creates one output `out_N` per pattern and reconnects each output to the JACK MIDI input matching its pattern every second (USB devices go through `a2jmidid`).

| Command | Sent when |
|---|---|
| `BPM 120.0` | The live tempo changes (by hand, or by a cue) |
| `OUTPUT n clock transport` | A device's clock/transport flags change; flags of devices sharing a pattern are OR-ed |
| `START` / `STOP` | Transport buttons |
| `PROGRAM n channel program` | A program change, from the MIDI context or a cue |

The clock ticks continuously (24 PPQN), also while stopped, so devices follow tempo changes.

## Cue state and snapshot model

### Actions and state keys

A `Cue` is an ordered list of typed actions (`frangilive/cues/domain/cue_action.py`):

| Action | State key |
|---|---|
| `ApplyAudioPatch(connections)` | `("patch",)` |
| `SetTempo(bpm)` | `("tempo",)` |
| `SendMidiProgramChange(device, port, channel, program)` | `("pc", device_name, channel)` |

State actions have a `state_key()`; event actions (planned: transport start/stop, waits) return `None`. Within a cue, the last action for a key wins; the editor warns about duplicates.

### Positions, fire and recall

`CueList` has two positions: **live** (what was last fired or recalled, `None` before the first GO) and **standby** (what GO fires next, `None` at the end). Selecting a cue only moves standby.

- **Fire** (`go`): runs the standby cue's actions in list order, events included. Standby advances.
- **Recall** (`jump_to_cue`, previous, first, deleting the live cue, startup): `CueList.resolve(index)` walks cues `0..index` and keeps the last action per state key, the *effective state* at that cue. It is applied in a fixed order (program changes, tempo, then patch) without events. A program change already sent is skipped, except at startup.

### Live state, capture and modified indicator

`live_actions(live)` (`frangilive/cues/domain/live_actions.py`) describes the `LiveState` as the same kind of state actions: the current patch, the live tempo, and the last program sent per (device, channel), whatever sent it. Comparing them with the effective state at the live cue gives the "modified" indicator (●). **Save** and **New** call `Cue.capture(live_actions, keys)`: each chosen key either updates the cue's winning action in place or is appended, in apply order.

Two tempos coexist: the **project tempo** (`MidiClock.bpm`, persisted, set by hand) and the **live tempo** (`LiveState.bpm`, read as `app.live.bpm`, which cues change). A tempo recalled by a cue is never saved as the project tempo.

### Snapshots and persistence

Domain objects reference library objects (`Device`, `AudioPort`). For persistence each has an immutable **snapshot** that refers to devices and ports by name:

```
Project ──to_snapshot()──▶ ProjectSnapshot ──to_dict()──▶ project.json
        ◀─from_snapshot(library)──         ◀─from_dict()──
```

```json
{
  "format": "frangilive.project", "version": 1,
  "midi_clock": { "bpm": 120.0, "targets": [{ "device": "Digitakt", "port": "USB", "clock": true, "transport": true, "channel": 1, "program": 0 }] },
  "port_defaults": { "inputs": {}, "outputs": { "Digitakt": "Track 5" } },
  "cue_list": { "live_index": 0, "standby_index": 1, "cues": [{ "id": "…", "name": "Intro", "color": null, "actions": [] }] }
}
```

- `ProjectSnapshot` holds the `CueListSnapshot` (cues, `live_index`, `standby_index`), the `MidiClockSnapshot` (project tempo, clock targets) and the `PortDefaultsSnapshot`.
- `CueSnapshot` holds id, name, colour and action snapshots, each serialised with a `"type"` discriminator (`audio_patch`, `tempo`, `program_change`), registered in `_SNAPSHOT_TYPES`. Connections and program changes name their devices with `source_device`/`target_device` and `device`.
- Loading resolves names against the current `DeviceLibrary`. Unknown action types, malformed actions, and actions, clock targets or default ports on devices or ports no longer in the library are skipped with a warning, so a rig change never prevents the project from loading.
- `JsonProjectRepository` adds the `format` and `version` envelope and guards the file: it saves to a temporary file and replaces `project.json` with it, so a crash mid-save keeps the previous file; it renames a file it cannot read to `project.json.unreadable-<time>` before the app starts an empty project, which would otherwise be saved over it; and it leaves a file from a newer version alone, saving nothing that session. A format change bumps `VERSION` and converts older files in `load()`.

To add an action type: write the action and its snapshot, register the snapshot in `_SNAPSHOT_TYPES`, and handle it in `ManageCuesUseCase._execute()`.

## Generated resources

`frangilive/resources/devices.json` and `frangilive/resources/icons/*.svg` are git-ignored and generated by `scripts/make_device_library.py` (the rig definition) and `scripts/generate_icons.py`. CI generates them before packaging; `tests/conftest.py` generates them when missing.
