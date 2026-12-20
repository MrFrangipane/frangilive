import logging

from frangilive.events import Event


def test_subscribers_run_in_order_until_unsubscribed():
    event, calls = Event(), []
    event.subscribe(lambda: calls.append("a"))
    unsubscribe_b = event.subscribe(lambda: calls.append("b"))
    event.emit()
    unsubscribe_b()
    unsubscribe_b()  # Twice is harmless
    event.emit()
    assert calls == ["a", "b", "a"]
    assert len(event) == 1


def test_unsubscribing_during_emit_still_reaches_everyone_once():
    event, calls = Event(), []
    unsubscribers = []
    unsubscribers.append(event.subscribe(lambda: (calls.append("a"), unsubscribers[0]())))
    event.subscribe(lambda: calls.append("b"))
    event.emit()
    event.emit()
    assert calls == ["a", "b", "b"]


def test_a_failing_subscriber_is_logged_and_the_others_run(caplog):
    event, calls = Event("patch_changed"), []
    event.subscribe(lambda: 1 / 0)
    event.subscribe(lambda: calls.append("after"))
    with caplog.at_level(logging.ERROR, logger="frangilive.events"):
        event.emit()
    assert calls == ["after"]
    assert "patch_changed" in caplog.text and "ZeroDivisionError" in caplog.text
    caplog.clear()  # Expected here: the autouse guard in conftest.py fails on it otherwise
