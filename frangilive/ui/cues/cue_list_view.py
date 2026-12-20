"""The cue rows: what the sidebar shows. Passive: it shows a cue list, and says which row was tapped or held."""
from collections.abc import Sequence

from PySide6.QtCore import Property, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPalette, QPen
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QStyledItemDelegate, QStyleOptionViewItem, QWidget

from frangilive.cues.domain.cue import CueColor
from frangilive.cues.domain.cue_list import CueListView
from frangilive.ui import icons
from frangilive.ui.cues.badges import BadgeColumns, paint_badges
from frangilive.ui.cues.colors import cue_color
from frangilive.ui.cues.labels import CueBadges, cue_badges, cue_row_text, cue_title
from frangilive.ui.widgets import HoldGesture

_ROW_HEIGHT = 56  # Two lines: title, then badges
_ROW_PADDING = 5  # Above the title and below the badges

LIVE_ROLE = Qt.ItemDataRole.UserRole + 1
STANDBY_ROLE = Qt.ItemDataRole.UserRole + 2
MODIFIED_ROLE = Qt.ItemDataRole.UserRole + 3  # Live cue only: what plays differs from it
TITLE_ROLE = Qt.ItemDataRole.UserRole + 4  # '3. Verse'
HOLD_ROLE = Qt.ItemDataRole.UserRole + 5  # Long press progress, 0 to 1
BADGES_ROLE = Qt.ItemDataRole.UserRole + 6  # CueBadges, drawn in columns under the title
COLOR_ROLE = Qt.ItemDataRole.UserRole + 7  # CueColor, drawn as a stripe on the left; None for none
LONG_PRESS_MS = 1000  # Holding a row this long fires it
_MARK_WIDTH = 30  # Live icon and modified dot, in their own column so cue titles line up
_MARK_ICON_SIZE = 14
_MODIFIED_DOT_SIZE = 7
_COLOR_STRIPE_WIDTH = 5  # Within the row's left margin, before the live mark
_ROW_FONT_SCALE = 0.85  # Relative to the theme font: smaller cue names fit more of them in the row

_HOLD_ALPHA = 90


class CueListWidget(QListWidget):
    """
    The cue rows (see _CueRowDelegate). Tapping a row emits `rowTapped`; holding it for LONG_PRESS_MS emits
    `rowHeld`, filling the row as it goes.

    Row colours are set by the app QSS layer (qproperty-liveColor, qproperty-standbyColor).
    """

    rowTapped = Signal(int)
    rowHeld = Signal(int)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._live_color = QColor(29, 124, 50)  # Fallbacks when no theme is loaded
        self._standby_color = QColor(56, 157, 201)

        self.setAlternatingRowColors(True)
        self._delegate = _CueRowDelegate(self)
        self.setItemDelegate(self._delegate)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMinimumHeight(2 * _ROW_HEIGHT + 12)
        self.currentRowChanged.connect(self.rowTapped)

        self.hold = HoldGesture(self.viewport(), self._row_at, LONG_PRESS_MS, self)
        self.hold.progressed.connect(self._set_hold_progress)
        self.hold.held.connect(self._on_held)

    def _get_live_color(self) -> QColor:
        return self._live_color

    def _set_live_color(self, color) -> None:
        self._live_color = QColor(color)
        self.viewport().update()

    def _get_standby_color(self) -> QColor:
        return self._standby_color

    def _set_standby_color(self, color) -> None:
        self._standby_color = QColor(color)
        self.viewport().update()

    liveColor = Property(QColor, _get_live_color, _set_live_color)
    standbyColor = Property(QColor, _get_standby_color, _set_standby_color)

    def show_cues(self, cue_list: CueListView, modified: bool) -> None:
        """
        One row per cue, updated in place: rebuilding them would scroll the list back to the top.
        `modified`: what plays differs from the live cue. The standby row becomes current, without scrolling
        and without emitting `rowTapped`.
        """
        self.blockSignals(True)
        while self.count() > len(cue_list):
            self.takeItem(self.count() - 1)
        while self.count() < len(cue_list):
            self.addItem(QListWidgetItem())
        all_badges = [cue_badges(cue) for cue in cue_list]
        self._delegate.set_all_badges(all_badges)
        for i, cue in enumerate(cue_list):
            live = i == cue_list.live_index
            item = self.item(i)
            item.setText(cue_row_text(i, cue, live=live, modified=modified))
            item.setData(TITLE_ROLE, cue_title(i, cue))
            item.setData(BADGES_ROLE, all_badges[i])
            item.setData(COLOR_ROLE, cue.color)
            item.setData(MODIFIED_ROLE, live and modified)
            item.setData(LIVE_ROLE, live)
            item.setData(STANDBY_ROLE, i == cue_list.standby_index)
        scroll = self.verticalScrollBar().value()
        self.setCurrentRow(cue_list.standby_index if cue_list.standby_index is not None else -1)
        self.verticalScrollBar().setValue(scroll)  # Selecting never scrolls: the row was just tapped
        self.blockSignals(False)

    def scroll_to(self, rows: Sequence[int | None]) -> None:
        """Brings each row into view, in order: the last one matters most."""
        for row in rows:
            if row is not None and self.item(row) is not None:
                self.scrollToItem(self.item(row))

    def _row_at(self, pos: QPoint) -> int | None:
        row = self.indexAt(pos).row()
        return row if row >= 0 else None

    def _on_held(self, row: int) -> None:
        self.rowHeld.emit(row)

    def _set_hold_progress(self, row: int, value: float) -> None:
        item = self.item(row)
        if item is not None:
            item.setData(HOLD_ROLE, value)


class _CueRowDelegate(QStyledItemDelegate):
    """
    Live cue: filled row, play icon. Standby cue: outlined row. A cue can be both. Its colour: a stripe on the left.
    Live mark, then two lines: title (elided), badges under it, aligned across rows.
    """

    def __init__(self, cue_list: CueListWidget):
        super().__init__(cue_list)
        self._cue_list = cue_list
        self._all_badges: list[CueBadges] = []
        self._columns: tuple[str, BadgeColumns] | None = None  # Font key, columns: fitted once per font

    def set_all_badges(self, badges: list[CueBadges]) -> None:
        """Badge columns fit every cue of the list"""
        self._all_badges = badges
        self._columns = None

    def badge_columns(self, metrics: QFontMetrics, font_key: str) -> BadgeColumns:
        if self._columns is None or self._columns[0] != font_key:
            self._columns = font_key, BadgeColumns.fitting(metrics, self._all_badges)
        return self._columns[1]

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        live_color = self._cue_list.liveColor
        standby_color = self._cue_list.standbyColor
        hold_color = QColor(standby_color)
        hold_color.setAlpha(_HOLD_ALPHA)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = option.rect.adjusted(2, 2, -2, -2)
        if index.data(LIVE_ROLE):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(live_color)
            painter.drawRoundedRect(rect, 4, 4)
        hold = index.data(HOLD_ROLE) or 0.0
        if hold > 0:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(hold_color)
            painter.drawRoundedRect(QRect(rect.left(), rect.top(), round(rect.width() * hold), rect.height()), 4, 4)
        # Item data comes back from Qt as a plain str, not the CueColor it was given
        color_name = index.data(COLOR_ROLE)
        if (color := cue_color(CueColor(color_name) if color_name else None)) is not None:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawRoundedRect(QRect(rect.left() + 2, rect.top() + 4, _COLOR_STRIPE_WIDTH, rect.height() - 8),
                                    2, 2)
        if index.data(STANDBY_ROLE):
            painter.setPen(QPen(standby_color, 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 4, 4)
        font = QFont(option.font)
        if font.pointSizeF() > 0:
            font.setPointSizeF(font.pointSizeF() * _ROW_FONT_SCALE)
        else:
            font.setPixelSize(max(1, round(font.pixelSize() * _ROW_FONT_SCALE)))
        # Columns are fitted with the bold font: the live row's digits must fit too
        font.setBold(True)
        columns = self.badge_columns(QFontMetrics(font), font.key())
        live = bool(index.data(LIVE_ROLE))
        font.setBold(live)
        painter.setFont(font)
        painter.setPen(option.palette.color(QPalette.ColorRole.Text))

        content = rect.adjusted(0, _ROW_PADDING, 0, -_ROW_PADDING)
        line_height = content.height() // 2
        title_line = QRect(content.left(), content.top(), content.width(), line_height)
        badges_line = QRect(content.left(), content.top() + line_height, content.width(),
                            content.height() - line_height)
        mark_rect = QRect(rect.left() + 8, title_line.top(), _MARK_WIDTH, title_line.height())
        if live:
            ratio = painter.device().devicePixelRatioF()
            top = mark_rect.top() + (mark_rect.height() - _MARK_ICON_SIZE) // 2
            painter.drawPixmap(mark_rect.left(), top,
                               icons.pixmap("play_button", _MARK_ICON_SIZE, device_pixel_ratio=ratio))
            if index.data(MODIFIED_ROLE):
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(icons.color("warning"))  # The theme's "modified" colour
                painter.drawEllipse(mark_rect.left() + _MARK_ICON_SIZE + 3,
                                    mark_rect.top() + (mark_rect.height() - _MODIFIED_DOT_SIZE) // 2,
                                    _MODIFIED_DOT_SIZE, _MODIFIED_DOT_SIZE)
                painter.setPen(option.palette.color(QPalette.ColorRole.Text))

        badges_width = columns.width
        badges_rect = QRect(mark_rect.right(), badges_line.top(), badges_width, badges_line.height())
        text_rect = QRect(mark_rect.right(), title_line.top(), rect.right() - 8 - mark_rect.right(),
                          title_line.height())
        text = painter.fontMetrics().elidedText(index.data(TITLE_ROLE) or "", Qt.TextElideMode.ElideRight,
                                                text_rect.width())
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        font.setBold(False)
        painter.setFont(font)

        badges = index.data(BADGES_ROLE)
        if badges_width and badges is not None:
            paint_badges(painter, badges_rect, badges, columns)
        painter.restore()

    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:
        return QSize(0, _ROW_HEIGHT)  # Rows take the list's width; long titles are elided
