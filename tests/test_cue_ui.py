import unittest

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from frangilive.audio.infrastructure.mock_audio_system import MockAudioSystem
from frangilive.cues.domain.cue import Cue, CueColor
from frangilive.cues.domain.cue_action import PATCH_KEY, TEMPO_KEY, ApplyAudioPatch, SetTempo, program_change_key
from frangilive.midi.infrastructure.mock_midi_clock import MockMidiClock
from frangilive.ui.cues.cue_editor_widget import AUDIO_EDITOR, MIDI_EDITOR, CueEditorWidget
from frangilive.ui.cues.cue_list_view import (
    BADGES_ROLE,
    COLOR_ROLE,
    HOLD_ROLE,
    LIVE_ROLE,
    MODIFIED_ROLE,
    STANDBY_ROLE,
    TITLE_ROLE,
)
from frangilive.ui.cues.cue_sidebar import CueSidebar
from frangilive.ui.cues.labels import CueBadges
from frangilive.ui.main_widget import MainWidget
from frangilive.ui.metrics import CUE_SIDEBAR_WIDTH, WIRE_INSPECTOR_WIDTH
from frangilive.ui.patcher.audio_context_widget import AudioContextWidget
from tests.app_fixtures import add_cue, make_app


class _Base(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app_qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.mock_audio = MockAudioSystem()
        self.clock = MockMidiClock()
        self.app = make_app(audio=self.mock_audio, midi_clock=self.clock)

    def connect_digitakt(self):
        digitakt = self.app.device_library.get_device("Digitakt")
        main_lr = self.app.device_library.get_device("Main LR")
        self.app.connect("Digitakt", digitakt.get_default_output().name, "Main LR", main_lr.get_default_input().name)


class TestCueUI(_Base):

    def setUp(self):
        super().setUp()
        self.audio_context = AudioContextWidget(app=self.app)
        self.cue_sidebar = CueSidebar(app=self.app)
        self.cue_sidebar.resize(300, 600)

    def rows(self):
        widget = self.cue_sidebar.cue_list
        return [widget.item(i) for i in range(widget.count())]

    def test_initial_state(self):
        self.assertEqual(len(self.app.cues), 0)
        self.assertEqual(self.cue_sidebar.cue_list.count(), 0)
        self.assertFalse(self.cue_sidebar.playback_bar.go_button.isEnabled())

    def test_new_cue_through_capture_panel(self):
        self.connect_digitakt()
        self.cue_sidebar.edit_bar.new_button.click()
        self.assertEqual(len(self.app.cues), 0)  # Opens the capture toggles first
        self.assertFalse(self.cue_sidebar.capture_dialog.isHidden())
        self.assertEqual(self.cue_sidebar.capture_selection(), [TEMPO_KEY, PATCH_KEY])  # All for a new cue
        self.cue_sidebar.capture_dialog.create_button.click()

        self.assertTrue(self.cue_sidebar.capture_dialog.isHidden())
        self.assertEqual(len(self.app.cues), 1)
        self.assertEqual(self.cue_sidebar.cue_list.count(), 1)
        text = self.rows()[0].text()
        self.assertIn("1. Cue 1", text)
        self.assertIn("Patch 1", text)
        self.assertIn("Tempo 120", text)
        self.assertTrue(text.endswith("(live)"))
        self.assertEqual(self.rows()[0].data(BADGES_ROLE), CueBadges(cables=1, bpm=120.0))

    def test_new_cue_with_unchecked_keys(self):
        self.connect_digitakt()
        self.cue_sidebar.open_capture("new")
        self.cue_sidebar.set_capture_checked(TEMPO_KEY, False)
        self.cue_sidebar.confirm_capture()
        self.assertEqual(self.app.cues[0].state_keys(), [PATCH_KEY])
        self.assertNotIn("Tempo", self.rows()[0].text())
        self.assertIsNone(self.rows()[0].data(BADGES_ROLE).bpm)

    def test_badges(self):
        self.app.send_program_change_to("Digitakt", 1, 3)
        self.app.send_program_change_to("Syntakt", 2, 4)
        self.cue_sidebar.create_new_cue()
        self.assertEqual(self.rows()[0].text(), "1. Cue 1  Patch 0  Tempo 120  PC×2 (live)")
        self.assertEqual(self.rows()[0].data(BADGES_ROLE), CueBadges(cables=0, bpm=120.0, programs=2))

    def test_go_fires_standby_and_rows_show_live_and_standby(self):
        self.connect_digitakt()
        self.cue_sidebar.create_new_cue()
        self.cue_sidebar.empty_patch()
        self.cue_sidebar.create_new_cue()
        self.app.jump_to_cue(0)
        self.cue_sidebar.refresh_cues()

        rows = self.rows()
        self.assertEqual([r.data(LIVE_ROLE) for r in rows], [True, False])
        self.assertEqual([r.data(STANDBY_ROLE) for r in rows], [False, True])
        self.assertTrue(rows[0].text().startswith("1. Cue 1"))
        self.assertTrue(rows[0].text().endswith("(live)"))
        self.assertTrue(self.cue_sidebar.playback_bar.go_button.isEnabled())

        self.cue_sidebar.playback_bar.go_button.click()
        self.assertEqual(self.app.cues.live_index, 1)
        self.assertIsNone(self.app.cues.standby_index)
        self.assertEqual(len(self.app.live.patch.connections), 0)
        self.assertFalse(self.cue_sidebar.playback_bar.go_button.isEnabled())  # End of list

        self.cue_sidebar.playback_bar.previous_button.click()
        self.assertEqual(self.app.cues.live_index, 0)
        self.assertEqual(len(self.app.live.patch.connections), 1)
        self.cue_sidebar.playback_bar.go_button.click()
        self.cue_sidebar.playback_bar.first_button.click()
        self.assertEqual(self.app.cues.live_index, 0)

    def test_tapping_a_row_moves_standby_only(self):
        self.connect_digitakt()
        self.cue_sidebar.create_new_cue()
        self.cue_sidebar.empty_patch()
        self.cue_sidebar.create_new_cue()  # Live: cue 2, empty patch
        standby = []
        self.app.cues_changed.subscribe(lambda: standby.append(self.app.cues.standby_index))

        self.cue_sidebar.cue_list.setCurrentRow(0)
        self.assertEqual(self.app.cues.standby_index, 0)
        self.assertEqual(self.app.cues.live_index, 1)
        self.assertEqual(len(self.app.live.patch.connections), 0)  # Not fired
        self.assertEqual(standby, [0])
        self.assertTrue(self.rows()[0].data(STANDBY_ROLE))

        self.cue_sidebar.go()
        self.assertEqual(self.app.cues.live_index, 0)
        self.assertEqual(len(self.app.live.patch.connections), 1)

    def test_tapping_a_row_keeps_the_scroll_position(self):
        for i in range(30):
            add_cue(self.app, Cue(f"Cue {i + 1}"))
        self.cue_sidebar.show()
        self.cue_sidebar.refresh_cues()
        list_widget = self.cue_sidebar.cue_list
        scroll_bar = list_widget.verticalScrollBar()
        self.assertGreater(scroll_bar.maximum(), 0)
        scroll_bar.setValue(scroll_bar.maximum() // 2)
        position = scroll_bar.value()

        item = list_widget.itemAt(list_widget.viewport().rect().center())
        QTest.mouseClick(list_widget.viewport(), Qt.MouseButton.LeftButton,
                         pos=list_widget.visualItemRect(item).center())
        self.assertEqual(self.app.cues.standby_index, list_widget.row(item))
        self.assertEqual(scroll_bar.value(), position)

    def test_go_scrolls_standby_into_view(self):
        for i in range(30):
            add_cue(self.app, Cue(f"Cue {i + 1}"))
        self.cue_sidebar.show()
        self.cue_sidebar.refresh_cues()
        self.cue_sidebar.select_cue(28)
        self.cue_sidebar.go()
        list_widget = self.cue_sidebar.cue_list
        self.assertTrue(list_widget.viewport().rect().intersects(list_widget.visualItemRect(list_widget.item(29))))

    def test_marks_have_their_own_column(self):
        add_cue(self.app, Cue("A"))
        add_cue(self.app, Cue("B"))
        self.cue_sidebar.go()
        rows = self.rows()
        self.assertEqual([r.data(LIVE_ROLE) for r in rows], [True, False])
        self.assertEqual([r.data(MODIFIED_ROLE) for r in rows], [False, False])
        self.assertEqual([r.data(TITLE_ROLE) for r in rows], ["1. A", "2. B"])

    def test_playback_buttons_act_on_press(self):
        self.cue_sidebar.show()
        for _ in range(3):
            add_cue(self.app, Cue("Cue"))
        self.cue_sidebar.refresh_cues()
        for button, expected in ((self.cue_sidebar.playback_bar.go_button, 0),
                                 (self.cue_sidebar.playback_bar.go_button, 1),
                                 (self.cue_sidebar.playback_bar.previous_button, 0),
                                 (self.cue_sidebar.playback_bar.first_button, 0)):
            QTest.mousePress(button, Qt.MouseButton.LeftButton)
            self.assertEqual(self.app.cues.live_index, expected)
            QTest.mouseRelease(button, Qt.MouseButton.LeftButton)
            self.assertEqual(self.app.cues.live_index, expected)

    def _row_center(self, row):
        list_widget = self.cue_sidebar.cue_list
        return list_widget.visualItemRect(list_widget.item(row)).center()

    def test_long_press_on_a_row_fires_it(self):
        for name in ("A", "B", "C"):
            add_cue(self.app, Cue(name))
        self.cue_sidebar.show()
        self.cue_sidebar.refresh_cues()
        self.cue_sidebar.cue_list.hold.animation.setDuration(50)
        live = []
        self.app.live_changed.subscribe(lambda: live.append(self.app.cues.live_index))
        viewport = self.cue_sidebar.cue_list.viewport()

        QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=self._row_center(2))
        self.assertEqual(self.app.cues.standby_index, 2)  # The tap itself only moves standby
        self.assertIsNone(self.app.cues.live_index)
        QTest.qWait(150)
        self.assertEqual(self.app.cues.live_index, 2)
        self.assertEqual(live, [2])
        QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=self._row_center(2))
        self.assertEqual(self.app.cues.live_index, 2)
        self.assertFalse(self.rows()[2].data(HOLD_ROLE))

    def test_short_tap_or_drag_does_not_fire(self):
        for name in ("A", "B"):
            add_cue(self.app, Cue(name))
        self.cue_sidebar.show()
        self.cue_sidebar.refresh_cues()
        self.cue_sidebar.cue_list.hold.animation.setDuration(100)
        viewport = self.cue_sidebar.cue_list.viewport()

        QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=self._row_center(1))
        QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=self._row_center(1))
        QTest.qWait(200)
        self.assertIsNone(self.app.cues.live_index)

        QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=self._row_center(0))
        QTest.mouseMove(viewport, self._row_center(1))
        QTest.qWait(200)
        self.assertIsNone(self.app.cues.live_index)

    def test_save_captures_selected_keys_into_live_cue(self):
        self.cue_sidebar.create_new_cue([PATCH_KEY])
        cue = self.app.cues.live_cue
        self.connect_digitakt()  # The sidebar follows the app's patch_changed
        self.assertTrue(self.rows()[0].data(MODIFIED_ROLE))
        self.assertIn("(live, modified)", self.rows()[0].text())
        self.app.set_midi_bpm(90)

        self.cue_sidebar.edit_bar.save_button.click()
        self.assertTrue(self.cue_sidebar.capture_dialog.create_button.isHidden())
        self.assertFalse(self.cue_sidebar.capture_dialog.overwrite_button.isHidden())
        self.assertEqual(self.cue_sidebar.capture_selection(), [PATCH_KEY])  # What the cue already stores
        self.assertIn("Save into 1. Cue 1", self.cue_sidebar.capture_dialog.title_label.text())
        self.cue_sidebar.confirm_capture()

        self.assertEqual(len(cue.patch.connections), 1)
        self.assertIsNone(cue.tempo)
        self.assertFalse(self.rows()[0].data(MODIFIED_ROLE))

        self.cue_sidebar.open_capture("save")
        self.cue_sidebar.set_capture_checked(TEMPO_KEY, True)
        self.cue_sidebar.confirm_capture()
        self.assertEqual(cue.tempo.bpm, 90.0)

    def test_save_without_live_cue_creates_one(self):
        self.cue_sidebar.open_capture("save")
        self.assertFalse(self.cue_sidebar.capture_dialog.create_button.isHidden())
        self.cue_sidebar.confirm_capture()
        self.assertEqual(len(self.app.cues), 1)

    def test_row_shows_cue_color(self):
        self.cue_sidebar.create_new_cue()
        self.assertIsNone(self.rows()[0].data(COLOR_ROLE))
        self.app.set_cue_color(self.app.cues[0], CueColor.GREEN)
        self.cue_sidebar.refresh_cues()
        self.assertEqual(self.rows()[0].data(COLOR_ROLE), CueColor.GREEN)

    def test_cancel_capture(self):
        self.cue_sidebar.open_capture("new")
        self.cue_sidebar.capture_dialog.cancel_button.click()
        self.assertTrue(self.cue_sidebar.capture_dialog.isHidden())
        self.assertFalse(self.cue_sidebar.edit_bar.isHidden())
        self.assertEqual(len(self.app.cues), 0)

    def test_delete_cue(self):
        self.connect_digitakt()
        self.cue_sidebar.create_new_cue()
        self.cue_sidebar.empty_patch()
        self.cue_sidebar.create_new_cue()
        self.assertEqual(self.app.cues.live_index, 1)

        # Live cue at the end of the list: it is the one deleted, the previous cue is recalled
        self.cue_sidebar.delete_cue()
        self.assertEqual(len(self.app.cues), 1)
        self.assertEqual(self.app.cues.live_index, 0)
        self.assertEqual(self.cue_sidebar.cue_list.count(), 1)
        self.assertEqual(len(self.app.live.patch.connections), 1)

        self.cue_sidebar.delete_cue()
        self.assertEqual(len(self.app.cues), 0)
        self.assertIsNone(self.app.cues.live_index)
        self.assertEqual(self.cue_sidebar.cue_list.count(), 0)
        self.assertEqual(len(self.app.live.patch.connections), 0)

    def test_delete_targets_standby(self):
        for name in ("A", "B", "C"):
            add_cue(self.app, Cue(name))
        self.cue_sidebar.go()
        self.cue_sidebar.select_cue(2)
        self.cue_sidebar.delete_cue()
        self.assertEqual([c.name for c in self.app.cues], ["A", "B"])
        self.assertEqual(self.app.cues.live_index, 0)

    def test_empty_patch_clears_connections(self):
        self.connect_digitakt()
        self.assertEqual(len(self.app.live.patch.connections), 1)
        self.cue_sidebar.empty_patch()
        self.assertEqual(len(self.app.live.patch.connections), 0)

    def test_delete_button_hold_and_release_only_deletes_one_cue(self):
        for _ in range(3):
            self.cue_sidebar.create_new_cue()
        self.assertEqual(len(self.app.cues), 3)
        self.assertEqual(self.app.cues.live_index, 2)

        self.cue_sidebar.edit_bar.delete_button.animation.setDuration(50)
        QTest.mousePress(self.cue_sidebar.edit_bar.delete_button, Qt.MouseButton.LeftButton)
        QTest.qWait(100)
        QTest.mouseRelease(self.cue_sidebar.edit_bar.delete_button, Qt.MouseButton.LeftButton)
        QTest.qWait(50)

        self.assertEqual(len(self.app.cues), 2)
        self.assertEqual(self.app.cues.live_index, 1)

    def test_show_mode_hides_edit_controls(self):
        self.cue_sidebar.show()
        modes = []
        self.cue_sidebar.editModeChanged.connect(modes.append)
        self.cue_sidebar.open_capture("new")
        self.cue_sidebar.edit_mode_button.click()

        self.assertFalse(self.cue_sidebar.edit_mode)
        self.assertEqual(modes, [False])
        for hidden in (self.cue_sidebar.edit_bar.new_button, self.cue_sidebar.edit_bar.save_button, self.cue_sidebar.edit_bar.delete_button,
                       self.cue_sidebar.edit_bar.empty_button, self.cue_sidebar.capture_dialog, self.cue_sidebar.playback_bar.first_button):
            self.assertFalse(hidden.isVisible())
        for shown in (self.cue_sidebar.playback_bar.go_button, self.cue_sidebar.playback_bar.previous_button, self.cue_sidebar.cue_list):
            self.assertTrue(shown.isVisible())
        self.cue_sidebar.open_capture("new")
        self.assertFalse(self.cue_sidebar.capture_dialog.isVisible())

        self.cue_sidebar.set_edit_mode(True)
        self.assertTrue(self.cue_sidebar.edit_bar.new_button.isVisible())
        self.assertEqual(modes, [False, True])

    def test_show_mode_still_plays(self):
        for name in ("A", "B"):
            add_cue(self.app, Cue(name))
        self.cue_sidebar.refresh_cues()
        self.cue_sidebar.set_edit_mode(False)
        self.cue_sidebar.cue_list.setCurrentRow(1)
        self.cue_sidebar.playback_bar.go_button.click()
        self.assertEqual(self.app.cues.live_index, 1)


class TestCueEditorUI(_Base):

    def setUp(self):
        super().setUp()
        add_cue(self.app, Cue("Verse", actions=[ApplyAudioPatch(()), SetTempo(100)]))
        add_cue(self.app, Cue("Chorus"))
        self.editor = CueEditorWidget(app=self.app)
        self.editor.resize(700, 500)
        self.changes = []
        self.app.cues_changed.subscribe(lambda: self.changes.append(True))

    def test_follows_standby(self):
        self.assertEqual(self.editor.cue.name, "Verse")
        self.assertEqual(self.editor._action_list.count(), 2)
        self.app.select_cue(1)
        self.editor.refresh()
        self.assertEqual(self.editor.cue.name, "Chorus")
        self.assertEqual(self.editor._action_list.count(), 0)

    def test_inline_tempo_and_program_edits(self):
        tempo_row = self.editor.row(1)
        tempo_row.steppers["bpm"].plus_button.click()
        self.assertEqual(self.editor.cue.actions[1], SetTempo(101))
        self.assertEqual(len(self.changes), 1)

        self.app.send_program_change_to("Digitakt", 1, 7)
        self.editor.add_program_change("Digitakt")
        action = self.editor.cue.actions[2]
        self.assertEqual((action.device.name, action.channel, action.program), ("Digitakt", 1, 7))
        row = self.editor.row(2)
        row.steppers["program"].plus_button.click()
        row.steppers["channel"].plus_button.click()
        action = self.editor.cue.actions[2]
        self.assertEqual((action.channel, action.program), (2, 8))
        self.assertEqual(self.clock.program_changes, [("Elektron Digitakt MIDI", 1, 7)])  # Editing sends nothing

    def test_tempo_value_opens_dial_and_edits_cue(self):
        self.editor.show()
        tempo_row = self.editor.row(1)
        QTest.mouseClick(tempo_row.steppers["bpm"]._label, Qt.MouseButton.LeftButton)

        popup = tempo_row.steppers["bpm"].dial_popup
        self.assertTrue(popup.isVisible())
        self.assertEqual(popup.dial.value(), 100)
        popup.dial.setValue(107)
        self.assertEqual(self.editor.cue.actions[1], SetTempo(107))
        self.assertEqual(self.clock.bpm, 120.0)
        self.assertEqual(len(self.changes), 1)
        popup.close()
        self.editor.close()

    def test_program_and_channel_values_open_dials(self):
        self.editor.add_program_change("Digitakt")
        self.editor.show()
        row = self.editor.row(2)
        QTest.mouseClick(row.steppers["channel"]._label, Qt.MouseButton.LeftButton)
        channel_popup = row.steppers["channel"].dial_popup  # 16 values: more than DIAL_MIN_RANGE
        self.assertTrue(channel_popup.isVisible())
        self.assertEqual((channel_popup.dial.minimum(), channel_popup.dial.maximum()), (1, 16))
        channel_popup.close()
        QTest.mouseClick(row.steppers["program"]._label, Qt.MouseButton.LeftButton)
        popup = row.steppers["program"].dial_popup
        self.assertTrue(popup.isVisible())
        self.assertEqual((popup.dial.minimum(), popup.dial.maximum()), (0, 127))
        popup.dial.setValue(42)
        self.assertEqual(self.editor.cue.actions[2].program, 42)
        self.assertEqual(popup.value_label.text(), "PC 42")
        popup.close()
        self.editor.close()

    def test_read_only_tempo_does_not_open_dial(self):
        self.editor.set_editable(False)
        self.editor.show()
        stepper = self.editor.row(1).steppers["bpm"]
        QTest.mouseClick(stepper._label, Qt.MouseButton.LeftButton)
        self.assertIsNone(stepper.dial_popup)
        self.editor.close()

    def test_program_change_uses_clock_channel(self):
        self.app.connect_midi_clock("Big Sky")
        self.app.set_midi_channel("Big Sky", 5)
        self.editor.add_program_change("Big Sky")
        self.assertEqual(self.editor.cue.actions[-1].state_key(), program_change_key("Big Sky", 5))

    def test_add_remove_move_and_duplicate_warning(self):
        self.assertEqual(self.editor.warning_text, "")
        self.editor.add_action(SetTempo(90))
        self.assertIn("Tempo", self.editor.warning_text)
        self.assertIn("last one wins", self.editor.warning_text)
        self.assertEqual(self.editor._action_list.count(), 3)

        self.editor.move_action(2, 0)
        self.assertEqual(self.editor.cue.actions[0], SetTempo(90))
        self.assertEqual(self.editor.cue.tempo, SetTempo(100))

        self.editor.row(0).remove_button.click()
        self.assertEqual(self.editor.cue.actions, [ApplyAudioPatch(()), SetTempo(100)])
        self.assertEqual(self.editor.warning_text, "")
        self.assertEqual(len(self.changes), 3)

    def test_drag_reorder_moves_the_action(self):
        model = self.editor._action_list.model()
        model.moveRow(model.index(0, 0).parent(), 0, model.index(0, 0).parent(), 2)
        self.assertEqual(self.editor.cue.actions, [SetTempo(100), ApplyAudioPatch(())])
        QTest.qWait(10)
        self.assertEqual(self.editor._action_list.count(), 2)

    def test_tapping_an_action_requests_its_editor(self):
        requested = []
        self.editor.editorRequested.connect(requested.append)
        self.editor.row(0).summary_button.click()
        self.editor.row(1).summary_button.click()
        self.assertEqual(requested, [AUDIO_EDITOR, MIDI_EDITOR])

    def test_rename(self):
        self.editor._name_edit.setText("Bridge")
        self.editor._name_edit.editingFinished.emit()
        self.assertEqual(self.app.cues[0].name, "Bridge")

    def test_color(self):
        self.editor._color_button.click()
        self.assertTrue(self.editor.color_popup.buttons[None].isChecked())
        self.editor.color_popup.buttons[CueColor.ORANGE].click()
        self.assertFalse(self.editor.color_popup.isVisible())
        self.assertIs(self.app.cues[0].color, CueColor.ORANGE)
        self.assertEqual(len(self.changes), 1)
        self.editor.color_popup.buttons[None].click()
        self.assertIsNone(self.app.cues[0].color)

    def test_read_only_in_show_mode(self):
        self.editor.set_editable(False)
        self.assertFalse(self.editor._color_button.isEnabled())
        self.editor.set_color(CueColor.RED)
        self.assertIsNone(self.app.cues[0].color)
        self.assertFalse(self.editor._add_button.isEnabled())
        self.assertFalse(self.editor._name_edit.isEnabled())
        self.assertTrue(self.editor.row(0).remove_button.isHidden())
        self.assertFalse(self.editor.row(1).steppers["bpm"].isEnabled())
        self.editor.add_action(SetTempo(90))
        self.editor.remove_action(0)
        self.editor.move_action(0, 1)
        self.assertEqual(len(self.editor.cue.actions), 2)
        self.assertEqual(self.changes, [])


class TestMainWidgetCues(_Base):

    def setUp(self):
        super().setUp()
        self.main = MainWidget(app=self.app)
        self.main.resize(1024, 600)
        self.main.show()

    def tearDown(self):
        self.main.close()

    def test_cue_sidebar_visible_in_every_context(self):
        for context in (MainWidget.AUDIO, MainWidget.MIDI, MainWidget.CUE):
            self.main._context_buttons.button(context).click()
            self.assertEqual(self.main.context, context)
            self.assertTrue(self.main.cue_sidebar.isVisible())

    def test_panel_widths_stay_fixed_across_contexts_and_modes(self):
        for context in (MainWidget.AUDIO, MainWidget.MIDI, MainWidget.CUE):
            self.main.set_context(context)
            for editable in (True, False):
                self.main.cue_sidebar.set_edit_mode(editable)
                self.assertEqual(self.main.audio_context.wire_panel.width(), WIRE_INSPECTOR_WIDTH)
                self.assertEqual(self.main.midi_context.wire_panel.width(), WIRE_INSPECTOR_WIDTH)
                self.assertEqual(self.main.cue_sidebar.width(), CUE_SIDEBAR_WIDTH)

    def test_transport_bar_follows_cues(self):
        bar = self.main.transport_bar
        self.assertEqual(bar.status_text, "120 BPM stopped")
        add_cue(self.app, Cue("Fast", actions=[SetTempo(140)]))
        self.main.cue_sidebar.refresh_cues()
        self.main.cue_sidebar.go()
        self.assertEqual(bar.status_text, "140 BPM stopped")
        self.assertEqual(self.app.midi_clock.bpm, 120.0)  # Recalled: not the project tempo
        bar.play_button.click()
        self.assertEqual(bar.status_text, "140 BPM playing")
        for context in (MainWidget.AUDIO, MainWidget.MIDI, MainWidget.CUE):
            self.main.set_context(context)
            self.assertTrue(bar.isVisible())

    def test_editor_follows_standby_and_opens_editors(self):
        add_cue(self.app, Cue("A", actions=[ApplyAudioPatch(())]))
        add_cue(self.app, Cue("B", actions=[SetTempo(90)]))
        self.main.cue_sidebar.refresh_cues()
        self.main.cue_sidebar.select_cue(1)
        self.assertEqual(self.main.cue_editor_widget.cue.name, "B")
        self.main.set_context(MainWidget.CUE)
        self.main.cue_editor_widget.row(0).summary_button.click()
        self.assertEqual(self.main.context, MainWidget.MIDI)

    def test_show_mode_makes_editor_read_only(self):
        add_cue(self.app, Cue("A"))
        self.main.cue_sidebar.refresh_cues()
        self.main.cue_sidebar.set_edit_mode(False)
        self.assertFalse(self.main.cue_editor_widget._add_button.isEnabled())
        self.main.cue_sidebar.set_edit_mode(True)
        self.assertTrue(self.main.cue_editor_widget._add_button.isEnabled())

    def test_editing_actions_refreshes_badges(self):
        add_cue(self.app, Cue("A"))
        self.main.cue_sidebar.refresh_cues()
        self.main.cue_editor_widget.refresh()
        self.main.cue_editor_widget.add_action(SetTempo(77))
        self.assertIn("Tempo 77", self.main.cue_sidebar.cue_list.item(0).text())

    def test_midi_changes_refresh_modified_marker(self):
        add_cue(self.app, Cue("A", actions=[SetTempo(120)]))
        self.main.cue_sidebar.go()
        self.assertFalse(self.main.cue_sidebar.cue_list.item(0).data(MODIFIED_ROLE))
        self.main.transport_bar.bpm_stepper.plus_button.click()
        self.assertTrue(self.main.cue_sidebar.cue_list.item(0).data(MODIFIED_ROLE))
        self.assertEqual(self.app.live.bpm, 121.0)


if __name__ == "__main__":
    unittest.main()
