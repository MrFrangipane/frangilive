from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget
from pyside6helpers.css import set_style_property

from frangilive.app import FrangiliveApp
from frangilive.midi.domain.midi_clock import MAX_BPM, MIN_BPM
from frangilive.ui import icons
from frangilive.ui.app_events import subscribe
from frangilive.ui.widgets import Stepper
from frangilive.ui.widgets.stepper import BUTTON_HEIGHT


class TransportBar(QWidget):
    """
    Tempo [-] 120 BPM [+] and Start/Stop, for the top bar: reachable from every context.
    Tapping the tempo value opens a big dial. A tempo set here is the project tempo (saved). Shows the live
    tempo, following the app's clock_changed (a cue recall included).
    """

    def __init__(self, app: FrangiliveApp, parent: QWidget | None = None):
        super().__init__(parent)
        self._app = app
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.bpm_stepper = Stepper("{} BPM", int(MIN_BPM), int(MAX_BPM))
        self.bpm_stepper.setFixedWidth(200)
        self.bpm_stepper.valueChanged.connect(self._set_bpm)
        layout.addWidget(self.bpm_stepper)

        # Far right, away from the context buttons
        self.play_button = QPushButton()
        self.play_button.setCheckable(True)
        set_style_property(self.play_button, "accent", "1")
        self.play_button.setMinimumSize(104, BUTTON_HEIGHT)
        self.play_button.clicked.connect(self._toggle_transport)
        layout.addWidget(self.play_button)
        self.sync()
        subscribe(self, app.clock_changed, self.sync)

    def sync(self) -> None:
        playing = self._app.live.playing
        self.bpm_stepper.setValue(round(self._app.live.bpm))
        with QSignalBlocker(self.play_button):
            self.play_button.setChecked(playing)
            self.play_button.setText("Stop" if playing else "Start")
            icons.set_button_icon(self.play_button, "stop" if playing else "play_button")

    def _toggle_transport(self) -> None:
        if self._app.live.playing:
            self._app.stop_midi_transport()
        else:
            self._app.start_midi_transport()

    def _set_bpm(self, bpm: int) -> None:
        self._app.set_midi_bpm(bpm)

    @property
    def status_text(self) -> str:
        return f"{self.bpm_stepper.value()} BPM {'playing' if self.play_button.isChecked() else 'stopped'}"
