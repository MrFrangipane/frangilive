from dataclasses import replace

from PySide6.QtCore import QModelIndex, QPoint, QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from pyside6helpers.css import set_style_property

from frangilive.app import FrangiliveApp
from frangilive.cues.domain.cue import Cue, CueColor
from frangilive.cues.domain.cue_action import (
    PATCH_KEY,
    TEMPO_KEY,
    ApplyAudioPatch,
    CueAction,
    SendMidiProgramChange,
    SetTempo,
)
from frangilive.midi.domain.midi_clock import MAX_BPM, MIN_BPM
from frangilive.ui import icons
from frangilive.ui.metrics import GUTTER
from frangilive.ui.cues.colors import NO_COLOR_LABEL, swatch_pixmap
from frangilive.ui.cues.labels import PATCH_ICON, TEMPO_ICON, action_icon, action_label, action_summary, key_label
from frangilive.ui.widgets import Stepper
from frangilive.ui.widgets.stepper import BUTTON_HEIGHT
from frangilive.ui.widgets.tempo_dial_popup import TempoDialPopup

_ACTION_ICON_SIZE = 24
_WARNING_ICON_SIZE = 20
_SWATCH_SIZE = 26
_COLOR_COLUMNS = 3  # No colour, then the palette: three rows of three

AUDIO_EDITOR = "audio"
MIDI_EDITOR = "midi"


class _ActionRow(QWidget):
    """Icon + summary (tap: open its editor) + inline steppers for tempo and program + remove button."""
    edited = Signal(object)  # The new action
    removeRequested = Signal()
    editorRequested = Signal(str)
    tempoValueClicked = Signal()

    def __init__(self, action: CueAction, parent: QWidget | None = None):
        super().__init__(parent)
        self.action = action
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)

        self.icon_label = QLabel()
        if (icon_name := action_icon(action)) is not None:
            self.icon_label.setPixmap(icons.pixmap(icon_name, _ACTION_ICON_SIZE, widget=self))
        else:
            self.icon_label.setText(action_label(action))
        self.icon_label.setFixedWidth(44)
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        set_style_property(self.icon_label, "role", "icon")
        layout.addWidget(self.icon_label)

        self.summary_button = QPushButton(action_summary(action))
        self.summary_button.setMinimumWidth(80)
        self.summary_button.setFlat(True)
        self.summary_button.setMinimumHeight(BUTTON_HEIGHT)
        set_style_property(self.summary_button, "align", "left")
        self.summary_button.clicked.connect(
            lambda: self.editorRequested.emit(AUDIO_EDITOR if isinstance(self.action, ApplyAudioPatch) else MIDI_EDITOR))
        layout.addWidget(self.summary_button, 1)

        self.steppers: dict[str, Stepper] = {}
        match action:
            case SetTempo(bpm=bpm):
                self._add_stepper(layout, "bpm", "{} BPM", int(MIN_BPM), int(MAX_BPM), round(bpm))
            case SendMidiProgramChange(channel=channel, program=program):
                self._add_stepper(layout, "channel", "Ch {}", 1, 16, channel)
                self._add_stepper(layout, "program", "PC {}", 0, 127, program)

        self.remove_button = QPushButton()
        self.remove_button.setToolTip("Remove action")
        self.remove_button.setFixedSize(BUTTON_HEIGHT, BUTTON_HEIGHT)
        set_style_property(self.remove_button, "accent", "2")
        icons.set_button_icon(self.remove_button, "cancel")
        self.remove_button.clicked.connect(self.removeRequested.emit)
        layout.addWidget(self.remove_button)

    def _add_stepper(self, layout, name: str, text: str, minimum: int, maximum: int, value: int):
        stepper = Stepper(text, minimum, maximum)
        stepper.setFixedWidth(170)
        stepper.setValue(value)
        stepper.valueChanged.connect(lambda v, n=name: self._on_stepper(n, v))
        if name == "bpm":
            stepper.valueClicked.connect(self.tempoValueClicked.emit)
        layout.addWidget(stepper)
        self.steppers[name] = stepper

    def set_stepper_value(self, name: str, value: int) -> None:
        self.steppers[name].setValue(value)
        self._on_stepper(name, value)

    def _on_stepper(self, name: str, value: int):
        self.action = replace(self.action, **{name: value})
        self.summary_button.setText(action_summary(self.action))
        self.edited.emit(self.action)


class _CueColorPopup(QFrame):
    """Cue colour swatches below the colour button: no colour, then the palette. Tapping outside closes it."""
    colorChosen = Signal(object)  # CueColor, None for no colour

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent, Qt.WindowType.Popup)
        set_style_property(self, "role", "popup")
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)  # The popup role pads
        grid.setSpacing(GUTTER)
        self.buttons: dict[CueColor | None, QPushButton] = {}
        for i, color in enumerate((None, *CueColor)):
            button = QPushButton()
            button.setCheckable(True)
            button.setFixedSize(BUTTON_HEIGHT + 8, BUTTON_HEIGHT + 8)
            button.setToolTip(color.value.capitalize() if color is not None else NO_COLOR_LABEL)
            button.setIcon(swatch_pixmap(color, _SWATCH_SIZE, self.devicePixelRatioF()))
            button.setIconSize(QSize(_SWATCH_SIZE, _SWATCH_SIZE))
            button.clicked.connect(lambda _checked=False, c=color: self._choose(c))
            grid.addWidget(button, i // _COLOR_COLUMNS, i % _COLOR_COLUMNS)
            self.buttons[color] = button

    def set_color(self, color: CueColor | None) -> None:
        for button_color, button in self.buttons.items():
            button.setChecked(button_color == color)

    def _choose(self, color: CueColor | None) -> None:
        self.set_color(color)
        self.hide()
        self.colorChosen.emit(color)

    def show_below(self, anchor: QWidget) -> None:
        """Left-aligned under the anchor, kept on its screen."""
        self.adjustSize()
        position = anchor.mapToGlobal(QPoint(0, anchor.height() + 4))
        screen = anchor.screen()
        if screen is not None:
            available = screen.availableGeometry()
            position.setX(max(available.left(), min(position.x(), available.right() - self.width())))
        self.move(position)
        self.show()


class CueEditorWidget(QWidget):
    """
    Cue tab: edits the standby cue's ordered actions. Drag rows to reorder, the cross to remove, "Add action"
    to add. Tempo and program are edited inline; tapping an action opens its editor (patch: Audio, MIDI: MIDI).
    Read-only in Show mode.
    """
    actionsChanged = Signal()
    editorRequested = Signal(str)  # AUDIO_EDITOR or MIDI_EDITOR

    def __init__(self, app: FrangiliveApp, parent: QWidget | None = None):
        super().__init__(parent)
        self._app = app
        self._cue: Cue | None = None
        self._editable = True
        self._tempo_dial_row: _ActionRow | None = None
        self._tempo_dial_popup = TempoDialPopup(self)
        self._tempo_dial_popup.valueChanged.connect(self._set_tempo_from_dial)
        self._init_ui()
        self.refresh()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)  # The main widget's gutters
        layout.setSpacing(GUTTER)

        header = QHBoxLayout()
        self._index_label = QLabel()
        set_style_property(self._index_label, "role", "title")
        header.addWidget(self._index_label)
        self._color_button = QPushButton()
        self._color_button.setToolTip("Cue colour")
        self._color_button.setFixedSize(BUTTON_HEIGHT, BUTTON_HEIGHT)
        self._color_button.setIconSize(QSize(_SWATCH_SIZE, _SWATCH_SIZE))
        self._color_button.clicked.connect(self._open_color_popup)
        header.addWidget(self._color_button)
        self.color_popup = _CueColorPopup(self)
        self.color_popup.colorChosen.connect(self.set_color)
        self._name_edit = QLineEdit()
        self._name_edit.setMinimumHeight(BUTTON_HEIGHT)
        self._name_edit.editingFinished.connect(self._rename)
        header.addWidget(self._name_edit, 1)
        layout.addLayout(header)

        self._warning = QWidget()
        warning_layout = QHBoxLayout(self._warning)
        warning_layout.setContentsMargins(0, 0, 0, 0)
        warning_icon = QLabel()
        warning_icon.setPixmap(icons.pixmap("warning", _WARNING_ICON_SIZE, "warning", widget=self))
        warning_layout.addWidget(warning_icon, 0, Qt.AlignmentFlag.AlignTop)
        self._warning_label = QLabel()
        self._warning_label.setWordWrap(True)
        set_style_property(self._warning_label, "role", "warning")
        warning_layout.addWidget(self._warning_label, 1)
        self._warning.hide()
        layout.addWidget(self._warning)

        self._action_list = QListWidget()
        self._action_list.setObjectName("cueActions")  # See frangilive.qss
        self._action_list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self._action_list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self._action_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        # set_style_property() calls update(), which needs an index on item views (pyside6helpers 0.9.0)
        self._action_list.setProperty("separators", "1")  # Not polished yet: no need to re-polish
        self._action_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._action_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self._action_list.model().rowsMoved.connect(self._on_rows_moved)
        layout.addWidget(self._action_list, 1)

        self._empty_label = QLabel("Select a cue in the list to edit its actions.")
        self._empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._empty_label, 1)

        self._add_button = QPushButton("Add action")
        icons.set_button_icon(self._add_button, "plus")
        self._add_button.setMinimumHeight(BUTTON_HEIGHT)
        self._add_menu = QMenu(self._add_button)
        self._add_menu.aboutToShow.connect(self._fill_add_menu)
        self._add_button.setMenu(self._add_menu)
        layout.addWidget(self._add_button)

    # -------------------------------------------------------------------------
    # Display
    # -------------------------------------------------------------------------

    @property
    def cue(self) -> Cue | None:
        return self._cue

    def set_editable(self, editable: bool) -> None:
        self._editable = bool(editable)
        self.refresh()

    def refresh(self) -> None:
        """Follows the standby cue."""
        cue_list = self._app.cue_list
        self._cue = cue_list.standby_cue
        if self._cue is None and cue_list.standby_index is None:
            self._cue = cue_list.live_cue  # End of the list: edit the live cue
        cue = self._cue

        self._action_list.setVisible(cue is not None)
        self._empty_label.setVisible(cue is None)
        self._add_button.setEnabled(cue is not None and self._editable)
        self._name_edit.setEnabled(cue is not None and self._editable)
        self._color_button.setEnabled(cue is not None and self._editable)
        self._color_button.setIcon(swatch_pixmap(cue.color if cue is not None else None, _SWATCH_SIZE,
                                                 self.devicePixelRatioF()))
        self._action_list.setDragEnabled(self._editable)
        with QSignalBlocker(self._name_edit):
            self._name_edit.setText(cue.name if cue is not None else "")
        index = cue_list.index_of(cue) if cue is not None else None
        self._index_label.setText(f"Cue {index + 1}" if index is not None else "Cue")
        self._rebuild_rows()
        self._refresh_warning()

    def _rebuild_rows(self) -> None:
        self._tempo_dial_popup.hide()
        self._tempo_dial_row = None
        self._action_list.clear()
        if self._cue is None:
            return
        for action in self._cue.actions:
            item = QListWidgetItem()
            row = _ActionRow(action)
            row.remove_button.setVisible(self._editable)
            for stepper in row.steppers.values():
                stepper.setEnabled(self._editable)
            row.edited.connect(lambda new_action, r=row: self._on_row_edited(r, new_action))
            row.removeRequested.connect(lambda r=row: self.remove_action(self._row_index(r)))
            row.editorRequested.connect(self.editorRequested.emit)
            row.tempoValueClicked.connect(lambda r=row: self._show_tempo_dial(r))
            item.setSizeHint(QSize(0, row.sizeHint().height() + 1))  # + separator line
            self._action_list.addItem(item)
            self._action_list.setItemWidget(item, row)

    def _show_tempo_dial(self, row: _ActionRow) -> None:
        if self._cue is None or not self._editable:
            return
        self._tempo_dial_row = row
        self._tempo_dial_popup.set_value(row.steppers["bpm"].value())
        self._tempo_dial_popup.show_below(row.steppers["bpm"])

    def _set_tempo_from_dial(self, bpm: int) -> None:
        row = self._tempo_dial_row
        if row is not None and self._cue is not None and self._editable:
            row.set_stepper_value("bpm", bpm)

    def _row_index(self, row: _ActionRow) -> int:
        for i in range(self._action_list.count()):
            if self._action_list.itemWidget(self._action_list.item(i)) is row:
                return i
        return -1

    def row(self, index: int) -> _ActionRow:
        return self._action_list.itemWidget(self._action_list.item(index))

    def _refresh_warning(self) -> None:
        duplicates = self._cue.duplicate_state_keys() if self._cue is not None else []
        self._warning.setVisible(bool(duplicates))
        if duplicates:
            names = ", ".join(key_label(k) for k in duplicates)
            self._warning_label.setText(f"Set more than once: {names}. The last one wins.")

    @property
    def warning_text(self) -> str:
        return self._warning_label.text() if not self._warning.isHidden() else ""

    # -------------------------------------------------------------------------
    # Editing
    # -------------------------------------------------------------------------

    def _fill_add_menu(self) -> None:
        self._add_menu.clear()
        self._add_menu.addAction(icons.icon(PATCH_ICON), "Audio patch (live patch)",
                                 lambda: self.add_action(self._live_action(PATCH_KEY)))
        self._add_menu.addAction(icons.icon(TEMPO_ICON), "Tempo (live tempo)",
                                 lambda: self.add_action(self._live_action(TEMPO_KEY)))
        programs = self._add_menu.addMenu("Program change")
        for instrument in self._app.device_library.instruments_with_midi:
            programs.addAction(instrument.name, lambda name=instrument.name: self.add_program_change(name))

    def _live_action(self, key) -> CueAction:
        return self._app.manage_cues.live_state()[key]

    def add_program_change(self, instrument_name: str) -> None:
        """Adds a program change to a device: its clock channel if it gets the clock, its last program sent."""
        instrument = self._app.device_library.get_instrument(instrument_name)
        target = self._app.midi_clock.get_target(instrument_name)
        channel = target.channel if target is not None else 1
        port_name = target.port.name if target is not None else None
        program = self._app.manage_midi_clock.last_program(instrument_name, channel) or 0
        self.add_action(SendMidiProgramChange.for_instrument(instrument, channel, program, port_name))

    def add_action(self, action: CueAction) -> None:
        if self._cue is None or not self._editable:
            return
        self._app.add_cue_action(self._cue, action)
        self._after_edit(rebuild=True)

    def remove_action(self, index: int) -> None:
        if self._cue is None or not self._editable:
            return
        if self._app.remove_cue_action(self._cue, index) is not None:
            self._after_edit(rebuild=True)

    def move_action(self, source: int, destination: int) -> None:
        if self._cue is None or not self._editable:
            return
        if self._app.move_cue_action(self._cue, source, destination):
            self._after_edit(rebuild=True)

    def _on_row_edited(self, row: _ActionRow, action: CueAction) -> None:
        index = self._row_index(row)
        if self._cue is not None and self._editable and self._app.replace_cue_action(self._cue, index, action):
            self._after_edit(rebuild=False)  # Keep the row: its stepper may be auto-repeating

    def _on_rows_moved(self, _parent: QModelIndex, start: int, _end: int, _destination: QModelIndex, row: int):
        # The list moved its row already: move the action, then rebuild the rows from the cue once Qt is done
        destination = row - 1 if row > start else row
        if self._cue is not None and self._app.move_cue_action(self._cue, start, destination):
            self.actionsChanged.emit()
        QTimer.singleShot(0, self.refresh)

    def _rename(self) -> None:
        if self._cue is not None and self._editable and self._name_edit.text() != self._cue.name:
            self._app.rename_cue(self._cue, self._name_edit.text())
            self.actionsChanged.emit()

    def _open_color_popup(self) -> None:
        if self._cue is not None and self._editable:
            self.color_popup.set_color(self._cue.color)
            self.color_popup.show_below(self._color_button)

    def set_color(self, color: CueColor | None) -> None:
        """None for no colour"""
        if self._cue is None or not self._editable or color == self._cue.color:
            return
        self._app.set_cue_color(self._cue, color)
        self._color_button.setIcon(swatch_pixmap(self._cue.color, _SWATCH_SIZE, self.devicePixelRatioF()))
        self.actionsChanged.emit()

    def _after_edit(self, rebuild: bool) -> None:
        if rebuild:
            self._rebuild_rows()
        self._refresh_warning()
        self.actionsChanged.emit()
