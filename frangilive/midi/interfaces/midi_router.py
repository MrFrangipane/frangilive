from abc import ABC, abstractmethod


class MidiRouterGateway(ABC):
    """Routes MIDI between device ports. Routes are (source_pattern, target_pattern) pairs."""

    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass

    @abstractmethod
    def set_connections(self, routes: list[tuple[str, str]]) -> None:
        pass
