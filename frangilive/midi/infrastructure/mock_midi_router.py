import logging

from frangilive.midi.interfaces.midi_router import MidiRouterGateway

_logger = logging.getLogger(__name__)


class MockMidiRouter(MidiRouterGateway):
    def __init__(self):
        self.connections: set[tuple[str, str]] = set()

    def set_connections(self, routes: list[tuple[str, str]]) -> None:
        _logger.info("Mock: MIDI routes %s", routes)
        self.connections = set(routes)
