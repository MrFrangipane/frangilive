from PySide6.QtCore import Signal
from PySide6.QtWidgets import QGridLayout, QPushButton, QWidget
from pyside6helpers.css import set_style_property

from frangilive.ui import icons
from frangilive.ui.widgets import ConfirmButton


class CueEditBar(QWidget):
    """New and Save (both open the capture popup), Delete Cue and Empty Patch (both confirmed by a second tap)."""

    newRequested = Signal()
    saveRequested = Signal()
    deleteRequested = Signal()
    emptyRequested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.new_button = QPushButton("New", self)
        icons.set_button_icon(self.new_button, "plus")
        self.new_button.clicked.connect(self.newRequested)
        layout.addWidget(self.new_button, 0, 0)

        self.save_button = QPushButton("Save", self)
        icons.set_button_icon(self.save_button, "diskette")
        self.save_button.clicked.connect(self.saveRequested)
        layout.addWidget(self.save_button, 0, 1)

        self.delete_button = ConfirmButton("Delete Cue", confirm_text="Delete ?", parent=self)
        set_style_property(self.delete_button, "accent", "2")
        icons.set_button_icon(self.delete_button, "trash")
        self.delete_button.clicked.connect(self.deleteRequested)
        layout.addWidget(self.delete_button, 1, 0)

        self.empty_button = ConfirmButton("Empty Patch", confirm_text="Clear ?", parent=self)
        set_style_property(self.empty_button, "accent", "2")
        icons.set_button_icon(self.empty_button, "disabled")
        self.empty_button.clicked.connect(self.emptyRequested)
        layout.addWidget(self.empty_button, 1, 1)

    def set_can_delete(self, can_delete: bool) -> None:
        self.delete_button.setEnabled(can_delete)
