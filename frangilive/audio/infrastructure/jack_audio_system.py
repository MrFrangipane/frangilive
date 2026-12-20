import logging

from frangilive.audio.infrastructure.jack_matrix_router import JackMatrixRouter
from frangilive.audio.infrastructure.jack_server import JackServer
from frangilive.audio.infrastructure.overwitch_service import OverwitchService
from frangilive.audio.interfaces.audio_engine import AudioEngineGateway
from frangilive.audio.interfaces.audio_router import AudioRouterGateway

_logger = logging.getLogger(__name__)


class JackAudioSystem(AudioRouterGateway, AudioEngineGateway):
    """
    The audio engine on Linux: starts the JACK server, restarts Overwitch, then starts the matrix router; stops
    in reverse. Also the router the app patches through: routing calls go to the matrix.
    """

    def __init__(self, server: JackServer | None = None, overwitch: OverwitchService | None = None,
                 router: JackMatrixRouter | None = None):
        self._server = server or JackServer()
        self._overwitch = overwitch or OverwitchService()
        self._router = router or JackMatrixRouter()

    def configure_ports(self, device_library) -> None:
        self._router.configure_ports(device_library)

    def set_connections(self, routes: list[tuple[str, str] | tuple[str, str, float]]) -> None:
        self._router.set_connections(routes)

    def remove_all_connections(self) -> None:
        self._router.remove_all_connections()

    def start(self, interface_name: str = "Fireface", buffer_size: int = 128, driver: str = "alsa",
              connection_type: str = "USB") -> None:
        self._server.start(interface_name, buffer_size, driver, connection_type)
        self._overwitch.restart()
        try:
            self._router.start()
        except Exception:
            self._server.stop()
            raise
        _logger.info("JACK audio system started")

    def stop(self) -> None:
        self._router.stop()
        self._server.stop()

    def is_running(self) -> bool:
        return self._router.is_running()
