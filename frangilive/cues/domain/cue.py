from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any, NewType

if TYPE_CHECKING:
    from frangilive.devices.domain.device_library import DeviceLibrary

from frangilive.cues.domain.cue_action import (
    PATCH_KEY,
    TEMPO_KEY,
    ApplyAudioPatch,
    AudioPatchSnapshot,
    CueAction,
    CueActionSnapshot,
    SendMidiProgramChange,
    SetTempo,
    StateKey,
    action_from_snapshot,
    action_snapshot_from_dict,
    apply_order,
)

CueId = NewType("CueId", str)

class CueColor(StrEnum):
    """Cue colour palette, saved by name: the UI picks the actual colours (see frangilive.ui.cues.colors)"""
    RED = "red"
    ORANGE = "orange"
    YELLOW = "yellow"
    GREEN = "green"
    CYAN = "cyan"
    BLUE = "blue"
    PURPLE = "purple"
    PINK = "pink"


def new_cue_id() -> CueId:
    return CueId(uuid.uuid4().hex)


@dataclass(frozen=True)
class CueSnapshot:
    """Fully immutable snapshot representing a cue's persistent state."""
    name: str
    actions: tuple[CueActionSnapshot, ...] = ()
    id: str | None = None
    color: CueColor | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "color": self.color,
            "actions": [action.to_dict() for action in self.actions],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CueSnapshot:
        if "actions" in data:
            actions = tuple(a for a in (action_snapshot_from_dict(d) for d in data["actions"]) if a is not None)
        else:
            # Legacy cue: only an audio patch
            actions = (AudioPatchSnapshot.from_dict({"connections": data.get("connections", [])}),)
        try:
            color = CueColor(data["color"]) if data.get("color") is not None else None
        except ValueError:
            color = None  # Not in the palette (anymore)
        return cls(name=data["name"], actions=actions, id=data.get("id"), color=color)

    def to_cue(self, library: DeviceLibrary) -> Cue:
        return Cue.from_snapshot(self, library)


@dataclass
class Cue:
    """
    A cue is an ordered list of actions (duplicates allowed): audio patch, tempo, MIDI program changes.
    On GO they run in list order; when recalling, only the effective state matters (see CueList.resolve).
    """
    name: str
    actions: list[CueAction] = field(default_factory=list)
    id: CueId = field(default_factory=new_cue_id)
    color: CueColor | None = None  # None for no colour

    def __post_init__(self):
        # Store a copy to prevent accidental external mutation
        self.actions = list(self.actions)

    # -- Queries --------------------------------------------------------------

    def state_keys(self) -> list[StateKey]:
        """State keys this cue sets, in apply order, without duplicates."""
        keys = []
        for action in self.actions:
            key = action.state_key()
            if key is not None and key not in keys:
                keys.append(key)
        return sorted(keys, key=apply_order)

    def duplicate_state_keys(self) -> list[StateKey]:
        """Keys set more than once in this cue (the last one wins)."""
        seen, duplicates = [], []
        for action in self.actions:
            key = action.state_key()
            if key is None:
                continue
            if key in seen and key not in duplicates:
                duplicates.append(key)
            seen.append(key)
        return duplicates

    def state(self) -> dict[StateKey, CueAction]:
        """The state this cue sets on its own: last action per state key."""
        state = {}
        for action in self.actions:
            key = action.state_key()
            if key is not None:
                state[key] = action
        return state

    @property
    def patch(self) -> ApplyAudioPatch | None:
        return self.state().get(PATCH_KEY)

    @property
    def tempo(self) -> SetTempo | None:
        return self.state().get(TEMPO_KEY)

    @property
    def program_changes(self) -> list[SendMidiProgramChange]:
        return [a for a in self.state().values() if isinstance(a, SendMidiProgramChange)]

    # -- Editing --------------------------------------------------------------

    def capture(self, live_actions: Mapping[StateKey, CueAction], keys: Iterable[StateKey]) -> None:
        """
        Records the live state (as live_actions() gives it) for the given keys. A key the cue already sets is updated in place (its last
        action, the one that wins); other keys are appended in apply order. Events and order are untouched.
        """
        appended = []
        for key in keys:
            live = live_actions.get(key)
            if live is None:
                continue
            index = next((i for i in range(len(self.actions) - 1, -1, -1)
                          if self.actions[i].state_key() == key), None)
            if index is None:
                appended.append(live)
            else:
                self.actions[index] = live
        self.actions.extend(sorted(appended, key=lambda a: apply_order(a.state_key())))

    def add_action(self, action: CueAction) -> None:
        self.actions.append(action)

    def remove_action(self, index: int) -> CueAction | None:
        if 0 <= index < len(self.actions):
            return self.actions.pop(index)
        return None

    def move_action(self, source: int, destination: int) -> bool:
        if not (0 <= source < len(self.actions) and 0 <= destination < len(self.actions)):
            return False
        self.actions.insert(destination, self.actions.pop(source))
        return True

    def replace_action(self, index: int, action: CueAction) -> bool:
        if not 0 <= index < len(self.actions):
            return False
        self.actions[index] = action
        return True

    # -- Snapshots ------------------------------------------------------------

    def to_snapshot(self) -> CueSnapshot:
        return CueSnapshot(
            name=self.name,
            actions=tuple(action.to_snapshot() for action in self.actions),
            id=self.id,
            color=self.color,
        )

    @classmethod
    def from_snapshot(cls, snapshot: CueSnapshot, library: DeviceLibrary) -> Cue:
        actions = [a for a in (action_from_snapshot(s, library) for s in snapshot.actions) if a is not None]
        return cls(name=snapshot.name, actions=actions, id=CueId(snapshot.id) if snapshot.id else new_cue_id(),
                   color=snapshot.color)
