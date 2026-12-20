import json
import unittest
from dataclasses import FrozenInstanceError

from frangilive.app import FrangiliveApp
from frangilive.audio.infrastructure.mock_audio_system import MockAudioSystem
from frangilive.cues.application.manage_cues import ManageCuesUseCase
from frangilive.cues.domain.cue import Cue, CueColor, CueSnapshot
from frangilive.cues.domain.cue_action import (
    PATCH_KEY,
    TEMPO_KEY,
    ApplyAudioPatch,
    AudioPatchSnapshot,
    ProgramChangeSnapshot,
    SendMidiProgramChange,
    SetTempo,
    TempoSnapshot,
    program_change_key,
)
from frangilive.cues.domain.cue_list import CueList, CueListSnapshot
from frangilive.devices.domain.audio_instrument import AudioInstrument
from frangilive.devices.domain.audio_port import AudioPort
from frangilive.devices.domain.device_library import DeviceLibrary
from frangilive.devices.domain.midi_port import MidiPort
from frangilive.midi.application.manage_midi_clock import ManageMidiClockUseCase
from frangilive.midi.domain.midi_clock import MidiClock
from frangilive.midi.infrastructure.mock_midi_clock import MockMidiClock
from frangilive.patcher.application.manage_connections import ManageConnectionsUseCase
from frangilive.patcher.domain.audio_connection import AudioConnection, AudioConnectionSnapshot
from frangilive.patcher.domain.patcher import Patcher
from tests.device_fixtures import FixtureDeviceRepository


class _Fixture(unittest.TestCase):
    def setUp(self):
        self.inst_a = AudioInstrument(
            name="SynthA",
            inputs=[AudioPort(name="In1", left="sys:in1")],
            outputs=[AudioPort(name="Out1", left="sys:out1"), AudioPort(name="Out2", left="sys:out2")],
            midi_inputs=[MidiPort("USB", "SynthA MIDI"), MidiPort("DIN", "Interface*Port 1")],
        )
        self.inst_b = AudioInstrument(
            name="EffectB",
            inputs=[AudioPort(name="In1", left="sys:in2"), AudioPort(name="In2", left="sys:in3")],
            outputs=[AudioPort(name="Out1", left="sys:out3")],
            midi_inputs=[MidiPort("DIN", "Interface*Port 2")],
        )
        self.inst_c = AudioInstrument(
            name="MasterC",
            inputs=[AudioPort(name="In1", left="sys:in4")],
            outputs=[],
        )
        self.library = DeviceLibrary(name="TestLib", audio_instruments=[self.inst_a, self.inst_b, self.inst_c])
        self.patcher = Patcher(device_library=self.library)
        self.mock_audio = MockAudioSystem()
        self.manage_connections = ManageConnectionsUseCase(router_gateway=self.mock_audio, patcher=self.patcher)
        self.cue_list = CueList()
        self.clock = MockMidiClock()
        self.manage_midi_clock = ManageMidiClockUseCase(self.clock, self.cue_list.midi_clock, self.library)
        self.manage_cues = ManageCuesUseCase(
            cue_list=self.cue_list,
            manage_connections=self.manage_connections,
            patcher=self.patcher,
            manage_midi_clock=self.manage_midi_clock,
        )
        self.conn1 = AudioConnection(self.inst_a, self.inst_a.outputs[0], self.inst_b, self.inst_b.inputs[0])
        self.conn2 = AudioConnection(self.inst_b, self.inst_b.outputs[0], self.inst_c, self.inst_c.inputs[0])
        self.conn3 = AudioConnection(self.inst_a, self.inst_a.outputs[1], self.inst_b, self.inst_b.inputs[1])

    def pc(self, instrument=None, channel=1, program=0, port=None):
        return SendMidiProgramChange.for_instrument(instrument or self.inst_a, channel, program, port)

    def add(self, name, *actions):
        return self.cue_list.add_cue(Cue(name=name, actions=list(actions)))


class TestCueActions(_Fixture):
    def test_state_keys(self):
        self.assertEqual(ApplyAudioPatch((self.conn1,)).state_key(), ("patch",))
        self.assertEqual(SetTempo(128).state_key(), ("tempo",))
        self.assertEqual(self.pc(channel=3, program=12).state_key(), ("pc", "SynthA", 3))

    def test_actions_validate(self):
        self.assertEqual(SetTempo(1000).bpm, 300.0)
        with self.assertRaises(ValueError):
            self.pc(channel=17)
        with self.assertRaises(ValueError):
            self.pc(program=128)
        with self.assertRaises(ValueError):
            self.pc(instrument=self.inst_c)  # No MIDI input
        self.assertEqual(self.pc().port.name, "USB")
        self.assertEqual(self.pc(port="DIN").port.name, "DIN")

    def test_patch_same_state_ignores_order(self):
        self.assertTrue(ApplyAudioPatch((self.conn1, self.conn2)).same_state(ApplyAudioPatch((self.conn2, self.conn1))))
        self.assertFalse(ApplyAudioPatch((self.conn1,)).same_state(ApplyAudioPatch((self.conn1, self.conn2))))


class TestCue(_Fixture):
    def test_initialization_and_ids(self):
        cue = Cue(name="Intro", actions=[ApplyAudioPatch((self.conn1,))])
        self.assertEqual(cue.name, "Intro")
        self.assertEqual(cue.patch.connections, (self.conn1,))
        self.assertIsNone(cue.tempo)
        self.assertNotEqual(Cue(name="A").id, Cue(name="A").id)

    def test_color(self):
        self.assertIsNone(Cue(name="A").color)
        snapshot = Cue(name="A", color=CueColor.BLUE).to_snapshot()
        data = snapshot.to_dict()
        self.assertEqual(data["color"], "blue")
        self.assertEqual(json.loads(json.dumps(data))["color"], "blue")  # Saved as the plain name
        self.assertIs(CueSnapshot.from_dict(data).color, CueColor.BLUE)
        self.assertIsNone(CueSnapshot.from_dict({"name": "Old", "actions": []}).color)  # Saved before colours
        self.assertIsNone(CueSnapshot.from_dict({"name": "B", "actions": [], "color": "beige"}).color)

    def test_duplicates_allowed_last_one_wins(self):
        cue = Cue(name="Dup", actions=[SetTempo(100), self.pc(program=1), SetTempo(120)])
        self.assertEqual(cue.tempo.bpm, 120.0)
        self.assertEqual(cue.duplicate_state_keys(), [TEMPO_KEY])
        self.assertEqual(cue.state_keys(), [program_change_key("SynthA", 1), TEMPO_KEY])

    def test_capture_updates_in_place_and_appends_in_apply_order(self):
        cue = Cue(name="Verse", actions=[ApplyAudioPatch((self.conn1,)), SetTempo(100), SetTempo(110)])
        live = {PATCH_KEY: ApplyAudioPatch((self.conn2,)), TEMPO_KEY: SetTempo(128),
                program_change_key("SynthA", 1): self.pc(program=7)}
        cue.capture(live, [TEMPO_KEY])
        # Only the winning tempo changes; order kept, nothing else touched
        self.assertEqual(cue.actions, [ApplyAudioPatch((self.conn1,)), SetTempo(100), SetTempo(128)])
        cue.capture(live, [PATCH_KEY, program_change_key("SynthA", 1)])
        self.assertEqual(cue.actions, [ApplyAudioPatch((self.conn2,)), SetTempo(100), SetTempo(128),
                                       self.pc(program=7)])
        cue.capture(live, [program_change_key("EffectB", 1)])  # Not live: ignored
        self.assertEqual(len(cue.actions), 4)

    def test_action_editing(self):
        cue = Cue(name="Edit", actions=[SetTempo(100), self.pc(program=1)])
        self.assertTrue(cue.move_action(0, 1))
        self.assertEqual(cue.actions, [self.pc(program=1), SetTempo(100)])
        self.assertFalse(cue.move_action(0, 5))
        self.assertTrue(cue.replace_action(1, SetTempo(90)))
        self.assertEqual(cue.remove_action(0), self.pc(program=1))
        self.assertIsNone(cue.remove_action(3))
        self.assertEqual(cue.actions, [SetTempo(90)])


class TestCueList(_Fixture):
    def test_resolve_last_action_per_key_wins(self):
        self.add("1", ApplyAudioPatch((self.conn1,)), SetTempo(100), self.pc(program=1))
        self.add("2", SetTempo(120))
        self.add("3", self.pc(program=5), self.pc(channel=2, program=9), self.pc(program=6))
        self.add("4", ApplyAudioPatch(()))

        self.assertEqual(self.cue_list.resolve(None), {})
        self.assertEqual(self.cue_list.resolve(0), {
            PATCH_KEY: ApplyAudioPatch((self.conn1,)), TEMPO_KEY: SetTempo(100),
            program_change_key("SynthA", 1): self.pc(program=1)})
        self.assertEqual(self.cue_list.resolve(1)[TEMPO_KEY], SetTempo(120))
        state = self.cue_list.resolve(2)
        self.assertEqual(state[program_change_key("SynthA", 1)], self.pc(program=6))
        self.assertEqual(state[program_change_key("SynthA", 2)], self.pc(channel=2, program=9))
        self.assertEqual(state[PATCH_KEY], ApplyAudioPatch((self.conn1,)))
        self.assertEqual(self.cue_list.resolve(3)[PATCH_KEY], ApplyAudioPatch(()))
        self.assertEqual(self.cue_list.resolve(4), {})

    def test_select_moves_standby_only(self):
        for name in "ABC":
            self.add(name)
        self.assertIsNone(self.cue_list.live_index)
        self.assertEqual(self.cue_list.standby_index, 0)
        self.assertEqual(self.cue_list.select(2).name, "C")
        self.assertEqual(self.cue_list.standby_index, 2)
        self.assertIsNone(self.cue_list.live_index)
        self.assertIsNone(self.cue_list.select(5))

    def test_go_and_jump(self):
        for name in "ABC":
            self.add(name)
        self.assertEqual(self.cue_list.go().name, "A")
        self.assertEqual((self.cue_list.live_index, self.cue_list.standby_index), (0, 1))
        self.cue_list.select(2)
        self.assertEqual(self.cue_list.go().name, "C")
        self.assertEqual((self.cue_list.live_index, self.cue_list.standby_index), (2, None))
        self.assertIsNone(self.cue_list.go())  # End of the list
        self.assertEqual(self.cue_list.jump(0).name, "A")
        self.assertEqual((self.cue_list.live_index, self.cue_list.standby_index), (0, 1))

    def test_add_keeps_positions(self):
        a, b = self.add("A"), self.add("B")
        self.cue_list.jump(1)
        c = self.cue_list.add_cue(Cue("C"), 0)
        self.assertEqual(self.cue_list.cues, [c, a, b])
        self.assertIs(self.cue_list.live_cue, b)
        self.assertEqual(self.cue_list.next_cue_name(), "Cue 4")

    def test_removal(self):
        a, b, c, d = (self.add(n) for n in "ABCD")
        self.cue_list.jump(1)  # live B, standby C
        self.assertIs(self.cue_list.remove_cue(0), a)
        self.assertIs(self.cue_list.live_cue, b)
        self.assertIs(self.cue_list.standby_cue, c)
        self.cue_list.remove_cue(1)  # Standby removed: the next cue takes its place
        self.assertIs(self.cue_list.standby_cue, d)
        self.cue_list.remove_cue(0)  # Live removed: the cue taking its place becomes live
        self.assertIs(self.cue_list.live_cue, d)
        self.assertIsNone(self.cue_list.standby_cue)
        self.cue_list.remove_cue(0)
        self.assertIsNone(self.cue_list.live_index)
        self.assertIsNone(self.cue_list.standby_index)
        self.assertIsNone(self.cue_list.remove_cue(0))

    def test_removing_live_last_cue_falls_back_to_previous(self):
        a, _ = self.add("A"), self.add("B")
        self.cue_list.jump(1)
        self.cue_list.remove_cue(1)
        self.assertIs(self.cue_list.live_cue, a)


class TestManageCues(_Fixture):
    def _show(self):
        """1: patch conn1, 100 BPM, PC 1 | 2: PC 2 (DIN), patch conn1+conn3 | 3: 140 BPM"""
        self.add("Intro", ApplyAudioPatch((self.conn1,)), SetTempo(100), self.pc(program=1))
        self.add("Verse", self.pc(program=2, port="DIN"), ApplyAudioPatch((self.conn1, self.conn3)))
        self.add("Solo", SetTempo(140))

    def test_go_fires_actions_in_list_order(self):
        self._show()
        self.assertEqual(self.manage_cues.go().name, "Intro")
        self.assertEqual(self.clock.program_changes, [("SynthA MIDI", 1, 1)])
        self.assertEqual(self.clock.bpm, 100.0)
        self.assertEqual(self.patcher.connections, [self.conn1])
        self.assertEqual(self.manage_cues.go().name, "Verse")
        self.assertEqual(self.clock.program_changes[-1], ("Interface*Port 1", 1, 2))
        self.assertEqual(len(self.patcher.connections), 2)
        self.manage_cues.go()
        self.assertEqual(self.clock.bpm, 140.0)
        self.assertEqual(len(self.patcher.connections), 2)  # Solo does not touch the patch
        self.assertIsNone(self.manage_cues.go())

    def test_go_fires_duplicates_too(self):
        self.add("Dup", self.pc(program=3), self.pc(program=4))
        self.manage_cues.go()
        self.assertEqual(self.clock.program_changes, [("SynthA MIDI", 1, 3), ("SynthA MIDI", 1, 4)])

    def test_go_fires_only_the_standby_cue(self):
        self._show()
        self.manage_cues.select_cue(2)
        self.manage_cues.go()
        self.assertEqual(self.clock.bpm, 140.0)
        self.assertEqual(self.patcher.connections, [])
        self.assertEqual(self.clock.program_changes, [])

    def test_selecting_does_not_fire(self):
        self._show()
        self.manage_cues.select_cue(1)
        self.assertEqual(self.clock.program_changes, [])
        self.assertEqual(self.patcher.connections, [])
        self.assertIsNone(self.cue_list.live_index)

    def test_jump_recalls_resolved_state_in_apply_order(self):
        self._show()
        calls = []
        self.manage_connections.apply_connections = lambda c: calls.append("patch")
        original_set_bpm = self.manage_midi_clock.set_bpm
        self.manage_midi_clock.set_bpm = lambda bpm, persist=True: calls.append("tempo") or original_set_bpm(bpm, persist)
        self.clock.program_change = lambda *args: calls.append("pc")
        self.manage_cues.jump_to_cue(2)
        self.assertEqual(calls, ["pc", "tempo", "patch"])

    def test_jump_and_previous(self):
        self._show()
        self.manage_cues.jump_to_cue(2)
        self.assertEqual(self.clock.bpm, 140.0)
        self.assertEqual(len(self.patcher.connections), 2)  # Tracked from Verse
        self.assertEqual(self.clock.program_changes, [("Interface*Port 1", 1, 2)])
        self.assertEqual((self.cue_list.live_index, self.cue_list.standby_index), (2, None))

        self.manage_cues.go_to_previous_cue()
        self.assertEqual(self.cue_list.live_index, 1)
        self.assertEqual(self.clock.bpm, 100.0)
        # Same program on the same port: not sent again
        self.assertEqual(self.clock.program_changes, [("Interface*Port 1", 1, 2)])

        self.manage_cues.go_to_first_cue()
        self.assertEqual(self.patcher.connections, [self.conn1])
        self.assertEqual(self.clock.program_changes[-1], ("SynthA MIDI", 1, 1))
        self.manage_cues.go_to_previous_cue()
        self.assertEqual(self.cue_list.live_index, 0)

    def test_recall_live_cue_sends_everything(self):
        self._show()
        self.manage_cues.jump_to_cue(0)
        self.manage_cues.recall_live_cue()
        self.assertEqual(self.clock.program_changes, [("SynthA MIDI", 1, 1)] * 2)

    def test_recalled_tempo_is_not_the_project_tempo(self):
        self._show()
        self.manage_cues.go()
        self.assertEqual(self.manage_midi_clock.bpm, 100.0)
        self.assertEqual(self.cue_list.midi_clock.bpm, 120.0)
        self.manage_midi_clock.set_bpm(90)
        self.assertEqual(self.cue_list.midi_clock.bpm, 90.0)

    def test_program_change_does_not_need_a_clock_target(self):
        self.assertEqual(self.manage_midi_clock.midi_clock.targets, [])
        self.assertTrue(self.manage_midi_clock.send_program_change_to("EffectB", 16, 127))
        self.assertFalse(self.manage_midi_clock.send_program_change_to("MasterC", 1, 1))
        self.assertFalse(self.manage_midi_clock.send_program_change_to("EffectB", 0, 1))
        self.assertEqual(self.clock.program_changes, [("Interface*Port 2", 16, 127)])
        self.assertEqual(self.manage_midi_clock.last_program("EffectB", 16), 127)

    def test_live_state_capture_and_modified(self):
        self.manage_connections.connect("SynthA", "Out1", "EffectB", "In1")
        self.manage_midi_clock.send_program_change_to("SynthA", 1, 5)
        self.assertFalse(self.manage_cues.is_live_cue_modified())  # No live cue

        cue = self.manage_cues.create_cue(name="Part 1")
        self.assertEqual(cue.state_keys(), [program_change_key("SynthA", 1), TEMPO_KEY, PATCH_KEY])
        self.assertEqual(cue.actions[0], self.pc(program=5))
        self.assertIs(self.cue_list.live_cue, cue)
        self.assertFalse(self.manage_cues.is_live_cue_modified())

        self.manage_connections.connect("EffectB", "Out1", "MasterC", "In1")
        self.assertTrue(self.manage_cues.is_live_cue_modified())
        self.manage_cues.save_live_cue()
        self.assertEqual(len(cue.patch.connections), 2)
        self.assertFalse(self.manage_cues.is_live_cue_modified())

        self.manage_midi_clock.set_bpm(90, persist=False)
        self.assertTrue(self.manage_cues.is_live_cue_modified())
        self.manage_cues.save_live_cue([PATCH_KEY])  # Tempo not captured
        self.assertEqual(cue.tempo.bpm, 120.0)
        self.assertTrue(self.manage_cues.is_live_cue_modified())

    def test_create_cue_with_selected_keys_after_live(self):
        a = self.add("A")
        self.add("B")
        self.manage_cues.jump_to_cue(0)
        cue = self.manage_cues.create_cue([TEMPO_KEY])
        self.assertEqual(cue.actions, [SetTempo(120)])
        self.assertEqual(cue.name, "Cue 3")
        self.assertEqual(self.cue_list.index_of(cue), 1)
        self.assertEqual(self.cue_list.live_index, 1)
        self.assertIs(self.cue_list[0], a)

    def test_capture_keys(self):
        cue = self.add("A", self.pc(instrument=self.inst_b, program=3))
        self.manage_midi_clock.send_program_change_to("SynthA", 2, 1)
        self.assertEqual(self.manage_cues.capture_keys(), [program_change_key("SynthA", 2), TEMPO_KEY, PATCH_KEY])
        self.assertEqual(self.manage_cues.capture_keys(cue), [
            program_change_key("SynthA", 2), program_change_key("EffectB", 1), TEMPO_KEY, PATCH_KEY])

    def test_delete_live_cue_recalls_without_events(self):
        self._show()
        self.manage_cues.go()
        self.manage_cues.go()  # Live: Verse
        sent = len(self.clock.program_changes)
        removed = self.manage_cues.delete_cue(1)
        self.assertEqual(removed.name, "Verse")
        self.assertEqual(self.cue_list.live_cue.name, "Solo")  # Takes its place
        self.assertEqual(self.patcher.connections, [self.conn1])  # Resolved: Intro's patch
        self.assertEqual(self.clock.bpm, 140.0)
        self.assertEqual(self.clock.program_changes[sent:], [("SynthA MIDI", 1, 1)])

        self.manage_cues.delete_cue(0)
        self.manage_cues.delete_cue()
        self.assertEqual(len(self.cue_list), 0)
        self.assertEqual(self.patcher.connections, [])
        self.assertIsNone(self.manage_cues.delete_cue())

    def test_delete_defaults_to_standby(self):
        self._show()
        self.manage_cues.go()
        self.manage_cues.delete_cue()
        self.assertEqual([c.name for c in self.cue_list], ["Intro", "Solo"])
        self.assertEqual(self.cue_list.standby_cue.name, "Solo")

    def test_cue_transition_differential_routing_no_router_reset(self):
        self.add("Cue 1", ApplyAudioPatch((self.conn1, self.conn2)))
        self.add("Cue 2", ApplyAudioPatch((self.conn1, self.conn3)))
        self.manage_cues.go()
        self.assertEqual(self.mock_audio.remove_all_calls, 0)
        self.assertCountEqual(self.patcher.connections, [self.conn1, self.conn2])

        self.mock_audio.connect_calls.clear()
        self.mock_audio.disconnect_calls.clear()
        self.manage_cues.go()

        self.assertEqual(self.mock_audio.remove_all_calls, 0)
        self.assertEqual(self.mock_audio.disconnect_calls, [("sys:out3", "sys:in4")])
        self.assertEqual(self.mock_audio.connect_calls, [("sys:out2", "sys:in3")])
        self.assertCountEqual(self.patcher.connections, [self.conn1, self.conn3])


class TestSnapshots(_Fixture):
    def test_audio_connection_snapshot_roundtrip(self):
        snapshot = self.conn1.to_snapshot()
        data = snapshot.to_dict()
        self.assertEqual(data, {"source_instrument": "SynthA", "source_port": "Out1", "target_instrument": "EffectB",
                                "target_port": "In1", "level_db": 0.0})
        self.assertEqual(AudioConnectionSnapshot.from_dict(data), snapshot)
        legacy_data = {key: value for key, value in data.items() if key != "level_db"}
        self.assertEqual(AudioConnectionSnapshot.from_dict(legacy_data), snapshot)
        self.assertEqual(snapshot.to_connection(self.library), self.conn1)
        with self.assertRaises(FrozenInstanceError):
            snapshot.source_instrument = "Other"

    def test_cue_snapshot_roundtrip(self):
        cue = Cue(name="Solo", actions=[ApplyAudioPatch((self.conn1, self.conn2)), SetTempo(128),
                                        self.pc(channel=2, program=12, port="DIN"), SetTempo(90)])
        snapshot = cue.to_snapshot()
        data = snapshot.to_dict()
        self.assertEqual(data["id"], cue.id)
        self.assertEqual([a["type"] for a in data["actions"]], ["audio_patch", "tempo", "program_change", "tempo"])
        self.assertEqual(data["actions"][2], {"type": "program_change", "instrument": "SynthA", "channel": 2,
                                              "program": 12, "port": "DIN"})
        self.assertEqual(CueSnapshot.from_dict(data), snapshot)
        restored = CueSnapshot.from_dict(data).to_cue(self.library)
        self.assertEqual(restored.id, cue.id)
        self.assertEqual(restored.actions, cue.actions)
        with self.assertRaises(FrozenInstanceError):
            snapshot.name = "Mutated"

    def test_legacy_cue_becomes_a_patch_action(self):
        data = {"name": "Old", "connections": [self.conn1.to_snapshot().to_dict()]}
        snapshot = CueSnapshot.from_dict(data)
        self.assertEqual(snapshot.actions, (AudioPatchSnapshot((self.conn1.to_snapshot(),)),))
        cue = snapshot.to_cue(self.library)
        self.assertEqual(cue.actions, [ApplyAudioPatch((self.conn1,))])
        self.assertTrue(cue.id)

    def test_program_change_port_defaults_to_first_midi_input(self):
        snapshot = CueSnapshot.from_dict({"name": "PC", "actions": [
            {"type": "program_change", "instrument": "SynthA", "channel": 1, "program": 12}]})
        self.assertEqual(snapshot.actions, (ProgramChangeSnapshot("SynthA", 1, 12),))
        self.assertEqual(snapshot.to_cue(self.library).actions[0].port.name, "USB")

    def test_unknown_types_and_devices_are_skipped(self):
        data = {"name": "Stale", "actions": [
            {"type": "laser_show"},
            {"type": "tempo"},  # Malformed
            {"type": "tempo", "bpm": 128},
            {"type": "program_change", "instrument": "Gone", "channel": 1, "program": 1},
            {"type": "program_change", "instrument": "SynthA", "channel": 1, "program": 1, "port": "Gone"},
            {"type": "program_change", "instrument": "MasterC", "channel": 1, "program": 1},  # No MIDI
            {"type": "audio_patch", "connections": [
                self.conn1.to_snapshot().to_dict(),
                {"source_instrument": "Ghost", "source_port": "Out1", "target_instrument": "EffectB",
                 "target_port": "In1"}]},
        ]}
        with self.assertLogs("frangilive.cues.domain.cue_action", "WARNING") as logs:
            snapshot = CueSnapshot.from_dict(data)
            self.assertEqual(snapshot.actions[0], TempoSnapshot(128.0))
            cue = snapshot.to_cue(self.library)
        self.assertEqual(cue.actions, [SetTempo(128), ApplyAudioPatch((self.conn1,))])
        self.assertEqual(len(logs.records), 6)

    def test_cue_list_snapshot_roundtrip(self):
        cue_list = CueList(cues=[Cue(name="Verse", actions=[ApplyAudioPatch((self.conn1,))]), Cue(name="Chorus")],
                           live_index=0, standby_index=0, midi_clock=MidiClock(bpm=98))
        snapshot = cue_list.to_snapshot()
        data = snapshot.to_dict()
        self.assertEqual((data["live_index"], data["standby_index"]), (0, 0))
        self.assertNotIn("current_index", data)
        self.assertEqual(CueListSnapshot.from_dict(data), snapshot)
        restored = snapshot.to_cue_list(self.library)
        self.assertEqual([c.name for c in restored], ["Verse", "Chorus"])
        self.assertEqual(restored[0].actions, [ApplyAudioPatch((self.conn1,))])
        self.assertEqual((restored.live_index, restored.standby_index), (0, 0))
        self.assertEqual(restored.midi_clock.bpm, 98.0)
        with self.assertRaises(FrozenInstanceError):
            snapshot.live_index = 1

    def test_legacy_current_index_becomes_live_and_standby(self):
        cues = [{"name": n, "connections": []} for n in "ABC"]
        snapshot = CueListSnapshot.from_dict({"cues": cues, "current_index": 1})
        self.assertEqual((snapshot.live_index, snapshot.standby_index), (1, 2))
        cue_list = snapshot.to_cue_list(self.library)
        self.assertEqual((cue_list.live_index, cue_list.standby_index), (1, 2))
        last = CueListSnapshot.from_dict({"cues": cues, "current_index": 2}).to_cue_list(self.library)
        self.assertEqual((last.live_index, last.standby_index), (2, None))
        empty = CueListSnapshot.from_dict({"cues": [], "current_index": None}).to_cue_list(self.library)
        self.assertEqual((empty.live_index, empty.standby_index), (None, None))

    def test_duplicate_ids_are_regenerated(self):
        data = {"cues": [{"id": "same", "name": "A", "actions": []}, {"id": "same", "name": "B", "actions": []}]}
        cue_list = CueListSnapshot.from_dict(data).to_cue_list(self.library)
        self.assertEqual(cue_list[0].id, "same")
        self.assertNotEqual(cue_list[1].id, "same")

    def test_snapshot_reconstitution_error_handling(self):
        cases = [
            (AudioConnectionSnapshot("GhostSynth", "Out1", "EffectB", "In1"), "Source instrument 'GhostSynth' not found"),
            (AudioConnectionSnapshot("SynthA", "Out1", "GhostEffect", "In1"), "Target instrument 'GhostEffect' not found"),
            (AudioConnectionSnapshot("SynthA", "NonExistentPort", "EffectB", "In1"),
             "Output port 'NonExistentPort' not found"),
        ]
        for snapshot, message in cases:
            with self.assertRaises(ValueError) as ctx:
                AudioConnection.from_snapshot(snapshot, self.library)
            self.assertIn(message, str(ctx.exception))


class TestAppCueMethods(unittest.TestCase):
    def test_frangilive_app_cue_methods(self):
        app = FrangiliveApp(
            device_repo=FixtureDeviceRepository(),
            audio_router=MockAudioSystem(),
            audio_engine=MockAudioSystem(),
            auto_save_cues_on_exit=False,
        )
        digitakt = app.device_library.get_instrument("Digitakt")
        main_lr = app.device_library.get_instrument("Main LR")
        app.connect("Digitakt", digitakt.get_default_output().name, "Main LR", main_lr.get_default_input().name)
        cue1 = app.create_cue(name="Track 1")
        self.assertEqual(len(app.cue_list), 1)
        self.assertIs(app.cue_list.live_cue, cue1)

        app.empty_patch()
        self.assertEqual(len(app.patcher.connections), 0)
        self.assertTrue(app.is_live_cue_modified())

        app.go_to_first_cue()
        self.assertEqual(len(app.patcher.connections), 1)

        self.assertIs(app.delete_cue(), cue1)
        self.assertEqual(len(app.cue_list), 0)
        self.assertEqual(len(app.patcher.connections), 0)


if __name__ == "__main__":
    unittest.main()
