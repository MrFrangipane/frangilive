from dataclasses import replace

from frangilive.devices.domain.audio_port import AudioPort
from frangilive.patcher.domain.audio_connection import AudioConnection
from frangilive.patcher.domain.patcher import Patcher
from frangilive.audio.interfaces.audio_router import AudioRouterGateway


class ManageConnectionsUseCase:
    def __init__(self, router_gateway: AudioRouterGateway, patcher: Patcher):
        self.router_gateway = router_gateway
        self.patcher = patcher

    def connect(self, source_name: str, source_port_name: str, target_name: str, target_port_name: str) -> bool:
        source = self.patcher.device_library.get_instrument(source_name)
        target = self.patcher.device_library.get_instrument(target_name)

        if not source or not target:
            return False

        source_port = source.get_output(source_port_name)
        target_port = target.get_input(target_port_name)

        connection = AudioConnection(source, source_port, target, target_port)
        if any(self._same_ports(connection, existing) for existing in self.patcher.connections):
            return False

        if not self.patcher.can_add_connection(connection):
            return False

        self.apply_connections([*self.patcher.connections, connection])
        return True

    def disconnect(self, source_name: str, source_port_name: str, target_name: str, target_port_name: str) -> bool:
        source = self.patcher.device_library.get_instrument(source_name)
        target = self.patcher.device_library.get_instrument(target_name)

        if not source or not target:
            return False

        source_port = source.get_output(source_port_name)
        target_port = target.get_input(target_port_name)

        probe = AudioConnection(source, source_port, target, target_port)
        connection = next((c for c in self.patcher.connections if self._same_ports(probe, c)), None)
        if connection is None:
            return False

        self.apply_connections([c for c in self.patcher.connections if c is not connection])
        return True

    @staticmethod
    def _same_ports(a: AudioConnection, b: AudioConnection) -> bool:
        return (a.source_instrument == b.source_instrument and a.source_port == b.source_port
                and a.target_instrument == b.target_instrument and a.target_port == b.target_port)

    def set_level(self, source_name: str, source_port_name: str, target_name: str,
                  target_port_name: str, level_db: float) -> bool:
        for connection in self.patcher.connections:
            if (connection.source_instrument.name == source_name and connection.source_port.name == source_port_name
                    and connection.target_instrument.name == target_name and connection.target_port.name == target_port_name):
                updated = replace(connection, level_db=level_db)
                self.apply_connections([updated if c is connection else c for c in self.patcher.connections])
                return True
        return False

    def set_ports(self, connection: AudioConnection, source_port_name: str, target_port_name: str) -> bool:
        if not any(c is connection for c in self.patcher.connections):
            return False
        try:
            updated = replace(connection, source_port=connection.source_instrument.get_output(source_port_name),
                              target_port=connection.target_instrument.get_input(target_port_name))
        except ValueError:
            return False
        if self._same_ports(connection, updated):
            return True
        if any(c is not connection and self._same_ports(c, updated) for c in self.patcher.connections):
            return False
        self.apply_connections([updated if c is connection else c for c in self.patcher.connections])
        return True

    def _connect_ports(self, source_port: AudioPort, target_port: AudioPort) -> None:
        if source_port.is_stereo:
            if target_port.is_stereo:
                self.router_gateway.connect(source_port.left, target_port.left)
                self.router_gateway.connect(source_port.right, target_port.right)
            else:
                self.router_gateway.connect(source_port.left, target_port.left)
                self.router_gateway.connect(source_port.right, target_port.left)
        else:
            if target_port.is_stereo:
                self.router_gateway.connect(source_port.left, target_port.left)
                self.router_gateway.connect(source_port.left, target_port.right)
            else:
                self.router_gateway.connect(source_port.left, target_port.left)

    def _disconnect_ports(self, source_port: AudioPort, target_port: AudioPort) -> None:
        if source_port.is_stereo:
            if target_port.is_stereo:
                self.router_gateway.disconnect(source_port.left, target_port.left)
                self.router_gateway.disconnect(source_port.right, target_port.right)
            else:
                self.router_gateway.disconnect(source_port.left, target_port.left)
                self.router_gateway.disconnect(source_port.right, target_port.left)
        else:
            if target_port.is_stereo:
                self.router_gateway.disconnect(source_port.left, target_port.left)
                self.router_gateway.disconnect(source_port.left, target_port.right)
            else:
                self.router_gateway.disconnect(source_port.left, target_port.left)

    def clear_all_connections(self) -> None:
        self.router_gateway.remove_all_connections()
        self.patcher.connections.clear()

    def empty_patch(self) -> None:
        self.clear_all_connections()

    def apply_connections(self, connections: list[AudioConnection]) -> None:
        candidate = Patcher(self.patcher.device_library,
                            [conn for conn in self.patcher.connections if conn in connections])
        for conn in connections:
            if conn not in candidate.connections and candidate.can_add_connection(conn):
                candidate.add_connection(conn)

        routes = []
        for conn in candidate.connections:
            source, target = conn.source_port, conn.target_port
            routes.append((source.left, target.left, conn.level_db))
            if source.is_stereo and target.is_stereo:
                routes.append((source.right, target.right, conn.level_db))
            elif source.is_stereo:
                routes.append((source.right, target.left, conn.level_db))
            elif target.is_stereo:
                routes.append((source.left, target.right, conn.level_db))
        self.router_gateway.set_connections(routes)
        self.patcher.connections[:] = candidate.connections
