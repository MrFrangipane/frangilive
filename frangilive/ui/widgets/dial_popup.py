from PySide6.QtCore import QPoint, QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import QDial, QFrame, QLabel, QVBoxLayout, QWidget
from pyside6helpers.css import set_style_property

_DIAL_SIZE = 200


class DialPopup(QFrame):
    """
    Big integer dial below its anchor, with the value above it. Tapping outside closes it.
    With `tracking` off, valueChanged is emitted only when the dial is released (the label still follows the drag).
    """
    valueChanged = Signal(int)

    def __init__(self, text: str, minimum: int, maximum: int, parent: QWidget | None = None,
                 tracking: bool = True):
        super().__init__(parent, Qt.WindowType.Popup)
        self._text = text
        set_style_property(self, "role", "popup")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)  # The popup role pads
        self.value_label = QLabel()
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        set_style_property(self.value_label, "role", "value")
        layout.addWidget(self.value_label)
        self.dial = QDial()
        self.dial.setRange(minimum, maximum)
        self.dial.setNotchesVisible(True)
        self.dial.setFixedSize(_DIAL_SIZE, _DIAL_SIZE)
        self.dial.setTracking(tracking)
        self.dial.sliderMoved.connect(self._show_value)
        self.dial.valueChanged.connect(self._on_dial)
        layout.addWidget(self.dial)

    def set_value(self, value: int) -> None:
        with QSignalBlocker(self.dial):
            self.dial.setValue(value)
        self._show_value(self.dial.value())

    def _show_value(self, value: int) -> None:
        self.value_label.setText(self._text.format(value))

    def _on_dial(self, value: int) -> None:
        self._show_value(value)
        self.valueChanged.emit(value)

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
