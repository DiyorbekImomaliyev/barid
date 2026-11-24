"""Encode Relate property values as JSON the browser loader can turn back into native types.

JSON has no dates, durations, points or vectors. The exporter writes each one in the text
or map form that Relate's own constructors accept (``date('2026-07-01')``,
``duration('PT2H')``, ``point({srid: 4326, x: 51.5, y: 25.3})``, ``vector([...], 24,
FLOAT32)``) and records the property key in a :class:`TypeMap`. The browser loader rebuilds
those keys in the same ``UNWIND`` that creates the node, so a query in the browser sees the
types the native store has. This mirrors the tested loader in ``graph-loader.js``, which
takes the type map as its third argument.

Floats need the same care. JavaScript has one number type, so ``5200.0`` reaches Relate as
the integer ``5200`` after a round trip through ``JSON.parse`` and ``JSON.stringify``, and a
graph type that declares ``floor_area_m2 :: FLOAT`` rejects it. Keys that hold floats are
listed under ``floats`` and rebuilt with ``toFloat()``.

A key is either typed everywhere or nowhere: the loader decides by key name, so mixing a
date and a string under one key would make it call ``date()`` on the string. Such a store
is rejected with an :class:`ExportError` naming the key. Integers under a float key are
fine (they become floats); text or other values under a float key are not.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import relate

__all__ = ["VECTOR_DECIMALS", "ExportError", "JsonValue", "TypeMap", "encode_props"]

VECTOR_DECIMALS = 6
"""FLOAT32 carries about seven significant digits; six decimals keep the JSON small."""

# Covariant containers, so a ``list[str]`` or ``dict[str, float]`` is a JsonValue without casts.
JsonValue = None | bool | int | float | str | Sequence["JsonValue"] | Mapping[str, "JsonValue"]

# Relate temporal kinds, keyed to the browser loader's constructor groups.
_TEMPORAL_KINDS = {
    "date": "dates",
    "datetime": "datetimes",
    "localdatetime": "local_datetimes",
    "time": "times",
    "localtime": "local_times",
}


class ExportError(ValueError):
    """The store cannot be exported faithfully (for example, inconsistent property types)."""


_TEMPORAL_GROUPS = frozenset(_TEMPORAL_KINDS.values())


@dataclass
class TypeMap:
    """Property keys whose values must be rebuilt as native types in the browser.

    A key normally has one kind across the whole graph. Temporal kinds may differ by entity
    (an Event's ``start`` a datetime, an Intervention's a date): such a key is *mixed*, and
    :meth:`seal` rewrites each of its values as ``{"kind": <group>, "text": <text>}`` so the
    loader can pick the constructor per value. Every other disagreement is an error.
    """

    kinds: dict[str, str] = field(default_factory=dict[str, str])
    vector_dims: dict[str, int] = field(default_factory=dict[str, int])
    plain: set[str] = field(default_factory=set[str])
    floats: set[str] = field(default_factory=set[str])
    non_numeric: set[str] = field(default_factory=set[str])
    mixed: set[str] = field(default_factory=set[str])
    _temporals: dict[str, list[tuple[dict[str, JsonValue], str]]] = field(
        default_factory=dict[str, list[tuple[dict[str, JsonValue], str]]]
    )

    def note_typed(self, key: str, kind: str, where: str) -> None:
        known = self.kinds.get(key)
        if known is not None and known != kind:
            if known in _TEMPORAL_GROUPS and kind in _TEMPORAL_GROUPS:
                self.mixed.add(key)
                return
            msg = f"property {key!r} is {known} in one entity and {kind} in {where}"
            raise ExportError(msg)
        if key in self.plain:
            msg = f"property {key!r} is typed ({kind}) in {where} but a plain value elsewhere"
            raise ExportError(msg)
        self.kinds[key] = kind

    def note_vector(self, key: str, dim: int, where: str) -> None:
        self.note_typed(key, "vectors", where)
        known = self.vector_dims.setdefault(key, dim)
        if known != dim:
            msg = f"vector property {key!r} has {known} dimensions elsewhere but {dim} in {where}"
            raise ExportError(msg)

    def note_plain(self, key: str, value: Any, where: str) -> None:
        if key in self.kinds:
            msg = f"property {key!r} is a plain value in {where} but {self.kinds[key]} elsewhere"
            raise ExportError(msg)
        self.plain.add(key)
        if value is None:
            return
        numeric = isinstance(value, int | float) and not isinstance(value, bool)
        if isinstance(value, float):
            self.floats.add(key)
        elif not numeric:
            self.non_numeric.add(key)
        if key in self.floats and key in self.non_numeric:
            msg = f"property {key!r} holds floats elsewhere but a {type(value).__name__} in {where}"
            raise ExportError(msg)

    def remember_temporal(self, encoded: dict[str, JsonValue], key: str, kind: str) -> None:
        """Keep where a temporal value was written, in case its key turns out to be mixed."""
        self._temporals.setdefault(key, []).append((encoded, kind))

    def seal(self) -> None:
        """Tag every value of a mixed temporal key with its kind. Call once, after encoding."""
        for key in self.mixed:
            for encoded, kind in self._temporals.get(key, []):
                encoded[key] = {"kind": kind, "text": encoded[key]}
        self._temporals.clear()

    def to_manifest(self) -> dict[str, Any]:
        """The ``types`` block of the manifest: the loader's third argument."""
        groups: dict[str, Any] = {"vectors": dict(sorted(self.vector_dims.items()))}
        for kind in sorted(_TEMPORAL_GROUPS | {"durations", "points"}):
            groups[kind] = sorted(key for key, k in self.kinds.items() if k == kind and key not in self.mixed)
        groups["mixed_temporals"] = sorted(self.mixed)
        groups["floats"] = sorted(self.floats)
        return groups


def _number(value: float) -> float | None:
    """JSON cannot carry NaN or infinity; Relate stores them, so they travel as null."""
    return value if math.isfinite(value) else None


# The native ``relate`` value classes ship without type stubs, hence ``Any`` below.
def _duration_text(value: Any) -> str:
    seconds = f"{value.seconds}.{value.nanoseconds:09d}".rstrip("0").rstrip(".")
    return f"P{value.months}M{value.days}DT{seconds}S"


def _point_map(value: Any) -> dict[str, JsonValue]:
    encoded: dict[str, JsonValue] = {"srid": value.srid, "x": value.x, "y": value.y}
    if value.z is not None:
        encoded["z"] = value.z
    return encoded


def _temporal(value: Any, key: str, where: str) -> tuple[str, str]:
    """(loader group, text) for a Relate ``Temporal`` or a Python date, datetime or time."""
    if isinstance(value, relate.Temporal):
        kind = _TEMPORAL_KINDS.get(value.kind)
        if kind is None:
            msg = f"unsupported temporal kind {value.kind!r} for {key!r} in {where}"
            raise ExportError(msg)
        return kind, value.text
    if isinstance(value, dt.datetime):
        return ("local_datetimes" if value.tzinfo is None else "datetimes"), value.isoformat()
    if isinstance(value, dt.time):
        return ("local_times" if value.tzinfo is None else "times"), value.isoformat()
    return "dates", value.isoformat()


# ``dt.datetime`` is a subclass of ``dt.date``, so it is covered here and told apart above.
_TEMPORAL = (relate.Temporal, dt.date, dt.time)
_TYPED = (relate.Vector, relate.Duration, relate.Point, *_TEMPORAL)


def _encode_typed(key: str, value: Any, types: TypeMap, where: str) -> tuple[JsonValue, str | None]:
    """Encode one value of a ``_TYPED`` class, record its kind, and return its temporal group."""
    if isinstance(value, relate.Vector):
        values = [round(float(v), VECTOR_DECIMALS) for v in value.values]
        types.note_vector(key, len(values), where)
        return {"values": values}, None
    if isinstance(value, _TEMPORAL):
        kind, text = _temporal(value, key, where)
        types.note_typed(key, kind, where)
        return text, kind
    if isinstance(value, relate.Duration):
        types.note_typed(key, "durations", where)
        return _duration_text(value), None
    types.note_typed(key, "points", where)
    return _point_map(value), None


def _encode_plain(key: str, value: Any, where: str) -> JsonValue:
    if value is None or isinstance(value, bool | int | str):
        return value
    if isinstance(value, float):
        return _number(value)
    if isinstance(value, list | tuple):
        items: Sequence[Any] = value
        return [_encode_plain(key, item, where) for item in items]
    if isinstance(value, Mapping):
        entries: Mapping[Any, Any] = value
        return {str(k): _encode_plain(key, v, where) for k, v in entries.items()}
    msg = f"property {key!r} in {where} holds {type(value).__name__}, which has no browser encoding"
    raise ExportError(msg)


def encode_props(props: Mapping[str, Any], types: TypeMap, where: str) -> dict[str, JsonValue]:
    """Encode one entity's properties, recording typed keys in ``types``.

    ``where`` names the entity in error messages (for example ``"Fault F-1"``).
    """
    encoded: dict[str, JsonValue] = {}
    for key in sorted(props):
        value = props[key]
        if isinstance(value, _TYPED):
            encoded[key], temporal = _encode_typed(key, value, types, where)
            if temporal is not None:
                types.remember_temporal(encoded, key, temporal)
        else:
            types.note_plain(key, value, where)
            encoded[key] = _encode_plain(key, value, where)
    return encoded
