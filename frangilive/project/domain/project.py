from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from frangilive.cues.domain.cue_list import CueList, CueListSnapshot
from frangilive.devices.domain.device_library import DeviceLibrary
from frangilive.midi.domain.midi_clock import MidiClock, MidiClockSnapshot

from .port_defaults import PortDefaults, PortDefaultsSnapshot


@dataclass(frozen=True)
class ProjectSnapshot:
    """A project's persistent state, referring to devices and ports by name."""
    cue_list: CueListSnapshot = field(default_factory=CueListSnapshot)
    midi_clock: MidiClockSnapshot = field(default_factory=MidiClockSnapshot)
    port_defaults: PortDefaultsSnapshot = field(default_factory=PortDefaultsSnapshot)

    def to_dict(self) -> dict[str, Any]:
        return {
            "midi_clock": self.midi_clock.to_dict(),
            "port_defaults": self.port_defaults.to_dict(),
            "cue_list": self.cue_list.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProjectSnapshot:
        return cls(
            cue_list=CueListSnapshot.from_dict(data.get("cue_list", {})),
            midi_clock=MidiClockSnapshot.from_dict(data.get("midi_clock", {})),
            port_defaults=PortDefaultsSnapshot.from_dict(data.get("port_defaults", {})),
        )


@dataclass
class Project:
    """
    What a show saves: the cue list, the MIDI clock setup (project tempo, clock targets) and the default
    ports. What plays now is not part of it (see LiveState).
    """
    cue_list: CueList = field(default_factory=CueList)
    midi_clock: MidiClock = field(default_factory=MidiClock)
    port_defaults: PortDefaults = field(default_factory=PortDefaults)

    def to_snapshot(self) -> ProjectSnapshot:
        return ProjectSnapshot(self.cue_list.to_snapshot(), self.midi_clock.to_snapshot(),
                               self.port_defaults.to_snapshot())

    @classmethod
    def from_snapshot(cls, snapshot: ProjectSnapshot, library: DeviceLibrary) -> Project:
        return cls(
            cue_list=CueList.from_snapshot(snapshot.cue_list, library),
            midi_clock=MidiClock.from_snapshot(snapshot.midi_clock, library),
            port_defaults=PortDefaults.from_snapshot(snapshot.port_defaults, library),
        )
