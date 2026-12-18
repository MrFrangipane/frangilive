from PySide6.QtWidgets import QPushButton, QSizePolicy

from frangilive.ui.widgets import ConfirmButton


def make_button(text: str, checkable=True, confirm=False):
    if confirm:
        button = ConfirmButton(text)
    else:
        button = QPushButton(text)

    button.setMinimumWidth(120)
    button.setCheckable(checkable)
    button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
    return button
