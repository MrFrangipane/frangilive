from abc import ABC, abstractmethod


class MidiRouterGateway(ABC):
    """Routes MIDI between device ports. Routes are (source, target) plain-text patterns found in JACK MIDI port names."""

    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass

    @abstractmethod
    def set_connections(self, routes: list[tuple[str, str]]) -> None:
        pass
