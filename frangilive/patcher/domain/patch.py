from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from .audio_connection import AudioConnection, ConnectionKey


class CyclicConnectionError(ValueError):
    """Raised when a patch would contain a cycle (a device feeding itself, directly or through others)."""


@dataclass(frozen=True)
class Patch:
    """
    An audio patch: connections between device ports. Immutable: changes return a new patch.

    Invariants: the device graph is acyclic (no feedback loop), and two connections never share the same ports
    (`AudioConnection.key`); several connections between the same two devices, on other ports, are fine.
    """
    connections: tuple[AudioConnection, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "connections", tuple(self.connections))
        keys = [c.key for c in self.connections]
        if len(set(keys)) != len(keys):
            raise ValueError("Two connections of a patch share the same ports")
        if not _is_acyclic(_edges(self.connections)):
            raise CyclicConnectionError("The patch contains a cycle")

    # -- Queries --------------------------------------------------------------

    def find(self, key: ConnectionKey) -> AudioConnection | None:
        """The connection on these ports, whatever its level."""
        return next((c for c in self.connections if c.key == key), None)

    def between(self, source_name: str, target_name: str) -> list[AudioConnection]:
        return [c for c in self.connections
                if c.source_device.name == source_name and c.target_device.name == target_name]

    def involving(self, device_name: str) -> list[AudioConnection]:
        return [c for c in self.connections
                if device_name in (c.source_device.name, c.target_device.name)]

    def would_create_cycle_between(self, source_name: str, target_name: str) -> bool:
        """Whether a connection from one device to the other would close a loop."""
        return not _is_acyclic([*_edges(self.connections), (source_name, target_name)])

    def can_add(self, connection: AudioConnection) -> bool:
        """False when the ports are taken or the connection would close a loop."""
        return (self.find(connection.key) is None
                and not self.would_create_cycle_between(connection.source_device.name,
                                                        connection.target_device.name))

    # -- Changes --------------------------------------------------------------

    def adding(self, connection: AudioConnection) -> Patch:
        """Raises CyclicConnectionError, or ValueError when the ports are taken."""
        return Patch((*self.connections, connection))

    def removing(self, key: ConnectionKey) -> Patch:
        return Patch(c for c in self.connections if c.key != key)

    def replacing(self, key: ConnectionKey, connection: AudioConnection) -> Patch:
        """The connection on `key` becomes `connection`, in place. Raises like `adding`."""
        return Patch(connection if c.key == key else c for c in self.connections)

    def applying(self, connections: Iterable[AudioConnection]) -> Patch:
        """
        The patch made of `connections`, as far as the invariants allow: connections already in this patch
        keep their place, new ones are appended in order, and one whose ports are taken or that would close a
        loop is skipped. Used to apply a cue's patch, which was valid when saved but may not be on this rig.
        """
        wanted = list(connections)
        result = Patch(c for c in self.connections if c in wanted)
        for connection in wanted:
            if connection not in result.connections and result.can_add(connection):
                result = result.adding(connection)
        return result


def _edges(connections: Iterable[AudioConnection]) -> list[tuple[str, str]]:
    return [(c.source_device.name, c.target_device.name) for c in connections]


def _is_acyclic(edges: list[tuple[str, str]]) -> bool:
    adjacency: dict[str, list[str]] = {}
    for source, target in edges:
        if source == target:
            return False
        adjacency.setdefault(source, []).append(target)

    visiting, done = set(), set()

    def visit(node: str) -> bool:
        visiting.add(node)
        for neighbour in adjacency.get(node, []):
            if neighbour in visiting or (neighbour not in done and not visit(neighbour)):
                return False
        visiting.discard(node)
        done.add(node)
        return True

    return all(node in done or visit(node) for node in list(adjacency))
