from frangilive.devices.domain.device_library import DeviceLibrary
from frangilive.midi.domain.midi_clock import MidiClock, MidiClockTarget, clamp_bpm
from frangilive.midi.interfaces.midi_clock_gateway import MidiClockGateway


class ManageMidiClockUseCase:
    """
    Drives the MIDI clock gateway.
    - `midi_clock.bpm` is the project tempo (persisted); `bpm` is the live tempo, which cues can change
      without touching the project tempo.
    - `programs` remembers the last program sent per (instrument, channel), whatever sent it.
    """

    def __init__(self, gateway: MidiClockGateway, midi_clock: MidiClock, device_library: DeviceLibrary):
        self.gateway = gateway
        self.midi_clock = midi_clock
        self.device_library = device_library
        self.playing = False
        self.bpm = midi_clock.bpm
        self.programs: dict[tuple[str, int], tuple[str, int]] = {}  # (instrument, channel) -> (port, program)
        patterns = []
        for instrument in device_library.audio_instruments:
            for port in instrument.midi_inputs:
                if port.pattern not in patterns:
                    patterns.append(port.pattern)
        gateway.configure_outputs(patterns)
        self.apply()

    def replace(self, midi_clock: MidiClock) -> None:
        self.midi_clock = midi_clock
        self.apply()

    def apply(self) -> None:
        self.bpm = self.midi_clock.bpm
        self.gateway.set_bpm(self.bpm)
        self._apply_outputs()

    def _apply_outputs(self) -> None:
        outputs: dict[str, tuple[bool, bool]] = {}
        for target in self.midi_clock.targets:
            clock, transport = outputs.get(target.port.pattern, (False, False))
            outputs[target.port.pattern] = (clock or target.clock, transport or target.transport)
        self.gateway.set_outputs(outputs)

    def connect(self, instrument_name: str, port_name: str | None = None) -> bool:
        instrument = self.device_library.get_instrument(instrument_name)
        if instrument is None or not instrument.midi_inputs or self.midi_clock.get_target(instrument_name):
            return False
        try:
            port = instrument.get_midi_input(port_name) if port_name else instrument.midi_inputs[0]
        except ValueError:
            return False
        self.midi_clock.targets.append(MidiClockTarget(instrument, port))
        self._apply_outputs()
        return True

    def disconnect(self, instrument_name: str) -> bool:
        target = self.midi_clock.get_target(instrument_name)
        if target is None:
            return False
        self.midi_clock.targets.remove(target)
        self._apply_outputs()
        return True

    def set_flags(self, instrument_name: str, clock: bool | None = None, transport: bool | None = None) -> bool:
        target = self.midi_clock.get_target(instrument_name)
        if target is None:
            return False
        if clock is not None:
            target.clock = bool(clock)
        if transport is not None:
            target.transport = bool(transport)
        self._apply_outputs()
        return True

    def set_channel(self, instrument_name: str, channel: int) -> bool:
        target = self.midi_clock.get_target(instrument_name)
        if target is None or not 1 <= channel <= 16:
            return False
        target.channel = channel
        return True

    def send_program_change(self, instrument_name: str, program: int) -> bool:
        """Program change to a clock target, on its channel. Remembered as the target's program."""
        target = self.midi_clock.get_target(instrument_name)
        if target is None or not 0 <= program <= 127:
            return False
        target.program = program
        return self.send_program_change_to(instrument_name, target.channel, program, target.port.name)

    def send_program_change_to(self, instrument_name: str, channel: int, program: int,
                               port_name: str | None = None) -> bool:
        """Program change to any device MIDI input (its first one by default)."""
        instrument = self.device_library.get_instrument(instrument_name)
        if instrument is None or not instrument.midi_inputs or not 1 <= channel <= 16 or not 0 <= program <= 127:
            return False
        try:
            port = instrument.get_midi_input(port_name) if port_name else instrument.midi_inputs[0]
        except ValueError:
            return False
        self.gateway.program_change(port.pattern, channel, program)
        self.programs[(instrument_name, channel)] = (port.name, program)
        return True

    def last_program(self, instrument_name: str, channel: int, port_name: str | None = None) -> int | None:
        """Last program sent to a device channel (through that port, when given)."""
        sent = self.programs.get((instrument_name, channel))
        if sent is None or (port_name is not None and sent[0] != port_name):
            return None
        return sent[1]

    def set_bpm(self, bpm: float, persist: bool = True) -> float:
        """Sets the live tempo; with persist, it also becomes the project tempo."""
        self.bpm = clamp_bpm(bpm)
        if persist:
            self.midi_clock.bpm = self.bpm
        self.gateway.set_bpm(self.bpm)
        return self.bpm

    def start(self) -> None:
        self.gateway.start_transport()
        self.playing = True

    def stop(self) -> None:
        self.gateway.stop_transport()
        self.playing = False
