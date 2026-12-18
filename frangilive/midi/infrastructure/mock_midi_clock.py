import logging

from frangilive.midi.interfaces.midi_clock_gateway import MidiClockGateway

_logger = logging.getLogger(__name__)


class MockMidiClock(MidiClockGateway):
    def __init__(self):
        self.patterns: list[str] = []
        self.bpm: float | None = None
        self.outputs: dict[str, tuple[bool, bool]] = {}
        self.playing = False
        self.program_changes: list[tuple[str, int, int]] = []

    def configure_outputs(self, patterns: list[str]) -> None:
        self.patterns = list(patterns)

    def set_bpm(self, bpm: float) -> None:
        _logger.info("Mock: MIDI clock %s BPM", bpm)
        self.bpm = bpm

    def set_outputs(self, outputs: dict[str, tuple[bool, bool]]) -> None:
        _logger.info("Mock: MIDI clock outputs %s", outputs)
        self.outputs = dict(outputs)

    def start_transport(self) -> None:
        _logger.info("Mock: MIDI Start")
        self.playing = True

    def stop_transport(self) -> None:
        _logger.info("Mock: MIDI Stop")
        self.playing = False

    def program_change(self, pattern: str, channel: int, program: int) -> None:
        _logger.info("Mock: MIDI program change %s ch %s -> %s", pattern, channel, program)
        self.program_changes.append((pattern, channel, program))
