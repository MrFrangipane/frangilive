from dataclasses import replace

from frangilive.audio.interfaces.audio_router import AudioRouterGateway
from frangilive.devices.domain.device_library import DeviceLibrary
from frangilive.live.domain.live_state import LiveState
from frangilive.patcher.domain.audio_connection import AudioConnection
from frangilive.patcher.domain.patch import Patch


class ManageConnectionsUseCase:
    """
    Changes the live audio patch: builds the new Patch, sends its routes to the router, then makes it live.
    Existing connections are found by their ports (AudioConnection.key), so a connection read before a level
    change still designates the same connection.
    """

    def __init__(self, router_gateway: AudioRouterGateway, live: LiveState, device_library: DeviceLibrary):
        self.router_gateway = router_gateway
        self.live = live
        self.device_library = device_library

    def connect(self, source_name: str, source_port_name: str, target_name: str, target_port_name: str) -> bool:
        """False for an unknown device or port, ports already connected, or a loop."""
        source = self.device_library.get_device(source_name)
        target = self.device_library.get_device(target_name)
        if source is None or target is None:
            return False
        try:
            connection = AudioConnection(source, source.get_output(source_port_name),
                                         target, target.get_input(target_port_name))
        except ValueError:
            return False
        if not self.live.patch.can_add(connection):
            return False
        self._commit(self.live.patch.adding(connection))
        return True

    def disconnect(self, connection: AudioConnection) -> bool:
        if self.live.patch.find(connection.key) is None:
            return False
        self._commit(self.live.patch.removing(connection.key))
        return True

    def set_level(self, connection: AudioConnection, level_db: float) -> bool:
        current = self.live.patch.find(connection.key)
        if current is None:
            return False
        self._commit(self.live.patch.replacing(current.key, replace(current, level_db=level_db)))
        return True

    def set_ports(self, connection: AudioConnection, source_port_name: str, target_port_name: str) -> bool:
        """Moves a connection to other ports of the same devices. False when these ports are taken."""
        return self.move(connection, connection.source_device.name, source_port_name,
                         connection.target_device.name, target_port_name)

    def move(self, connection: AudioConnection, source_name: str, source_port_name: str,
             target_name: str, target_port_name: str) -> bool:
        """
        Moves a connection to other ports, possibly of other devices, keeping its level and its place.
        False for an unknown device or port, ports already taken, or a loop.
        """
        current = self.live.patch.find(connection.key)
        source = self.device_library.get_device(source_name)
        target = self.device_library.get_device(target_name)
        if current is None or source is None or target is None:
            return False
        try:
            moved = replace(current, source_device=source, source_port=source.get_output(source_port_name),
                            target_device=target, target_port=target.get_input(target_port_name))
        except ValueError:
            return False
        if moved.key == current.key:
            return True
        if self.live.patch.find(moved.key) is not None:
            return False
        try:
            patch = self.live.patch.replacing(current.key, moved)
        except ValueError:  # A loop
            return False
        self._commit(patch)
        return True

    def clear(self) -> None:
        self.router_gateway.remove_all_connections()
        self.live.patch = Patch()

    def apply_connections(self, connections: list[AudioConnection]) -> None:
        """Makes `connections` the live patch, skipping those that break its invariants (see Patch.applying)."""
        self._commit(self.live.patch.applying(connections))

    def _commit(self, patch: Patch) -> None:
        self.router_gateway.set_connections(_routes(patch))
        self.live.patch = patch


def _routes(patch: Patch) -> list[tuple[str, str, float]]:
    """Matrix routes (JACK source port, JACK target port, level in dB): stereo/mono expansion happens here."""
    routes = []
    for connection in patch.connections:
        source, target, level = connection.source_port, connection.target_port, connection.level_db
        routes.append((source.left, target.left, level))
        if source.is_stereo and target.is_stereo:
            routes.append((source.right, target.right, level))
        elif source.is_stereo:
            routes.append((source.right, target.left, level))
        elif target.is_stereo:
            routes.append((source.left, target.right, level))
    return routes
