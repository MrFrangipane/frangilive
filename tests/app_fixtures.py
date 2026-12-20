"""
Builds FrangiliveApp for tests: mocks for the outputs, the fixture rig, and an in-memory project repository, so
no test reads or writes the project.json of the working directory.
"""
from frangilive.app import FrangiliveApp
from frangilive.audio.infrastructure.mock_audio_system import MockAudioSystem
from frangilive.cues.domain.cue import Cue
from frangilive.cues.domain.cue_list import CueList
from frangilive.devices.domain.device_library import DeviceLibrary
from frangilive.devices.interfaces.device_repository import DeviceRepository
from frangilive.midi.infrastructure.mock_midi_clock import MockMidiClock
from frangilive.midi.interfaces.midi_clock_gateway import MidiClockGateway
from frangilive.project.domain.project import Project
from frangilive.project.interfaces.project_repository import ProjectRepository
from tests.device_fixtures import FixtureDeviceRepository


class InMemoryProjectRepository(ProjectRepository):
    """Keeps the last saved project as a snapshot, the way a file would: loading gives a fresh Project."""

    def __init__(self, project: Project | None = None):
        self._snapshot = project.to_snapshot() if project is not None else None
        self.save_count = 0

    @classmethod
    def with_cues(cls, cue_list: CueList) -> "InMemoryProjectRepository":
        return cls(Project(cue_list=cue_list))

    def load(self, library: DeviceLibrary) -> Project | None:
        return Project.from_snapshot(self._snapshot, library) if self._snapshot is not None else None

    def save(self, project: Project) -> None:
        self._snapshot = project.to_snapshot()
        self.save_count += 1


def make_app(
        device_repo: DeviceRepository | None = None,
        audio: MockAudioSystem | None = None,
        project_repo: ProjectRepository | None = None,
        midi_clock: MidiClockGateway | None = None,
) -> FrangiliveApp:
    audio = audio if audio is not None else MockAudioSystem()
    return FrangiliveApp(
        device_repo=device_repo if device_repo is not None else FixtureDeviceRepository(),
        audio_router=audio,
        audio_engine=audio,
        project_repo=project_repo if project_repo is not None else InMemoryProjectRepository(),
        midi_clock=midi_clock if midi_clock is not None else MockMidiClock(),
    )


def add_cue(app: FrangiliveApp, cue: Cue, index: int | None = None) -> Cue:
    """
    Seeds a ready-made cue (appended by default), as if it had been loaded. The UI has no such command: it
    creates cues from the live state. The one place tests reach behind the facade.
    """
    return app._project.cue_list.add_cue(cue, index)
