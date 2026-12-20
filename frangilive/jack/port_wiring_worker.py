import logging
import threading
from collections.abc import Callable

WIRING_RETRY_INTERVAL_S = 1.0


class PortWiringWorker:
    """
    Keeps JACK connections in place: `connect_all` makes every connection it can and returns what is still
    missing (as display strings). Devices appear after JACK starts (USB, Overwitch, a2jmidid), so a thread calls
    it again every WIRING_RETRY_INTERVAL_S. Each item is logged once when it goes missing and, with
    `restored_message`, once when it comes back.
    """

    def __init__(self, connect_all: Callable[[], set[str]], logger: logging.Logger, missing_message: str,
                 restored_message: str | None = None, interval_s: float = WIRING_RETRY_INTERVAL_S):
        self._connect_all = connect_all
        self._logger = logger
        self._missing_message = missing_message
        self._restored_message = restored_message
        self._interval_s = interval_s
        self._lock = threading.Lock()
        self._missing: set[str] = set()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def missing(self) -> frozenset[str]:
        return frozenset(self._missing)

    def wire(self) -> None:
        """One wiring pass, now."""
        with self._lock:
            missing = self._connect_all()
            for item in sorted(missing - self._missing):
                self._logger.warning(self._missing_message, item)
            if self._restored_message:
                for item in sorted(self._missing - missing):
                    self._logger.info(self._restored_message, item)
            self._missing = missing

    def start(self) -> None:
        """Wires once, then keeps retrying in the background."""
        self.wire()
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join()
            self._thread = None
        self._missing = set()

    def _loop(self) -> None:
        while not self._stop.wait(self._interval_s):
            self.wire()
