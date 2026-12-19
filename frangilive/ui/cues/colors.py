"""
Cue colours: the palette (frangilive.cues.domain.cue.CueColor) to colours, and their swatches.

Mid-tone colours that read on the dark theme, on the live row's green fill as well as on the list background.
"""
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap

from frangilive.cues.domain.cue import CueColor
from frangilive.ui import icons

CUE_COLOR_VALUES: dict[CueColor, str] = {
    CueColor.RED: "#e5484d",
    CueColor.ORANGE: "#f08c2e",
    CueColor.YELLOW: "#f2c94c",
    CueColor.GREEN: "#5bc46a",
    CueColor.CYAN: "#3cc7d6",
    CueColor.BLUE: "#4a7cf0",
    CueColor.PURPLE: "#9b6cf0",
    CueColor.PINK: "#e86bb3",
}
assert set(CUE_COLOR_VALUES) == set(CueColor), "every cue colour needs a value"

NO_COLOR_LABEL = "No colour"


def cue_color(color: CueColor | None) -> QColor | None:
    """None for no colour"""
    return QColor(CUE_COLOR_VALUES[color]) if color is not None else None


def swatch_pixmap(color: CueColor | None, size: int, device_pixel_ratio: float = 1.0) -> QPixmap:
    """Filled rounded square; no colour is an outlined square crossed out"""
    pixmap = QPixmap(round(size * device_pixel_ratio), round(size * device_pixel_ratio))
    pixmap.setDevicePixelRatio(device_pixel_ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    rect = QRectF(1, 1, size - 2, size - 2)
    fill = cue_color(color)
    if fill is not None:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(rect, 4, 4)
    else:
        painter.setPen(QPen(icons.color("foreground"), 1.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, 4, 4)
        painter.drawLine(rect.bottomLeft(), rect.topRight())
    painter.end()
    return pixmap


def swatch_icon(color: CueColor | None, size: int, device_pixel_ratio: float = 1.0) -> QIcon:
    """The swatch, not greyed out on a disabled button: the colour still reads in show mode"""
    pixmap = swatch_pixmap(color, size, device_pixel_ratio)
    icon = QIcon(pixmap)
    icon.addPixmap(pixmap, QIcon.Mode.Disabled)
    return icon
