from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QWidget
from pyside6helpers import icons as library_icons

from frangilive.app import FrangiliveApp
from frangilive.devices.domain.device import Device
from frangilive.devices.domain.midi_port import MidiPort
from frangilive.events import Event
from frangilive.ui.patcher.config import PatcherWidgetConfig
from frangilive.ui.patcher.geometry import node_shape
from frangilive.ui.patcher.patcher_widget import PatcherWidget

# The clock is drawn as a node in the middle of the device circle
CLOCK_NODE = Device(name="Clock")
CLOCK_PORT = MidiPort("Clock", "")

@dataclass(frozen=True)
class ClockWire:
    """A clock target, shaped like a patcher connection so the patcher can draw and hit-test it."""
    source_device: Device
    source_port: MidiPort
    target_device: Device
    target_port: MidiPort


class _ClockWires:
    def __init__(self, app: FrangiliveApp):
        self._app = app

    @property
    def connections(self) -> list[ClockWire]:
        return [ClockWire(CLOCK_NODE, CLOCK_PORT, t.device, t.port) for t in self._app.midi_clock.targets]

    @staticmethod
    def would_create_cycle_between(source_name: str, target_name: str) -> bool:
        return False

    def involving(self, device_name: str) -> list[ClockWire]:
        return [w for w in self.connections if device_name in (w.source_device.name, w.target_device.name)]


class MidiClockWidget(PatcherWidget):
    """
    MIDI canvas: the clock sits in the middle of the device circle. Drag from the clock to a device
    to send it clock and transport. Tap a wire to edit it in the wire panel (see MidiContextWidget).
    The Start/Stop button and the tempo are in the main window's top bar (TransportBar).
    """

    port_defaults_menu = False

    def __init__(self, app: FrangiliveApp, config: PatcherWidgetConfig | None = None, parent: QWidget | None = None):
        super().__init__(app=app, config=config if config is not None else PatcherWidgetConfig(wire_curvature=0.0),
                         parent=parent)

    # -------------------------------------------------------------------------
    # Patcher hooks
    # -------------------------------------------------------------------------

    def _refresh_event(self, app: FrangiliveApp) -> Event:
        return app.clock_changed  # Clock targets, and the tempo and transport drawn on the clock node

    def _patcher_view(self, app: FrangiliveApp):
        return _ClockWires(app)

    def _outputs(self, device: Device) -> list:
        return [CLOCK_PORT] if device is CLOCK_NODE else []

    def _inputs(self, device: Device) -> list:
        return [] if device is CLOCK_NODE else device.midi_inputs

    def _default_output(self, device: Device):
        outputs = self._outputs(device)
        return outputs[0] if outputs else None

    def _default_input(self, device: Device):
        inputs = self._inputs(device)
        return inputs[0] if inputs else None

    def _is_device_enabled(self, device: Device) -> bool:
        return device is CLOCK_NODE or device.has_midi

    def _calculate_node_rects(self) -> dict[str, QRectF]:
        rects = super()._calculate_node_rects()
        center = self._canvas_center()
        width, height = self._config.node_width, self._config.node_height
        rects[CLOCK_NODE.name] = QRectF(center.x() - width / 2.0, center.y() - height / 2.0, width, height)
        self._node_rects = rects
        return rects

    def _get_device_at_pos(self, pos: QPointF) -> Device | None:
        rect = self._node_rects.get(CLOCK_NODE.name)
        padding = self._config.node_touch_padding
        if rect is not None and node_shape(rect.adjusted(-padding, -padding, padding, padding)).contains(pos):
            return CLOCK_NODE
        return super()._get_device_at_pos(pos)

    def _is_target_valid_for_connection(self, source: Device, target: Device) -> bool:
        return (source is CLOCK_NODE and target is not CLOCK_NODE and bool(target.midi_inputs)
                and self._app.midi_clock.get_target(target.name) is None)

    def _connect_devices(self, source: Device, source_port: str, target: Device, target_port: str):
        if self._app.connect_midi_clock(target.name, target_port):
            self._selected_key = (CLOCK_NODE.name, CLOCK_PORT.name, target.name, target_port)
        self.refresh()  # Selects the new wire, or ends a failed drag

    def disconnect_connection(self, connection: ClockWire):
        if not self._app.disconnect_midi_clock(connection.target_device.name):
            self.refresh()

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
        playing = self._app.live.playing
        color = QColor(self._config.primary_cable_color if playing else self._config.node_text_color)
        painter.setPen(color)
        text_rect = rect.adjusted(0, self._config.node_name_rect_y_padding + self._config.node_name_rect_height, 0, 0)
        # Play / stop icon, then the tempo: centered together
        bpm_text = f"{self._app.live.bpm:g}"
        icon_size = painter.fontMetrics().height() * 3 // 4
        gap = icon_size // 3
        total_width = icon_size + gap + painter.fontMetrics().horizontalAdvance(bpm_text)
        left = text_rect.center().x() - total_width / 2
        icon = library_icons.pixmap("play_button" if playing else "stop", icon_size, color,
                                    painter.device().devicePixelRatioF())
        painter.drawPixmap(QPointF(left, text_rect.center().y() - icon_size / 2), icon)
        painter.drawText(QRectF(left + icon_size + gap, text_rect.top(), total_width, text_rect.height()),
                         Qt.AlignVCenter | Qt.AlignLeft, bpm_text)
