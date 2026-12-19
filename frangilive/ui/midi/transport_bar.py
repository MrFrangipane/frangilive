from PySide6.QtCore import QPoint, QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import QDial, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from pyside6helpers.css import set_style_property

from frangilive.app import FrangiliveApp
from frangilive.midi.domain.midi_clock import MAX_BPM, MIN_BPM
from frangilive.ui import icons
from frangilive.ui.widgets import Stepper
from frangilive.ui.widgets.stepper import BUTTON_HEIGHT

_DIAL_SIZE = 200


class _TempoDialPopup(QFrame):
    """Big tempo dial below the tempo value. Tapping outside closes it."""
    valueChanged = Signal(int)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent, Qt.WindowType.Popup)
        set_style_property(self, "role", "popup")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)  # The popup role pads
        self.value_label = QLabel()
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        set_style_property(self.value_label, "role", "value")
        layout.addWidget(self.value_label)
        self.dial = QDial()
        self.dial.setRange(int(MIN_BPM), int(MAX_BPM))
        self.dial.setNotchesVisible(True)
        self.dial.setFixedSize(_DIAL_SIZE, _DIAL_SIZE)
        self.dial.valueChanged.connect(self._on_dial)
        layout.addWidget(self.dial)

    def set_value(self, bpm: int) -> None:
        with QSignalBlocker(self.dial):
            self.dial.setValue(bpm)
        self.value_label.setText(f"{bpm} BPM")

    def _on_dial(self, bpm: int) -> None:
        self.value_label.setText(f"{bpm} BPM")
        self.valueChanged.emit(bpm)

    def show_below(self, anchor: QWidget) -> None:
        """Centered under the anchor, kept on its screen."""
        self.adjustSize()
        bottom_center = anchor.mapToGlobal(QPoint(anchor.width() // 2, anchor.height()))
        position = QPoint(bottom_center.x() - self.width() // 2, bottom_center.y() + 4)
        screen = anchor.screen()
        if screen is not None:
            available = screen.availableGeometry()
            position.setX(max(available.left(), min(position.x(), available.right() - self.width())))
        self.move(position)
        self.show()


class TransportBar(QWidget):
    """
    Tempo [-] 120 BPM [+] and Start/Stop, for the top bar: reachable from every context.
    Tapping the tempo value opens a big dial. A tempo set here is the project tempo (saved); call sync()
    after a cue recalls one.
    """
    changed = Signal()

    def __init__(self, app: FrangiliveApp, parent: QWidget | None = None):
        super().__init__(parent)
        self._app = app
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.bpm_stepper = Stepper("{} BPM", int(MIN_BPM), int(MAX_BPM))
        self.bpm_stepper.setFixedWidth(200)
        self.bpm_stepper.valueChanged.connect(self._set_bpm)
        self.bpm_stepper.valueClicked.connect(self.show_dial)
        layout.addWidget(self.bpm_stepper)

        self.dial_popup = _TempoDialPopup(self)
        self.dial_popup.valueChanged.connect(self._set_bpm_from_dial)

        # Far right, away from the context buttons
        self.play_button = QPushButton()
        self.play_button.setCheckable(True)
        set_style_property(self.play_button, "accent", "1")
        self.play_button.setMinimumSize(104, BUTTON_HEIGHT)
        self.play_button.clicked.connect(self._toggle_transport)
        layout.addWidget(self.play_button)
        self.sync()

    def sync(self) -> None:
        clock = self._app.manage_midi_clock
        self.bpm_stepper.setValue(round(clock.bpm))
        self.dial_popup.set_value(round(clock.bpm))
        with QSignalBlocker(self.play_button):
            self.play_button.setChecked(clock.playing)
            self.play_button.setText("Stop" if clock.playing else "Start")
            icons.set_button_icon(self.play_button, "stop" if clock.playing else "play_button")

    def show_dial(self) -> None:
        self.dial_popup.set_value(self.bpm_stepper.value())
        self.dial_popup.show_below(self.bpm_stepper)

    def _toggle_transport(self) -> None:
        if self._app.manage_midi_clock.playing:
            self._app.stop_midi_transport()
        else:
            self._app.start_midi_transport()
        self.sync()
        self.changed.emit()

    def _set_bpm(self, bpm: int) -> None:
        self._app.set_midi_bpm(bpm)
        self.dial_popup.set_value(bpm)
        self.changed.emit()

    def _set_bpm_from_dial(self, bpm: int) -> None:
        self.bpm_stepper.setValue(bpm)
        self._app.set_midi_bpm(bpm)
        self.changed.emit()

    @property
    def status_text(self) -> str:
        return f"{self.bpm_stepper.value()} BPM {'playing' if self.play_button.isChecked() else 'stopped'}"
