from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

BUTTON_HEIGHT = 44


class _ValueLabel(QLabel):
    clicked = Signal()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class Stepper(QWidget):
    """Touch-friendly integer input: [-] value [+] (hold a button to repeat). Tapping the value emits valueClicked."""
    valueChanged = Signal(int)
    valueClicked = Signal()

    def __init__(self, text: str, minimum: int, maximum: int, parent: QWidget | None = None):
        super().__init__(parent)
        self._text, self._minimum, self._maximum, self._value = text, minimum, maximum, minimum
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._label = _ValueLabel()
        self._label.setAlignment(Qt.AlignCenter)
        self._label.clicked.connect(self.valueClicked.emit)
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

    def _step(self, step: int) -> None:
        value = self._value
        self.setValue(value + step)
        if self._value != value:
            self.valueChanged.emit(self._value)

    def _refresh(self) -> None:
        self._label.setText(self._text.format(self._value))
