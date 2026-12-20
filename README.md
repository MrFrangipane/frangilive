# Frangilive

### Audio

![Audio](screenshot-audio.jpg)

### MIDI

![MIDI](screenshot-midi.jpg)

### Cue

![Cue](screenshot-cue.jpg)

Frangilive is a touch-friendly live audio patcher with cues for recalling your setup during a performance.

## Set up a fresh Raspberry Pi

Use **64-bit Raspberry Pi OS Bookworm or newer** with a graphical desktop and Internet access. The build is Linux ARM64 only; 32-bit Raspberry Pi OS is not supported. Open a terminal in the desktop session and install the host tools:

```bash
sudo apt update
sudo apt install jackd2 a2jmidid alsa-utils dbus-user-session libgl1 libegl1 libxkbcommon0 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-render-util0 libxcb-xinerama0 libxcb-xkb1 curl unzip
```

During JACK installation, follow the realtime-priority prompt if offered. If you enable realtime scheduling, log out and back in so the audio group permissions take effect. Connect your audio and MIDI devices. The app currently searches for an ALSA audio interface containing **Fireface** in its name; check that it appears with:

```bash
aplay -l
command -v jack_control
```

The interface name is currently fixed in the application, not configurable in the UI. The app stops and reconfigures JACK at startup (ALSA, 48 kHz, 128 frames, three periods), so save work in other JACK applications first.

### Overwitch

Overwitch is needed for supported Elektron USB audio devices. For those devices, the repository's existing setup uses Overwitch 2.2. Install its build dependencies and build it separately from the packaged app:

```bash
sudo apt install git automake autoconf libtool libusb-1.0-0-dev libjack-jackd2-dev libsamplerate0-dev libsndfile1-dev autopoint gettext libsystemd-dev libjson-glib-dev build-essential pkg-config

cd ~
git clone https://github.com/dagargo/overwitch.git
cd overwitch
git checkout 2.2

autoreconf --install
CLI_ONLY=yes ./configure
make clean
make
sudo make install
sudo ldconfig

cd udev && sudo make install

cd ../systemd && sudo make install

systemctl --user daemon-reload
systemctl --user enable --now overwitch.service
```

Run the user service commands as your desktop user, not with `sudo`. Reconnect the device or reboot after installing the udev rules. Check `systemctl --user status overwitch.service` if it does not appear. Frangilive attempts to restart this service at startup; a warning is expected if Overwitch is not installed. See the [Overwitch project](https://github.com/dagargo/overwitch) for supported devices and troubleshooting.

## Download and run

The archive contains the application and the native JACK matrix and MIDI clock; Python, UV, a source checkout, and the repository's root scripts are not needed to run it.

1. Download `frangilive-linux-arm64.tar.gz` from the [latest release](https://github.com/MrFrangipane/frangilive/releases/latest), or run:

   ```bash
   curl -fL -o ~/Downloads/frangilive-linux-arm64.tar.gz https://github.com/MrFrangipane/frangilive/releases/latest/download/frangilive-linux-arm64.tar.gz
   ```

2. From a writable directory in your graphical desktop session, extract and run it:

   ```bash
   tar -xzf ~/Downloads/frangilive-linux-arm64.tar.gz
   ./frangilive-app/frangilive-app
   ```

   Adjust the archive path if you downloaded it elsewhere; for the `curl` command above, use the location where you ran it. Keep the entire extracted `frangilive-app` directory together. The app saves `project.json` (cues, MIDI clock setup, default ports) in the current working directory: always launch from the same directory and back up that file.

### Update

Remove the `frangilive-app` directory and download a new release.

```bash
rm -rf -d frangilive-app
```

### Update and run script

You can create a `~/update-and-run.sh` script with this content:

```bash
#!/usr/bin/env bash
rm -rf -d frangilive-app
rm -f ~/Downloads/frangilive-linux-arm64.tar.gz
curl -fL -o ~/Downloads/frangilive-linux-arm64.tar.gz https://github.com/MrFrangipane/frangilive/releases/latest/download/frangilive-linux-arm64.tar.gz
tar -xzf ~/Downloads/frangilive-linux-arm64.tar.gz
./frangilive-app/frangilive-app
```

### Download a GitHub Actions build

Open [Actions](https://github.com/MrFrangipane/frangilive/actions), select a successful **Build and release** run, and download the `frangilive-linux-arm64` artifact. GitHub may require you to sign in. Extract the downloaded ZIP to get `frangilive-linux-arm64.tar.gz`, then follow the extraction and launch steps above. Artifacts expire; tagged releases provide release assets instead.

## Using Frangilive

Drag between devices in the patcher to create connections. The app wires configured device ports through its JACK matrix and retries when ports appear.

Use the **Audio** / **MIDI** / **Cue** buttons at the top to switch editor. The tempo (-/+, or tap the value for a big dial) and **Start** / **Stop** are at the top right, in every context. The **CUES** sidebar on the right stays visible in every context.

### Cues

A cue is an ordered list of actions: an audio patch, a tempo, and MIDI program changes (any device with a MIDI input, on any channel). In the **CUES** sidebar:

- The live cue (▶, filled) is what plays. The standby cue (outlined) is what **GO** fires next, shown under the list as **Next**. Tapping a cue makes it standby; it never fires it.
- **GO** runs the standby cue's actions in order, then standby moves to the following cue. **< Previous** and **|<** recall the state at a cue instead: each patch, tempo and program change as last set by that cue or an earlier one. A program already sent is not sent again.
- **●** next to ▶ means what plays differs from the live cue.
- **Save** records what plays into the live cue, and **+ New** makes a new cue after it. Both first open a popup of toggles (**Patch**, **Tempo**, and a program change per device, shown with a pencil) to choose what to record: by default, what the cue already holds for Save and everything for New. Hold **Overwrite** to confirm a save.
- **Delete Cue** deletes the standby cue (the live one at the end of the list). **Empty Patch** clears the audio patch.
- **Edit** / **Show** switches modes: Show leaves only **GO**, **< Previous** and cue selection, and makes the Cue editor read-only.

The **Cue** context edits the standby cue: rename it, give it a colour (the swatch next to its name, shown as a stripe in the cue list), drag its actions to reorder them, remove them with ✕, adjust tempos, channels and programs with -/+, or add one with **+ Add action** (a patch or tempo is taken from what plays). When an action is set more than once, the last one wins and a warning says so. Tap an action to open the Audio or MIDI context.

A tempo recalled by a cue is not saved as the project tempo; setting the tempo by hand in the MIDI context is.

The MIDI context is a master clock, drawn in the middle of the device circle. Drag from the clock to a device to send it MIDI clock and transport; devices without a MIDI input are greyed out. Tap a wire to choose what that device receives (**Clock**, **Transport**), set its MIDI channel, and step the program with **-** / **+**: each step sends the program change right away. The tap-a-wire controls are in the left column; **Start** / **Stop** and the tempo are in the top bar. The clock ticks continuously (24 per quarter note) so devices follow the tempo while stopped too. The project tempo and the wires are saved in `project.json` as soon as they change. The wires are not part of cues; a tempo or a program change can be, as a cue action. **Save** records the last program sent to each device.

The MIDI inputs are:

| Device | MIDI input | JACK port pattern |
|---|---|---|
| Digitakt, Syntakt, Digitone | USB | `Elektron <name> MIDI` |
| Time Factor | Fireface MIDI DIN output 1 | `Fireface*Port 1` |
| Big Sky | Fireface MIDI DIN output 2 | `Fireface*Port 2` |

USB MIDI devices reach JACK through the `a2jmidid` bridge, which the app enables at startup (`a2j_control --ehw --start`). Device ports are found by a pattern contained in their JACK MIDI input port name, where `*` matches any characters (see `jack_lsp`), and connected when they appear; a warning is logged if a pattern matches no port or several ports. Patterns are set in `scripts/make_device_library.py`.

## Development

You need Git, [uv](https://docs.astral.sh/uv/) and Python 3.11 or newer (uv can install it). The app runs on Linux, Windows and macOS: only Linux drives JACK; elsewhere it runs with mock audio and MIDI gateways, which log what they would do. See [ARCHITECTURE.md](ARCHITECTURE.md) for how the code is organised.

### Set up

```bash
git clone https://github.com/MrFrangipane/frangilive.git
cd frangilive
uv sync
```

`uv sync` creates `.venv` with the app and the `dev` dependency group (pytest, ruff).

### Generate resources

The device library and its icons are generated, not committed. Generate them after cloning and whenever you change the rig in `scripts/make_device_library.py`:

```bash
uv run python -m scripts.make_device_library
uv run python -m scripts.generate_icons
```

They are written to `frangilive/resources/devices.json` and `frangilive/resources/icons/`. On a Linux machine without a display, prefix the second command with `QT_QPA_PLATFORM=offscreen`.

### Run

```bash
uv run python -m frangilive.ui
```

- **Windows / macOS**: the app opens in a 1024×600 window with `MockAudioSystem` and `MockMidiClock`. Nothing is routed or sent; the log shows what would be. Use this to work on the UI, cues and persistence.
- **Linux**: the app runs fullscreen and uses JACK. Build the native clients first (`make -C native`, see [native/README.md](native/README.md)), and note that it stops and reconfigures the JACK server at startup (see [Set up a fresh Raspberry Pi](#set-up-a-fresh-raspberry-pi)).

The project is saved to `project.json` in the working directory, so run it from a scratch directory if you do not want to touch a real project file.

### Test

```bash
uv run pytest
```

The Python tests need no display, JACK or audio hardware: Qt runs offscreen and `tests/conftest.py` generates the resources above if they are missing. Most tests use a fixed device library (`tests/device_fixtures.py`) instead of your rig, so editing `scripts/make_device_library.py` does not break them; the few that check the shipped `devices.json` and icons on purpose read the generated files.

The native tests (matrix mixing and fades, MIDI clock timing and commands) run on Linux with a C11 compiler, `make`, `pkg-config` and the JACK development headers (`libjack-jackd2-dev`), but no running JACK server:

```bash
make -C native test
```

The **Build and release** workflow runs ruff and the Python tests on every pull request, and the native tests as part of the build.

### Lint

```bash
uv run ruff check
```

CI fails on any finding; `uv run ruff check --fix` applies the safe fixes. The rules are ruff's defaults (version pinned in `uv.lock`) with the settings in `pyproject.toml`.
