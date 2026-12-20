from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget
from pyside6helpers.css import set_style_property

from frangilive.app import FrangiliveApp
from frangilive.ui import icons
from frangilive.ui.midi.midi_clock_widget import MidiClockWidget
from frangilive.ui.patcher.config import PatcherWidgetConfig
from frangilive.ui.patcher.context_widget import PatcherContextWidget, WirePanel
from frangilive.ui.widgets import Stepper
from frangilive.ui.widgets.stepper import BUTTON_HEIGHT


class MidiWirePanel(WirePanel):
    """
    Selected clock wire: what it receives (clock, transport), its MIDI channel, and a program: stepping it
    sends the program change.
    """
    clockChanged = Signal()  # A program change was sent: what a cue can capture

    def __init__(self, app: FrangiliveApp, canvas: MidiClockWidget, parent: QWidget | None = None):
        super().__init__(app, canvas, parent)
        self._synced_key = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.target_label = QLabel()
        self.target_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.target_label)

        flags = QHBoxLayout()
        self.clock_button = QPushButton("Clock")
        self.transport_button = QPushButton("Transport")
        for button in (self.clock_button, self.transport_button):
            button.setCheckable(True)
            button.setMinimumHeight(BUTTON_HEIGHT)
            flags.addWidget(button)
        self.clock_button.toggled.connect(lambda checked: self._set_flags(clock=checked))
        self.transport_button.toggled.connect(lambda checked: self._set_flags(transport=checked))
        layout.addLayout(flags)

        self.channel_stepper = Stepper("Ch {}", 1, 16)
        self.channel_stepper.valueChanged.connect(self._set_channel)
        layout.addWidget(self.channel_stepper)
        self.program_stepper = Stepper("PC {}", 0, 127)
        self.program_stepper.valueChanged.connect(self._send_program)  # Each step sends it
        layout.addWidget(self.program_stepper)
        layout.addStretch(1)

        self.delete_button = QPushButton("Delete wire")
        set_style_property(self.delete_button, "accent", "2")
        icons.set_button_icon(self.delete_button, "trash")
        self.delete_button.setMinimumHeight(BUTTON_HEIGHT)
        self.delete_button.clicked.connect(self._delete)
        layout.addWidget(self.delete_button)
        self._follow_canvas()

    def _target(self):
        wire = self._canvas.selected_connection()
        return self._app.midi_clock.get_target(wire.target_instrument.name) if wire is not None else None

    def sync(self) -> None:
        target = self._target()
        for control in (self.clock_button, self.transport_button, self.channel_stepper, self.program_stepper,
                        self.delete_button):
            control.setEnabled(target is not None)
        self.target_label.setText(f"{target.instrument.name} ({target.port.name})" if target else "Tap a wire")
        with QSignalBlocker(self.clock_button), QSignalBlocker(self.transport_button):
            self.clock_button.setChecked(bool(target and target.clock))
            self.transport_button.setChecked(bool(target and target.transport))
        self.channel_stepper.setValue(target.channel if target else 1)
        # Keep the program being dialed in until another wire is selected
        key = self._canvas.selected_key if target is not None else None
        if key != self._synced_key:
            self.program_stepper.setValue(target.program if target else 0)
            self._synced_key = key

    def _set_flags(self, clock: bool | None = None, transport: bool | None = None) -> None:
        target = self._target()
        if target is not None:
            self._app.set_midi_clock_flags(target.instrument.name, clock=clock, transport=transport)
        self._canvas.refresh()

    def _set_channel(self, channel: int) -> None:
        target = self._target()
        if target is not None:
            self._app.set_midi_channel(target.instrument.name, channel)
        self._canvas.refresh()

    def _send_program(self) -> None:
        target = self._target()
        if target is not None and self._app.send_midi_program_change(
                target.instrument.name, self.program_stepper.value()):
            self.clockChanged.emit()
        self._canvas.refresh()

    def _delete(self) -> None:
        wire = self._canvas.selected_connection()
        if wire is not None:
            self._canvas.disconnect_connection(wire)
        else:
            self._canvas.refresh()


class MidiContextWidget(PatcherContextWidget):
    """MIDI context: [ wire panel | clock canvas ]."""
    clockChanged = Signal()  # A program change was sent: what a cue can capture

    def __init__(self, app: FrangiliveApp, config: PatcherWidgetConfig | None = None, parent: QWidget | None = None):
        canvas = MidiClockWidget(app=app, config=config)
        panel = MidiWirePanel(app, canvas)
        super().__init__(canvas, panel, parent)
        panel.clockChanged.connect(self.clockChanged)
