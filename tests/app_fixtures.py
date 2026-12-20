"""
Builds FrangiliveApp for tests: mocks for the outputs, the fixture rig, and an in-memory cue repository, so no
test reads or writes the cues.json of the working directory.
"""
from frangilive.app import FrangiliveApp
from frangilive.audio.infrastructure.mock_audio_system import MockAudioSystem
from frangilive.cues.domain.cue import Cue
from frangilive.cues.domain.cue_list import CueList
from frangilive.cues.interfaces.cue_repository import CueRepository
from frangilive.devices.domain.device_library import DeviceLibrary
from frangilive.devices.interfaces.device_repository import DeviceRepository
from frangilive.midi.infrastructure.mock_midi_clock import MockMidiClock
from frangilive.midi.interfaces.midi_clock_gateway import MidiClockGateway
from tests.device_fixtures import FixtureDeviceRepository


class InMemoryCueRepository(CueRepository):
    """Keeps the last saved cue list as a snapshot, the way a file would: loading gives a fresh CueList."""

    def __init__(self, cue_list: CueList | None = None):
        self._snapshot = cue_list.to_snapshot() if cue_list is not None else None
        self.save_count = 0

    def load_cues(self, library: DeviceLibrary) -> CueList | None:
        return self._snapshot.to_cue_list(library) if self._snapshot is not None else None

    def save_cues(self, cue_list: CueList) -> None:
        self._snapshot = cue_list.to_snapshot()
        self.save_count += 1


def make_app(
        device_repo: DeviceRepository | None = None,
        audio: MockAudioSystem | None = None,
        cue_repo: CueRepository | None = None,
        midi_clock: MidiClockGateway | None = None,
) -> FrangiliveApp:
    audio = audio if audio is not None else MockAudioSystem()
    return FrangiliveApp(
        device_repo=device_repo if device_repo is not None else FixtureDeviceRepository(),
        audio_router=audio,
        audio_engine=audio,
        cue_repo=cue_repo if cue_repo is not None else InMemoryCueRepository(),
        midi_clock=midi_clock if midi_clock is not None else MockMidiClock(),
    )


def add_cue(app: FrangiliveApp, cue: Cue, index: int | None = None) -> Cue:
    """
    Seeds a ready-made cue (appended by default), as if it had been loaded. The UI has no such command: it
    creates cues from the live state. The one place tests reach behind the facade.
    """
    return app._cue_list.add_cue(cue, index)
