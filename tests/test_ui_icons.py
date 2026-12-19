import os
import unittest
from pathlib import Path

from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import QApplication

from frangilive.app import FrangiliveApp
from frangilive.audio.infrastructure.mock_audio_system import MockAudioSystem
from frangilive.cues.domain.cue import Cue
from frangilive.cues.domain.cue_action import SetTempo
from frangilive.devices.infrastructure.json_device_repository import JsonDeviceRepository
from frangilive.midi.infrastructure.mock_midi_clock import MockMidiClock
from frangilive.ui.cues.badges import ICON_GAP, ICON_SIZE, BadgeColumns
from frangilive.ui.cues.labels import CueBadges
from frangilive.ui.main_widget import MainWidget

os.environ["QT_QPA_PLATFORM"] = "offscreen"

_UI_SOURCES = Path(__file__).parent.parent / "frangilive" / "ui"


class TestNoFontDependentGlyphs(unittest.TestCase):

    def test_ui_code_has_no_symbols_or_emoji(self):
        """Shapes, symbols and emoji need fonts a Raspberry Pi may not have: the UI uses icons instead"""
        found = []
        for path in sorted(_UI_SOURCES.rglob("*.py")):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                glyphs = [c for c in line if ord(c) >= 0x2500]  # Box drawing, shapes, symbols, dingbats, emoji
                if glyphs:
                    found.append(f"{path.relative_to(_UI_SOURCES)}:{number} {' '.join(glyphs)}")
        self.assertEqual(found, [])


class TestBadgeColumns(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app_qt = QApplication.instance() or QApplication([])

    def test_columns_fit_the_widest_value_and_hide_unused(self):
        metrics = QFontMetrics(QFont())
        columns = BadgeColumns.fitting(metrics, [CueBadges(cables=3, bpm=90), CueBadges(cables=12)])
        cables, bpm, programs = columns.widths
        self.assertEqual(cables, ICON_SIZE + ICON_GAP + metrics.horizontalAdvance("12"))
        self.assertEqual(bpm, ICON_SIZE + ICON_GAP + metrics.horizontalAdvance("90"))
        self.assertEqual(programs, 0)  # No cue sends programs

    def test_no_badges_take_no_width(self):
        self.assertEqual(BadgeColumns.fitting(QFontMetrics(QFont()), [CueBadges()]).width, 0)


class TestIconsPaint(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app_qt = QApplication.instance() or QApplication([])

    def setUp(self):
        mock_audio = MockAudioSystem()
        self.app = FrangiliveApp(
            device_repo=JsonDeviceRepository(),
            audio_router=mock_audio,
            audio_engine=mock_audio,
            auto_save_cues_on_exit=False,
            midi_clock=MockMidiClock(),
        )
        self.main = MainWidget(app=self.app)
        self.main.resize(1280, 720)

    def test_buttons_have_icons(self):
        cues = self.main.cue_widget
        for button in (cues._btn_save, cues._btn_capture_overwrite, cues._btn_new, cues._btn_capture_create,
                       cues._btn_delete, cues._btn_empty, cues._btn_edit_mode, self.main.transport_bar.play_button):
            self.assertFalse(button.icon().isNull(), button.text())
            self.assertFalse(button.icon().pixmap(20).isNull(), button.text())

    def test_cue_rows_and_clock_node_paint(self):
        self.app.cue_list.add_cue(Cue("A", actions=[SetTempo(120)]))
        self.app.cue_list.add_cue(Cue("B"))
        self.main.cue_widget.go()
        self.main.transport_bar.bpm_stepper.plus_button.click()  # Live cue modified: dot drawn
        self.main.transport_bar.play_button.click()  # Clock node shows the play icon
        self.main.show()
        self.assertFalse(self.main.cue_widget.grab().isNull())
        self.assertFalse(self.main.midi_clock_widget.grab().isNull())
        self.main.cue_editor_widget.refresh()
        self.assertFalse(self.main.cue_editor_widget.grab().isNull())


if __name__ == "__main__":
    unittest.main()
