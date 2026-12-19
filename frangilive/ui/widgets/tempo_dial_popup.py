from PySide6.QtCore import QPoint, QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import QDial, QFrame, QLabel, QVBoxLayout, QWidget

from pyside6helpers.css import set_style_property

from frangilive.midi.domain.midi_clock import MAX_BPM, MIN_BPM

_DIAL_SIZE = 200


class TempoDialPopup(QFrame):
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