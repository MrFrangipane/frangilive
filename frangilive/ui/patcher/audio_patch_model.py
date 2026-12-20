from collections.abc import Hashable

from frangilive.app import FrangiliveApp
from frangilive.patcher.domain.audio_connection import AudioConnection, ConnectionKey
from frangilive.ui.graph.model import GraphEdge, GraphNode


class AudioPatchModel:
    """The live audio patch as a graph: a node per device, an edge per connection, keyed by `AudioConnection.key`."""

    editable_defaults = True

    def __init__(self, app: FrangiliveApp):
        self._app = app
        self.changed = app.patch_changed

    def connection(self, key: Hashable | None) -> AudioConnection | None:
        """The live connection behind an edge key."""
        return self._app.live.patch.find(key) if key is not None else None

    def nodes(self) -> list[GraphNode]:
        return [GraphNode(key=d.name, label=d.name, icon=d.icon_name) for d in self._app.device_library.devices]

    @staticmethod
    def edge(c: AudioConnection) -> GraphEdge:
        return GraphEdge(c.key, c.source_device.name, c.source_port.name, c.target_device.name, c.target_port.name)

    def edges(self) -> list[GraphEdge]:
        return [self.edge(c) for c in self._app.live.patch.connections]

    def outputs(self, node: str) -> list[str]:
        device = self._app.device_library.get_device(node)
        return [p.name for p in device.outputs] if device is not None else []

    def inputs(self, node: str) -> list[str]:
        device = self._app.device_library.get_device(node)
        return [p.name for p in device.inputs] if device is not None else []

    def default_output(self, node: str) -> str | None:
        port = self._app.default_output(node)
        return port.name if port is not None else None

    def default_input(self, node: str) -> str | None:
        port = self._app.default_input(node)
        return port.name if port is not None else None

    def can_connect(self, source: str, target: str) -> bool:
        """The target has inputs, and the new edge would not close a loop."""
        return (source != target and bool(self.inputs(target))
                and not self._app.live.patch.would_create_cycle_between(source, target))

    def connect(self, source: str, source_port: str, target: str, target_port: str) -> ConnectionKey | None:
        if self._app.connect(source, source_port, target, target_port):
            return source, source_port, target, target_port
        return None

    def reconnect(self, edge: Hashable, source: str, source_port: str, target: str, target_port: str
                  ) -> ConnectionKey | None:
        connection = self.connection(edge)
        if connection is not None and self._app.move_connection(connection, source, source_port, target, target_port):
            return source, source_port, target, target_port
        return None

    def disconnect(self, edge: Hashable) -> bool:
        connection = self.connection(edge)
        return connection is not None and self._app.disconnect(connection)

    def set_default_output(self, node: str, port: str) -> bool:
        return self._app.set_default_output(node, port)

    def set_default_input(self, node: str, port: str) -> bool:
        return self._app.set_default_input(node, port)
