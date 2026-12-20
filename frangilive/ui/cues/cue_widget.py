from PySide6.QtCore import Property, QEvent, QObject, QPoint, QRect, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPalette, QPen
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QScroller,
    QSizePolicy,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from pyside6helpers.css import set_style_property

from frangilive.app import FrangiliveApp
from frangilive.cues.domain.cue import CueColor
from frangilive.cues.domain.cue_action import StateKey
from frangilive.ui import icons
from frangilive.ui.cues.colors import cue_color
from frangilive.ui.cues.badges import BadgeColumns, CueBadgesWidget, paint_badges
from frangilive.ui.cues.labels import CueBadges, cue_badges, cue_row_text, cue_title, key_icon, key_label
from frangilive.ui.metrics import CUE_SIDEBAR_WIDTH, GUTTER
from frangilive.ui.patcher.audio_context_widget import AudioContextWidget
from frangilive.ui.widgets import ConfirmButton
from frangilive.ui.widgets.stepper import BUTTON_HEIGHT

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

_CAPTURE_COLUMNS = 3  # Toggles per row in the capture popup, past four of them
_CAPTURE_MIN_WIDTH = 480


class CueListWidget(QListWidget):
    """Cue rows colours, set by the app QSS layer (qproperty-liveColor, qproperty-standbyColor)"""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._live_color = QColor(29, 124, 50)  # Fallbacks when no theme is loaded
        self._standby_color = QColor(56, 157, 201)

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


class CueWidget(QWidget):
    """
    Touch-friendly cue sidebar for playback, always visible.

    The live cue (play icon, filled) is what plays; the standby cue (outlined) is what GO fires. Tapping a row
    moves standby only; holding a row for a second fires it. A dot marks the live cue when what plays differs
    from it.

    Edit mode adds Save / New (with toggles choosing what to capture), Delete and Empty Patch.
    Show mode leaves GO, Previous and standby selection only.
    """

    cueChanged = Signal(int)  # The live state changed (GO, recall, delete): index of the live cue, -1 if none
    standbyChanged = Signal(int)  # Index of the standby cue, -1 if none
    cuesEdited = Signal()  # Cues were created, deleted or saved
    editModeChanged = Signal(bool)
    patchChanged = Signal()

    def __init__(
        self,
        app: FrangiliveApp,
        audio_context: AudioContextWidget | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._app = app
        self._audio_context = audio_context
        self._edit_mode = True
        self._capture_mode: str | None = None  # "save" or "new" while the capture panel is open
        self._capture_buttons: list[tuple[StateKey, QPushButton]] = []
        self._hold_row = -1
        self._hold_origin = QPoint()

        self.long_press_animation = QVariantAnimation(self)
        self.long_press_animation.setStartValue(0.0)
        self.long_press_animation.setEndValue(1.0)
        self.long_press_animation.setDuration(LONG_PRESS_MS)
        self.long_press_animation.valueChanged.connect(self._on_hold_progress)
        self.long_press_animation.finished.connect(self._on_hold_finished)

        self.setFixedWidth(CUE_SIDEBAR_WIDTH)

        self._init_ui()
        self.refresh_cues()

        if self._audio_context is not None:
            self.patchChanged.connect(self._audio_context.refresh)
            self._audio_context.connectionChanged.connect(self.refresh_cues)

    # -------------------------------------------------------------------------
    # UI
    # -------------------------------------------------------------------------

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(GUTTER, GUTTER, GUTTER, GUTTER)
        layout.setSpacing(GUTTER)

        header = QHBoxLayout()
        title_label = QLabel("CUES")
        set_style_property(title_label, "role", "header")
        header.addWidget(title_label, 1)
        self._btn_edit_mode = QPushButton("Edit")
        self._btn_edit_mode.setCheckable(True)
        self._btn_edit_mode.setMinimumHeight(BUTTON_HEIGHT)  # As the top bar: the cue list lines up with the editor
        self._btn_edit_mode.setChecked(self._edit_mode)
        icons.set_button_icon(self._btn_edit_mode, "pencil")
        self._btn_edit_mode.toggled.connect(self.set_edit_mode)
        header.addWidget(self._btn_edit_mode)
        layout.addLayout(header)

        self._cue_list_widget = CueListWidget(self)
        self._cue_list_widget.setAlternatingRowColors(True)
        self._cue_row_delegate = _CueRowDelegate(self._cue_list_widget)
        self._cue_list_widget.setItemDelegate(self._cue_row_delegate)
        self._cue_list_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._cue_list_widget.setMinimumHeight(2 * _ROW_HEIGHT + 12)
        self._cue_list_widget.currentRowChanged.connect(self._on_list_row_selected)
        self._cue_list_widget.viewport().installEventFilter(self)
        layout.addWidget(self._cue_list_widget, 1)

        # Capture popup: what Save / New record. A popup, like the port selector: the sidebar has no room for it
        self._capture_panel = QDialog(self)
        self._capture_panel.setModal(True)
        self._capture_panel.setWindowFlags(
            self._capture_panel.windowFlags() | Qt.WindowType.FramelessWindowHint | Qt.WindowType.Dialog)
        set_style_property(self._capture_panel, "role", "popup")
        self._capture_panel.rejected.connect(self.close_capture)  # Escape
        capture_layout = QVBoxLayout(self._capture_panel)
        capture_layout.setSpacing(GUTTER)
        self._capture_title = QLabel()
        self._capture_title.setWordWrap(True)
        self._capture_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        set_style_property(self._capture_title, "role", "title")
        capture_layout.addWidget(self._capture_title)
        toggles = QWidget()
        self._capture_toggles = QGridLayout(toggles)
        self._capture_toggles.setContentsMargins(0, 0, 0, 0)
        self._capture_toggles.setSpacing(GUTTER)
        self._capture_scroll = QScrollArea()
        self._capture_scroll.setWidget(toggles)
        self._capture_scroll.setWidgetResizable(True)
        self._capture_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._capture_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        QScroller.grabGesture(self._capture_scroll.viewport(), QScroller.ScrollerGestureType.LeftMouseButtonGesture)
        capture_layout.addWidget(self._capture_scroll, 1)
        capture_buttons = QHBoxLayout()
        self._btn_capture_cancel = QPushButton("Cancel", self._capture_panel)
        self._btn_capture_cancel.setMinimumHeight(BUTTON_HEIGHT)
        self._btn_capture_cancel.clicked.connect(self.close_capture)
        capture_buttons.addWidget(self._btn_capture_cancel)
        self._btn_capture_overwrite = ConfirmButton("Overwrite", confirm_text="Overwrite ?", parent=self._capture_panel)
        self._btn_capture_overwrite.setMinimumHeight(BUTTON_HEIGHT)
        set_style_property(self._btn_capture_overwrite, "accent", "1")
        icons.set_button_icon(self._btn_capture_overwrite, "diskette")
        self._btn_capture_overwrite.clicked.connect(self.confirm_capture)
        capture_buttons.addWidget(self._btn_capture_overwrite)
        self._btn_capture_create = QPushButton("Create", self._capture_panel)
        self._btn_capture_create.setMinimumHeight(BUTTON_HEIGHT)
        set_style_property(self._btn_capture_create, "accent", "1")
        icons.set_button_icon(self._btn_capture_create, "check")
        self._btn_capture_create.clicked.connect(self.confirm_capture)
        capture_buttons.addWidget(self._btn_capture_create)
        capture_layout.addLayout(capture_buttons)

        # Edit controls
        self._edit_controls = QWidget(self)
        edit_layout = QGridLayout(self._edit_controls)
        edit_layout.setContentsMargins(0, 0, 0, 0)
        self._btn_new = QPushButton("New", self)
        icons.set_button_icon(self._btn_new, "plus")
        self._btn_new.clicked.connect(lambda: self.open_capture("new"))
        edit_layout.addWidget(self._btn_new, 0, 0)
        self._btn_save = QPushButton("Save", self)
        icons.set_button_icon(self._btn_save, "diskette")
        self._btn_save.clicked.connect(lambda: self.open_capture("save"))
        edit_layout.addWidget(self._btn_save, 0, 1)
        self._btn_delete = ConfirmButton("Delete Cue", confirm_text="Delete ?", parent=self)
        set_style_property(self._btn_delete, "accent", "2")
        icons.set_button_icon(self._btn_delete, "trash")
        self._btn_delete.clicked.connect(self.delete_cue)
        edit_layout.addWidget(self._btn_delete, 1, 0)
        self._btn_empty = ConfirmButton("Empty Patch", confirm_text="Clear ?", parent=self)
        set_style_property(self._btn_empty, "accent", "2")
        icons.set_button_icon(self._btn_empty, "disabled")
        self._btn_empty.clicked.connect(self.empty_patch)
        edit_layout.addWidget(self._btn_empty, 1, 1)
        layout.addWidget(self._edit_controls)

        # Playback: navigation, then GO at the bottom, within thumb reach
        navigation = QHBoxLayout()
        self._btn_first = QPushButton("|<", self)
        self._btn_first.pressed.connect(self.go_to_first_cue)
        navigation.addWidget(self._btn_first, 1)
        self._btn_prev = QPushButton("< Previous", self)
        self._btn_prev.pressed.connect(self.go_to_previous_cue)
        navigation.addWidget(self._btn_prev, 2)
        layout.addLayout(navigation)

        self._btn_go = QPushButton("GO", self)
        self._btn_go.setMinimumHeight(50)
        icons.set_button_icon(self._btn_go, "play_button")
        set_style_property(self._btn_go, "accent", "1")
        self._btn_go.pressed.connect(self.go)
        layout.addWidget(self._btn_go)

    # -------------------------------------------------------------------------
    # Display
    # -------------------------------------------------------------------------

    @property
    def edit_mode(self) -> bool:
        return self._edit_mode

    def set_edit_mode(self, edit: bool) -> None:
        edit = bool(edit)
        if self._btn_edit_mode.isChecked() != edit:
            self._btn_edit_mode.setChecked(edit)  # Comes back here through toggled
            return
        changed = edit != self._edit_mode
        self._edit_mode = edit
        self._btn_edit_mode.setText("Edit" if edit else "Show")
        icons.set_button_icon(self._btn_edit_mode, "pencil" if edit else "vision")
        if not edit:
            self.close_capture()
        self._edit_controls.setVisible(edit)
        self._btn_first.setVisible(edit)
        if changed:
            self.editModeChanged.emit(edit)

    def refresh_cues(self):
        """Updates the cue rows and the buttons."""
        cue_list = self._app.cue_list
        modified = self._app.is_live_cue_modified()
        widget = self._cue_list_widget
        widget.blockSignals(True)
        # Update rows in place: rebuilding them would scroll the list back to the top
        while widget.count() > len(cue_list):
            widget.takeItem(widget.count() - 1)
        while widget.count() < len(cue_list):
            widget.addItem(QListWidgetItem())
        all_badges = [cue_badges(cue) for cue in cue_list]
        self._cue_row_delegate.set_all_badges(all_badges)
        for i, cue in enumerate(cue_list):
            live = i == cue_list.live_index
            item = widget.item(i)
            item.setText(cue_row_text(i, cue, live=live, modified=modified))
            item.setData(TITLE_ROLE, cue_title(i, cue))
            item.setData(BADGES_ROLE, all_badges[i])
            item.setData(COLOR_ROLE, cue.color)
            item.setData(MODIFIED_ROLE, live and modified)
            item.setData(LIVE_ROLE, live)
            item.setData(STANDBY_ROLE, i == cue_list.standby_index)
        scroll = widget.verticalScrollBar().value()
        widget.setCurrentRow(cue_list.standby_index if cue_list.standby_index is not None else -1)
        widget.verticalScrollBar().setValue(scroll)  # Selecting never scrolls: the row was just tapped
        self._cue_list_widget.blockSignals(False)

        self._btn_go.setEnabled(cue_list.standby_cue is not None)
        self._btn_prev.setEnabled(len(cue_list) > 0)
        self._btn_first.setEnabled(len(cue_list) > 0)
        self._btn_delete.setEnabled(len(cue_list) > 0)
        if self._capture_mode is not None:
            self._refresh_capture_title()

    def _on_list_row_selected(self, row: int):
        if 0 <= row < len(self._app.cue_list) and row != self._app.cue_list.standby_index:
            self.select_cue(row)

    # -------------------------------------------------------------------------
    # Long press: fires the held row
    # -------------------------------------------------------------------------

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self._cue_list_widget.viewport():
            kind = event.type()
            if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self._start_hold(event.position().toPoint())
            elif kind == QEvent.Type.MouseMove and self._hold_row >= 0:
                if (event.position().toPoint() - self._hold_origin).manhattanLength()                         > QApplication.startDragDistance():
                    self._cancel_hold()  # Scrolling, not holding
            elif kind in (QEvent.Type.MouseButtonRelease, QEvent.Type.Leave):
                self._cancel_hold()
        return super().eventFilter(watched, event)

    def _start_hold(self, pos: QPoint) -> None:
        self._cancel_hold()
        row = self._cue_list_widget.indexAt(pos).row()
        if row < 0:
            return
        self._hold_row = row
        self._hold_origin = pos
        self.long_press_animation.start()

    def _cancel_hold(self) -> None:
        self.long_press_animation.stop()
        self._set_hold_progress(0.0)
        self._hold_row = -1

    def _on_hold_progress(self, value: float) -> None:
        if self._hold_row >= 0:
            self._set_hold_progress(value)

    def _set_hold_progress(self, value: float) -> None:
        item = self._cue_list_widget.item(self._hold_row) if self._hold_row >= 0 else None
        if item is not None:
            item.setData(HOLD_ROLE, value)

    def _on_hold_finished(self) -> None:
        row = self._hold_row
        self._cancel_hold()
        if 0 <= row < len(self._app.cue_list):
            self.go_to_cue(row)

    # -------------------------------------------------------------------------
    # Playback
    # -------------------------------------------------------------------------

    def select_cue(self, index: int):
        """Moves standby. Fires nothing."""
        if self._app.select_cue(index) is not None:
            self.refresh_cues()
            self.standbyChanged.emit(index)

    def go(self):
        """GO: fires the standby cue."""
        if self._app.go() is not None:
            self._after_live_change()

    def go_to_cue(self, index: int):
        """Fires the given cue: makes it standby, then GO."""
        if self._app.cue_list.standby_index != index and self._app.select_cue(index) is None:
            return
        self.go()

    def go_to_first_cue(self):
        if self._app.go_to_first_cue() is not None:
            self._after_live_change()

    def go_to_previous_cue(self):
        if self._app.go_to_previous_cue() is not None:
            self._after_live_change()

    def _after_live_change(self):
        self.refresh_cues()
        cue_list = self._app.cue_list
        for index in (cue_list.live_index, cue_list.standby_index):  # Standby last: it matters most for GO
            if index is not None:
                self._cue_list_widget.scrollToItem(self._cue_list_widget.item(index))
        self.cueChanged.emit(cue_list.live_index if cue_list.live_index is not None else -1)
        self.standbyChanged.emit(cue_list.standby_index if cue_list.standby_index is not None else -1)
        self.patchChanged.emit()

    # -------------------------------------------------------------------------
    # Editing
    # -------------------------------------------------------------------------

    def open_capture(self, mode: str):
        """Shows the capture toggles for Save ("save") or New ("new"). Save without a live cue creates one."""
        if not self._edit_mode:
            return
        live_cue = self._app.cue_list.live_cue
        if mode == "save" and live_cue is None:
            mode = "new"
        self._capture_mode = mode
        cue = live_cue if mode == "save" else None
        keys = self._app.capture_keys(cue)
        checked = cue.state_keys() if cue is not None else keys

        while self._capture_toggles.count():
            self._capture_toggles.takeAt(0).widget().deleteLater()
        self._capture_buttons = []
        columns = _CAPTURE_COLUMNS if len(keys) > 4 else 2
        for i, key in enumerate(keys):
            button = QPushButton(key_label(key))
            if (icon_name := key_icon(key)) is not None:
                icons.set_button_icon(button, icon_name)
            button.setCheckable(True)
            button.setChecked(key in checked)
            button.setMinimumHeight(BUTTON_HEIGHT)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            self._capture_toggles.addWidget(button, i // columns, i % columns)
            self._capture_buttons.append((key, button))

        self._btn_capture_overwrite.setVisible(mode == "save")
        self._btn_capture_create.setVisible(mode == "new")
        self._refresh_capture_title()
        self._show_capture_panel()

    def _show_capture_panel(self):
        """Centred over the window, as wide as the toggles need, within the window"""
        panel = self._capture_panel
        window = self.window()
        panel.setMinimumWidth(min(_CAPTURE_MIN_WIDTH, max(200, window.width() - 2 * GUTTER)))
        max_height = max(200, window.height() - 2 * GUTTER)
        panel.setMaximumSize(max(200, window.width() - 2 * GUTTER), max_height)
        # Scroll areas don't grow to their content: show every toggle, scrolling only past the window
        toggles_height = self._capture_scroll.widget().sizeHint().height()
        self._capture_scroll.setMinimumHeight(min(toggles_height, max_height - 3 * BUTTON_HEIGHT))
        panel.adjustSize()
        center = window.mapToGlobal(window.rect().center())
        panel.move(center.x() - panel.width() // 2, center.y() - panel.height() // 2)
        panel.show()
        panel.raise_()
        panel.activateWindow()

    def _refresh_capture_title(self):
        cue_list = self._app.cue_list
        if self._capture_mode == "save" and cue_list.live_cue is not None:
            self._capture_title.setText(f"Save into {cue_title(cue_list.live_index, cue_list.live_cue)}:")
        else:
            self._capture_title.setText("New cue capturing:")

    def capture_selection(self) -> list[StateKey]:
        return [key for key, button in self._capture_buttons if button.isChecked()]

    def set_capture_checked(self, key: StateKey, checked: bool) -> None:
        for button_key, button in self._capture_buttons:
            if button_key == key:
                button.setChecked(checked)

    def confirm_capture(self):
        mode, keys = self._capture_mode, self.capture_selection()
        self.close_capture()
        if mode == "save":
            self.save_live_cue(keys)
        elif mode == "new":
            self.create_new_cue(keys)

    def close_capture(self):
        self._capture_mode = None
        self._capture_panel.hide()

    def create_new_cue(self, keys: list[StateKey] | None = None):
        """New cue after the live one, capturing the live state (all of it by default). It becomes live."""
        self._app.create_cue(keys)
        self._after_cues_edited()

    def save_live_cue(self, keys: list[StateKey] | None = None):
        """Captures the live state into the live cue (the keys it already sets by default)."""
        if self._app.cue_list.live_cue is None:
            self.create_new_cue(keys)
            return
        self._app.save_live_cue(keys)
        self._after_cues_edited()

    def delete_cue(self):
        """Deletes the standby cue (the live one at the end of the list); deleting the live cue recalls the next."""
        cue_list = self._app.cue_list
        live_before = cue_list.live_cue
        if self._app.delete_cue() is None:
            return
        self._after_cues_edited()
        if cue_list.live_cue is not live_before:
            self._after_live_change()
            if self._audio_context is not None and cue_list.live_cue is None:
                self._audio_context.connectionChanged.emit()

    def _after_cues_edited(self):
        self.refresh_cues()
        self.cuesEdited.emit()
        cue_list = self._app.cue_list
        self.standbyChanged.emit(cue_list.standby_index if cue_list.standby_index is not None else -1)

    def empty_patch(self):
        """Clears all live connections from the patcher and audio router."""
        self._app.empty_patch()
        self.patchChanged.emit()
        if self._audio_context is not None:
            self._audio_context.connectionChanged.emit()
        else:
            self.refresh_cues()
