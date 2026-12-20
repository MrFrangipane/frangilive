from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QVariantAnimation, Signal
from PySide6.QtWidgets import QApplication, QWidget


class HoldGesture(QObject):
    """
    Press and hold on a widget (e.g. a list's viewport) to act on what is under the finger.

    A left press starts the hold on `target_at(pos)` (nothing happens when it returns None). Moving past the drag
    distance (scrolling, not holding), releasing or leaving cancels it. `progressed(target, 0..1)` follows the hold,
    and goes back to 0 when it ends; `held(target)` fires once it completes.
    """

    progressed = Signal(object, float)
    held = Signal(object)

    def __init__(self, watched: QWidget, target_at: Callable[[QPoint], Any | None], duration_ms: int,
                 parent: QObject | None = None):
        super().__init__(parent)
        self._watched = watched
        self._target_at = target_at
        self._target: Any | None = None
        self._origin = QPoint()

        self.animation = QVariantAnimation(self)
        self.animation.setStartValue(0.0)
        self.animation.setEndValue(1.0)
        self.animation.setDuration(duration_ms)
        self.animation.valueChanged.connect(self._on_progress)
        self.animation.finished.connect(self._on_finished)

        watched.installEventFilter(self)

    @property
    def target(self) -> Any | None:
        """What is being held, or None."""
        return self._target

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self._watched:
            kind = event.type()
            if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self._start(event.position().toPoint())
            elif kind == QEvent.Type.MouseMove and self._target is not None:
                if (event.position().toPoint() - self._origin).manhattanLength() > QApplication.startDragDistance():
                    self.cancel()  # Scrolling, not holding
            elif kind in (QEvent.Type.MouseButtonRelease, QEvent.Type.Leave):
                self.cancel()
        return super().eventFilter(watched, event)

    def _start(self, pos: QPoint) -> None:
        self.cancel()
        target = self._target_at(pos)
        if target is None:
            return
        self._target = target
        self._origin = pos
        self.animation.start()

    def cancel(self) -> None:
        self.animation.stop()
        if self._target is not None:
            self.progressed.emit(self._target, 0.0)
        self._target = None

    def _on_progress(self, value: float) -> None:
        if self._target is not None:
            self.progressed.emit(self._target, value)

    def _on_finished(self) -> None:
        target = self._target
        self.cancel()
        if target is not None:
            self.held.emit(target)
