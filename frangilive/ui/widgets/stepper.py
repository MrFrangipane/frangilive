from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from frangilive.ui.widgets.dial_popup import DialPopup

BUTTON_HEIGHT = 44
DIAL_MIN_RANGE = 8  # Smaller ranges are quicker with -/+ than with a dial


class _ValueLabel(QLabel):
    clicked = Signal()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class Stepper(QWidget):
    """
    Touch-friendly integer input: [-] value [+] (hold a button to repeat). Tapping the value opens a big dial
    when `dial` is on (default: ranges of more than DIAL_MIN_RANGE values). The dial emits valueChanged too:
    while it turns, or only on release with `dial_tracking` off (for values that are costly to send, like a PC).
    """
    valueChanged = Signal(int)

    def __init__(self, text: str, minimum: int, maximum: int, parent: QWidget | None = None,
                 dial: bool | None = None, dial_tracking: bool = True):
        super().__init__(parent)
        self._text, self._minimum, self._maximum, self._value = text, minimum, maximum, minimum
        self._dial_enabled = dial if dial is not None else maximum - minimum + 1 > DIAL_MIN_RANGE
        self._dial_tracking = dial_tracking
        self._dial_popup: DialPopup | None = None  # Created on first tap: cue rows are rebuilt often
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._label = _ValueLabel()
        self._label.setAlignment(Qt.AlignCenter)
        self._label.clicked.connect(self.show_dial)
        self.minus_button = QPushButton("-")
        self.plus_button = QPushButton("+")
        for button, step in ((self.minus_button, -1), (self.plus_button, 1)):
            button.setFixedSize(BUTTON_HEIGHT, BUTTON_HEIGHT)
            button.setAutoRepeat(True)
            button.clicked.connect(lambda _=False, s=step: self._step(s))
        layout.addWidget(self.minus_button)
        layout.addWidget(self._label, 1)
        layout.addWidget(self.plus_button)
        self._refresh()

    def value(self) -> int:
        return self._value

    def setValue(self, value: int) -> None:
        self._value = max(self._minimum, min(self._maximum, int(value)))
        self._refresh()

    @property
    def has_dial(self) -> bool:
        return self._dial_enabled

    @property
    def dial_popup(self) -> DialPopup | None:
        """None until the dial is first opened."""
        return self._dial_popup

    def show_dial(self) -> None:
        if not self._dial_enabled or not self.isEnabled():
            return
        if self._dial_popup is None:
            self._dial_popup = DialPopup(self._text, self._minimum, self._maximum, self, self._dial_tracking)
            self._dial_popup.valueChanged.connect(self._set_from_user)
        self._dial_popup.set_value(self._value)
        self._dial_popup.show_below(self)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.EnabledChange and not self.isEnabled() and self._dial_popup is not None:
            self._dial_popup.hide()

    def _step(self, step: int) -> None:
        self._set_from_user(self._value + step)

    def _set_from_user(self, value: int) -> None:
        previous = self._value
        self.setValue(value)
        if self._value != previous:
            self.valueChanged.emit(self._value)

    def _refresh(self) -> None:
        self._label.setText(self._text.format(self._value))
        if self._dial_popup is not None:
            self._dial_popup.set_value(self._value)
