"""
Cue badges drawn as columns, icon + number: they line up from row to row, and need no special font.
"""
from dataclasses import dataclass

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QFontMetrics, QPainter
from PySide6.QtWidgets import QSizePolicy, QWidget

from frangilive.ui import icons
from frangilive.ui.cues.labels import PATCH_ICON, PROGRAM_LABEL, TEMPO_ICON, CueBadges

ICON_SIZE = 16
ICON_GAP = 3  # Between a badge's icon and its number
COLUMN_GAP = 10

# (CueBadges field, icon name or None for a text label, CueBadges text property)
_COLUMNS = (
    ("cables", PATCH_ICON, "cables_text"),
    ("bpm", TEMPO_ICON, "bpm_text"),
    ("programs", None, "programs_text"),
)


@dataclass(frozen=True)
class BadgeColumns:
    """Column widths in pixels, 0 for a column no cue uses (hidden)."""
    widths: tuple[int, ...] = (0, 0, 0)

    @property
    def width(self) -> int:
        """Columns and the gaps between them"""
        visible = [w for w in self.widths if w]
        return sum(visible) + COLUMN_GAP * max(0, len(visible) - 1)

    @classmethod
    def fitting(cls, metrics: QFontMetrics, badges: list[CueBadges]) -> "BadgeColumns":
        """Wide enough for the badges of every given cue"""
        widths = []
        for field, icon_name, text_property in _COLUMNS:
            texts = [getattr(b, text_property) for b in badges if getattr(b, field) is not None]
            if not texts:
                widths.append(0)
                continue
            lead = ICON_SIZE if icon_name else metrics.horizontalAdvance(PROGRAM_LABEL)
            widths.append(lead + ICON_GAP + max(metrics.horizontalAdvance(t) for t in texts))
        return cls(tuple(widths))


def paint_badges(painter: QPainter, rect: QRect, badges: CueBadges, columns: BadgeColumns) -> None:
    """Draws the badges left to right from rect's left, with the painter's font and pen. Empty cells stay empty."""
    device = painter.device()
    ratio = device.devicePixelRatioF() if device is not None else 1.0
    metrics = painter.fontMetrics()
    x = rect.left()
    for (field, icon_name, text_property), width in zip(_COLUMNS, columns.widths):
        if not width:
            continue
        if getattr(badges, field) is not None:
            if icon_name:
                lead = ICON_SIZE
                top = rect.top() + (rect.height() - ICON_SIZE) // 2
                painter.drawPixmap(x, top, icons.pixmap(icon_name, ICON_SIZE, device_pixel_ratio=ratio))
            else:
                lead = metrics.horizontalAdvance(PROGRAM_LABEL)
                painter.drawText(QRect(x, rect.top(), lead, rect.height()),
                                 Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, PROGRAM_LABEL)
            number_rect = QRect(x + lead + ICON_GAP, rect.top(), width - lead - ICON_GAP, rect.height())
            painter.drawText(number_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                             getattr(badges, text_property))
        x += width + COLUMN_GAP


class CueBadgesWidget(QWidget):
    """One cue's badges, e.g. next to the next cue's title."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._badges = CueBadges()
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)

    @property
    def badges(self) -> CueBadges:
        return self._badges

    def set_badges(self, badges: CueBadges) -> None:
        self._badges = badges
        self.updateGeometry()
        self.update()

    def _columns(self) -> BadgeColumns:
        return BadgeColumns.fitting(self.fontMetrics(), [self._badges])

    def sizeHint(self) -> QSize:
        return QSize(self._columns().width, max(ICON_SIZE, self.fontMetrics().height()))

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(self.palette().color(self.foregroundRole()))
        paint_badges(painter, self.rect(), self._badges, self._columns())
        painter.end()
