from frangilive.midi.interfaces.midi_router import MidiRouterGateway
from frangilive.patcher.domain.midi_connection import MidiConnection
from frangilive.patcher.domain.patcher import Patcher


class ManageMidiConnectionsUseCase:
    def __init__(self, router_gateway: MidiRouterGateway, patcher: Patcher):
        self.router_gateway = router_gateway
        self.patcher = patcher

    def _probe(self, source_name, source_port_name, target_name, target_port_name) -> MidiConnection | None:
        source = self.patcher.device_library.get_instrument(source_name)
        target = self.patcher.device_library.get_instrument(target_name)
        if not source or not target:
            return None
        return MidiConnection(source, source.get_midi_output(source_port_name),
                              target, target.get_midi_input(target_port_name))

    def connect(self, source_name: str, source_port_name: str, target_name: str, target_port_name: str) -> bool:
        connection = self._probe(source_name, source_port_name, target_name, target_port_name)
        if connection is None or connection in self.patcher.connections:
            return False
        if not self.patcher.can_add_connection(connection):
            return False
        self.apply_connections([*self.patcher.connections, connection])
        return True

    def disconnect(self, source_name: str, source_port_name: str, target_name: str, target_port_name: str) -> bool:
        connection = self._probe(source_name, source_port_name, target_name, target_port_name)
        if connection is None or connection not in self.patcher.connections:
            return False
        self.apply_connections([c for c in self.patcher.connections if c != connection])
        return True

    def clear_all_connections(self) -> None:
        self.apply_connections([])

    def apply_connections(self, connections: list[MidiConnection]) -> None:
        candidate = Patcher(self.patcher.device_library)
        for connection in connections:
            if connection not in candidate.connections and candidate.can_add_connection(connection):
                candidate.add_connection(connection)
        self.router_gateway.set_connections(
            [(c.source_port.pattern, c.target_port.pattern) for c in candidate.connections])
        self.patcher.connections[:] = candidate.connections
