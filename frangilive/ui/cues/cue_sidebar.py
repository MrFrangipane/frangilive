from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget
from pyside6helpers.css import set_style_property

from frangilive.app import FrangiliveApp
from frangilive.cues.domain.cue_action import StateKey
from frangilive.ui import icons
from frangilive.ui.app_events import subscribe
from frangilive.ui.cues.capture_dialog import NEW, SAVE, CaptureDialog
from frangilive.ui.cues.cue_edit_bar import CueEditBar
from frangilive.ui.cues.cue_list_view import CueListWidget
from frangilive.ui.cues.labels import cue_title
from frangilive.ui.cues.playback_bar import PlaybackBar
from frangilive.ui.metrics import CUE_SIDEBAR_WIDTH, GUTTER
from frangilive.ui.widgets.stepper import BUTTON_HEIGHT


class CueSidebar(QWidget):
    """
    Touch-friendly cue sidebar for playback, always visible.

    The live cue (play icon, filled) is what plays; the standby cue (outlined) is what GO fires. Tapping a row
    moves standby only; holding a row for a second fires it. A dot marks the live cue when what plays differs
    from it.

    Edit mode adds Save / New (with toggles choosing what to capture), Delete and Empty Patch.
    Show mode leaves GO, Previous and standby selection only.

    The only part that talks to the app: the list, the bars and the capture popup are passive.
    """

    editModeChanged = Signal(bool)

    def __init__(self, app: FrangiliveApp, parent: QWidget | None = None):
        super().__init__(parent)
        self._app = app
        self._edit_mode = True
        self.setFixedWidth(CUE_SIDEBAR_WIDTH)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(GUTTER, GUTTER, GUTTER, GUTTER)
        layout.setSpacing(GUTTER)

        header = QHBoxLayout()
        title_label = QLabel("CUES")
        set_style_property(title_label, "role", "header")
        header.addWidget(title_label, 1)
        self.edit_mode_button = QPushButton("Edit")
        self.edit_mode_button.setCheckable(True)
        self.edit_mode_button.setMinimumHeight(BUTTON_HEIGHT)  # As the top bar: the cue list lines up with the editor
        self.edit_mode_button.setChecked(self._edit_mode)
        icons.set_button_icon(self.edit_mode_button, "pencil")
        self.edit_mode_button.toggled.connect(self.set_edit_mode)
        header.addWidget(self.edit_mode_button)
        layout.addLayout(header)

        self.cue_list = CueListWidget(self)
        self.cue_list.rowTapped.connect(self._on_row_tapped)
        self.cue_list.rowHeld.connect(self._on_row_held)
        layout.addWidget(self.cue_list, 1)

        self.capture_dialog = CaptureDialog(self)
        self.capture_dialog.confirmed.connect(self._on_capture_confirmed)

        self.edit_bar = CueEditBar(self)
        self.edit_bar.newRequested.connect(lambda: self.open_capture(NEW))
        self.edit_bar.saveRequested.connect(lambda: self.open_capture(SAVE))
        self.edit_bar.deleteRequested.connect(self.delete_cue)
        self.edit_bar.emptyRequested.connect(self.empty_patch)
        layout.addWidget(self.edit_bar)

        self.playback_bar = PlaybackBar(self)
        self.playback_bar.firstRequested.connect(self.go_to_first_cue)
        self.playback_bar.previousRequested.connect(self.go_to_previous_cue)
        self.playback_bar.goRequested.connect(self.go)
        layout.addWidget(self.playback_bar)

        self.refresh_cues()
        # Rows, positions, and the modified marker (live state vs live cue: patch and MIDI)
        subscribe(self, (app.cues_changed, app.live_changed, app.patch_changed, app.clock_changed),
                  self.refresh_cues)

    # -------------------------------------------------------------------------
    # Display
    # -------------------------------------------------------------------------

    @property
    def edit_mode(self) -> bool:
        return self._edit_mode

    def set_edit_mode(self, edit: bool) -> None:
        edit = bool(edit)
        if self.edit_mode_button.isChecked() != edit:
            self.edit_mode_button.setChecked(edit)  # Comes back here through toggled
            return
        changed = edit != self._edit_mode
        self._edit_mode = edit
        self.edit_mode_button.setText("Edit" if edit else "Show")
        icons.set_button_icon(self.edit_mode_button, "pencil" if edit else "vision")
        if not edit:
            self.close_capture()
        self.edit_bar.setVisible(edit)
        self.playback_bar.set_first_visible(edit)
        if changed:
            self.editModeChanged.emit(edit)

    def refresh_cues(self):
        """Updates the cue rows and the buttons."""
        cue_list = self._app.cues
        self.cue_list.show_cues(cue_list, modified=self._app.is_live_cue_modified())
        self.playback_bar.set_state(has_cues=len(cue_list) > 0, has_standby=cue_list.standby_cue is not None)
        self.edit_bar.set_can_delete(len(cue_list) > 0)
        if self.capture_dialog.mode is not None:
            self.capture_dialog.set_title(self._capture_title(self.capture_dialog.mode))

    def _on_row_tapped(self, row: int):
        if 0 <= row < len(self._app.cues) and row != self._app.cues.standby_index:
            self.select_cue(row)

    def _on_row_held(self, row: int):
        if 0 <= row < len(self._app.cues):
            self.go_to_cue(row)

    def _scroll_to_positions(self):
        """After this widget moved the live cue. The rows themselves follow the app's events."""
        cues = self._app.cues
        self.cue_list.scroll_to((cues.live_index, cues.standby_index))  # Standby last: it matters most for GO

    # -------------------------------------------------------------------------
    # Playback
    # -------------------------------------------------------------------------

    def select_cue(self, index: int):
        """Moves standby. Fires nothing."""
        self._app.select_cue(index)

    def go(self):
        """GO: fires the standby cue."""
        if self._app.go() is not None:
            self._scroll_to_positions()

    def go_to_cue(self, index: int):
        """Fires the given cue: makes it standby, then GO."""
        if self._app.cues.standby_index != index and self._app.select_cue(index) is None:
            return
        self.go()

    def go_to_first_cue(self):
        if self._app.go_to_first_cue() is not None:
            self._scroll_to_positions()

    def go_to_previous_cue(self):
        if self._app.go_to_previous_cue() is not None:
            self._scroll_to_positions()

    # -------------------------------------------------------------------------
    # Editing
    # -------------------------------------------------------------------------

    def open_capture(self, mode: str):
        """Shows the capture toggles for Save (SAVE) or New (NEW). Save without a live cue creates one."""
        if not self._edit_mode:
            return
        live_cue = self._app.cues.live_cue
        if mode == SAVE and live_cue is None:
            mode = NEW
        cue = live_cue if mode == SAVE else None
        keys = self._app.capture_keys(cue)
        checked = cue.state_keys() if cue is not None else keys
        self.capture_dialog.open_for(mode, self._capture_title(mode), keys, checked)

    def _capture_title(self, mode: str) -> str:
        cue_list = self._app.cues
        if mode == SAVE and cue_list.live_cue is not None:
            return f"Save into {cue_title(cue_list.live_index, cue_list.live_cue)}:"
        return "New cue capturing:"

    def capture_selection(self) -> list[StateKey]:
        return self.capture_dialog.selection()

    def set_capture_checked(self, key: StateKey, checked: bool) -> None:
        self.capture_dialog.set_checked(key, checked)

    def confirm_capture(self):
        self.capture_dialog.confirm()

    def close_capture(self):
        self.capture_dialog.close_capture()

    def _on_capture_confirmed(self, mode: str, keys: list[StateKey]):
        if mode == SAVE:
            self.save_live_cue(keys)
        elif mode == NEW:
            self.create_new_cue(keys)

    def create_new_cue(self, keys: list[StateKey] | None = None):
        """New cue after the live one, capturing the live state (all of it by default). It becomes live."""
        self._app.create_cue(keys)

    def save_live_cue(self, keys: list[StateKey] | None = None):
        """Captures the live state into the live cue (the keys it already sets by default)."""
        if self._app.cues.live_cue is None:
            self.create_new_cue(keys)
            return
        self._app.save_live_cue(keys)

    def delete_cue(self):
        """Deletes the standby cue (the live one at the end of the list); deleting the live cue recalls the next."""
        live_before = self._app.cues.live_cue
        if self._app.delete_cue() is not None and self._app.cues.live_cue is not live_before:
            self._scroll_to_positions()

    def empty_patch(self):
        """Clears all live connections from the patch and the audio router."""
        self._app.empty_patch()
