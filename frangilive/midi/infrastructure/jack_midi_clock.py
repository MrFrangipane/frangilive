import logging
import re
import subprocess

try:
    import jack
except ImportError:
    jack = None

from frangilive.jack.native_binaries import native_binary
from frangilive.jack.native_line_process import NativeLineProcess
from frangilive.jack.port_wiring_worker import PortWiringWorker
from frangilive.midi.interfaces.midi_clock_gateway import MidiClockGateway

_logger = logging.getLogger(__name__)
_CLIENT_NAME = "midi-clock"
_CONTROL_CLIENT_NAME = "Frangilive MIDI"
MAX_CLOCK_OUTPUTS = 64  # native/midi_clock.c MAX_OUTPUTS
# a2jmidid: export hardware ports (--ehw), then start the bridge
_A2J_COMMANDS = (["--ehw"], ["--start"])


def pattern_to_regex(pattern: str) -> str:
    """Plain text where `*` matches any characters."""
    return ".*".join(re.escape(part) for part in pattern.split("*"))


class JackMidiClock(MidiClockGateway):
    """
    Drives the native `midi-clock` JACK client (one MIDI output per pattern) and connects each output
    to the device JACK MIDI input whose name matches its pattern. USB MIDI devices are ALSA sequencer
    clients: the a2jmidid bridge exposes them to JACK (e.g. "a2j:Elektron Digitone [32] (playback):
    Elektron Digitone MIDI 1"). A wiring worker reconnects in the background so that devices plugged in
    later get connected.
    """

    def __init__(self):
        self._patterns: list[str] = []
        self._bpm = 120.0
        self._outputs: dict[str, tuple[bool, bool]] = {}
        self._process: NativeLineProcess | None = None
        self._client = None
        self._ambiguous: dict[str, list[str]] = {}
        self._wiring = PortWiringWorker(
            self._connect_outputs, _logger,
            missing_message="MIDI clock: no JACK MIDI input matches '%s' yet; retrying",
        )

    def configure_outputs(self, patterns: list[str]) -> None:
        if self._process is not None:
            raise RuntimeError("Cannot reconfigure a running MIDI clock")
        if len(patterns) > MAX_CLOCK_OUTPUTS:
            raise ValueError(f"MIDI clock supports at most {MAX_CLOCK_OUTPUTS} outputs")
        self._patterns = list(patterns)

    def start(self) -> None:
        if jack is None:
            raise ImportError("jack-client package is required for JackMidiClock")
        for args in _A2J_COMMANDS:
            try:
                subprocess.check_output(["a2j_control", *args], stderr=subprocess.STDOUT)
            except Exception as e:
                _logger.warning("a2j_control %s failed (is a2jmidid installed?): %s", " ".join(args), e)
        self._client = jack.Client(_CONTROL_CLIENT_NAME)
        self._client.activate()
        try:
            self._process = NativeLineProcess.spawn(
                _CLIENT_NAME, native_binary("midi-clock"),
                # The clock needs at least one output
                ["--outputs", str(max(1, len(self._patterns))), "--name", _CLIENT_NAME],
                handshake=f"BPM {self._bpm}",
            )
            self._send_outputs()
            self._wiring.start()
        except Exception:
            self.stop()
            raise
        _logger.info("MIDI clock started")

    def stop(self) -> None:
        self._wiring.stop()
        if self._process:
            self._process.shutdown()
            self._process = None
        if self._client:
            self._client.close()
            self._client = None
        self._ambiguous.clear()

    def _indices(self, pattern: str) -> list[int]:
        return [i for i, p in enumerate(self._patterns) if p == pattern]

    def set_bpm(self, bpm: float) -> None:
        self._bpm = bpm
        if self._process:
            self._process.send(f"BPM {bpm}")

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
            self._process.send(f"OUTPUT {index} {int(clock)} {int(transport)}")

    def start_transport(self) -> None:
        if self._process:
            self._process.send("START")

    def stop_transport(self) -> None:
        if self._process:
            self._process.send("STOP")

    def program_change(self, pattern: str, channel: int, program: int) -> None:
        indices = self._indices(pattern)
        if not indices:
            raise ValueError(f"Unknown MIDI clock output: {pattern}")
        if self._process:
            for index in indices:
                self._process.send(f"PROGRAM {index} {channel} {program}")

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

    def _connect_outputs(self) -> set[str]:
        """Returns the patterns with no connected input."""
        if self._client is None:
            return set()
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
        return missing
