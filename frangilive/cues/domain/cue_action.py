"""
Typed cue actions.

A cue holds an ordered list of actions. State actions (audio patch, tempo, program change) carry a
`state_key()`: walking the cue list, the last action per key gives the effective state at a cue.
Event actions (transport start/stop, waits: not implemented yet) return None and only fire on GO.

Each action has an immutable snapshot (names instead of library objects) serialized with a "type"
discriminator. To add an action type: write the action and its snapshot, register the snapshot in
_SNAPSHOT_TYPES, and handle it in ManageCuesUseCase._execute().
"""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar, Union

if TYPE_CHECKING:
    from frangilive.devices.domain.device_library import DeviceLibrary

from frangilive.devices.domain.audio_instrument import AudioInstrument
from frangilive.devices.domain.midi_port import MidiPort
from frangilive.midi.domain.midi_clock import clamp_bpm
from frangilive.patcher.domain.audio_connection import AudioConnection, AudioConnectionSnapshot

_logger = logging.getLogger(__name__)

StateKey = tuple

PATCH_KEY: StateKey = ("patch",)
TEMPO_KEY: StateKey = ("tempo",)


def program_change_key(instrument_name: str, channel: int) -> StateKey:
    return "pc", instrument_name, channel


def apply_order(key: StateKey) -> int:
    """Order to apply a resolved state in: program changes, then tempo, then the audio patch."""
    return {"pc": 0, "cc": 1, "tempo": 2, "patch": 3}.get(key[0], 4)


def _check_midi(channel: int, program: int) -> None:
    if not 1 <= channel <= 16:
        raise ValueError(f"MIDI channel must be 1-16, got {channel}")
    if not 0 <= program <= 127:
        raise ValueError(f"MIDI program must be 0-127, got {program}")


# -----------------------------------------------------------------------------
# Actions
# -----------------------------------------------------------------------------

class CueActionBase(ABC):
    @abstractmethod
    def state_key(self) -> StateKey | None:
        """Key of the state this action sets, or None for an event."""

    @abstractmethod
    def to_snapshot(self) -> CueActionSnapshot:
        pass


@dataclass(frozen=True)
class ApplyAudioPatch(CueActionBase):
    connections: tuple[AudioConnection, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "connections", tuple(self.connections))

    def state_key(self) -> StateKey:
        return PATCH_KEY

    def to_snapshot(self) -> AudioPatchSnapshot:
        return AudioPatchSnapshot(tuple(c.to_snapshot() for c in self.connections))

    def same_state(self, other: ApplyAudioPatch) -> bool:
        """Same connections, whatever their order."""
        return (len(self.connections) == len(other.connections)
                and all(c in other.connections for c in self.connections))


@dataclass(frozen=True)
class SetTempo(CueActionBase):
    bpm: float

    def __post_init__(self):
        object.__setattr__(self, "bpm", clamp_bpm(self.bpm))

    def state_key(self) -> StateKey:
        return TEMPO_KEY

    def to_snapshot(self) -> TempoSnapshot:
        return TempoSnapshot(self.bpm)


@dataclass(frozen=True)
class SendMidiProgramChange(CueActionBase):
    """Sends a program change to a device MIDI input. Independent from the MIDI clock targets."""
    instrument: AudioInstrument
    port: MidiPort
    channel: int = 1
    program: int = 0

    def __post_init__(self):
        _check_midi(self.channel, self.program)

    @classmethod
    def for_instrument(cls, instrument: AudioInstrument, channel: int = 1, program: int = 0,
                       port_name: str | None = None) -> SendMidiProgramChange:
        if not instrument.midi_inputs:
            raise ValueError(f"instrument '{instrument.name}' has no MIDI input")
        port = instrument.get_midi_input(port_name) if port_name else instrument.midi_inputs[0]
        return cls(instrument, port, channel, program)

    def state_key(self) -> StateKey:
        return program_change_key(self.instrument.name, self.channel)

    def to_snapshot(self) -> ProgramChangeSnapshot:
        return ProgramChangeSnapshot(self.instrument.name, self.channel, self.program, self.port.name)


# Room for: SendMidiControlChange (state key ("cc", device, channel, cc)), StartTransport, StopTransport, Wait
CueAction = Union[ApplyAudioPatch, SetTempo, SendMidiProgramChange]


# -----------------------------------------------------------------------------
# Snapshots
# -----------------------------------------------------------------------------

@dataclass(frozen=True)
class AudioPatchSnapshot:
    TYPE: ClassVar[str] = "audio_patch"
    connections: tuple[AudioConnectionSnapshot, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.TYPE, "connections": [c.to_dict() for c in self.connections]}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AudioPatchSnapshot:
        return cls(tuple(AudioConnectionSnapshot.from_dict(c) for c in data.get("connections", [])))

    def to_action(self, library: DeviceLibrary) -> ApplyAudioPatch:
        connections = []
        for snapshot in self.connections:
            try:
                connections.append(AudioConnection.from_snapshot(snapshot, library))
            except ValueError as e:
                _logger.warning("Skipping cue connection: %s", e)
        return ApplyAudioPatch(tuple(connections))


@dataclass(frozen=True)
class TempoSnapshot:
    TYPE: ClassVar[str] = "tempo"
    bpm: float

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.TYPE, "bpm": self.bpm}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TempoSnapshot:
        return cls(float(data["bpm"]))

    def to_action(self, library: DeviceLibrary) -> SetTempo:
        return SetTempo(self.bpm)


@dataclass(frozen=True)
class ProgramChangeSnapshot:
    TYPE: ClassVar[str] = "program_change"
    instrument: str
    channel: int
    program: int
    port: str | None = None  # None: the instrument's first MIDI input

    def to_dict(self) -> dict[str, Any]:
        data = {"type": self.TYPE, "instrument": self.instrument, "channel": self.channel, "program": self.program}
        if self.port is not None:
            data["port"] = self.port
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProgramChangeSnapshot:
        return cls(data["instrument"], int(data.get("channel", 1)), int(data["program"]), data.get("port"))

    def to_action(self, library: DeviceLibrary) -> SendMidiProgramChange:
        instrument = library.get_instrument(self.instrument)
        if instrument is None:
            raise ValueError(f"instrument '{self.instrument}' not found in library '{library.name}'")
        return SendMidiProgramChange.for_instrument(instrument, self.channel, self.program, self.port)


CueActionSnapshot = Union[AudioPatchSnapshot, TempoSnapshot, ProgramChangeSnapshot]

_SNAPSHOT_TYPES: dict[str, type] = {
    AudioPatchSnapshot.TYPE: AudioPatchSnapshot,
    TempoSnapshot.TYPE: TempoSnapshot,
    ProgramChangeSnapshot.TYPE: ProgramChangeSnapshot,
}


def action_snapshot_from_dict(data: dict[str, Any]) -> CueActionSnapshot | None:
    """Reads an action by its "type"; unknown or malformed actions are skipped with a warning."""
    snapshot_type = _SNAPSHOT_TYPES.get(data.get("type"))
    if snapshot_type is None:
        _logger.warning("Skipping cue action of unknown type %r", data.get("type"))
        return None
    try:
        return snapshot_type.from_dict(data)
    except (KeyError, TypeError, ValueError) as e:
        _logger.warning("Skipping malformed %s cue action: %s", data.get("type"), e)
        return None


def action_from_snapshot(snapshot: CueActionSnapshot, library: DeviceLibrary) -> CueAction | None:
    """Builds an action against the library; actions on unknown devices are skipped with a warning."""
    try:
        return snapshot.to_action(library)
    except ValueError as e:
        _logger.warning("Skipping %s cue action: %s", snapshot.TYPE, e)
        return None
