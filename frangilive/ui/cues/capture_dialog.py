"""The capture popup: which parts of the live state Save or New record."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QScroller,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)
from pyside6helpers.css import set_style_property

from frangilive.cues.domain.cue_action import StateKey
from frangilive.ui import icons
from frangilive.ui.cues.labels import key_icon, key_label
from frangilive.ui.metrics import GUTTER
from frangilive.ui.widgets import ConfirmButton
from frangilive.ui.widgets.stepper import BUTTON_HEIGHT

_CAPTURE_COLUMNS = 3  # Toggles per row, past four of them
_CAPTURE_MIN_WIDTH = 480

SAVE = "save"
NEW = "new"


class CaptureDialog(QDialog):
    """
    A toggle per state key, then Cancel and Overwrite (Save) or Create (New). A popup, like the port selector:
    the sidebar has no room for it. Centred over its parent's window.

    Passive: `open_for` gives it the keys; confirming emits `confirmed(mode, checked keys)` and closes it.
    """

    confirmed = Signal(str, list)

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self._mode: str | None = None
        self._buttons: list[tuple[StateKey, QPushButton]] = []

        self.setModal(True)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint | Qt.WindowType.Dialog)
        set_style_property(self, "role", "popup")
        self.rejected.connect(self.close_capture)  # Escape

        layout = QVBoxLayout(self)
        layout.setSpacing(GUTTER)
        self.title_label = QLabel()
        self.title_label.setWordWrap(True)
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        set_style_property(self.title_label, "role", "title")
        layout.addWidget(self.title_label)

        toggles = QWidget()
        self._toggles = QGridLayout(toggles)
        self._toggles.setContentsMargins(0, 0, 0, 0)
        self._toggles.setSpacing(GUTTER)
        self._scroll = QScrollArea()
        self._scroll.setWidget(toggles)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        QScroller.grabGesture(self._scroll.viewport(), QScroller.ScrollerGestureType.LeftMouseButtonGesture)
        layout.addWidget(self._scroll, 1)

        buttons = QHBoxLayout()
        self.cancel_button = QPushButton("Cancel", self)
        self.cancel_button.setMinimumHeight(BUTTON_HEIGHT)
        self.cancel_button.clicked.connect(self.close_capture)
        buttons.addWidget(self.cancel_button)
        self.overwrite_button = ConfirmButton("Overwrite", confirm_text="Overwrite ?", parent=self)
        self.overwrite_button.setMinimumHeight(BUTTON_HEIGHT)
        set_style_property(self.overwrite_button, "accent", "1")
        icons.set_button_icon(self.overwrite_button, "diskette")
        self.overwrite_button.clicked.connect(self.confirm)
        buttons.addWidget(self.overwrite_button)
        self.create_button = QPushButton("Create", self)
        self.create_button.setMinimumHeight(BUTTON_HEIGHT)
        set_style_property(self.create_button, "accent", "1")
        icons.set_button_icon(self.create_button, "check")
        self.create_button.clicked.connect(self.confirm)
        buttons.addWidget(self.create_button)
        layout.addLayout(buttons)

    @property
    def mode(self) -> str | None:
        """SAVE or NEW while open, else None."""
        return self._mode

    def open_for(self, mode: str, title: str, keys: list[StateKey], checked: list[StateKey]) -> None:
        """Shows a toggle per key (those in `checked` on), and Overwrite for SAVE or Create for NEW."""
        self._mode = mode
        while self._toggles.count():
            self._toggles.takeAt(0).widget().deleteLater()
        self._buttons = []
        columns = _CAPTURE_COLUMNS if len(keys) > 4 else 2
        for i, key in enumerate(keys):
            button = QPushButton(key_label(key))
            if (icon_name := key_icon(key)) is not None:
                icons.set_button_icon(button, icon_name)
            button.setCheckable(True)
            button.setChecked(key in checked)
            button.setMinimumHeight(BUTTON_HEIGHT)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            self._toggles.addWidget(button, i // columns, i % columns)
            self._buttons.append((key, button))

        self.overwrite_button.setVisible(mode == SAVE)
        self.create_button.setVisible(mode == NEW)
        self.set_title(title)
        self._show_over_window()

    def set_title(self, title: str) -> None:
        self.title_label.setText(title)

    def selection(self) -> list[StateKey]:
        return [key for key, button in self._buttons if button.isChecked()]

    def set_checked(self, key: StateKey, checked: bool) -> None:
        for button_key, button in self._buttons:
            if button_key == key:
                button.setChecked(checked)

    def confirm(self) -> None:
        mode, keys = self._mode, self.selection()
        self.close_capture()
        if mode is not None:
            self.confirmed.emit(mode, keys)

    def close_capture(self) -> None:
        self._mode = None
        self.hide()

    def _show_over_window(self) -> None:
        """Centred over the window, as wide as the toggles need, within the window"""
        window = self.parentWidget().window()
        self.setMinimumWidth(min(_CAPTURE_MIN_WIDTH, max(200, window.width() - 2 * GUTTER)))
        max_height = max(200, window.height() - 2 * GUTTER)
        self.setMaximumSize(max(200, window.width() - 2 * GUTTER), max_height)
        # Scroll areas don't grow to their content: show every toggle, scrolling only past the window
        toggles_height = self._scroll.widget().sizeHint().height()
        self._scroll.setMinimumHeight(min(toggles_height, max_height - 3 * BUTTON_HEIGHT))
        self.adjustSize()
        center = window.mapToGlobal(window.rect().center())
        self.move(center.x() - self.width() // 2, center.y() - self.height() // 2)
        self.show()
        self.raise_()
        self.activateWindow()
