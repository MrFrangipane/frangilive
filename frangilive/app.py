from collections.abc import Iterable

from frangilive.audio.application.manage_audio_engine import ManageAudioEngineUseCase
from frangilive.audio.interfaces.audio_engine import AudioEngineGateway
from frangilive.audio.interfaces.audio_router import AudioRouterGateway
from frangilive.cues.application.manage_cues import ManageCuesUseCase
from frangilive.cues.domain.cue import Cue, CueColor
from frangilive.cues.domain.cue_action import CueAction, StateKey
from frangilive.cues.domain.cue_list import CueList
from frangilive.cues.interfaces.cue_repository import CueRepository
from frangilive.devices.interfaces.device_repository import DeviceRepository
from frangilive.midi.application.manage_midi_clock import ManageMidiClockUseCase
from frangilive.midi.interfaces.midi_clock_gateway import MidiClockGateway
from frangilive.patcher.application.manage_connections import ManageConnectionsUseCase
from frangilive.patcher.domain.patcher import Patcher


class FrangiliveApp:
    """
    Facade over the use cases. Every collaborator is injected (see frangilive/bootstrap.py): the app picks no
    infrastructure, and building it sends nothing to the outputs until start_app() runs the startup sequence.
    """

    def __init__(
            self,
            device_repo: DeviceRepository,
            audio_router: AudioRouterGateway,
            audio_engine: AudioEngineGateway,
            cue_repo: CueRepository,
            midi_clock: MidiClockGateway,
    ):
        self.device_repo = device_repo
        self.device_library = self.device_repo.load_library()
        audio_router.configure_ports(self.device_library)
        self.patcher = Patcher(device_library=self.device_library)
        self.midi_clock_gateway = midi_clock
        self.cue_repo = cue_repo

        loaded_cues = self.cue_repo.load_cues(self.device_library)
        self.cue_list = loaded_cues if loaded_cues is not None else CueList()

        self.manage_connections = ManageConnectionsUseCase(audio_router, self.patcher)
        self.manage_engine = ManageAudioEngineUseCase(audio_engine)
        self.manage_midi_clock = ManageMidiClockUseCase(
            self.midi_clock_gateway, self.cue_list.midi_clock, self.device_library)
        self.manage_cues = ManageCuesUseCase(
            self.cue_list, self.manage_connections, self.patcher, self.manage_midi_clock)

    # Lifecycle (called by bootstrap.start_app, in this order)

    def start_audio_engine(self, **settings) -> None:
        self.manage_engine.start_engine(**settings)

    def clear_connections(self) -> None:
        self.manage_connections.clear_all_connections()

    def start_clock_output(self) -> None:
        self.midi_clock_gateway.start()

    def recall_live_cue(self) -> Cue | None:
        """Re-applies the full state at the live cue. Needs running outputs: program changes sent before are dropped."""
        return self.manage_cues.recall_live_cue()

    # Persistence

    def save_cues(self) -> None:
        """Persists the current cue list using the configured cue repository."""
        self.cue_list.midi_clock = self.manage_midi_clock.midi_clock
        self.cue_repo.save_cues(self.cue_list)

    def load_cues(self) -> CueList | None:
        """Loads cues from the repository and recalls the live cue if any."""
        loaded = self.cue_repo.load_cues(self.device_library)
        if loaded is not None:
            self.cue_list = loaded
            self.manage_cues.cue_list = loaded
            self.manage_midi_clock.replace(self.cue_list.midi_clock)
            self.manage_cues.recall_live_cue()
            return loaded
        return None

    def connect(self, source_name: str, source_port_name: str, target_name: str, target_port_name: str) -> bool:
        return self.manage_connections.connect(source_name, source_port_name, target_name, target_port_name)

    def disconnect(self, source_name: str, source_port_name: str, target_name: str, target_port_name: str) -> bool:
        return self.manage_connections.disconnect(source_name, source_port_name, target_name, target_port_name)

    def set_connection_level(self, source_name: str, source_port_name: str, target_name: str,
                             target_port_name: str, level_db: float) -> bool:
        return self.manage_connections.set_level(source_name, source_port_name, target_name, target_port_name, level_db)

    @property
    def midi_clock(self):
        return self.manage_midi_clock.midi_clock

    def connect_midi_clock(self, instrument_name: str, port_name: str | None = None) -> bool:
        return self._save_midi_change(self.manage_midi_clock.connect(instrument_name, port_name))

    def disconnect_midi_clock(self, instrument_name: str) -> bool:
        return self._save_midi_change(self.manage_midi_clock.disconnect(instrument_name))

    def set_midi_clock_flags(self, instrument_name: str, clock: bool | None = None,
                             transport: bool | None = None) -> bool:
        return self._save_midi_change(self.manage_midi_clock.set_flags(instrument_name, clock, transport))

    def set_midi_channel(self, instrument_name: str, channel: int) -> bool:
        return self._save_midi_change(self.manage_midi_clock.set_channel(instrument_name, channel))

    def send_midi_program_change(self, instrument_name: str, program: int) -> bool:
        return self._save_midi_change(self.manage_midi_clock.send_program_change(instrument_name, program))

    def set_midi_bpm(self, bpm: float) -> float:
        bpm = self.manage_midi_clock.set_bpm(bpm)
        self._save_midi_change(True)
        return bpm

    def start_midi_transport(self) -> None:
        self.manage_midi_clock.start()

    def stop_midi_transport(self) -> None:
        self.manage_midi_clock.stop()

    def _save_midi_change(self, changed: bool) -> bool:
        """
        The MIDI clock setup is not part of a cue: persist it right away.
        A tempo recalled by a cue goes through ManageCuesUseCase instead and is not saved as the project tempo.
        """
        if changed:
            self.save_cues()
        return changed

    def empty_patch(self) -> None:
        self.manage_cues.empty_patch()

    # Cue playback

    def go(self) -> Cue | None:
        """GO: fires the standby cue."""
        return self.manage_cues.go()

    def select_cue(self, index: int) -> Cue | None:
        return self.manage_cues.select_cue(index)

    def jump_to_cue(self, index: int) -> Cue | None:
        return self.manage_cues.jump_to_cue(index)

    def go_to_first_cue(self) -> Cue | None:
        return self.manage_cues.go_to_first_cue()

    def go_to_previous_cue(self) -> Cue | None:
        return self.manage_cues.go_to_previous_cue()

    def is_live_cue_modified(self) -> bool:
        return self.manage_cues.is_live_cue_modified()

    # Cue editing

    def capture_keys(self, cue: Cue | None = None) -> list[StateKey]:
        return self.manage_cues.capture_keys(cue)

    def create_cue(self, keys: Iterable[StateKey] | None = None, name: str | None = None) -> Cue:
        return self.manage_cues.create_cue(keys, name)

    def save_live_cue(self, keys: Iterable[StateKey] | None = None) -> Cue | None:
        return self.manage_cues.save_live_cue(keys)

    def delete_cue(self, index: int | None = None) -> Cue | None:
        return self.manage_cues.delete_cue(index)

    def add_cue_action(self, cue: Cue, action: CueAction) -> None:
        self.manage_cues.add_action(cue, action)

    def remove_cue_action(self, cue: Cue, index: int) -> CueAction | None:
        return self.manage_cues.remove_action(cue, index)

    def move_cue_action(self, cue: Cue, source: int, destination: int) -> bool:
        return self.manage_cues.move_action(cue, source, destination)

    def replace_cue_action(self, cue: Cue, index: int, action: CueAction) -> bool:
        return self.manage_cues.replace_action(cue, index, action)

    def rename_cue(self, cue: Cue, name: str) -> None:
        self.manage_cues.rename_cue(cue, name)

    def set_cue_color(self, cue: Cue, color: CueColor | None) -> None:
        self.manage_cues.set_cue_color(cue, color)
