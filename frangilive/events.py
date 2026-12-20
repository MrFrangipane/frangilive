"""
Plain-Python observer, so the app can announce changes without depending on Qt.

Events carry no payload: a subscriber reads what it needs back from the app. Callbacks run synchronously,
in subscription order, once the change is complete.
"""
import logging
from collections.abc import Callable

_logger = logging.getLogger(__name__)


class Event:
    def __init__(self, name: str = "event"):
        self.name = name
        self._subscribers: list[Callable[[], None]] = []

    def subscribe(self, callback: Callable[[], None]) -> Callable[[], None]:
        """Calls `callback()` on every emit. Returns a function that unsubscribes it."""
        self._subscribers.append(callback)

        def unsubscribe() -> None:
            if callback in self._subscribers:
                self._subscribers.remove(callback)

        return unsubscribe

    def emit(self) -> None:
        # A copy: a callback may subscribe or unsubscribe. A failing callback must not stop the others or the
        # command that emitted, during a show: it is logged and the next one runs.
        for callback in list(self._subscribers):
            try:
                callback()
            except Exception:
                _logger.exception("A subscriber to %s failed", self.name)

    def __len__(self) -> int:
        return len(self._subscribers)
