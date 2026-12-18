import json
import os
import tempfile
import unittest
from pathlib import Path

from frangilive.app import FrangiliveApp
from frangilive.audio.infrastructure.mock_audio_system import MockAudioSystem
from frangilive.cues.domain.cue import Cue
from frangilive.cues.domain.cue_action import ApplyAudioPatch, SendMidiProgramChange, SetTempo
from frangilive.cues.domain.cue_list import CueList
from frangilive.cues.infrastructure.json_cue_repository import JsonCueRepository
from frangilive.devices.domain.audio_instrument import AudioInstrument
from frangilive.devices.domain.audio_port import AudioPort
from frangilive.devices.domain.device_library import DeviceLibrary
from frangilive.devices.domain.midi_port import MidiPort
from frangilive.devices.infrastructure.json_device_repository import JsonDeviceRepository
from frangilive.patcher.domain.audio_connection import AudioConnection


class TestCuePersistence(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.temp_path = Path(self.temp_dir.name)
        self.cues_json_path = self.temp_path / "cues.json"

        self.inst_a = AudioInstrument(
            name="SynthA",
            inputs=[AudioPort("In1", left=1)],
            outputs=[AudioPort("Out1", left=1)],
            midi_inputs=[MidiPort("USB", "SynthA MIDI")],
        )
        self.inst_b = AudioInstrument(
            name="EffectB",
            inputs=[AudioPort("In1", left=2)],
            outputs=[AudioPort("Out1", left=2)],
        )
        self.library = DeviceLibrary(name="TestLib", audio_instruments=[self.inst_a, self.inst_b])

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_load_non_existent_file_returns_none(self):
        repo = JsonCueRepository(file_path=self.temp_path / "does_not_exist.json")
        loaded = repo.load_cues(self.library)
        self.assertIsNone(loaded)

    def test_save_and_load_roundtrip(self):
        repo = JsonCueRepository(file_path=self.cues_json_path)

        conn = AudioConnection(
            source_instrument=self.inst_a,
            source_port=self.inst_a.outputs[0],
            target_instrument=self.inst_b,
            target_port=self.inst_b.inputs[0],
            level_db=-9.0,
        )
        program_change = SendMidiProgramChange.for_instrument(self.inst_a, channel=2, program=12)
        cue1 = Cue(name="Intro", actions=[ApplyAudioPatch((conn,)), SetTempo(128), program_change])
        cue2 = Cue(name="Chorus")
        cue_list = CueList(cues=[cue1, cue2], live_index=0, standby_index=0)

        repo.save_cues(cue_list)
        self.assertTrue(self.cues_json_path.exists())

        with open(self.cues_json_path, "r", encoding="utf-8") as f:
            raw_data = json.load(f)
        self.assertEqual(len(raw_data["cues"]), 2)
        self.assertEqual((raw_data["live_index"], raw_data["standby_index"]), (0, 0))
        self.assertEqual(raw_data["cues"][0]["id"], cue1.id)
        self.assertEqual(raw_data["cues"][0]["name"], "Intro")
        self.assertEqual(raw_data["cues"][0]["actions"][0]["type"], "audio_patch")
        self.assertEqual(raw_data["cues"][0]["actions"][0]["connections"][0]["level_db"], -9.0)
        self.assertEqual(raw_data["cues"][0]["actions"][1], {"type": "tempo", "bpm": 128.0})
        self.assertEqual(raw_data["cues"][0]["actions"][2], {
            "type": "program_change", "instrument": "SynthA", "channel": 2, "program": 12, "port": "USB"})

        loaded_cue_list = repo.load_cues(self.library)
        self.assertIsNotNone(loaded_cue_list)
        self.assertEqual(len(loaded_cue_list), 2)
        self.assertEqual((loaded_cue_list.live_index, loaded_cue_list.standby_index), (0, 0))
        self.assertEqual(loaded_cue_list[0].id, cue1.id)
        self.assertEqual(loaded_cue_list[0].actions, cue1.actions)
        self.assertEqual(loaded_cue_list[1].name, "Chorus")
        self.assertEqual(loaded_cue_list[1].actions, [])

    def test_load_legacy_file(self):
        legacy = {
            "cues": [
                {"name": "Intro", "connections": [{"source_instrument": "SynthA", "source_port": "Out1",
                                                   "target_instrument": "EffectB", "target_port": "In1"}]},
                {"name": "Outro", "connections": []},
            ],
            "current_index": 0,
            "midi_clock": {"bpm": 98, "targets": []},
        }
        self.cues_json_path.write_text(json.dumps(legacy), encoding="utf-8")
        repo = JsonCueRepository(file_path=self.cues_json_path)
        loaded = repo.load_cues(self.library)
        self.assertEqual((loaded.live_index, loaded.standby_index), (0, 1))
        self.assertEqual(len(loaded[0].patch.connections), 1)
        self.assertEqual(loaded[1].actions, [ApplyAudioPatch(())])
        self.assertTrue(loaded[0].id and loaded[1].id and loaded[0].id != loaded[1].id)
        self.assertEqual(loaded.midi_clock.bpm, 98.0)

        # Saved back in the new format
        repo.save_cues(loaded)
        data = json.loads(self.cues_json_path.read_text(encoding="utf-8"))
        self.assertNotIn("current_index", data)
        self.assertNotIn("connections", data["cues"][0])
        self.assertEqual(data["cues"][0]["actions"][0]["type"], "audio_patch")

    def test_load_corrupted_json_returns_none(self):
        corrupt_file = self.temp_path / "corrupt.json"
        with open(corrupt_file, "w", encoding="utf-8") as f:
            f.write("{ invalid json")

        repo = JsonCueRepository(file_path=corrupt_file)
        self.assertIsNone(repo.load_cues(self.library))

    def test_save_creates_nested_directories_if_needed(self):
        nested_file = self.temp_path / "nested" / "sub" / "cues.json"
        repo = JsonCueRepository(file_path=nested_file)
        cue_list = CueList(cues=[Cue(name="Solo")], live_index=0)

        repo.save_cues(cue_list)
        self.assertTrue(nested_file.exists())
        loaded = repo.load_cues(self.library)
        self.assertIsNotNone(loaded)
        self.assertEqual(len(loaded), 1)

    def test_app_loads_cues_on_startup_and_recalls_live_cue(self):
        # 1. Pre-save a cue list with an active patch
        repo = JsonCueRepository(file_path=self.cues_json_path)

        device_repo = JsonDeviceRepository()
        real_library = device_repo.load_library()
        digitakt = real_library.get_instrument("Digitakt")
        main_lr = real_library.get_instrument("Main LR")

        conn = AudioConnection(
            source_instrument=digitakt,
            source_port=digitakt.get_default_output(),
            target_instrument=main_lr,
            target_port=main_lr.get_default_input(),
        )
        pre_saved_cues = CueList(
            cues=[Cue(name="Song 1", actions=[ApplyAudioPatch((conn,)), SetTempo(132)])],
            live_index=0,
        )
        repo.save_cues(pre_saved_cues)

        # 2. Start app with this repo
        mock_audio = MockAudioSystem()
        app = FrangiliveApp(
            device_repo=device_repo,
            audio_router=mock_audio,
            audio_engine=mock_audio,
            cue_repo=repo,
            auto_save_cues_on_exit=False,
        )

        self.assertEqual(len(app.cue_list), 1)
        self.assertEqual(app.cue_list.live_index, 0)
        self.assertEqual(app.cue_list.live_cue.name, "Song 1")
        # The live cue's state is recalled; its tempo is live, not the project tempo
        self.assertEqual(list(app.patcher.connections), [conn])
        self.assertEqual(app.manage_midi_clock.bpm, 132.0)
        self.assertEqual(app.midi_clock.bpm, 120.0)

    def test_app_save_and_reopen(self):
        repo = JsonCueRepository(file_path=self.cues_json_path)
        mock_audio = MockAudioSystem()
        device_repo = JsonDeviceRepository()

        # Instance 1: Create cue and save
        app1 = FrangiliveApp(
            device_repo=device_repo,
            audio_router=mock_audio,
            audio_engine=mock_audio,
            cue_repo=repo,
            auto_save_cues_on_exit=False,
        )
        digitakt = app1.device_library.get_instrument("Digitakt")
        main_lr = app1.device_library.get_instrument("Main LR")
        app1.connect("Digitakt", digitakt.get_default_output().name, "Main LR", main_lr.get_default_input().name)
        app1.create_cue(name="Live Track 1")
        app1.save_cues()

        # Instance 2: Loads persisted cues
        app2 = FrangiliveApp(
            device_repo=device_repo,
            audio_router=mock_audio,
            audio_engine=mock_audio,
            cue_repo=repo,
            auto_save_cues_on_exit=False,
        )
        self.assertEqual(len(app2.cue_list), 1)
        self.assertEqual(app2.cue_list[0].name, "Live Track 1")
        self.assertEqual(len(app2.patcher.connections), 1)

    def test_recalled_tempo_is_not_saved_as_project_tempo(self):
        repo = JsonCueRepository(file_path=self.cues_json_path)
        mock_audio = MockAudioSystem()
        app = FrangiliveApp(device_repo=JsonDeviceRepository(), audio_router=mock_audio, audio_engine=mock_audio,
                            cue_repo=repo, auto_save_cues_on_exit=False)
        app.cue_list.add_cue(Cue(name="Fast", actions=[SetTempo(150)]))
        app.go()
        self.assertEqual(app.manage_midi_clock.bpm, 150.0)
        app.save_cues()
        self.assertEqual(json.loads(self.cues_json_path.read_text())["midi_clock"]["bpm"], 120.0)

        app.set_midi_bpm(99)  # Set by hand: the project tempo
        app.save_cues()
        self.assertEqual(json.loads(self.cues_json_path.read_text())["midi_clock"]["bpm"], 99.0)


if __name__ == "__main__":
    unittest.main()
