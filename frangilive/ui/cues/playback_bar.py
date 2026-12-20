from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QWidget
from pyside6helpers.css import set_style_property

from frangilive.ui import icons
from frangilive.ui.metrics import GUTTER


class PlaybackBar(QWidget):
    """First and Previous, then GO at the bottom, within thumb reach. Buttons act on press: no waiting for release."""

    firstRequested = Signal()
    previousRequested = Signal()
    goRequested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(GUTTER)

        navigation = QHBoxLayout()
        self.first_button = QPushButton("|<", self)
        self.first_button.pressed.connect(self.firstRequested)
        navigation.addWidget(self.first_button, 1)
        self.previous_button = QPushButton("< Previous", self)
        self.previous_button.pressed.connect(self.previousRequested)
        navigation.addWidget(self.previous_button, 2)
        layout.addLayout(navigation)

        self.go_button = QPushButton("GO", self)
        self.go_button.setMinimumHeight(50)
        icons.set_button_icon(self.go_button, "play_button")
        set_style_property(self.go_button, "accent", "1")
        self.go_button.pressed.connect(self.goRequested)
        layout.addWidget(self.go_button)

    def set_state(self, has_cues: bool, has_standby: bool) -> None:
        """GO needs a standby cue; First and Previous need cues."""
        self.go_button.setEnabled(has_standby)
        self.previous_button.setEnabled(has_cues)
        self.first_button.setEnabled(has_cues)

    def set_first_visible(self, visible: bool) -> None:
        self.first_button.setVisible(visible)
