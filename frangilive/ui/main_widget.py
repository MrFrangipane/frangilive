from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QPushButton, QStackedWidget, QVBoxLayout, QWidget

from frangilive.app import FrangiliveApp
from frangilive.ui.cues.cue_widget import CueWidget
from frangilive.ui.midi.midi_clock_widget import MidiClockWidget
from frangilive.ui.patcher.patcher_widget import PatcherWidget


class MainWidget(QWidget):
    """Top row switches between the audio context (patcher + cues) and the MIDI context (MIDI clock)."""

    AUDIO = 0
    MIDI = 1

    def __init__(self, app: FrangiliveApp, parent: QWidget | None = None):
        super().__init__(parent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(8, 8, 8, 0)
        self._context_buttons = QButtonGroup(self)
        self._context_buttons.setExclusive(True)
        for index, text in ((self.AUDIO, "Audio"), (self.MIDI, "MIDI")):
            button = QPushButton(text)
            button.setCheckable(True)
            button.setMinimumHeight(44)
            self._context_buttons.addButton(button, index)
            top_row.addWidget(button)
        layout.addLayout(top_row)

        audio_page = QWidget()
        audio_layout = QHBoxLayout(audio_page)
        audio_layout.setContentsMargins(0, 0, 0, 0)
        audio_layout.setSpacing(0)
        self.patcher_widget = PatcherWidget(app=app)
        self.cue_widget = CueWidget(app=app, patcher_widget=self.patcher_widget)
        audio_layout.addWidget(self.patcher_widget, stretch=1)
        audio_layout.addWidget(self.cue_widget, stretch=0)

        self.midi_clock_widget = MidiClockWidget(app=app)

        self._stack = QStackedWidget()
        self._stack.addWidget(audio_page)
        self._stack.addWidget(self.midi_clock_widget)
        layout.addWidget(self._stack, stretch=1)

        self._context_buttons.idClicked.connect(self.set_context)
        self.set_context(self.AUDIO)

    @property
    def context(self) -> int:
        return self._stack.currentIndex()

    def set_context(self, context: int) -> None:
        self._context_buttons.button(context).setChecked(True)
        self._stack.setCurrentIndex(context)
