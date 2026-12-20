import logging
from collections.abc import Iterable

from frangilive.cues.domain.cue import Cue, CueColor
from frangilive.cues.domain.cue_action import (
    PATCH_KEY,
    TEMPO_KEY,
    ApplyAudioPatch,
    CueAction,
    SendMidiProgramChange,
    SetTempo,
    StateKey,
    apply_order,
)
from frangilive.cues.domain.cue_list import CueList
from frangilive.midi.application.manage_midi_clock import ManageMidiClockUseCase
from frangilive.patcher.application.manage_connections import ManageConnectionsUseCase
from frangilive.patcher.domain.patcher import Patcher

_logger = logging.getLogger(__name__)


class ManageCuesUseCase:
    """
    Plays and edits the cue list.

    Playback:
    - go(): fires the standby cue, running all its actions in list order. The single entry point for GO
      (button, later a MIDI note or a footswitch).
    - jump_to_cue() / go_to_previous_cue() / go_to_first_cue() / deleting the live cue: recall the effective
      state at a cue (CueList.resolve), without events.
    - select_cue(): moves standby only.

    A recalled or fired tempo is the live tempo, never saved as the project tempo.
    """

    def __init__(
        self,
        cue_list: CueList,
        manage_connections: ManageConnectionsUseCase,
        patcher: Patcher,
        manage_midi_clock: ManageMidiClockUseCase,
    ):
        self.cue_list = cue_list
        self.manage_connections = manage_connections
        self.patcher = patcher
        self.manage_midi_clock = manage_midi_clock

    # -------------------------------------------------------------------------
    # Activation
    # -------------------------------------------------------------------------

    def _execute(self, action: CueAction, skip_unchanged_program: bool = False) -> None:
        match action:
            case ApplyAudioPatch(connections=connections):
                self.manage_connections.apply_connections(list(connections))
            case SetTempo(bpm=bpm):
                self.manage_midi_clock.set_bpm(bpm, persist=False)
            case SendMidiProgramChange(instrument=instrument, port=port, channel=channel, program=program):
                if skip_unchanged_program and self.manage_midi_clock.last_program(
                        instrument.name, channel, port.name) == program:
                    return
                self.manage_midi_clock.send_program_change_to(instrument.name, channel, program, port.name)
            case _:
                _logger.warning("Cue action not supported: %r", action)

    def _activate(self, cue: Cue | None, fire: bool, skip_unchanged_programs: bool = True) -> Cue | None:
        """
        Fire: runs the cue's actions in list order, events included.
        Recall: applies the effective state at the cue (program changes, tempo, then patch), no events.
        """
        if cue is None:
            return None
        if fire:
            for action in cue.actions:
                self._execute(action)
        else:
            index = self.cue_list.index_of(cue)
            state = self.cue_list.resolve(index)
            for key in sorted(state, key=apply_order):
                self._execute(state[key], skip_unchanged_program=skip_unchanged_programs)
        return cue

    def go(self) -> Cue | None:
        """GO: fires the standby cue, which becomes live; standby advances."""
        return self._activate(self.cue_list.go(), fire=True)

    def select_cue(self, index: int) -> Cue | None:
        """Moves standby to a cue without firing it."""
        return self.cue_list.select(index)

    def jump_to_cue(self, index: int) -> Cue | None:
        """Recalls the state at a cue, which becomes live."""
        return self._activate(self.cue_list.jump(index), fire=False)

    def go_to_first_cue(self) -> Cue | None:
        return self.jump_to_cue(0)

    def go_to_previous_cue(self) -> Cue | None:
        live = self.cue_list.live_index
        return self.jump_to_cue(max(0, live - 1) if live is not None else 0)

    def recall_live_cue(self) -> Cue | None:
        """Re-applies the full state at the live cue (at startup, once outputs are running)."""
        return self._activate(self.cue_list.live_cue, fire=False, skip_unchanged_programs=False)

    # -------------------------------------------------------------------------
    # Live state and capture
    # -------------------------------------------------------------------------

    def live_state(self) -> dict[StateKey, CueAction]:
        """What is playing now, as state actions: patch, tempo, last program per device channel."""
        state: dict[StateKey, CueAction] = {}
        library = self.patcher.device_library
        for (instrument_name, channel), (port_name, program) in self.manage_midi_clock.programs.items():
            instrument = library.get_instrument(instrument_name)
            if instrument is None:
                continue
            action = SendMidiProgramChange.for_instrument(instrument, channel, program, port_name)
            state[action.state_key()] = action
        state[TEMPO_KEY] = SetTempo(self.manage_midi_clock.bpm)
        state[PATCH_KEY] = ApplyAudioPatch(tuple(self.patcher.connections))
        return state

    def capture_keys(self, cue: Cue | None = None) -> list[StateKey]:
        """Keys that can be captured: the live state's and the cue's, in apply order."""
        keys = list(self.live_state())
        if cue is not None:
            keys += [k for k in cue.state_keys() if k not in keys]
        return sorted(keys, key=apply_order)

    def is_live_cue_modified(self) -> bool:
        """True when what plays differs from the effective state at the live cue."""
        if self.cue_list.live_index is None:
            return False
        live = self.live_state()
        for key, action in self.cue_list.resolve(self.cue_list.live_index).items():
            current = live.get(key)
            if current is None:
                return True
            if isinstance(action, ApplyAudioPatch):
                if not action.same_state(current):
                    return True
            elif action != current:
                return True
        return False

    def save_live_cue(self, keys: Iterable[StateKey] | None = None) -> Cue | None:
        """Captures the live state into the live cue: by default, the keys it already sets."""
        cue = self.cue_list.live_cue
        if cue is None:
            return None
        cue.capture(self.live_state(), cue.state_keys() if keys is None else keys)
        return cue

    def create_cue(self, keys: Iterable[StateKey] | None = None, name: str | None = None) -> Cue:
        """
        New cue capturing the live state (all of it by default), inserted after the live cue.
        It becomes live, as it holds what plays.
        """
        live_state = self.live_state()
        cue = Cue(name=name if name is not None else self.cue_list.next_cue_name())
        cue.capture(live_state, list(live_state) if keys is None else keys)
        live = self.cue_list.live_index
        index = live + 1 if live is not None else len(self.cue_list)
        self.cue_list.add_cue(cue, index)
        self.cue_list.jump(index)
        return cue

    # -------------------------------------------------------------------------
    # Editing
    # -------------------------------------------------------------------------

    def empty_patch(self) -> None:
        """Clears all audio connections in the active patch and router."""
        self.manage_connections.clear_all_connections()

    def delete_cue(self, index: int | None = None) -> Cue | None:
        """
        Deletes a cue (standby by default). Deleting the live cue recalls the cue that takes its place,
        or empties the patch when no cue remains.
        """
        target = self.cue_list.standby_index if index is None else index
        if target is None:
            target = self.cue_list.live_index
        if target is None:
            return None
        was_live = target == self.cue_list.live_index
        removed = self.cue_list.remove_cue(target)
        if removed is not None and was_live:
            if self.cue_list.live_cue is not None:
                self._activate(self.cue_list.live_cue, fire=False)
            else:
                self.manage_connections.clear_all_connections()
        return removed

    def add_action(self, cue: Cue, action: CueAction) -> None:
        cue.add_action(action)

    def remove_action(self, cue: Cue, index: int) -> CueAction | None:
        return cue.remove_action(index)

    def move_action(self, cue: Cue, source: int, destination: int) -> bool:
        return cue.move_action(source, destination)

    def replace_action(self, cue: Cue, index: int, action: CueAction) -> bool:
        return cue.replace_action(index, action)

    def rename_cue(self, cue: Cue, name: str) -> None:
        cue.name = name.strip() or cue.name

    def set_cue_color(self, cue: Cue, color: CueColor | None) -> None:
        """None for no colour"""
        cue.color = color
