from collections.abc import Iterable

from frangilive.audio.application.manage_audio_engine import ManageAudioEngineUseCase
from frangilive.audio.interfaces.audio_engine import AudioEngineGateway
from frangilive.audio.interfaces.audio_router import AudioRouterGateway
from frangilive.cues.application.manage_cues import ManageCuesUseCase
from frangilive.cues.domain.cue import Cue, CueColor
from frangilive.cues.domain.cue_action import CueAction, StateKey
from frangilive.cues.domain.cue_list import CueListView
from frangilive.devices.domain.audio_port import AudioPort
from frangilive.devices.domain.device_library import DeviceLibrary
from frangilive.devices.interfaces.device_repository import DeviceRepository
from frangilive.events import Event
from frangilive.live.domain.live_state import LiveState, LiveStateView
from frangilive.midi.application.manage_midi_clock import ManageMidiClockUseCase
from frangilive.midi.domain.midi_clock import MidiClock
from frangilive.midi.interfaces.midi_clock_gateway import MidiClockGateway
from frangilive.patcher.application.manage_connections import ManageConnectionsUseCase
from frangilive.patcher.domain.audio_connection import AudioConnection
from frangilive.project.domain.project import Project
from frangilive.project.interfaces.project_repository import ProjectRepository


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
            project_repo: ProjectRepository,
            midi_clock: MidiClockGateway,
    ):
        self._device_library = device_repo.load_library()
        audio_router.configure_ports(self._device_library)
        self._live = LiveState()  # What plays now: shared by the use cases, which keep it in step with the outputs
        self._clock_gateway = midi_clock
        self._project_repo = project_repo
        loaded = project_repo.load(self._device_library)
        self._project = loaded if loaded is not None else Project()

        self._connections = ManageConnectionsUseCase(audio_router, self._live, self._device_library)
        self._engine = ManageAudioEngineUseCase(audio_engine)
        self._midi = ManageMidiClockUseCase(self._clock_gateway, self._project.midi_clock, self._live,
                                            self._device_library)
        self._cues = ManageCuesUseCase(self._project.cue_list, self._connections, self._midi, self._live)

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
    def live(self) -> LiveStateView:
        """What plays now: patch, live tempo, transport, last program per device channel. A read-only view."""
        return LiveStateView(self._live)

    @property
    def cues(self) -> CueListView:
        return CueListView(self._project.cue_list)

    def live_actions(self) -> dict[StateKey, CueAction]:
        """The live state as the state actions a cue would hold (what capture records)."""
        return self._cues.live_actions()

    @property
    def midi_clock(self) -> MidiClock:
        """The MIDI clock setup: project tempo and clock targets (live.bpm is the live tempo). Change it through
        the methods below."""
        return self._midi.midi_clock

    # Lifecycle (called by bootstrap.start_app, in this order)

    def start_audio_engine(self, **settings) -> None:
        self._engine.start_engine(**settings)

    def empty_patch(self) -> None:
        """Removes every connection, and tells the router to drop every route (also at startup)."""
        self._connections.clear()
        self.patch_changed.emit()

    def start_clock_output(self) -> None:
        self._clock_gateway.start()

    def recall_live_cue(self) -> Cue | None:
        """Re-applies the full state at the live cue. Needs running outputs: program changes sent before are dropped."""
        return self._activated(self._cues.recall_live_cue())

    # Persistence

    def save_project(self) -> None:
        """Saves the cue list, the MIDI clock setup and the default ports."""
        self._project_repo.save(self._project)

    def load_project(self) -> bool:
        """Replaces the project with the saved one, sends its MIDI setup and recalls its live cue."""
        loaded = self._project_repo.load(self._device_library)
        if loaded is None:
            return False
        self._project = loaded
        self._cues.cue_list = loaded.cue_list
        self._midi.replace(loaded.midi_clock)
        self._cues.recall_live_cue()
        self._notify(self.live_changed, self.cues_changed, self.patch_changed, self.clock_changed)
        return True

    # Default ports: where a drag on the patcher starts or lands. Saved with the project; nothing is drawn
    # from them, so changing them emits no event

    def default_input(self, device_name: str) -> AudioPort | None:
        device = self._device_library.get_device(device_name)
        return self._project.port_defaults.default_input(device) if device is not None else None

    def default_output(self, device_name: str) -> AudioPort | None:
        device = self._device_library.get_device(device_name)
        return self._project.port_defaults.default_output(device) if device is not None else None

    def set_default_input(self, device_name: str, port_name: str) -> bool:
        return self._set_default_port(device_name, port_name, is_output=False)

    def set_default_output(self, device_name: str, port_name: str) -> bool:
        return self._set_default_port(device_name, port_name, is_output=True)

    def _set_default_port(self, device_name: str, port_name: str, is_output: bool) -> bool:
        device = self._device_library.get_device(device_name)
        if device is None:
            return False
        defaults = self._project.port_defaults
        try:
            (defaults.set_output if is_output else defaults.set_input)(device, port_name)
        except ValueError:
            return False
        self.save_project()
        return True

    # Audio patch

    def connect(self, source_name: str, source_port_name: str, target_name: str, target_port_name: str) -> bool:
        return self._patch_changed(self._connections.connect(source_name, source_port_name, target_name, target_port_name))

    # The commands below take a connection of the patch: it is found by its ports, whatever its level

    def disconnect(self, connection: AudioConnection) -> bool:
        return self._patch_changed(self._connections.disconnect(connection))

    def set_connection_ports(self, connection: AudioConnection, source_port_name: str, target_port_name: str) -> bool:
        """Moves a connection to other ports of the same devices."""
        return self._patch_changed(self._connections.set_ports(connection, source_port_name, target_port_name))

    def move_connection(self, connection: AudioConnection, source_name: str, source_port_name: str,
                        target_name: str, target_port_name: str) -> bool:
        """Moves a connection to other ports, possibly of other devices, keeping its level."""
        return self._patch_changed(self._connections.move(connection, source_name, source_port_name,
                                                          target_name, target_port_name))

    def set_connection_level(self, connection: AudioConnection, level_db: float) -> bool:
        return self._patch_changed(self._connections.set_level(connection, level_db))

    # MIDI clock

    def connect_midi_clock(self, device_name: str, port_name: str | None = None) -> bool:
        return self._save_midi_change(self._midi.connect(device_name, port_name))

    def disconnect_midi_clock(self, device_name: str) -> bool:
        return self._save_midi_change(self._midi.disconnect(device_name))

    def move_midi_clock(self, device_name: str, new_device_name: str, port_name: str | None = None) -> bool:
        """Moves a clock target to another device, keeping its clock, transport and channel settings."""
        return self._save_midi_change(self._midi.move(device_name, new_device_name, port_name))

    def set_midi_clock_flags(self, device_name: str, clock: bool | None = None,
                             transport: bool | None = None) -> bool:
        return self._save_midi_change(self._midi.set_flags(device_name, clock, transport))

    def set_midi_channel(self, device_name: str, channel: int) -> bool:
        return self._save_midi_change(self._midi.set_channel(device_name, channel))

    def send_midi_program_change(self, device_name: str, program: int) -> bool:
        return self._save_midi_change(self._midi.send_program_change(device_name, program))

    def send_program_change_to(self, device_name: str, channel: int, program: int) -> bool:
        """Program change to any channel of a device's first MIDI input, clock target or not. Not persisted."""
        sent = self._midi.send_program_change_to(device_name, channel, program)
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
        The MIDI clock setup is part of the project, not of a cue: save it right away.
        A tempo recalled by a cue goes through ManageCuesUseCase instead and is not saved as the project tempo.
        """
        if changed:
            self.save_project()
            self.clock_changed.emit()
        return changed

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
        live_before = self._project.cue_list.live_cue
        removed = self._cues.delete_cue(index)
        if removed is not None:
            self.cues_changed.emit()
            if self._project.cue_list.live_cue is not live_before:  # The cue taking its place was recalled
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
