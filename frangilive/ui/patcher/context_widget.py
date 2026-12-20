from PySide6.QtWidgets import QHBoxLayout, QWidget

from frangilive.app import FrangiliveApp
from frangilive.ui.metrics import GUTTER, WIRE_INSPECTOR_WIDTH
from frangilive.ui.patcher.patcher_widget import PatcherWidget


class WirePanel(QWidget):
    """Side panel editing the canvas's selected wire. Follows the canvas's `wireChanged`."""

    def __init__(self, app: FrangiliveApp, canvas: PatcherWidget, parent: QWidget | None = None):
        super().__init__(parent)
        self._app = app
        self._canvas = canvas
        self.setFixedWidth(WIRE_INSPECTOR_WIDTH)

    def _follow_canvas(self) -> None:
        """Call at the end of a subclass's __init__, once its controls exist."""
        self._canvas.wireChanged.connect(self.sync)
        self.sync()

    def sync(self) -> None:
        raise NotImplementedError


class PatcherContextWidget(QWidget):
    """[ wire panel | canvas ]: a context of the editor. The canvas follows the app's change events."""

    def __init__(self, canvas: PatcherWidget, wire_panel: WirePanel, parent: QWidget | None = None):
        super().__init__(parent)
        self.canvas = canvas
        self.wire_panel = wire_panel
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(GUTTER)
        layout.addWidget(wire_panel)
        layout.addWidget(canvas, 1)
