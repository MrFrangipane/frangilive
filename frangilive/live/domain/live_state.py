from dataclasses import dataclass, field

from frangilive.devices.domain.device import Device
from frangilive.devices.domain.midi_port import MidiPort
from frangilive.midi.domain.midi_clock import DEFAULT_BPM
from frangilive.patcher.domain.patch import Patch


@dataclass(frozen=True)
class ProgramSent:
    """A program change that went out: the last one per device channel is remembered."""
    device: Device
    port: MidiPort
    channel: int
    program: int


@dataclass
class LiveState:
    """
    What plays now: what the outputs were last told. Not persisted.

    - patch: the audio patch sent to the router.
    - bpm: the live tempo, which cues change (MidiClock.bpm is the project tempo, saved with the project).
    - playing: the MIDI transport.
    - programs: the last program sent per (device name, channel), whatever sent it.

    The use cases change it only once their gateway accepted the change, so it never runs ahead of the outputs.
    """
    patch: Patch = field(default_factory=Patch)
    bpm: float = DEFAULT_BPM
    playing: bool = False
    programs: dict[tuple[str, int], ProgramSent] = field(default_factory=dict)

    def record_program(self, sent: ProgramSent) -> None:
        self.programs[(sent.device.name, sent.channel)] = sent

    def last_program(self, device_name: str, channel: int, port_name: str | None = None) -> int | None:
        """Last program sent to a device channel (through that port, when given)."""
        sent = self.programs.get((device_name, channel))
        if sent is None or (port_name is not None and sent.port.name != port_name):
            return None
        return sent.program
