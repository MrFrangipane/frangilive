import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from frangilive.audio.infrastructure.mock_audio_system import MockAudioSystem
from frangilive.cues.domain.cue import Cue
from frangilive.cues.domain.cue_action import ApplyAudioPatch, SendMidiProgramChange, SetTempo
from frangilive.cues.domain.cue_list import CueList
from frangilive.devices.domain.audio_port import AudioPort
from frangilive.devices.domain.device import Device
from frangilive.devices.domain.device_library import DeviceLibrary
from frangilive.devices.domain.midi_port import MidiPort
from frangilive.midi.domain.midi_clock import MidiClock, MidiClockTarget
from frangilive.patcher.domain.audio_connection import AudioConnection
from frangilive.project.domain.port_defaults import PortDefaults, PortDefaultsSnapshot
from frangilive.project.domain.project import Project
from frangilive.project.infrastructure.json_project_repository import FORMAT, VERSION, JsonProjectRepository
from tests.app_fixtures import add_cue, make_app
from tests.device_fixtures import FixtureDeviceRepository


class _Fixture(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.temp_path = Path(self.temp_dir.name)
        self.path = self.temp_path / "project.json"
        self.synth = Device(
            name="SynthA",
            inputs=[AudioPort("In1", left="a:in1"), AudioPort("In2", left="a:in2")],
            outputs=[AudioPort("Out1", left="a:out1"), AudioPort("Out2", left="a:out2")],
            midi_inputs=[MidiPort("USB", "SynthA MIDI")],
        )
        self.effect = Device(name="EffectB", inputs=[AudioPort("In1", left="b:in1")],
                             outputs=[AudioPort("Out1", left="b:out1")])
        self.library = DeviceLibrary(name="TestLib", devices=[self.synth, self.effect])

    def tearDown(self):
        self.temp_dir.cleanup()

    def write(self, data) -> None:
        self.path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")

    def files(self) -> list[str]:
        return sorted(p.name for p in self.temp_path.iterdir())


class TestPortDefaults(_Fixture):
    def test_fall_back_to_the_rig(self):
        defaults = PortDefaults()
        self.assertEqual(defaults.default_input(self.synth).name, "In1")
        defaults.set_input(self.synth, "In2")
        defaults.set_output(self.synth, "Out2")
        self.assertEqual((defaults.default_input(self.synth).name, defaults.default_output(self.synth).name),
                         ("In2", "Out2"))
        self.assertEqual(self.synth.get_default_input().name, "In1")  # The rig is not changed
        with self.assertRaises(ValueError):
            defaults.set_input(self.synth, "Nope")

    def test_snapshot_skips_stale_choices(self):
        snapshot = PortDefaultsSnapshot.from_dict({"inputs": {"SynthA": "In2", "Gone": "In1"},
                                                   "outputs": {"SynthA": "Gone", "EffectB": "Out1"}})
        with self.assertLogs("frangilive.project.domain.port_defaults", "WARNING") as logs:
            defaults = PortDefaults.from_snapshot(snapshot, self.library)
        self.assertEqual((defaults.inputs, defaults.outputs), ({"SynthA": "In2"}, {"EffectB": "Out1"}))
        self.assertEqual(len(logs.records), 2)


class TestJsonProjectRepository(_Fixture):
    def test_missing_file_loads_nothing(self):
        self.assertIsNone(JsonProjectRepository(self.path).load(self.library))
        self.assertEqual(self.files(), [])

    def test_save_and_load_roundtrip(self):
        repo = JsonProjectRepository(self.path)
        connection = AudioConnection(self.synth, self.synth.outputs[0], self.effect, self.effect.inputs[0], -9.0)
        program_change = SendMidiProgramChange.for_device(self.synth, channel=2, program=12)
        cue = Cue(name="Intro", actions=[ApplyAudioPatch((connection,)), SetTempo(128), program_change])
        project = Project(
            cue_list=CueList(cues=[cue, Cue(name="Chorus")], live_index=0, standby_index=0),
            midi_clock=MidiClock(bpm=98, targets=[MidiClockTarget(self.synth, self.synth.midi_inputs[0])]),
            port_defaults=PortDefaults(inputs={"SynthA": "In2"}),
        )
        repo.save(project)
        self.assertEqual(self.files(), ["project.json"])  # The temporary file is gone

        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual((data["format"], data["version"]), (FORMAT, VERSION))
        self.assertEqual(data["midi_clock"]["bpm"], 98.0)
        self.assertEqual(data["midi_clock"]["targets"][0]["device"], "SynthA")
        self.assertEqual(data["port_defaults"], {"inputs": {"SynthA": "In2"}, "outputs": {}})
        cues = data["cue_list"]["cues"]
        self.assertEqual((data["cue_list"]["live_index"], data["cue_list"]["standby_index"]), (0, 0))
        self.assertEqual(cues[0]["actions"][0]["connections"][0], {
            "source_device": "SynthA", "source_port": "Out1", "target_device": "EffectB", "target_port": "In1",
            "level_db": -9.0})
        self.assertEqual(cues[0]["actions"][2], {
            "type": "program_change", "device": "SynthA", "channel": 2, "program": 12, "port": "USB"})

        loaded = repo.load(self.library)
        self.assertEqual(loaded.to_snapshot(), project.to_snapshot())
        self.assertEqual(loaded.cue_list[0].actions, cue.actions)

    def test_save_creates_directories(self):
        nested = self.temp_path / "nested" / "sub" / "project.json"
        repo = JsonProjectRepository(nested)
        repo.save(Project(cue_list=CueList(cues=[Cue(name="Solo")], live_index=0)))
        self.assertEqual(len(repo.load(self.library).cue_list), 1)

    def test_unreadable_file_is_moved_aside(self):
        for content in ("{ invalid json", {"cues": []}, {"format": FORMAT}, [1, 2],
                        {"format": FORMAT, "version": 1, "cue_list": {"cues": [{"no name": True}]}}):
            with self.subTest(content=content):
                self.write(content)
                repo = JsonProjectRepository(self.path)
                with self.assertLogs("frangilive.project.infrastructure.json_project_repository", "ERROR"):
                    self.assertIsNone(repo.load(self.library))
                aside = [name for name in self.files() if name.startswith("project.json.unreadable-")]
                self.assertEqual(len(aside), 1)
                self.assertFalse(self.path.exists())
                repo.save(Project())  # Saving the empty project does not touch the unreadable file
                self.assertTrue(self.path.exists())
                for name in self.files():
                    (self.temp_path / name).unlink()

    def test_unreadable_file_that_cannot_be_moved_is_never_saved_over(self):
        self.write("{ invalid json")
        repo = JsonProjectRepository(self.path)
        with patch("frangilive.project.infrastructure.json_project_repository.os.replace", side_effect=OSError):
            with self.assertLogs("frangilive.project.infrastructure.json_project_repository", "ERROR"):
                self.assertIsNone(repo.load(self.library))
        repo.save(Project())
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{ invalid json")

    def test_newer_version_is_left_alone(self):
        newer = {"format": FORMAT, "version": VERSION + 1, "cue_list": {"cues": []}}
        self.write(newer)
        repo = JsonProjectRepository(self.path)
        with self.assertLogs("frangilive.project.infrastructure.json_project_repository", "ERROR"):
            self.assertIsNone(repo.load(self.library))
        self.assertTrue(repo.read_only)
        repo.save(Project())
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), newer)
        self.assertEqual(self.files(), ["project.json"])

    def test_failed_write_keeps_the_previous_file(self):
        repo = JsonProjectRepository(self.path)
        repo.save(Project(cue_list=CueList(cues=[Cue(name="Kept")])))
        with patch("frangilive.project.infrastructure.json_project_repository.os.replace", side_effect=OSError):
            with self.assertLogs("frangilive.project.infrastructure.json_project_repository", "ERROR"):
                repo.save(Project())  # Logged, not raised
        self.assertEqual(repo.load(self.library).cue_list[0].name, "Kept")


class TestAppPersistence(_Fixture):
    def test_app_loads_the_project_and_recalls_the_live_cue(self):
        device_repo = FixtureDeviceRepository()
        library = device_repo.load_library()
        digitakt, main_lr = library.get_device("Digitakt"), library.get_device("Main LR")
        connection = AudioConnection(digitakt, digitakt.get_default_output(), main_lr, main_lr.get_default_input())
        repo = JsonProjectRepository(self.path)
        repo.save(Project(cue_list=CueList(
            cues=[Cue(name="Song 1", actions=[ApplyAudioPatch((connection,)), SetTempo(132)])], live_index=0)))

        app = make_app(device_repo=device_repo, project_repo=repo)
        app.recall_live_cue()  # What bootstrap.start_app() does once outputs run
        self.assertEqual(app.cues.live_cue.name, "Song 1")
        self.assertEqual(list(app.live.patch.connections), [connection])
        self.assertEqual(app.live.bpm, 132.0)
        self.assertEqual(app.midi_clock.bpm, 120.0)  # The recalled tempo is live, not the project tempo

    def test_app_save_and_reopen(self):
        repo = JsonProjectRepository(self.path)
        device_repo = FixtureDeviceRepository()
        app1 = make_app(device_repo=device_repo, audio=MockAudioSystem(), project_repo=repo)
        app1.connect("Digitakt", "Main LR", "Main LR", "Main LR")
        app1.create_cue(name="Live Track 1")
        app1.set_default_output("Digitakt", "Track 5")
        app1.save_project()

        app2 = make_app(device_repo=device_repo, project_repo=repo)
        app2.recall_live_cue()
        self.assertEqual([c.name for c in app2.cues], ["Live Track 1"])
        self.assertEqual(len(app2.live.patch.connections), 1)
        self.assertEqual(app2.default_output("Digitakt").name, "Track 5")

    def test_recalled_tempo_is_not_saved_as_project_tempo(self):
        repo = JsonProjectRepository(self.path)
        app = make_app(project_repo=repo)
        add_cue(app, Cue(name="Fast", actions=[SetTempo(150)]))
        app.go()
        self.assertEqual(app.live.bpm, 150.0)
        app.save_project()
        self.assertEqual(json.loads(self.path.read_text())["midi_clock"]["bpm"], 120.0)
        app.set_midi_bpm(99)  # Set by hand: the project tempo, saved right away
        self.assertEqual(json.loads(self.path.read_text())["midi_clock"]["bpm"], 99.0)


if __name__ == "__main__":
    unittest.main()
