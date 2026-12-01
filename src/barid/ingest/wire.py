"""One reading per message: the payload contract, its canonical bytes and the topics it travels on.

The payload is ``queries/contract/reading.schema.json``. It is written as canonical JSON (sorted
keys, no spaces), so the broker and a replay file carry the same bytes and a resend is
byte-identical. The topic routes (``barid/v1/<site>/readings/<stream>``); the payload is the
record, and a payload that disagrees with its topic is refused.
"""

from __future__ import annotations

import datetime as dt
import json
import math
from collections.abc import Mapping, Sequence
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

__all__ = [
    "TOPIC_ROOT",
    "ContractError",
    "Delivery",
    "Feed",
    "Reading",
    "Sink",
    "command_topic",
    "decode",
    "encode",
    "reading_topic",
    "readings_filter",
    "site_of_topic",
]

TOPIC_ROOT = "barid/v1"
_SITE = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"
_STREAM = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$"
_INSTANT = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$"


class ContractError(ValueError):
    """A message the contract refuses; the text is the reason a dead letter records."""


class Reading(BaseModel):
    """One reading as ``reading.schema.json`` states it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    v: Literal[1]
    site: str = Field(pattern=_SITE)
    stream: str = Field(pattern=_STREAM)
    ts: str = Field(pattern=_INSTANT)
    value: float
    seq: int = Field(ge=0)

    @field_validator("ts")
    @classmethod
    def _instant(cls, ts: str) -> str:
        try:
            dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except ValueError as exc:
            msg = f"ts is not a real instant: {exc}"
            raise ValueError(msg) from exc
        return ts

    @field_validator("value")
    @classmethod
    def _finite(cls, value: float) -> float:
        if not math.isfinite(value):
            msg = "value is not a finite number"
            raise ValueError(msg)
        return value

    @property
    def at(self) -> dt.datetime:
        """The event time, as an aware datetime."""
        return dt.datetime.fromisoformat(self.ts.replace("Z", "+00:00"))

    def payload(self) -> dict[str, Any]:
        return self.model_dump()


class Delivery(BaseModel):
    """A message as a feed hands it over: where it came from and its raw bytes.

    ``token`` is the feed's handle for acknowledging it (an MQTT message id, a replay line);
    a delivery is acknowledged only after what it caused is durable.
    """

    model_config = ConfigDict(frozen=True)

    topic: str
    payload: bytes
    token: int
    received: float = 0.0
    """Monotonic wall time it arrived, for measuring how long a card took."""


class Feed(Protocol):
    """Where messages come from: a broker subscription or a replay file."""

    def poll(self, timeout: float, limit: int) -> list[Delivery]:
        """Up to ``limit`` messages, waiting at most ``timeout`` seconds for the first."""
        ...

    def ack(self, deliveries: Sequence[Delivery]) -> None:
        """Acknowledge messages whose effect is durable; an unacknowledged one is delivered again."""
        ...

    @property
    def exhausted(self) -> bool:
        """True once a finite feed has delivered its last message."""
        ...

    @property
    def ordered(self) -> bool:
        """True when a delivery's token is its position in the source (a replay file's line), so a
        restart can resume after the last durable one; a broker's tokens are only for acknowledging."""
        ...

    def describe(self) -> str: ...

    def close(self) -> None: ...


class Sink(Protocol):
    """Where a publisher sends payloads: a broker or a replay file."""

    def send(self, payload: Mapping[str, Any]) -> None: ...

    def close(self) -> None: ...


def encode(payload: Mapping[str, Any]) -> bytes:
    """Canonical JSON bytes: the same object always gives the same bytes."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def decode(payload: bytes, topic: str | None = None) -> Reading:
    """A reading from a message's bytes; :class:`ContractError` says why one is refused."""
    try:
        data = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        msg = f"not JSON: {exc}"
        raise ContractError(msg) from exc
    if not isinstance(data, dict):
        msg = "not a JSON object"
        raise ContractError(msg)
    try:
        reading = Reading.model_validate(data)
    except ValidationError as exc:
        reasons = "; ".join(
            (f"{e['loc'][0]}: " if e["loc"] else "") + str(e["msg"]).removeprefix("Value error, ")
            for e in exc.errors()
        )
        raise ContractError(reasons) from exc
    if topic is not None and topic != reading_topic(reading.site, reading.stream):
        msg = f"topic {topic} does not match the payload's site and stream"
        raise ContractError(msg)
    return reading


def reading_topic(site: str, stream: str) -> str:
    return f"{TOPIC_ROOT}/{site}/readings/{stream}"


def readings_filter(site: str) -> str:
    """The subscription that receives every reading of a site."""
    return f"{TOPIC_ROOT}/{site}/readings/#"


def command_topic(site: str) -> str:
    """Where a person's inbox commands (``command.schema.json``) for a site are published."""
    return f"{TOPIC_ROOT}/{site}/commands"


def site_of_topic(topic: str) -> str | None:
    parts = topic.split("/")
    return parts[2] if len(parts) >= 4 and "/".join(parts[:2]) == TOPIC_ROOT else None
