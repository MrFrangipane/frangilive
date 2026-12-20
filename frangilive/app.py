from collections.abc import Iterable

from frangilive.audio.application.manage_audio_engine import ManageAudioEngineUseCase
from frangilive.audio.interfaces.audio_engine import AudioEngineGateway
from frangilive.audio.interfaces.audio_router import AudioRouterGateway
from frangilive.cues.application.manage_cues import ManageCuesUseCase
from frangilive.cues.domain.cue import Cue, CueColor
from frangilive.cues.domain.cue_action import CueAction, StateKey
from frangilive.cues.domain.cue_list import CueList, CueListView
from frangilive.cues.interfaces.cue_repository import CueRepository
from frangilive.devices.domain.device_library import DeviceLibrary
from frangilive.devices.interfaces.device_repository import DeviceRepository
from frangilive.events import Event
from frangilive.midi.application.manage_midi_clock import ManageMidiClockUseCase
from frangilive.midi.domain.midi_clock import MidiClock
from frangilive.midi.interfaces.midi_clock_gateway import MidiClockGateway
from frangilive.patcher.application.manage_connections import ManageConnectionsUseCase
from frangilive.patcher.domain.audio_connection import AudioConnection
from frangilive.patcher.domain.patcher import Patcher


class FrangiliveApp:
    """
    The only API the UI uses: commands, and read-only views of the state. The use cases and the mutable
    domain objects behind them are private.

    Every collaborator is injected (see frangilive/bootstrap.py): the app picks no infrastructure, and building
    it sends nothing to the outputs until start_app() runs the startup sequence.

    Change events (frangilive.events.Event, no payload) are emitted once a command has succeeded:
    - patch_changed: the audio patch (connections, ports, levels).
    - clock_changed: the MIDI state: live and project tempo, transport, clock targets, programs sent.
    - cues_changed: the cue list's content (cues, actions, names, colours) or the standby position.
    - live_changed: the live position. A recall also emits the other three: it may change any of them.
    """

    def __init__(
            self,
            device_repo: DeviceRepository,
            audio_router: AudioRouterGateway,
            audio_engine: AudioEngineGateway,
            cue_repo: CueRepository,
            midi_clock: MidiClockGateway,
    ):
        self._device_library = device_repo.load_library()
        audio_router.configure_ports(self._device_library)
        self._patcher = Patcher(device_library=self._device_library)
        self._clock_gateway = midi_clock
        self._cue_repo = cue_repo

        loaded_cues = self._cue_repo.load_cues(self._device_library)
        self._cue_list = loaded_cues if loaded_cues is not None else CueList()

        self._connections = ManageConnectionsUseCase(audio_router, self._patcher)
        self._engine = ManageAudioEngineUseCase(audio_engine)
        self._midi = ManageMidiClockUseCase(self._clock_gateway, self._cue_list.midi_clock, self._device_library)
        self._cues = ManageCuesUseCase(self._cue_list, self._connections, self._patcher, self._midi)

        self.patch_changed = Event("patch_changed")
        self.clock_changed = Event("clock_changed")
        self.cues_changed = Event("cues_changed")
        self.live_changed = Event("live_changed")

    def _notify(self, *events: Event) -> None:
        for event in events:
            event.emit()

    def _activated(self, cue: Cue | None) -> Cue | None:
        """After a fire or a recall: the live position and anything it applied may have changed."""
        if cue is not None:
            self._notify(self.live_changed, self.cues_changed, self.patch_changed, self.clock_changed)
        return cue

    def _patch_changed(self, changed: bool) -> bool:
        if changed:
            self.patch_changed.emit()
        return changed

    def _cues_changed(self, result):
        if result is not None and result is not False:
            self.cues_changed.emit()
        return result

    # Read-only state

    @property
    def device_library(self) -> DeviceLibrary:
        """The rig. Read-only at runtime."""
        return self._device_library

    @property
    def connections(self) -> tuple[AudioConnection, ...]:
        """The live audio patch."""
        return tuple(self._patcher.connections)

    def connections_between(self, source_name: str, target_name: str) -> list[AudioConnection]:
        return self._patcher.get_connections_between(source_name, target_name)

    def would_create_cycle_between(self, source_name: str, target_name: str) -> bool:
        return self._patcher.would_create_cycle_between(source_name, target_name)

    @property
    def cues(self) -> CueListView:
        return CueListView(self._cue_list)

    def live_state(self) -> dict[StateKey, CueAction]:
        """What is playing now, as state actions: patch, live tempo, last program per device channel."""
        return self._cues.live_state()

    @property
    def midi_clock(self) -> MidiClock:
        """The MIDI clock setup: project tempo and clock targets. Change it through the methods below."""
        return self._midi.midi_clock

    @property
    def live_bpm(self) -> float:
        """The tempo playing now, which cues can change (midi_clock.bpm is the project tempo)."""
        return self._midi.bpm

    @property
    def is_playing(self) -> bool:
        """MIDI transport state."""
        return self._midi.playing

    def last_program(self, instrument_name: str, channel: int) -> int | None:
        """Last program sent to a device channel, whatever sent it."""
        return self._midi.last_program(instrument_name, channel)

    # Lifecycle (called by bootstrap.start_app, in this order)

    def start_audio_engine(self, **settings) -> None:
        self._engine.start_engine(**settings)

    def clear_connections(self) -> None:
        self._connections.clear_all_connections()
        self.patch_changed.emit()

    def start_clock_output(self) -> None:
        self._clock_gateway.start()

    def recall_live_cue(self) -> Cue | None:
        """Re-applies the full state at the live cue. Needs running outputs: program changes sent before are dropped."""
        return self._activated(self._cues.recall_live_cue())

    # Persistence

    def save_cues(self) -> None:
        """Persists the current cue list using the configured cue repository."""
        self._cue_list.midi_clock = self._midi.midi_clock
        self._cue_repo.save_cues(self._cue_list)

    def load_cues(self) -> CueListView | None:
        """Loads cues from the repository and recalls the live cue if any."""
        loaded = self._cue_repo.load_cues(self._device_library)
        if loaded is not None:
            self._cue_list = loaded
            self._cues.cue_list = loaded
            self._midi.replace(self._cue_list.midi_clock)
            self._cues.recall_live_cue()
            self._notify(self.live_changed, self.cues_changed, self.patch_changed, self.clock_changed)
            return self.cues
        return None

    # Audio patch

    def connect(self, source_name: str, source_port_name: str, target_name: str, target_port_name: str) -> bool:
        return self._patch_changed(self._connections.connect(source_name, source_port_name, target_name, target_port_name))

    def disconnect(self, source_name: str, source_port_name: str, target_name: str, target_port_name: str) -> bool:
        return self._patch_changed(
            self._connections.disconnect(source_name, source_port_name, target_name, target_port_name))

    def set_connection_ports(self, connection: AudioConnection, source_port_name: str, target_port_name: str) -> bool:
        """Moves a connection to other ports of the same devices."""
        return self._patch_changed(self._connections.set_ports(connection, source_port_name, target_port_name))

    def set_connection_level(self, source_name: str, source_port_name: str, target_name: str,
                             target_port_name: str, level_db: float) -> bool:
        return self._patch_changed(
            self._connections.set_level(source_name, source_port_name, target_name, target_port_name, level_db))

    # MIDI clock

    def connect_midi_clock(self, instrument_name: str, port_name: str | None = None) -> bool:
        return self._save_midi_change(self._midi.connect(instrument_name, port_name))

    def disconnect_midi_clock(self, instrument_name: str) -> bool:
        return self._save_midi_change(self._midi.disconnect(instrument_name))

    def set_midi_clock_flags(self, instrument_name: str, clock: bool | None = None,
                             transport: bool | None = None) -> bool:
        return self._save_midi_change(self._midi.set_flags(instrument_name, clock, transport))

    def set_midi_channel(self, instrument_name: str, channel: int) -> bool:
        return self._save_midi_change(self._midi.set_channel(instrument_name, channel))

    def send_midi_program_change(self, instrument_name: str, program: int) -> bool:
        return self._save_midi_change(self._midi.send_program_change(instrument_name, program))

    def send_program_change_to(self, instrument_name: str, channel: int, program: int) -> bool:
        """Program change to any channel of a device's first MIDI input, clock target or not. Not persisted."""
        sent = self._midi.send_program_change_to(instrument_name, channel, program)
        if sent:
            self.clock_changed.emit()
        return sent

    def set_midi_bpm(self, bpm: float) -> float:
        bpm = self._midi.set_bpm(bpm)
        self._save_midi_change(True)
        return bpm

    def start_midi_transport(self) -> None:
        self._midi.start()
        self.clock_changed.emit()

    def stop_midi_transport(self) -> None:
        self._midi.stop()
        self.clock_changed.emit()

    def _save_midi_change(self, changed: bool) -> bool:
        """
        The MIDI clock setup is not part of a cue: persist it right away.
        A tempo recalled by a cue goes through ManageCuesUseCase instead and is not saved as the project tempo.
        """
        if changed:
            self.save_cues()
            self.clock_changed.emit()
        return changed

    def empty_patch(self) -> None:
        self._cues.empty_patch()
        self.patch_changed.emit()

    # Cue playback

    def go(self) -> Cue | None:
        """GO: fires the standby cue."""
        return self._activated(self._cues.go())

    def select_cue(self, index: int) -> Cue | None:
        return self._cues_changed(self._cues.select_cue(index))

    def jump_to_cue(self, index: int) -> Cue | None:
        return self._activated(self._cues.jump_to_cue(index))

    def go_to_first_cue(self) -> Cue | None:
        return self._activated(self._cues.go_to_first_cue())

    def go_to_previous_cue(self) -> Cue | None:
        return self._activated(self._cues.go_to_previous_cue())

    def is_live_cue_modified(self) -> bool:
        return self._cues.is_live_cue_modified()

    # Cue editing

    def capture_keys(self, cue: Cue | None = None) -> list[StateKey]:
        return self._cues.capture_keys(cue)

    def create_cue(self, keys: Iterable[StateKey] | None = None, name: str | None = None) -> Cue:
        cue = self._cues.create_cue(keys, name)
        self._notify(self.cues_changed, self.live_changed)  # The new cue is live: nothing is applied
        return cue

    def save_live_cue(self, keys: Iterable[StateKey] | None = None) -> Cue | None:
        return self._cues_changed(self._cues.save_live_cue(keys))

    def delete_cue(self, index: int | None = None) -> Cue | None:
        live_before = self._cue_list.live_cue
        removed = self._cues.delete_cue(index)
        if removed is not None:
            self.cues_changed.emit()
            if self._cue_list.live_cue is not live_before:  # The cue taking its place was recalled
                self._notify(self.live_changed, self.patch_changed, self.clock_changed)
        return removed

    def add_cue_action(self, cue: Cue, action: CueAction) -> None:
        self._cues.add_action(cue, action)
        self.cues_changed.emit()

    def remove_cue_action(self, cue: Cue, index: int) -> CueAction | None:
        return self._cues_changed(self._cues.remove_action(cue, index))

    def move_cue_action(self, cue: Cue, source: int, destination: int) -> bool:
        return self._cues_changed(self._cues.move_action(cue, source, destination))

    def replace_cue_action(self, cue: Cue, index: int, action: CueAction) -> bool:
        return self._cues_changed(self._cues.replace_action(cue, index, action))

    def rename_cue(self, cue: Cue, name: str) -> None:
        self._cues.rename_cue(cue, name)
        self.cues_changed.emit()

    def set_cue_color(self, cue: Cue, color: CueColor | None) -> None:
        self._cues.set_cue_color(cue, color)
        self.cues_changed.emit()
