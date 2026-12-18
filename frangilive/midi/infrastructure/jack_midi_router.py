import logging
import subprocess
import threading

try:
    import jack
except ImportError:
    jack = None

from frangilive.midi.interfaces.midi_router import MidiRouterGateway

_logger = logging.getLogger(__name__)


class JackMidiRouter(MidiRouterGateway):
    """
    Connects JACK MIDI ports matching each route's regex patterns.
    USB MIDI devices are exposed to JACK by the a2jmidid bridge; their port names carry
    ALSA client numbers, hence the pattern matching. A worker thread reconciles routes
    every second so that devices plugged in later get connected.
    """

    def __init__(self):
        self._client = None
        self._routes: list[tuple[str, str]] = []
        self._made: set[tuple[str, str]] = set()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None

    def start(self) -> None:
        if jack is None:
            raise ImportError("jack-client package is required for JackMidiRouter")
        for args in (["--ehw"], ["--start"]):
            try:
                subprocess.check_output(["a2j_control", *args], stderr=subprocess.STDOUT)
            except Exception as e:
                _logger.warning("a2j_control %s failed: %s", " ".join(args), e)
        self._client = jack.Client("Frangilive MIDI")
        self._client.activate()
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        self._reconcile()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join()
            self._thread = None
        if self._client:
            self._client.close()
            self._client = None
        self._made.clear()

    def set_connections(self, routes: list[tuple[str, str]]) -> None:
        with self._lock:
            self._routes = list(routes)
        self._reconcile()

    def _loop(self):
        while not self._stop.wait(1):
            self._reconcile()

    def _find_port(self, pattern: str, is_output: bool):
        try:
            ports = self._client.get_ports(pattern, is_midi=True, is_output=is_output, is_input=not is_output)
        except jack.JackError:
            return None
        return ports[0].name if ports else None

    def _reconcile(self):
        with self._lock:
            if self._client is None:
                return
            desired = set()
            for source_pattern, target_pattern in self._routes:
                source = self._find_port(source_pattern, is_output=True)
                target = self._find_port(target_pattern, is_output=False)
                if source and target:
                    desired.add((source, target))
            for source, target in self._made - desired:
                try:
                    self._client.disconnect(source, target)
                except jack.JackError:
                    pass  # Device unplugged: connection already gone
            for source, target in desired:
                try:
                    port = self._client.get_port_by_name(source)
                    if target not in {p.name for p in self._client.get_all_connections(port)}:
                        self._client.connect(source, target)
                        _logger.info("MIDI connected: %s -> %s", source, target)
                except jack.JackError as e:
                    _logger.warning("MIDI connection failed: %s -> %s: %s", source, target, e)
                    desired.discard((source, target))
            self._made = desired
