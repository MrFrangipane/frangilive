import logging
import math

try:
    import jack
except ImportError:
    jack = None

from frangilive.audio.interfaces.audio_router import AudioRouterGateway
from frangilive.jack.native_binaries import native_binary
from frangilive.jack.native_line_process import NativeLineProcess
from frangilive.jack.port_wiring_worker import PortWiringWorker

_logger = logging.getLogger(__name__)

MATRIX_CLIENT_NAME = "jack-matrix"
_CONTROL_CLIENT_NAME = "Frangilive"
MAX_MATRIX_CHANNELS = 128  # Inputs and outputs each, native/matrix.c MAX_PORTS
# 10 ** (770 / 20) ≈ 3.2e38: the gain of a higher level would not fit the native float.
MAX_LEVEL_DB = 770.0
MUTE_BELOW_DB = -900.0  # Levels below this (-inf included) are sent as gain 0
# Disables route 0 -> 0, which every matrix has and which starts disabled: a no-op whose OK means the ports exist.
_HANDSHAKE = "SET 0 0 0"


def _route_token(source: int, target: int, level_db: float) -> str:
    """`in,out` for unity gain (0 dB), else `in,out,gain` with the linear gain."""
    if not level_db:
        return f"{source},{target}"
    gain = 0.0 if level_db < MUTE_BELOW_DB else 10 ** (level_db / 20)
    return f"{source},{target},{gain}"


class JackMatrixRouter(AudioRouterGateway):
    """
    Routes audio through the native `jack-matrix` client: every device port is wired once to a matrix port
    (sources to `in_N`, targets to `out_N`) and a patch is one atomic `MATRIX` command. Routes set before
    start() are queued and sent at start.
    """

    def __init__(self):
        self._client = None
        self._sources: dict[str, int] = {}
        self._targets: dict[str, int] = {}
        self._levels: dict[tuple[str, str], float] = {}
        self._matrix: NativeLineProcess | None = None
        self._wiring = PortWiringWorker(
            self._connect_matrix_ports, _logger,
            missing_message="JACK matrix connection missing: %s; retrying",
            restored_message="JACK matrix connection restored: %s",
        )

    def configure_ports(self, device_library) -> None:
        if self._matrix is not None:
            raise RuntimeError("Cannot reconfigure a running matrix")
        sources, targets = {}, {}
        for instrument in device_library.audio_instruments:
            for ports, mapping in ((instrument.outputs, sources), (instrument.inputs, targets)):
                for port in ports:
                    for name in (port.left, port.right):
                        if name and name not in mapping:
                            mapping[name] = len(mapping)
        if len(sources) > MAX_MATRIX_CHANNELS or len(targets) > MAX_MATRIX_CHANNELS:
            raise ValueError(f"JACK matrix supports at most {MAX_MATRIX_CHANNELS} input and output channels")
        self._sources, self._targets = sources, targets

    def set_connections(self, routes: list[tuple[str, str] | tuple[str, str, float]]) -> None:
        levels = {}
        for route in routes:
            source, target = route[:2]
            level = route[2] if len(route) == 3 else 0.0
            if not math.isfinite(level) or level > MAX_LEVEL_DB:
                raise ValueError("Level must be finite and produce a representable gain")
            if (source, target) in levels and levels[source, target] != level:
                raise ValueError("Overlapping matrix routes must have the same level")
            levels[source, target] = level
        if any(source not in self._sources or target not in self._targets for source, target in levels):
            raise ValueError("Unknown matrix source or target port")
        if self._matrix:
            tokens = sorted((self._sources[source], self._targets[target], level)
                            for (source, target), level in levels.items())
            self._matrix.send("MATRIX" + "".join(f" {_route_token(*token)}" for token in tokens))
        self._levels = levels

    def remove_all_connections(self) -> None:
        self.set_connections([])

    def start(self) -> None:
        """Needs a running JACK server."""
        if jack is None:
            raise ImportError("jack-client package is required for JackMatrixRouter")
        self._client = jack.Client(_CONTROL_CLIENT_NAME)
        self._client.activate()
        try:
            self._matrix = NativeLineProcess.spawn(
                MATRIX_CLIENT_NAME, native_binary("jack-matrix"),
                # The matrix needs at least one port of each kind
                ["--inputs", str(max(1, len(self._sources))), "--outputs", str(max(1, len(self._targets))),
                 "--name", MATRIX_CLIENT_NAME],
                handshake=_HANDSHAKE,
            )
            self._wiring.start()
            self.set_connections([(*route, level) for route, level in self._levels.items()])
        except Exception:
            self.stop()
            raise
        _logger.info("JACK matrix started")

    def stop(self) -> None:
        self._wiring.stop()
        if self._matrix:
            self._matrix.shutdown()
            self._matrix = None
        if self._client:
            self._client.close()
            self._client = None

    def is_running(self) -> bool:
        return self._client is not None and self._matrix is not None and self._matrix.is_running()

    def _connect_matrix_ports(self) -> set[str]:
        wires = [(source, f"{MATRIX_CLIENT_NAME}:in_{index}") for source, index in self._sources.items()]
        wires += [(f"{MATRIX_CLIENT_NAME}:out_{index}", target) for target, index in self._targets.items()]
        return {f"{source} -> {target}" for source, target in wires if not self._ensure_wire(source, target)}

    def _ensure_wire(self, source: str, target: str) -> bool:
        """Connects if needed, then checks that JACK reports the connection."""
        try:
            port = self._client.get_port_by_name(source)
            if target not in {p.name for p in self._client.get_all_connections(port)}:
                self._client.connect(source, target)
            return target in {p.name for p in self._client.get_all_connections(port)}
        except jack.JackError:
            return False
