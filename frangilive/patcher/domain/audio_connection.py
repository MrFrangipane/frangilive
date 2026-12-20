from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from frangilive.devices.domain.device_library import DeviceLibrary

from frangilive.devices.domain.audio_instrument import AudioInstrument
from frangilive.devices.domain.audio_port import AudioPort


@dataclass(frozen=True)
class AudioConnectionSnapshot:
    """Lightweight, fully immutable value object capturing a single connection."""
    source_instrument: str
    source_port: str
    target_instrument: str
    target_port: str
    level_db: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_instrument": self.source_instrument,
            "source_port": self.source_port,
            "target_instrument": self.target_instrument,
            "target_port": self.target_port,
            "level_db": self.level_db,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AudioConnectionSnapshot:
        return cls(
            source_instrument=data["source_instrument"],
            source_port=data["source_port"],
            target_instrument=data["target_instrument"],
            target_port=data["target_port"],
            level_db=data.get("level_db", 0.0),
        )

    def to_connection(self, library: DeviceLibrary) -> AudioConnection:
        return AudioConnection.from_snapshot(self, library)


@dataclass(frozen=True)
class AudioConnection:
    source_instrument: AudioInstrument
    source_port: AudioPort
    target_instrument: AudioInstrument
    target_port: AudioPort
    level_db: float = 0.0

    def __post_init__(self):
        if not math.isfinite(self.level_db) or self.level_db > 770.0:
            raise ValueError("Level must be finite and produce a representable gain")

    def to_snapshot(self) -> AudioConnectionSnapshot:
        return AudioConnectionSnapshot(
            source_instrument=self.source_instrument.name,
            source_port=self.source_port.name,
            target_instrument=self.target_instrument.name,
            target_port=self.target_port.name,
            level_db=self.level_db,
        )

    @classmethod
    def from_snapshot(cls, snapshot: AudioConnectionSnapshot, library: DeviceLibrary) -> AudioConnection:
        src_inst = library.get_instrument(snapshot.source_instrument)
        if src_inst is None:
            raise ValueError(
                f"Source instrument '{snapshot.source_instrument}' not found in library '{library.name}'"
            )
        tgt_inst = library.get_instrument(snapshot.target_instrument)
        if tgt_inst is None:
            raise ValueError(
                f"Target instrument '{snapshot.target_instrument}' not found in library '{library.name}'"
            )
        src_port = src_inst.get_output(snapshot.source_port)
        tgt_port = tgt_inst.get_input(snapshot.target_port)
        return cls(
            source_instrument=src_inst,
            source_port=src_port,
            target_instrument=tgt_inst,
            target_port=tgt_port,
            level_db=snapshot.level_db,
        )
