from __future__ import annotations
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from frangilive.devices.domain.device_library import DeviceLibrary

from frangilive.devices.domain.audio_instrument import AudioInstrument
from frangilive.devices.domain.midi_port import MidiPort


@dataclass(frozen=True)
class MidiConnectionSnapshot:
    source_instrument: str
    source_port: str
    target_instrument: str
    target_port: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_instrument": self.source_instrument,
            "source_port": self.source_port,
            "target_instrument": self.target_instrument,
            "target_port": self.target_port,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MidiConnectionSnapshot:
        return cls(
            source_instrument=data["source_instrument"],
            source_port=data["source_port"],
            target_instrument=data["target_instrument"],
            target_port=data["target_port"],
        )

    def to_connection(self, library: DeviceLibrary) -> MidiConnection:
        return MidiConnection.from_snapshot(self, library)


@dataclass(frozen=True)
class MidiConnection:
    source_instrument: AudioInstrument
    source_port: MidiPort
    target_instrument: AudioInstrument
    target_port: MidiPort

    def to_snapshot(self) -> MidiConnectionSnapshot:
        return MidiConnectionSnapshot(
            source_instrument=self.source_instrument.name,
            source_port=self.source_port.name,
            target_instrument=self.target_instrument.name,
            target_port=self.target_port.name,
        )

    @classmethod
    def from_snapshot(cls, snapshot: MidiConnectionSnapshot, library: DeviceLibrary) -> MidiConnection:
        source = library.get_instrument(snapshot.source_instrument)
        target = library.get_instrument(snapshot.target_instrument)
        if source is None or target is None:
            raise ValueError(
                f"MIDI connection {snapshot.source_instrument} -> {snapshot.target_instrument}: "
                f"instrument not found in library '{library.name}'"
            )
        return cls(source, source.get_midi_output(snapshot.source_port),
                   target, target.get_midi_input(snapshot.target_port))
