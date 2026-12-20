import unittest
from unittest.mock import patch

from frangilive.cues.domain.cue_action import PATCH_KEY, TEMPO_KEY, SendMidiProgramChange, SetTempo
from frangilive.cues.domain.live_actions import live_actions
from frangilive.live.domain.live_state import LiveState, ProgramSent
from frangilive.midi.application.manage_midi_clock import ManageMidiClockUseCase
from frangilive.midi.domain.midi_clock import MidiClock
from frangilive.midi.infrastructure.mock_midi_clock import MockMidiClock
from frangilive.patcher.domain.patch import Patch
from tests.device_fixtures import FixtureDeviceRepository


class TestLiveState(unittest.TestCase):
    def setUp(self):
        self.library = FixtureDeviceRepository().load_library()
        self.digitakt = self.library.get_device("Digitakt")
        self.usb = self.digitakt.midi_inputs[0]

    def test_last_program_per_device_channel_and_port(self):
        live = LiveState()
        self.assertIsNone(live.last_program("Digitakt", 1))
        live.record_program(ProgramSent(self.digitakt, self.usb, 1, 5))
        live.record_program(ProgramSent(self.digitakt, self.usb, 1, 7))  # Replaces: same channel
        self.assertEqual(live.last_program("Digitakt", 1), 7)
        self.assertEqual(live.last_program("Digitakt", 1, self.usb.name), 7)
        self.assertIsNone(live.last_program("Digitakt", 1, "Another port"))
        self.assertIsNone(live.last_program("Digitakt", 2))

    def test_live_actions(self):
        live = LiveState(bpm=97.0)
        self.assertEqual(set(live_actions(live)), {TEMPO_KEY, PATCH_KEY})
        self.assertEqual(live_actions(live)[TEMPO_KEY], SetTempo(97.0))
        self.assertEqual(live_actions(live)[PATCH_KEY].connections, ())
        live.record_program(ProgramSent(self.digitakt, self.usb, 3, 9))
        self.assertEqual(live_actions(live)[("pc", "Digitakt", 3)], SendMidiProgramChange(self.digitakt, self.usb, 3, 9))
        self.assertIsInstance(LiveState().patch, Patch)


class TestLiveStateFollowsTheOutputs(unittest.TestCase):
    """The live state changes only once the gateway accepted the change."""

    def setUp(self):
        self.library = FixtureDeviceRepository().load_library()
        self.gateway = MockMidiClock()
        self.live = LiveState()
        self.midi = ManageMidiClockUseCase(self.gateway, MidiClock(bpm=110.0), self.live, self.library)

    def test_project_tempo_becomes_live_tempo(self):
        self.assertEqual(self.live.bpm, 110.0)

    def test_failed_tempo_keeps_live_and_project_tempo(self):
        with patch.object(self.gateway, "set_bpm", side_effect=RuntimeError("ERR")):
            with self.assertRaises(RuntimeError):
                self.midi.set_bpm(150.0)
        self.assertEqual((self.live.bpm, self.midi.midi_clock.bpm), (110.0, 110.0))

    def test_failed_transport_keeps_state(self):
        with patch.object(self.gateway, "start_transport", side_effect=RuntimeError("ERR")):
            with self.assertRaises(RuntimeError):
                self.midi.start()
        self.assertFalse(self.live.playing)

    def test_failed_program_change_is_not_recorded(self):
        with patch.object(self.gateway, "program_change", side_effect=RuntimeError("ERR")):
            with self.assertRaises(RuntimeError):
                self.midi.send_program_change_to("Digitakt", 1, 5)
        self.assertEqual(self.live.programs, {})


if __name__ == "__main__":
    unittest.main()
