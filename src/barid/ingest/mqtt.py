"""MQTT both ways, with Eclipse Paho: a publisher sink and a consumer feed with manual acknowledgement.

Both sides use QoS 1 and a persistent session (MQTT 3.1.1, ``clean_session=False``, a fixed
client id). The consumer acknowledges a message (PUBACK) only when the service says its effect
is durable, so a message in flight when the consumer or the broker dies is delivered again on
reconnect; the gate drops the copy it already has. Paho runs the network loop on its own thread;
the feed hands messages to the service's thread through a queue, and every graph write stays on
that one thread.
"""

from __future__ import annotations

import queue
import time
from collections.abc import Mapping, Sequence
from typing import Any

import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion, MQTTProtocolVersion

from barid.ingest.wire import Delivery, command_topic, encode, reading_topic, readings_filter
from barid.obs import log

__all__ = ["MqttFeed", "MqttSink", "parse_broker"]

QOS = 1
KEEPALIVE_S = 30


def parse_broker(address: str) -> tuple[str, int]:
    """``host:port`` or ``mqtt://host:port`` (port 1883 when left out)."""
    rest = address.removeprefix("mqtt://")
    host, _, port = rest.partition(":")
    return host or "localhost", int(port or 1883)


def _client(client_id: str, *, manual_ack: bool) -> mqtt.Client:
    client = mqtt.Client(
        CallbackAPIVersion.VERSION2,
        client_id=client_id,
        clean_session=False,
        protocol=MQTTProtocolVersion.MQTTv311,
        manual_ack=manual_ack,
    )
    client.reconnect_delay_set(min_delay=1, max_delay=2)
    client.max_queued_messages_set(0)
    return client


class MqttSink:
    """Publishes each payload with QoS 1; :meth:`close` waits until the broker has every one."""

    def __init__(self, address: str, *, client_id: str = "barid-publisher", timeout_s: float = 30.0) -> None:
        self._host, self._port = parse_broker(address)
        self._timeout = timeout_s
        self._client = _client(client_id, manual_ack=False)
        self._client.max_inflight_messages_set(200)
        self._pending: list[mqtt.MQTTMessageInfo] = []
        self._client.connect(self._host, self._port, keepalive=KEEPALIVE_S)
        self._client.loop_start()

    def send(self, payload: Mapping[str, Any]) -> None:
        topic = reading_topic(str(payload["site"]), str(payload["stream"]))
        self._pending.append(self._client.publish(topic, encode(payload), qos=QOS))

    def close(self) -> None:
        deadline = time.monotonic() + self._timeout
        while self._pending and time.monotonic() < deadline:
            self._pending = [info for info in self._pending if not info.is_published()]
            if self._pending:
                time.sleep(0.02)
        unsent = len(self._pending)
        self._client.disconnect()
        self._client.loop_stop()
        if unsent:
            msg = f"{unsent} message(s) not acknowledged by the broker within {self._timeout:g} s"
            raise TimeoutError(msg)


class MqttFeed:
    """A site's readings and commands from a broker, acknowledged by the service when durable."""

    def __init__(self, address: str, site: str, *, client_id: str | None = None) -> None:
        self._host, self._port = parse_broker(address)
        self._site = site
        self._queue: queue.Queue[Delivery] = queue.Queue()
        self._client = _client(client_id or f"barid-live-{site}", manual_ack=True)
        self._client.on_connect = self._on_connect
        self._client.on_message = self._on_message
        self._client.on_subscribe = self._on_subscribe
        self._client.on_disconnect = self._on_disconnect
        self._client.connect(self._host, self._port, keepalive=KEEPALIVE_S)
        self._client.loop_start()

    def _on_connect(self, client: mqtt.Client, _userdata: Any, flags: Any, reason: Any, _props: Any) -> None:
        log(
            "mqtt.connected", broker=f"{self._host}:{self._port}", session_present=bool(flags.session_present)
        )
        client.subscribe([(readings_filter(self._site), QOS), (command_topic(self._site), QOS)])

    def _on_subscribe(
        self, _client: mqtt.Client, _userdata: Any, _mid: int, granted: Any, _props: Any
    ) -> None:
        log("mqtt.subscribed", broker=f"{self._host}:{self._port}", granted=[str(g) for g in granted])

    def _on_disconnect(
        self, _client: mqtt.Client, _userdata: Any, _flags: Any, reason: Any, _props: Any
    ) -> None:
        log("mqtt.disconnected", level="warning", broker=f"{self._host}:{self._port}", reason=str(reason))

    def _on_message(self, _client: mqtt.Client, _userdata: Any, message: mqtt.MQTTMessage) -> None:
        self._queue.put(
            Delivery(
                topic=message.topic,
                payload=bytes(message.payload),
                token=message.mid,
                received=time.monotonic(),
            )
        )

    def poll(self, timeout: float, limit: int) -> list[Delivery]:
        out: list[Delivery] = []
        try:
            out.append(self._queue.get(timeout=timeout))
            while len(out) < limit:
                out.append(self._queue.get_nowait())
        except queue.Empty:
            pass
        return out

    def ack(self, deliveries: Sequence[Delivery]) -> None:
        for delivery in deliveries:
            self._client.ack(delivery.token, QOS)

    @property
    def exhausted(self) -> bool:
        return False

    @property
    def ordered(self) -> bool:
        return False

    def describe(self) -> str:
        return f"mqtt://{self._host}:{self._port}"

    def close(self) -> None:
        self._client.disconnect()
        self._client.loop_stop()
