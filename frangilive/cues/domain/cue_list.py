from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from frangilive.devices.domain.device_library import DeviceLibrary

from frangilive.cues.domain.cue import Cue, CueSnapshot, new_cue_id
from frangilive.cues.domain.cue_action import CueAction, StateKey
from frangilive.midi.domain.midi_clock import MidiClock, MidiClockSnapshot


@dataclass(frozen=True)
class CueListSnapshot:
    """Fully immutable snapshot representing an entire cue list's persistent state."""
    cues: tuple[CueSnapshot, ...] = ()
    live_index: int | None = None
    standby_index: int | None = None
    midi_clock: MidiClockSnapshot = field(default_factory=MidiClockSnapshot)

    def to_dict(self) -> dict[str, Any]:
        return {
            "cues": [c.to_dict() for c in self.cues],
            "live_index": self.live_index,
            "standby_index": self.standby_index,
            "midi_clock": self.midi_clock.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CueListSnapshot:
        if "live_index" in data:
            live_index, standby_index = data.get("live_index"), data.get("standby_index")
        else:
            # Legacy: a single current cue, which was live; GO fires the next one
            live_index = data.get("current_index")
            standby_index = live_index + 1 if live_index is not None else None
        return cls(
            cues=tuple(CueSnapshot.from_dict(c) for c in data.get("cues", [])),
            live_index=live_index,
            standby_index=standby_index,
            midi_clock=MidiClockSnapshot.from_dict(data.get("midi_clock", {})),
        )

    def to_cue_list(self, library: DeviceLibrary) -> CueList:
        return CueList.from_snapshot(self, library)


@dataclass
class CueList:
    """
    An ordered list of cues with two positions:
    - live: the cue being played (None before the first GO),
    - standby: the cue GO fires next (None at the end of the list).
    Selecting a cue moves standby only. The MIDI clock is project-wide and persisted alongside the cues.
    """
    cues: list[Cue] = field(default_factory=list)
    live_index: int | None = None
    standby_index: int | None = None
    midi_clock: MidiClock = field(default_factory=MidiClock)

    def __post_init__(self):
        self.cues = list(self.cues)
        self.live_index = self._valid(self.live_index)
        self.standby_index = self._valid(self.standby_index)
        if self.standby_index is None:
            self.standby_index = self._next_of(self.live_index)

    def _valid(self, index: int | None) -> int | None:
        return index if index is not None and 0 <= index < len(self.cues) else None

    def _next_of(self, index: int | None) -> int | None:
        return self._valid(0 if index is None else index + 1)

    # -- Positions ------------------------------------------------------------

    @property
    def live_cue(self) -> Cue | None:
        return self.cues[self.live_index] if self.live_index is not None else None

    @property
    def standby_cue(self) -> Cue | None:
        return self.cues[self.standby_index] if self.standby_index is not None else None

    def select(self, index: int) -> Cue | None:
        """Moves standby to a cue. Fires nothing."""
        if self._valid(index) is None:
            return None
        self.standby_index = index
        return self.cues[index]

    def go(self) -> Cue | None:
        """The standby cue becomes live; standby advances to the following cue. Returns the fired cue."""
        cue = self.standby_cue
        if cue is None:
            return None
        self.live_index = self.standby_index
        self.standby_index = self._next_of(self.live_index)
        return cue

    def jump(self, index: int) -> Cue | None:
        """Makes a cue live without GO (recall); standby moves to the following cue."""
        if self._valid(index) is None:
            return None
        self.live_index = index
        self.standby_index = self._next_of(index)
        return self.cues[index]

    def index_of(self, cue: Cue) -> int | None:
        return next((i for i, c in enumerate(self.cues) if c is cue), None)

    # -- Tracking -------------------------------------------------------------

    def resolve(self, index: int | None) -> dict[StateKey, CueAction]:
        """
        Effective state at a cue: walks cues 0..index, the last action per state key wins.
        Events are ignored. Keys keep the order they first appeared in.
        """
        state: dict[StateKey, CueAction] = {}
        if self._valid(index) is None:
            return state
        for cue in self.cues[:index + 1]:
            for action in cue.actions:
                key = action.state_key()
                if key is not None:
                    state[key] = action
        return state

    # -- Editing --------------------------------------------------------------

    def add_cue(self, cue: Cue, index: int | None = None) -> Cue:
        """Inserts a cue (appends by default). Live and standby keep pointing at the same cues, if any."""
        index = len(self.cues) if index is None else max(0, min(index, len(self.cues)))
        self.cues.insert(index, cue)
        if self.live_index is not None and self.live_index >= index:
            self.live_index += 1
        if self.standby_index is not None and self.standby_index >= index:
            self.standby_index += 1
        if self.standby_index is None:  # Was at the end of the list: there is a next cue now
            self.standby_index = self._next_of(self.live_index)
        return cue

    def next_cue_name(self) -> str:
        names = {c.name for c in self.cues}
        number = len(self.cues) + 1
        while f"Cue {number}" in names:
            number += 1
        return f"Cue {number}"

    def remove_cue(self, index: int) -> Cue | None:
        """
        Removes a cue. When it was live, the cue that takes its place (or the previous one at the end of the
        list) becomes live: the caller recalls it, and standby is the cue after it. Otherwise standby keeps its
        cue, or moves to the following one.
        """
        if self._valid(index) is None:
            return None
        removed = self.cues.pop(index)
        if self.live_index == index:
            self.live_index = self._valid(min(index, len(self.cues) - 1))
            self.standby_index = self._next_of(self.live_index)
            return removed
        if self.live_index is not None and self.live_index > index:
            self.live_index -= 1
        if self.standby_index is not None:
            if self.standby_index > index:
                self.standby_index -= 1
            elif self.standby_index == index:
                self.standby_index = self._valid(index)
        if self.standby_index is None:
            self.standby_index = self._next_of(self.live_index)
        return removed

    def clear(self) -> None:
        self.cues.clear()
        self.live_index = None
        self.standby_index = None

    # -- Snapshots ------------------------------------------------------------

    def to_snapshot(self) -> CueListSnapshot:
        return CueListSnapshot(
            cues=tuple(cue.to_snapshot() for cue in self.cues),
            live_index=self.live_index,
            standby_index=self.standby_index,
            midi_clock=self.midi_clock.to_snapshot(),
        )

    @classmethod
    def from_snapshot(cls, snapshot: CueListSnapshot, library: DeviceLibrary) -> CueList:
        cues, ids = [], set()
        for cue_snapshot in snapshot.cues:
            cue = Cue.from_snapshot(cue_snapshot, library)
            if cue.id in ids:
                cue.id = new_cue_id()
            ids.add(cue.id)
            cues.append(cue)
        return cls(cues=cues, live_index=snapshot.live_index, standby_index=snapshot.standby_index,
                   midi_clock=MidiClock.from_snapshot(snapshot.midi_clock, library))

    def __len__(self) -> int:
        return len(self.cues)

    def __getitem__(self, index: int) -> Cue:
        return self.cues[index]

    def __iter__(self) -> Iterator[Cue]:
        return iter(self.cues)


class CueListView:
    """
    Read-only view of a CueList, for the UI: positions and cues, no way to add, move, fire or remove.
    The cues are the live entities (cue edits go through FrangiliveApp, which takes them as arguments).
    """

    __slots__ = ("_cue_list",)

    def __init__(self, cue_list: CueList):
        self._cue_list = cue_list

    @property
    def live_index(self) -> int | None:
        return self._cue_list.live_index

    @property
    def standby_index(self) -> int | None:
        return self._cue_list.standby_index

    @property
    def live_cue(self) -> Cue | None:
        return self._cue_list.live_cue

    @property
    def standby_cue(self) -> Cue | None:
        return self._cue_list.standby_cue

    def index_of(self, cue: Cue) -> int | None:
        return self._cue_list.index_of(cue)

    def __len__(self) -> int:
        return len(self._cue_list)

    def __getitem__(self, index: int) -> Cue:
        return self._cue_list[index]

    def __iter__(self) -> Iterator[Cue]:
        return iter(self._cue_list)
