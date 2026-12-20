from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QPushButton, QStackedWidget, QVBoxLayout, QWidget

from frangilive.app import FrangiliveApp
from frangilive.ui import icons
from frangilive.ui.cues.cue_editor_widget import AUDIO_EDITOR, CueEditorWidget
from frangilive.ui.cues.cue_sidebar import CueSidebar
from frangilive.ui.metrics import GUTTER
from frangilive.ui.midi.midi_context_widget import MidiContextWidget
from frangilive.ui.midi.transport_bar import TransportBar
from frangilive.ui.patcher.audio_context_widget import AudioContextWidget


class MainWidget(QWidget):
    """
    [ top bar + editor | cue sidebar ]

    The top bar switches the editor between Audio (patcher), MIDI (MIDI clock) and Cue (standby cue's
    actions), and holds the tempo and Start/Stop. The cue sidebar (playback) stays visible in every context.

    Each widget follows the app's change events itself: only UI state (context, edit mode) is wired here.
    """

    AUDIO = 0
    MIDI = 1
    CUE = 2

    def __init__(self, app: FrangiliveApp, parent: QWidget | None = None):
        super().__init__(parent)
        self._app = app

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Same gutters as the cue sidebar: the editor's top edge lines up with the cue list
        editor = QVBoxLayout()
        editor.setContentsMargins(GUTTER, GUTTER, 0, GUTTER)  # The sidebar has its own left gutter
        editor.setSpacing(GUTTER)

        top_bar = QHBoxLayout()
        top_bar.setContentsMargins(0, 0, 0, 0)
        top_bar.setSpacing(GUTTER)
        self._context_buttons = QButtonGroup(self)
        self._context_buttons.setExclusive(True)
        for index, text, icon_name in ((self.AUDIO, "Audio", "volume"), (self.MIDI, "MIDI", "metronome"),
                                       (self.CUE, "Cue", "tasks")):
            button = QPushButton(text)
            icons.set_button_icon(button, icon_name)
            button.setCheckable(True)
            button.setMinimumSize(96, 44)
            self._context_buttons.addButton(button, index)
            top_bar.addWidget(button)
        top_bar.addStretch(1)
        self.transport_bar = TransportBar(app)
        top_bar.addWidget(self.transport_bar)
        editor.addLayout(top_bar)

        self.audio_context = AudioContextWidget(app=app)
        self.midi_context = MidiContextWidget(app=app)
        self.cue_editor_widget = CueEditorWidget(app=app)

        self._stack = QStackedWidget()
        self._stack.addWidget(self.audio_context)
        self._stack.addWidget(self.midi_context)
        self._stack.addWidget(self.cue_editor_widget)
        editor.addWidget(self._stack, stretch=1)
        layout.addLayout(editor, stretch=1)

        self.cue_sidebar = CueSidebar(app=app)
        layout.addWidget(self.cue_sidebar, stretch=0)

        self._context_buttons.idClicked.connect(self.set_context)
        self.cue_sidebar.editModeChanged.connect(self.cue_editor_widget.set_editable)
        self.cue_editor_widget.editorRequested.connect(
            lambda name: self.set_context(self.AUDIO if name == AUDIO_EDITOR else self.MIDI))

        self.set_context(self.AUDIO)

    @property
    def context(self) -> int:
        return self._stack.currentIndex()

    def set_context(self, context: int) -> None:
        self._context_buttons.button(context).setChecked(True)
        self._stack.setCurrentIndex(context)
