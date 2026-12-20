from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from frangilive.devices.domain.device_library import DeviceLibrary

from frangilive.devices.domain.device import Device
from frangilive.devices.domain.audio_port import AudioPort

ConnectionKey = tuple[str, str, str, str]  # Source device, source port, target device, target port (names)


@dataclass(frozen=True)
class AudioConnectionSnapshot:
    """Lightweight, fully immutable value object capturing a single connection."""
    source_device: str
    source_port: str
    target_device: str
    target_port: str
    level_db: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_instrument": self.source_device,
            "source_port": self.source_port,
            "target_instrument": self.target_device,
            "target_port": self.target_port,
            "level_db": self.level_db,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AudioConnectionSnapshot:
        return cls(
            source_device=data["source_instrument"],
            source_port=data["source_port"],
            target_device=data["target_instrument"],
            target_port=data["target_port"],
            level_db=data.get("level_db", 0.0),
        )

    def to_connection(self, library: DeviceLibrary) -> AudioConnection:
        return AudioConnection.from_snapshot(self, library)


@dataclass(frozen=True)
class AudioConnection:
    source_device: Device
    source_port: AudioPort
    target_device: Device
    target_port: AudioPort
    level_db: float = 0.0

    def __post_init__(self):
        if not math.isfinite(self.level_db) or self.level_db > 770.0:
            raise ValueError("Level must be finite and produce a representable gain")

    @property
    def key(self) -> ConnectionKey:
        """Identifies the connection within a patch, whatever its level."""
        return self.source_device.name, self.source_port.name, self.target_device.name, self.target_port.name

    def to_snapshot(self) -> AudioConnectionSnapshot:
        return AudioConnectionSnapshot(
            source_device=self.source_device.name,
            source_port=self.source_port.name,
            target_device=self.target_device.name,
            target_port=self.target_port.name,
            level_db=self.level_db,
        )

    @classmethod
    def from_snapshot(cls, snapshot: AudioConnectionSnapshot, library: DeviceLibrary) -> AudioConnection:
        source_device = library.get_device(snapshot.source_device)
        if source_device is None:
            raise ValueError(
                f"Source device '{snapshot.source_device}' not found in library '{library.name}'"
            )
        target_device = library.get_device(snapshot.target_device)
        if target_device is None:
            raise ValueError(
                f"Target device '{snapshot.target_device}' not found in library '{library.name}'"
            )
        src_port = source_device.get_output(snapshot.source_port)
        tgt_port = target_device.get_input(snapshot.target_port)
        return cls(
            source_device=source_device,
            source_port=src_port,
            target_device=target_device,
            target_port=tgt_port,
            level_db=snapshot.level_db,
        )
