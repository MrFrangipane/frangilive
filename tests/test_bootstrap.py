import json
import tempfile
import unittest
from pathlib import Path

from frangilive.audio.infrastructure.mock_audio_system import MockAudioSystem
from frangilive.bootstrap import AppConfig, build_app, default_config, select_adapters, start_app
from frangilive.cues.domain.cue import Cue
from frangilive.cues.domain.cue_action import ApplyAudioPatch, SendMidiProgramChange, SetTempo
from frangilive.cues.domain.cue_list import CueList
from frangilive.midi.infrastructure.mock_midi_clock import MockMidiClock
from frangilive.patcher.domain.audio_connection import AudioConnection
from tests.app_fixtures import InMemoryProjectRepository, make_app
from tests.device_fixtures import make_test_library


class _LoggedAudio(MockAudioSystem):
    def __init__(self, log: list):
        super().__init__()
        self.log = log
        self.start_settings = None

    def start(self, **kwargs) -> None:
        super().start(**kwargs)
        self.start_settings = kwargs
        self.log.append("engine start")

    def remove_all_connections(self) -> None:
        super().remove_all_connections()
        self.log.append("clear")

    def set_connections(self, routes) -> None:
        super().set_connections(routes)
        self.log.append("patch")


class _LoggedClock(MockMidiClock):
    def __init__(self, log: list):
        super().__init__()
        self.log = log

    def start(self) -> None:
        self.log.append("clock start")

    def set_bpm(self, bpm: float) -> None:
        super().set_bpm(bpm)
        self.log.append(f"bpm {bpm:g}")

    def program_change(self, pattern: str, channel: int, program: int) -> None:
        super().program_change(pattern, channel, program)
        self.log.append("program")


def _live_cue_list() -> CueList:
    library = make_test_library()
    digitakt = library.get_device("Digitakt")
    main_lr = library.get_device("Main LR")
    connection = AudioConnection(digitakt, digitakt.get_default_output(), main_lr, main_lr.get_default_input())
    return CueList(cues=[Cue("Song", actions=[
        SendMidiProgramChange(digitakt, digitakt.midi_inputs[0], 1, 5),
        SetTempo(150),
        ApplyAudioPatch((connection,)),
    ])], live_index=0)


class TestStartup(unittest.TestCase):
    def setUp(self):
        self.log: list[str] = []
        self.audio = _LoggedAudio(self.log)
        self.clock = _LoggedClock(self.log)
        self.config = AppConfig(audio_router=self.audio, audio_engine=self.audio, midi_clock=self.clock,
                                interface_name="Babyface", buffer_size=256, connection_type="PCI", driver="dummy")
        self.app = make_app(audio=self.audio, midi_clock=self.clock, project_repo=InMemoryProjectRepository.with_cues(_live_cue_list()))

    def test_building_the_app_starts_nothing_and_recalls_nothing(self):
        self.assertNotIn("engine start", self.log)
        self.assertNotIn("clock start", self.log)
        self.assertNotIn("program", self.log)
        self.assertNotIn("patch", self.log)
        self.assertEqual(list(self.app.live.patch.connections), [])

    def test_live_cue_is_recalled_once_after_outputs_run(self):
        self.log.clear()
        start_app(self.app, self.config)
        self.assertEqual(self.log[:3], ["engine start", "clear", "clock start"])
        recall = self.log[3:]
        self.assertEqual(recall.count("program"), 1)
        self.assertEqual(recall.count("patch"), 1)
        self.assertEqual(self.clock.program_changes, [("Elektron Digitakt MIDI", 1, 5)])
        self.assertEqual(self.app.live.bpm, 150.0)
        self.assertEqual(len(self.app.live.patch.connections), 1)

    def test_engine_gets_the_configured_settings(self):
        start_app(self.app, self.config)
        self.assertEqual(self.audio.start_settings, {
            "interface_name": "Babyface", "buffer_size": 256, "connection_type": "PCI", "driver": "dummy"})

    def test_config_is_frozen(self):
        with self.assertRaises(AttributeError):
            self.config.buffer_size = 64


class TestBuildApp(unittest.TestCase):
    def test_build_app_uses_the_configured_project_file(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project_file = Path(temp_dir) / "show" / "project.json"
            app = build_app(AppConfig(
                audio_router=MockAudioSystem(), audio_engine=MockAudioSystem(), midi_clock=MockMidiClock(),
                project_file=project_file,
            ), save_at_exit=False)
            app.create_cue(name="Intro")
            app.save_project()
            data = json.loads(project_file.read_text())
            self.assertEqual([c["name"] for c in data["cue_list"]["cues"]], ["Intro"])


class TestAdapterSelection(unittest.TestCase):
    def test_mocks_off_linux(self):
        audio_router, audio_engine, midi_clock = select_adapters("win32")
        self.assertIsInstance(audio_router, MockAudioSystem)
        self.assertIs(audio_router, audio_engine)  # One audio system plays both roles
        self.assertIsInstance(midi_clock, MockMidiClock)

    def test_default_config(self):
        config = default_config("darwin")
        self.assertEqual((config.interface_name, config.buffer_size, config.connection_type, config.driver),
                         ("Fireface", 128, "USB", "alsa"))
        self.assertEqual(config.project_file, Path("project.json"))
        self.assertIs(config.audio_router, config.audio_engine)


if __name__ == "__main__":
    unittest.main()
