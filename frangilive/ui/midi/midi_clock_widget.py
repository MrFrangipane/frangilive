from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt, Signal, QSignalBlocker
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QDial, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from frangilive.app import FrangiliveApp
from frangilive.devices.domain.audio_instrument import AudioInstrument
from frangilive.devices.domain.midi_port import MidiPort
from frangilive.midi.domain.midi_clock import MAX_BPM, MIN_BPM
from frangilive.ui.patcher.config import PatcherWidgetConfig
from frangilive.ui.patcher.geometry import node_shape
from frangilive.ui.patcher.patcher_widget import PatcherWidget

# The clock is drawn as a node in the middle of the device circle
CLOCK_NODE = AudioInstrument(name="Clock")
CLOCK_PORT = MidiPort("Clock", "")

_BUTTON_HEIGHT = 44
_PANEL_WIDTH = 190
_MARGIN = 9


@dataclass(frozen=True)
class ClockWire:
    """A clock target, shaped like a patcher connection so the patcher can draw and hit-test it."""
    source_instrument: AudioInstrument
    source_port: MidiPort
    target_instrument: AudioInstrument
    target_port: MidiPort


class _ClockWires:
    def __init__(self, app: FrangiliveApp):
        self._app = app

    @property
    def connections(self) -> list[ClockWire]:
        return [ClockWire(CLOCK_NODE, CLOCK_PORT, t.instrument, t.port) for t in self._app.midi_clock.targets]

    @staticmethod
    def would_create_cycle_between(source_name: str, target_name: str) -> bool:
        return False


class _Stepper(QWidget):
    """Touch-friendly integer input: [-] value [+] (hold a button to repeat)."""
    valueChanged = Signal(int)

    def __init__(self, text: str, minimum: int, maximum: int, parent: QWidget | None = None):
        super().__init__(parent)
        self._text, self._minimum, self._maximum, self._value = text, minimum, maximum, minimum
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._label = QLabel()
        self._label.setAlignment(Qt.AlignCenter)
        self.minus_button = QPushButton("-")
        self.plus_button = QPushButton("+")
        for button, step in ((self.minus_button, -1), (self.plus_button, 1)):
            button.setFixedSize(_BUTTON_HEIGHT, _BUTTON_HEIGHT)
            button.setAutoRepeat(True)
            button.clicked.connect(lambda _=False, s=step: self._step(s))
        layout.addWidget(self.minus_button)
        layout.addWidget(self._label, 1)
        layout.addWidget(self.plus_button)
        self._refresh()

    def value(self) -> int:
        return self._value

    def setValue(self, value: int) -> None:
        self._value = max(self._minimum, min(self._maximum, int(value)))
        self._refresh()

    def _step(self, step: int) -> None:
        value = self._value
        self.setValue(value + step)
        if self._value != value:
            self.valueChanged.emit(self._value)

    def _refresh(self) -> None:
        self._label.setText(self._text.format(self._value))


class MidiClockWidget(PatcherWidget):
    """
    MIDI context: the clock sits in the middle of the device circle. Drag from the clock to a device
    to send it clock and transport. Tap a wire to choose what it receives (clock, transport), its MIDI
    channel, and to send a program change. The Start/Stop button and the tempo are on the right.
    """

    port_defaults_menu = False

    def __init__(self, app: FrangiliveApp, config: PatcherWidgetConfig | None = None, parent: QWidget | None = None):
        super().__init__(app=app, config=config if config is not None else PatcherWidgetConfig(wire_curvature=0.0),
                         parent=parent)
        self._init_transport_panel()
        self._sync_wire_inspector()

    # -------------------------------------------------------------------------
    # Patcher hooks
    # -------------------------------------------------------------------------

    def _patcher_view(self, app: FrangiliveApp):
        return _ClockWires(app)

    def _inspector_width(self) -> int:
        return 0

    def _outputs(self, device: AudioInstrument) -> list:
        return [CLOCK_PORT] if device is CLOCK_NODE else []

    def _inputs(self, device: AudioInstrument) -> list:
        return [] if device is CLOCK_NODE else device.midi_inputs

    def _default_output(self, device: AudioInstrument):
        outputs = self._outputs(device)
        return outputs[0] if outputs else None

    def _default_input(self, device: AudioInstrument):
        inputs = self._inputs(device)
        return inputs[0] if inputs else None

    def _is_device_enabled(self, device: AudioInstrument) -> bool:
        return device is CLOCK_NODE or device.has_midi

    def _calculate_node_rects(self) -> dict[str, QRectF]:
        rects = super()._calculate_node_rects()
        center = self._canvas_center()
        width, height = self._config.node_width, self._config.node_height
        rects[CLOCK_NODE.name] = QRectF(center.x() - width / 2.0, center.y() - height / 2.0, width, height)
        self._node_rects = rects
        return rects

    def _get_device_at_pos(self, pos: QPointF) -> AudioInstrument | None:
        rect = self._node_rects.get(CLOCK_NODE.name)
        padding = self._config.node_touch_padding
        if rect is not None and node_shape(rect.adjusted(-padding, -padding, padding, padding)).contains(pos):
            return CLOCK_NODE
        return super()._get_device_at_pos(pos)

    def _is_target_valid_for_connection(self, source: AudioInstrument, target: AudioInstrument) -> bool:
        return (source is CLOCK_NODE and target is not CLOCK_NODE and bool(target.midi_inputs)
                and self._app.midi_clock.get_target(target.name) is None)

    def _connect_devices(self, source: AudioInstrument, source_port: str, target: AudioInstrument, target_port: str):
        if self._app.connect_midi_clock(target.name, target_port):
            self._selected_key = (CLOCK_NODE.name, CLOCK_PORT.name, target.name, target_port)
            self.connectionChanged.emit()
        self.update()

    def _disconnect_connection(self, connection: ClockWire):
        if self._app.disconnect_midi_clock(connection.target_instrument.name):
            self.connectionChanged.emit()
        self.update()

    def _draw_device_nodes(self, painter: QPainter, node_rects: dict[str, QRectF]):
        super()._draw_device_nodes(painter, node_rects)
        rect = node_rects.get(CLOCK_NODE.name)
        if rect is None:
            return
        self._draw_device_node(painter, CLOCK_NODE, rect)
        font = QFont(self.font())
        font.setBold(True)
        font.setPointSize(self._config.node_name_font_size)
        painter.setFont(font)
        playing = self._app.manage_midi_clock.playing
        painter.setPen(QColor(self._config.primary_cable_color if playing else self._config.node_text_color))
        text_rect = rect.adjusted(0, self._config.node_name_rect_y_padding + self._config.node_name_rect_height, 0, 0)
        painter.drawText(text_rect, Qt.AlignCenter, f"{'▶' if playing else '■'} {self._app.midi_clock.bpm:g}")

    # -------------------------------------------------------------------------
    # Wire panel (bottom left)
    # -------------------------------------------------------------------------

    def _init_wire_inspector(self):
        self._wire_inspector = QWidget(self)
        self._wire_inspector.setFixedWidth(_PANEL_WIDTH)
        layout = QVBoxLayout(self._wire_inspector)
        layout.setContentsMargins(0, 0, 0, 0)
        self._target_label = QLabel()
        self._target_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self._target_label)

        flags = QHBoxLayout()
        self._clock_button = QPushButton("Clock")
        self._transport_button = QPushButton("Transport")
        for button in (self._clock_button, self._transport_button):
            button.setCheckable(True)
            button.setMinimumHeight(_BUTTON_HEIGHT)
            flags.addWidget(button)
        self._clock_button.toggled.connect(lambda checked: self._set_selected_flags(clock=checked))
        self._transport_button.toggled.connect(lambda checked: self._set_selected_flags(transport=checked))
        layout.addLayout(flags)

        self._channel_stepper = _Stepper("Ch {}", 1, 16)
        self._channel_stepper.valueChanged.connect(self._set_selected_channel)
        layout.addWidget(self._channel_stepper)
        self._program_stepper = _Stepper("PC {}", 0, 127)
        layout.addWidget(self._program_stepper)
        self._send_program_button = QPushButton("Send PC")
        self._send_program_button.setMinimumHeight(_BUTTON_HEIGHT)
        self._send_program_button.clicked.connect(self._send_selected_program)
        layout.addWidget(self._send_program_button)

        self._delete_wire_button = QPushButton("Delete wire")
        self._delete_wire_button.setProperty("accent", 2)
        self._delete_wire_button.setMinimumHeight(_BUTTON_HEIGHT)
        self._delete_wire_button.clicked.connect(self._delete_selected_connection)
        layout.addWidget(self._delete_wire_button)
        self._synced_key = None
        self._wire_inspector.show()
        self._sync_wire_inspector()

    def _selected_target(self):
        return self._app.midi_clock.get_target(self._selected_key[2]) if self._selected_connection() else None

    def _sync_wire_inspector(self):
        if hasattr(self, "_bpm_dial"):
            self._sync_transport_panel()
        target = self._selected_target()
        if target is None:
            self._selected_key = None
        for control in (self._clock_button, self._transport_button, self._channel_stepper, self._program_stepper,
                        self._send_program_button, self._delete_wire_button):
            control.setEnabled(target is not None)
        self._target_label.setText(f"{target.instrument.name} ({target.port.name})" if target else "Tap a wire")
        with QSignalBlocker(self._clock_button), QSignalBlocker(self._transport_button):
            self._clock_button.setChecked(bool(target and target.clock))
            self._transport_button.setChecked(bool(target and target.transport))
        self._channel_stepper.setValue(target.channel if target else 1)
        # Keep the program being dialed in until another wire is selected
        if self._selected_key != self._synced_key:
            self._program_stepper.setValue(target.program if target else 0)
            self._synced_key = self._selected_key

    def _set_selected_flags(self, clock: bool | None = None, transport: bool | None = None):
        target = self._selected_target()
        if target is not None:
            self._app.set_midi_clock_flags(target.instrument.name, clock=clock, transport=transport)
        self.update()

    def _set_selected_channel(self, channel: int):
        target = self._selected_target()
        if target is not None:
            self._app.set_midi_channel(target.instrument.name, channel)
        self.update()

    def _send_selected_program(self):
        target = self._selected_target()
        if target is not None:
            self._app.send_midi_program_change(target.instrument.name, self._program_stepper.value())
        self.update()

    # -------------------------------------------------------------------------
    # Transport panel (top right)
    # -------------------------------------------------------------------------

    def _init_transport_panel(self):
        self._transport_panel = QWidget(self)
        self._transport_panel.setFixedWidth(_PANEL_WIDTH)
        layout = QGridLayout(self._transport_panel)
        layout.setContentsMargins(0, 0, 0, 0)
        self._play_button = QPushButton("Start")
        self._play_button.setCheckable(True)
        self._play_button.setProperty("accent", 1)
        self._play_button.setMinimumHeight(_BUTTON_HEIGHT)
        self._play_button.clicked.connect(self._toggle_transport)
        layout.addWidget(self._play_button, 0, 0, 1, 2)

        self._bpm_dial = QDial()
        self._bpm_dial.setRange(int(MIN_BPM), int(MAX_BPM))
        self._bpm_dial.setNotchesVisible(True)
        self._bpm_dial.setFixedSize(130, 130)
        self._bpm_dial.valueChanged.connect(self._set_bpm)
        layout.addWidget(self._bpm_dial, 1, 0, 1, 2, Qt.AlignHCenter)
        self._bpm_stepper = _Stepper("{} BPM", int(MIN_BPM), int(MAX_BPM))
        self._bpm_stepper.valueChanged.connect(self._set_bpm)
        layout.addWidget(self._bpm_stepper, 2, 0, 1, 2)
        self._transport_panel.show()
        self._sync_transport_panel()
        self._layout_panels()

    def _sync_transport_panel(self):
        bpm = round(self._app.midi_clock.bpm)
        playing = self._app.manage_midi_clock.playing
        with QSignalBlocker(self._bpm_dial), QSignalBlocker(self._play_button):
            self._bpm_dial.setValue(bpm)
            self._play_button.setChecked(playing)
            self._play_button.setText("Stop" if playing else "Start")
        self._bpm_stepper.setValue(bpm)

    def _toggle_transport(self):
        if self._app.manage_midi_clock.playing:
            self._app.stop_midi_transport()
        else:
            self._app.start_midi_transport()
        self.update()

    def _set_bpm(self, bpm: int):
        self._app.set_midi_bpm(bpm)
        self.update()

    # -------------------------------------------------------------------------
    # Layout
    # -------------------------------------------------------------------------

    def _layout_panels(self):
        height = self._wire_inspector.sizeHint().height()
        self._wire_inspector.setGeometry(_MARGIN, self.height() - height - _MARGIN, _PANEL_WIDTH, height)
        if hasattr(self, "_transport_panel"):
            height = self._transport_panel.sizeHint().height()
            self._transport_panel.setGeometry(self.width() - _PANEL_WIDTH - _MARGIN, _MARGIN, _PANEL_WIDTH, height)

    def resizeEvent(self, event):
        QWidget.resizeEvent(self, event)
        self._layout_panels()
