from collections.abc import Hashable

from frangilive.app import FrangiliveApp
from frangilive.ui.graph.model import CENTER, GraphEdge, GraphNode

CLOCK = "<clock>"  # Key of the clock node: cannot clash with a device name
CLOCK_PORT = "Clock"


class MidiClockModel:
    """
    The MIDI clock as a graph: the clock in the centre, a node per device (faded without MIDI), and an edge
    from the clock to each clock target, keyed by the target's device name. The clock node shows the transport
    and tempo.
    """

    editable_defaults = False

    def __init__(self, app: FrangiliveApp):
        self._app = app
        self.changed = app.clock_changed  # Clock targets, and the tempo and transport drawn on the clock node

    def nodes(self) -> list[GraphNode]:
        devices = [GraphNode(key=d.name, label=d.name, icon=d.icon_name, enabled=d.has_midi)
                   for d in self._app.device_library.devices]
        live = self._app.live
        clock = GraphNode(key=CLOCK, label="Clock", placement=CENTER, caption=f"{live.bpm:g}",
                          caption_icon="play_button" if live.playing else "stop", accent=live.playing)
        return devices + [clock]

    def edges(self) -> list[GraphEdge]:
        return [GraphEdge(t.device.name, CLOCK, CLOCK_PORT, t.device.name, t.port.name)
                for t in self._app.midi_clock.targets]

    def outputs(self, node: str) -> list[str]:
        return [CLOCK_PORT] if node == CLOCK else []

    def inputs(self, node: str) -> list[str]:
        device = self._app.device_library.get_device(node)
        return [p.name for p in device.midi_inputs] if device is not None else []

    def default_output(self, node: str) -> str | None:
        return next(iter(self.outputs(node)), None)

    def default_input(self, node: str) -> str | None:
        return next(iter(self.inputs(node)), None)

    def can_connect(self, source: str, target: str) -> bool:
        """From the clock to a device with a MIDI input that is not a clock target yet."""
        return (source == CLOCK and target != CLOCK and bool(self.inputs(target))
                and self._app.midi_clock.get_target(target) is None)

    def connect(self, source: str, source_port: str, target: str, target_port: str) -> str | None:
        return target if source == CLOCK and self._app.connect_midi_clock(target, target_port) else None

    def reconnect(self, edge: Hashable, source: str, source_port: str, target: str, target_port: str) -> str | None:
        """Only the target end moves: the clock is the only source."""
        return target if source == CLOCK and self._app.move_midi_clock(edge, target, target_port) else None

    def disconnect(self, edge: Hashable) -> bool:
        return self._app.disconnect_midi_clock(edge)

    def set_default_output(self, node: str, port: str) -> bool:
        return False

    def set_default_input(self, node: str, port: str) -> bool:
        return False
