"""Widgets follow the app's change events by themselves: no MainWidget, no manual refresh."""
import unittest

import shiboken6
from PySide6.QtWidgets import QApplication

from frangilive.cues.domain.cue import Cue
from frangilive.cues.domain.cue_action import ApplyAudioPatch, SetTempo
from frangilive.patcher.domain.audio_connection import AudioConnection
from frangilive.ui.cues.cue_editor_widget import CueEditorWidget
from frangilive.ui.cues.cue_list_view import LIVE_ROLE, MODIFIED_ROLE
from frangilive.ui.cues.cue_sidebar import CueSidebar
from frangilive.ui.midi.midi_context_widget import MidiContextWidget
from frangilive.ui.midi.transport_bar import TransportBar
from frangilive.ui.patcher.audio_context_widget import AudioContextWidget
from frangilive.ui.patcher.audio_patch_model import AudioPatchModel
from tests.app_fixtures import add_cue, make_app


class TestWidgetsFollowTheApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app_qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.app = make_app()
        digitakt = self.app.device_library.get_device("Digitakt")
        main_lr = self.app.device_library.get_device("Main LR")
        self.connection = AudioConnection(digitakt, digitakt.get_default_output(), main_lr,
                                          main_lr.get_default_input())
        add_cue(self.app, Cue("Fast", actions=[SetTempo(140), ApplyAudioPatch((self.connection,))]))
        add_cue(self.app, Cue("Empty", actions=[ApplyAudioPatch(())]))
        # Built side by side, connected to nothing but the app
        self.bar = TransportBar(app=self.app)
        self.audio = AudioContextWidget(app=self.app)
        self.midi = MidiContextWidget(app=self.app)
        self.cues = CueSidebar(app=self.app)
        self.editor = CueEditorWidget(app=self.app)

    def test_a_recall_from_the_app_reaches_every_widget(self):
        self.audio.canvas.select(None)
        self.app.go()
        self.assertEqual(self.bar.status_text, "140 BPM stopped")
        self.assertEqual(self.audio.canvas.model.edges(), [AudioPatchModel.edge(self.connection)])
        self.assertTrue(self.cues.cue_list.item(0).data(LIVE_ROLE))
        self.assertEqual(self.editor.cue.name, "Empty")  # Follows standby

        key = self.connection.key
        self.audio.canvas.select(key)
        self.assertTrue(self.audio.wire_panel.delete_button.isEnabled())
        self.app.go()  # Empties the patch: the selected wire is gone
        self.assertIsNone(self.audio.canvas.selected_key)
        self.assertFalse(self.audio.wire_panel.delete_button.isEnabled())

    def test_live_changes_mark_the_live_cue_modified(self):
        self.app.go()
        row = self.cues.cue_list.item(0)
        self.assertFalse(row.data(MODIFIED_ROLE))
        self.app.set_midi_bpm(90)
        self.assertTrue(row.data(MODIFIED_ROLE))
        self.assertEqual(self.bar.status_text, "90 BPM stopped")
        self.app.set_midi_bpm(140)
        self.app.empty_patch()
        self.assertTrue(row.data(MODIFIED_ROLE))

    def test_transport_and_clock_targets(self):
        self.app.start_midi_transport()
        self.assertEqual(self.bar.status_text, "120 BPM playing")
        self.app.connect_midi_clock("Digitakt")
        self.assertEqual([e.target for e in self.midi.canvas.model.edges()], ["Digitakt"])

    def test_cue_edits_from_elsewhere_reach_the_editor(self):
        cue = self.editor.cue
        self.app.rename_cue(cue, "Renamed")
        self.assertEqual(self.editor._name_edit.text(), "Renamed")
        self.app.add_cue_action(cue, SetTempo(90))
        self.assertEqual(self.editor._action_list.count(), 3)

    def test_the_editor_keeps_the_row_it_edits(self):
        row = self.editor.row(0)
        row.steppers["bpm"].plus_button.click()
        self.assertIs(self.editor.row(0), row)  # Not rebuilt: an auto-repeating stepper keeps going
        row.steppers["bpm"].plus_button.click()
        self.assertEqual(self.editor.cue.actions[0], SetTempo(142))
        self.assertIn("Tempo 142", self.cues.cue_list.item(0).text())  # The sidebar follows


class TestSubscriptionLifetime(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app_qt = QApplication.instance() or QApplication([])

    def test_a_deleted_widget_is_unsubscribed(self):
        app = make_app()
        before = len(app.clock_changed)
        bar = TransportBar(app=app)
        self.assertEqual(len(app.clock_changed), before + 1)
        shiboken6.delete(bar)
        self.assertEqual(len(app.clock_changed), before)
        app.set_midi_bpm(100)  # Nothing left to call


if __name__ == "__main__":
    unittest.main()
