from frangilive.devices.domain.device_library import DeviceLibrary
from frangilive.live.domain.live_state import LiveState, ProgramSent
from frangilive.midi.domain.midi_clock import MidiClock, MidiClockTarget, clamp_bpm
from frangilive.midi.interfaces.midi_clock_gateway import MidiClockGateway


class ManageMidiClockUseCase:
    """
    Drives the MIDI clock gateway, and keeps the live MIDI state (tempo, transport, programs sent) in step.
    `midi_clock.bpm` is the project tempo (persisted); `live.bpm` is the live tempo, which cues can change
    without touching the project tempo.
    """

    def __init__(self, gateway: MidiClockGateway, midi_clock: MidiClock, live: LiveState,
                 device_library: DeviceLibrary):
        self.gateway = gateway
        self.midi_clock = midi_clock
        self.live = live
        self.device_library = device_library
        patterns = []
        for device in device_library.devices:
            for port in device.midi_inputs:
                if port.pattern not in patterns:
                    patterns.append(port.pattern)
        gateway.configure_outputs(patterns)
        self.apply()

    def replace(self, midi_clock: MidiClock) -> None:
        self.midi_clock = midi_clock
        self.apply()

    def apply(self) -> None:
        """Sends the setup: the project tempo becomes the live tempo, and the clock outputs."""
        self.gateway.set_bpm(self.midi_clock.bpm)
        self.live.bpm = self.midi_clock.bpm
        self._apply_outputs()

    def _apply_outputs(self) -> None:
        outputs: dict[str, tuple[bool, bool]] = {}
        for target in self.midi_clock.targets:
            clock, transport = outputs.get(target.port.pattern, (False, False))
            outputs[target.port.pattern] = (clock or target.clock, transport or target.transport)
        self.gateway.set_outputs(outputs)

    def connect(self, device_name: str, port_name: str | None = None) -> bool:
        device = self.device_library.get_device(device_name)
        if device is None or not device.midi_inputs or self.midi_clock.get_target(device_name):
            return False
        try:
            port = device.get_midi_input(port_name) if port_name else device.midi_inputs[0]
        except ValueError:
            return False
        self.midi_clock.targets.append(MidiClockTarget(device, port))
        self._apply_outputs()
        return True

    def disconnect(self, device_name: str) -> bool:
        target = self.midi_clock.get_target(device_name)
        if target is None:
            return False
        self.midi_clock.targets.remove(target)
        self._apply_outputs()
        return True

    def move(self, device_name: str, new_device_name: str, port_name: str | None = None) -> bool:
        """
        Moves a clock target to another device (or another input of the same device), in place, keeping its
        clock, transport and channel settings; the program is the old device's, so it is not kept.
        """
        target = self.midi_clock.get_target(device_name)
        device = self.device_library.get_device(new_device_name)
        if target is None or device is None or not device.midi_inputs:
            return False
        if new_device_name != device_name and self.midi_clock.get_target(new_device_name):
            return False
        try:
            port = device.get_midi_input(port_name) if port_name else device.midi_inputs[0]
        except ValueError:
            return False
        index = self.midi_clock.targets.index(target)
        self.midi_clock.targets[index] = MidiClockTarget(device, port, target.clock, target.transport, target.channel)
        self._apply_outputs()
        return True

    def set_flags(self, device_name: str, clock: bool | None = None, transport: bool | None = None) -> bool:
        target = self.midi_clock.get_target(device_name)
        if target is None:
            return False
        if clock is not None:
            target.clock = bool(clock)
        if transport is not None:
            target.transport = bool(transport)
        self._apply_outputs()
        return True

    def set_channel(self, device_name: str, channel: int) -> bool:
        target = self.midi_clock.get_target(device_name)
        if target is None or not 1 <= channel <= 16:
            return False
        target.channel = channel
        return True

    def send_program_change(self, device_name: str, program: int) -> bool:
        """Program change to a clock target, on its channel. Remembered as the target's program."""
        target = self.midi_clock.get_target(device_name)
        if target is None or not 0 <= program <= 127:
            return False
        target.program = program
        return self.send_program_change_to(device_name, target.channel, program, target.port.name)

    def send_program_change_to(self, device_name: str, channel: int, program: int,
                               port_name: str | None = None) -> bool:
        """Program change to any device MIDI input (its first one by default)."""
        device = self.device_library.get_device(device_name)
        if device is None or not device.midi_inputs or not 1 <= channel <= 16 or not 0 <= program <= 127:
            return False
        try:
            port = device.get_midi_input(port_name) if port_name else device.midi_inputs[0]
        except ValueError:
            return False
        self.gateway.program_change(port.pattern, channel, program)
        self.live.record_program(ProgramSent(device, port, channel, program))
        return True

    def set_bpm(self, bpm: float, persist: bool = True) -> float:
        """Sets the live tempo; with persist, it also becomes the project tempo."""
        bpm = clamp_bpm(bpm)
        self.gateway.set_bpm(bpm)
        self.live.bpm = bpm
        if persist:
            self.midi_clock.bpm = bpm
        return bpm

    def start(self) -> None:
        self.gateway.start_transport()
        self.live.playing = True

    def stop(self) -> None:
        self.gateway.stop_transport()
        self.live.playing = False
