"""F8 over a real MQTT connection to the in-process broker (``_broker``): no network service.

The publisher and the live twin both hold persistent sessions at QoS 1. The broker goes down in
the middle of the night and comes back on the same port; the consumer reconnects, the broker
resends what was in flight, the gate drops the copies, and the store ends as the replay left it.
"""

from __future__ import annotations

import dataclasses
import threading
import time
from collections.abc import Callable, Iterator
from typing import Any

import pytest

pytest.importorskip("paho.mqtt")

from _broker import Broker
from _twin import FAST, SCENE_CARD, SITE, facts, feed, fingerprint

from barid.ingest.mqtt import MqttFeed, MqttSink
from barid.live.service import LiveRun, Summary
from barid.live.workspace import Workspace

CONSUMER = f"barid-live-{SITE}"


@pytest.fixture
def broker() -> Iterator[Broker]:
    running = Broker().start()
    try:
        yield running
    finally:
        running.close()


def wait_for(condition: Callable[[], bool], timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            msg = "timed out waiting"
            raise TimeoutError(msg)
        time.sleep(0.02)


class Consumer:
    """``barid live run --mqtt`` in a thread: it stops after a quiet spell, as at the end of a replay."""

    def __init__(self, space: Workspace, broker: Broker, *, idle: float = 2.5) -> None:
        self._space, self._address = space, broker.address
        self._options = dataclasses.replace(FAST, idle_exit_s=idle)
        self.summary: Summary | None = None
        self.error: BaseException | None = None
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        """The store connection belongs to the thread that opens it, so the run is built here."""
        try:
            live = LiveRun(self._space, MqttFeed(self._address, SITE), options=self._options)
            try:
                self.summary = live.run()
            finally:
                live.close()
        except BaseException as exc:  # handed to the test thread
            self.error = exc

    def join(self, timeout: float = 120.0) -> Summary:
        self._thread.join(timeout)
        if self.error is not None:
            raise self.error
        assert self.summary is not None, "the consumer did not stop"
        return self.summary


def publish(broker: Broker, messages: list[dict[str, Any]], *, client_id: str = "barid-publisher") -> None:
    sink = MqttSink(broker.address, client_id=client_id)
    for message in messages:
        sink.send(message)
    sink.close()


def test_f8_a_night_over_mqtt_ends_as_the_replay_and_posts_the_scene_card(
    space: Workspace, broker: Broker, reference: dict[str, Any]
) -> None:
    consumer = Consumer(space, broker)
    wait_for(lambda: broker.subscribed(CONSUMER))
    publish(broker, feed())
    summary = consumer.join()
    assert fingerprint(space) == reference
    assert summary.readings == len(feed()) and summary.duplicates == 0
    assert SCENE_CARD in {c["id"] for c in facts(space, "cards")}
    assert broker.inflight(CONSUMER) == 0, "every delivery was acknowledged"


def test_f8_the_broker_going_down_mid_night_loses_nothing_and_doubles_nothing(
    space: Workspace, broker: Broker, reference: dict[str, Any]
) -> None:
    messages = feed()
    half = len(messages) // 2
    consumer = Consumer(space, broker, idle=6.0)
    wait_for(lambda: broker.subscribed(CONSUMER))
    publish(broker, messages[:half], client_id="publisher-1")
    wait_for(lambda: broker.sessions[CONSUMER].delivered >= half)
    broker.stop()
    time.sleep(0.5)
    broker.start()
    wait_for(lambda: broker.subscribed(CONSUMER), timeout=30.0)
    publish(broker, messages[half:], client_id="publisher-2")
    summary = consumer.join()
    assert fingerprint(space) == reference
    assert summary.readings == len(messages)
    assert broker.inflight(CONSUMER) == 0


def test_f8_messages_sent_while_the_consumer_is_away_wait_in_its_session(
    space: Workspace, broker: Broker, reference: dict[str, Any]
) -> None:
    """The consumer stops after the first half; the second half waits at the broker for its session."""
    messages = feed()
    half = len(messages) // 2
    first = Consumer(space, broker, idle=1.0)
    wait_for(lambda: broker.subscribed(CONSUMER))
    publish(broker, messages[:half], client_id="publisher-1")
    first.join()
    wait_for(lambda: not broker.subscribed(CONSUMER))
    publish(broker, messages[half:], client_id="publisher-2")
    assert broker.inflight(CONSUMER) == len(messages) - half
    summary = Consumer(space, broker).join()
    assert summary.duplicates == 0 and summary.readings == len(messages), "the counts carry over the restart"
    assert fingerprint(space) == reference
