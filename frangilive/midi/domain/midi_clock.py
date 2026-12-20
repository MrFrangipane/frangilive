from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from frangilive.devices.domain.device_library import DeviceLibrary

from frangilive.devices.domain.device import Device
from frangilive.devices.domain.midi_port import MidiPort

_logger = logging.getLogger(__name__)

MIN_BPM = 20.0
MAX_BPM = 300.0
DEFAULT_BPM = 120.0


def clamp_bpm(bpm: float) -> float:
    return round(max(MIN_BPM, min(MAX_BPM, float(bpm))), 1)


@dataclass(frozen=True)
class MidiClockTargetSnapshot:
    device: str
    port: str
    clock: bool = True
    transport: bool = True
    channel: int = 1
    program: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "instrument": self.device,
            "port": self.port,
            "clock": self.clock,
            "transport": self.transport,
            "channel": self.channel,
            "program": self.program,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MidiClockTargetSnapshot:
        return cls(
            device=data["instrument"],
            port=data["port"],
            clock=bool(data.get("clock", True)),
            transport=bool(data.get("transport", True)),
            channel=int(data.get("channel", 1)),
            program=int(data.get("program", 0)),
        )


@dataclass(frozen=True)
class MidiClockSnapshot:
    bpm: float = DEFAULT_BPM
    targets: tuple[MidiClockTargetSnapshot, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"bpm": self.bpm, "targets": [t.to_dict() for t in self.targets]}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MidiClockSnapshot:
        return cls(
            bpm=float(data.get("bpm", DEFAULT_BPM)),
            targets=tuple(MidiClockTargetSnapshot.from_dict(t) for t in data.get("targets", [])),
        )


@dataclass
class MidiClockTarget:
    """A device MIDI input that receives the clock: clock ticks, transport (Start/Stop) and program changes."""
    device: Device
    port: MidiPort
    clock: bool = True
    transport: bool = True
    channel: int = 1
    program: int = 0

    def __post_init__(self):
        if not 1 <= self.channel <= 16:
            raise ValueError(f"MIDI channel must be 1-16, got {self.channel}")
        if not 0 <= self.program <= 127:
            raise ValueError(f"MIDI program must be 0-127, got {self.program}")

    def to_snapshot(self) -> MidiClockTargetSnapshot:
        return MidiClockTargetSnapshot(self.device.name, self.port.name, self.clock,
                                       self.transport, self.channel, self.program)


@dataclass
class MidiClock:
    """Project-wide MIDI master clock: tempo and the devices it drives (at most one target per device)."""
    bpm: float = DEFAULT_BPM
    targets: list[MidiClockTarget] = field(default_factory=list)

    def __post_init__(self):
        self.bpm = clamp_bpm(self.bpm)
        self.targets = list(self.targets)

    def get_target(self, device_name: str) -> MidiClockTarget | None:
        return next((t for t in self.targets if t.device.name == device_name), None)

    def to_snapshot(self) -> MidiClockSnapshot:
        return MidiClockSnapshot(self.bpm, tuple(t.to_snapshot() for t in self.targets))

    @classmethod
    def from_snapshot(cls, snapshot: MidiClockSnapshot, library: DeviceLibrary) -> MidiClock:
        targets = []
        for ts in snapshot.targets:
            device = library.get_device(ts.device)
            try:
                if device is None:
                    raise ValueError(f"device '{ts.device}' not found in library '{library.name}'")
                if any(t.device.name == ts.device for t in targets):
                    raise ValueError(f"duplicate target '{ts.device}'")
                targets.append(MidiClockTarget(device, device.get_midi_input(ts.port), ts.clock,
                                               ts.transport, ts.channel, ts.program))
            except ValueError as e:
                _logger.warning("Skipping MIDI clock target: %s", e)
        return cls(bpm=snapshot.bpm, targets=targets)
