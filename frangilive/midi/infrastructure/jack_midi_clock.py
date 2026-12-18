import logging
import re
import subprocess
import threading
from pathlib import Path

try:
    import jack
except ImportError:
    jack = None

from frangilive.midi.interfaces.midi_clock_gateway import MidiClockGateway

_logger = logging.getLogger(__name__)
_CLIENT_NAME = "midi-clock"


def pattern_to_regex(pattern: str) -> str:
    """Plain text where `*` matches any characters."""
    return ".*".join(re.escape(part) for part in pattern.split("*"))


class JackMidiClock(MidiClockGateway):
    """
    Drives the native `midi-clock` JACK client (one MIDI output per pattern) and connects each output
    to the device JACK MIDI input whose name matches its pattern. USB MIDI devices are ALSA sequencer
    clients: the a2jmidid bridge exposes them to JACK (e.g. "a2j:Elektron Digitone [32] (playback):
    Elektron Digitone MIDI 1"). A worker thread reconnects every second so that devices plugged in
    later get connected.
    """

    def __init__(self):
        self._patterns: list[str] = []
        self._bpm = 120.0
        self._outputs: dict[str, tuple[bool, bool]] = {}
        self._process = None
        self._client = None
        self._command_lock = threading.Lock()
        self._wire_lock = threading.Lock()
        self._missing: set[str] = set()
        self._ambiguous: dict[str, list[str]] = {}
        self._stop = threading.Event()
        self._thread = None

    def configure_outputs(self, patterns: list[str]) -> None:
        if self._process is not None:
            raise RuntimeError("Cannot reconfigure a running MIDI clock")
        if len(patterns) > 64:
            raise ValueError("MIDI clock supports at most 64 outputs")
        self._patterns = list(patterns)

    def start(self) -> None:
        if jack is None:
            raise ImportError("jack-client package is required for JackMidiClock")
        for args in (["--ehw"], ["--start"]):
            try:
                subprocess.check_output(["a2j_control", *args], stderr=subprocess.STDOUT)
            except Exception as e:
                _logger.warning("a2j_control %s failed (is a2jmidid installed?): %s", " ".join(args), e)
        self._client = jack.Client("Frangilive MIDI")
        self._client.activate()
        try:
            binary = Path(__file__).resolve().parents[3] / "native" / "midi-clock"
            self._process = subprocess.Popen(
                [str(binary), "--outputs", str(max(1, len(self._patterns))), "--name", _CLIENT_NAME],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1,
            )
            # The first response confirms that the process registered its JACK ports.
            self._command(f"BPM {self._bpm}")
            self._send_outputs()
            self._wire()
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()
        except Exception:
            self.stop()
            raise
        _logger.info("MIDI clock started")

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join()
            self._thread = None
        if self._process:
            self._process.stdin.close()
            try:
                self._process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait()
            self._process.stdout.close()
            self._process = None
        if self._client:
            self._client.close()
            self._client = None
        self._missing.clear()
        self._ambiguous.clear()

    def _command(self, line: str) -> None:
        with self._command_lock:
            self._process.stdin.write(line + "\n")
            self._process.stdin.flush()
            response = self._process.stdout.readline().strip()
        if response != "OK":
            raise RuntimeError(f"MIDI clock command '{line}' failed: {response or 'process exited'}")

    def _indices(self, pattern: str) -> list[int]:
        return [i for i, p in enumerate(self._patterns) if p == pattern]

    def set_bpm(self, bpm: float) -> None:
        self._bpm = bpm
        if self._process:
            self._command(f"BPM {bpm}")

    def set_outputs(self, outputs: dict[str, tuple[bool, bool]]) -> None:
        unknown = set(outputs) - set(self._patterns)
        if unknown:
            raise ValueError(f"Unknown MIDI clock outputs: {sorted(unknown)}")
        self._outputs = dict(outputs)
        if self._process:
            self._send_outputs()

    def _send_outputs(self) -> None:
        for index, pattern in enumerate(self._patterns):
            clock, transport = self._outputs.get(pattern, (False, False))
            self._command(f"OUTPUT {index} {int(clock)} {int(transport)}")

    def start_transport(self) -> None:
        if self._process:
            self._command("START")

    def stop_transport(self) -> None:
        if self._process:
            self._command("STOP")

    def program_change(self, pattern: str, channel: int, program: int) -> None:
        indices = self._indices(pattern)
        if not indices:
            raise ValueError(f"Unknown MIDI clock output: {pattern}")
        if self._process:
            for index in indices:
                self._command(f"PROGRAM {index} {channel} {program}")

    def _loop(self):
        while not self._stop.wait(1):
            self._wire()

    def _find_port(self, pattern: str) -> str | None:
        try:
            ports = self._client.get_ports(pattern_to_regex(pattern), is_midi=True, is_input=True)
        except jack.JackError:
            return None
        names = [port.name for port in ports if not port.name.startswith(_CLIENT_NAME + ":")]
        if len(names) > 1:
            if self._ambiguous.get(pattern) != names:
                _logger.warning("MIDI pattern '%s' matches %d input ports, using '%s': %s",
                                pattern, len(names), names[0], names)
            self._ambiguous[pattern] = names
        else:
            self._ambiguous.pop(pattern, None)
        return names[0] if names else None

    def _wire(self):
        with self._wire_lock:
            if self._client is None:
                return
            missing = set()
            for index, pattern in enumerate(self._patterns):
                source = f"{_CLIENT_NAME}:out_{index}"
                target = self._find_port(pattern)
                try:
                    if target is None:
                        raise LookupError
                    port = self._client.get_port_by_name(source)
                    if target not in {p.name for p in self._client.get_all_connections(port)}:
                        self._client.connect(source, target)
                        _logger.info("MIDI clock connected: %s -> %s", source, target)
                except (LookupError, jack.JackError):
                    missing.add(pattern)
            for pattern in sorted(missing - self._missing):
                _logger.warning("MIDI clock: no JACK MIDI input matches '%s' yet; retrying", pattern)
            self._missing = missing
