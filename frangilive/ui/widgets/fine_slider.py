from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QSlider, QStyle, QStyleOptionSlider, QWidget


class FineSlider(QSlider):
    """
    Mixer-style slider (as in the Allen & Heath Qu apps), for mouse and touch:
    - Dragging is relative: pressing anywhere never moves the value; only sliding along the groove does.
    - The farther the pointer is from the groove, across it, the slower the value follows, for precision.
      Moving across the groove only changes that precision, never the value.
    - A double click (or double tap) sets the value back to reset_value.
    Wheel and keyboard keep the QSlider behaviour.
    """

    precision_margin = 12.0
    """Distance beyond half the slider's thickness still at full speed, in pixels."""

    precision_falloff = 30.0
    """Distance beyond the margin at which the speed has halved, in pixels."""

    minimum_speed = 0.05

    def __init__(self, orientation: Qt.Orientation, parent: QWidget | None = None, reset_value: int = 0):
        super().__init__(orientation, parent)
        self.reset_value = reset_value
        self._last_pos: QPointF | None = None
        self._position = 0.0  # Unrounded slider position while dragging

    def speed_at(self, pos: QPointF) -> float:
        """Fraction of the drag applied to the value with the pointer at pos (widget coordinates)."""
        if self.orientation() == Qt.Vertical:
            distance = abs(pos.x() - self.width() / 2) - self.width() / 2
        else:
            distance = abs(pos.y() - self.height() / 2) - self.height() / 2
        distance -= self.precision_margin
        if distance <= 0:
            return 1.0
        return max(self.minimum_speed, 1.0 / (1.0 + distance / self.precision_falloff))

    def _span(self) -> float:
        """Pointer travel, in pixels, covering the whole range at full speed (the handle's travel)."""
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        handle = self.style().subControlRect(QStyle.CC_Slider, option, QStyle.SC_SliderHandle, self)
        if self.orientation() == Qt.Vertical:
            return max(1.0, self.height() - handle.height())
        return max(1.0, self.width() - handle.width())

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.LeftButton:
            super().mousePressEvent(event)
            return
        self._last_pos = event.position()
        self._position = float(self.value())
        self.setSliderDown(True)
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._last_pos is None:
            super().mouseMoveEvent(event)
            return
        pos = event.position()
        if self.orientation() == Qt.Vertical:
            delta = self._last_pos.y() - pos.y()  # Up increases
        else:
            delta = pos.x() - self._last_pos.x()
        if self.invertedAppearance():
            delta = -delta
        self._last_pos = pos
        steps = delta * self.speed_at(pos) * (self.maximum() - self.minimum()) / self._span()
        self._position = min(float(self.maximum()), max(float(self.minimum()), self._position + steps))
        self.setSliderPosition(round(self._position))
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._last_pos is None or event.button() != Qt.LeftButton:
            super().mouseReleaseEvent(event)
            return
        self._last_pos = None
        self.setSliderDown(False)
        event.accept()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.LeftButton:
            super().mouseDoubleClickEvent(event)
            return
        self._last_pos = event.position()  # Qt sends a release after the double click
        self._position = float(self.reset_value)
        self.setSliderDown(True)
        self.setValue(self.reset_value)
        event.accept()
