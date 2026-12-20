"""Ties a widget's refresh to app change events, for as long as the widget lives."""
from collections.abc import Callable, Iterable

import shiboken6
from PySide6.QtCore import QObject

from frangilive.events import Event


def subscribe(widget: QObject, events: Event | Iterable[Event], callback: Callable[[], None]) -> None:
    """
    Calls `callback()` when any of `events` is emitted. Unsubscribes when the widget is destroyed, and skips
    a widget whose C++ object is already gone (deleted, not yet unsubscribed).
    """
    events = [events] if isinstance(events, Event) else list(events)

    def guarded() -> None:
        if shiboken6.isValid(widget):
            callback()

    unsubscribers = [event.subscribe(guarded) for event in events]

    def unsubscribe_all(*_args) -> None:
        for unsubscribe in unsubscribers:
            unsubscribe()

    widget.destroyed.connect(unsubscribe_all)
