"""
Icons from pyside6helpers, coloured from the theme: one place for icon sizes and colours.

Icons are images, not text: they show the same on every machine, whatever fonts it has.
"""
from functools import cache

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import QAbstractButton, QWidget
from pyside6helpers import icons as library
from pyside6helpers.css import theme_tokens, to_color

from frangilive.resources import THEME

BUTTON_ICON_SIZE = 20


@cache
def _tokens() -> dict[str, str]:
    return theme_tokens(THEME)


def color(token: str = "foreground") -> QColor:
    """A theme colour, by token name (foreground, warning, danger_text...)"""
    return to_color(_tokens()[token])


def icon(name: str, token: str = "foreground") -> QIcon:
    return library.icon(name, color(token))


def pixmap(name: str, size: int, token: str = "foreground", widget: QWidget | None = None,
           device_pixel_ratio: float | None = None) -> QPixmap:
    """Sharp on high-DPI screens: pass the widget it is shown on, or the paint device's ratio."""
    if device_pixel_ratio is None:
        device_pixel_ratio = widget.devicePixelRatioF() if widget is not None else 1.0
    return library.pixmap(name, size, color(token), device_pixel_ratio)


def set_button_icon(button: QAbstractButton, name: str) -> None:
    """Icon in the button's text colour (danger text on destructive buttons): set the accent first."""
    token = "danger_text" if button.property("accent") == "2" else "foreground"
    button.setIcon(icon(name, token))
    button.setIconSize(QSize(BUTTON_ICON_SIZE, BUTTON_ICON_SIZE))
