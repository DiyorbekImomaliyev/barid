"""Wire encoding: every Relate value type maps to a form the browser loader rebuilds."""

from __future__ import annotations

import datetime as dt
import math

import pytest

from barid.export.wire import ExportError, TypeMap, encode_props
from barid.store import open_store


def _props(cypher: str) -> dict[str, object]:
    db = open_store(":memory:", schema=False)
    return dict(db.execute(f"RETURN {cypher} AS p").fetchall()[0]["p"])


def test_typed_values_are_encoded_and_recorded() -> None:
    props = _props(
        "{day: date('2026-07-01'), at: datetime('2026-07-01T08:00:00[Asia/Qatar]'), "
        "local: localdatetime('2026-07-01T08:00'), t: time('08:00+03:00'), lt: localtime('08:00'), "
        "span: duration('PT2H30.5S'), loc: point({latitude: 25.3, longitude: 51.5}), "
        "xyz: point({x: 1, y: 2, z: 3}), shape: vector([0.1, 0.2, 0.3], 3, FLOAT32)}"
    )
    types = TypeMap()
    encoded = encode_props(props, types, "Probe p")
    assert encoded["day"] == "2026-07-01"
    assert str(encoded["at"]).startswith("2026-07-01T08:00")
    assert encoded["span"] == "P0M0DT7230.5S"
    assert encoded["loc"] == {"srid": 4326, "x": 51.5, "y": 25.3}
    assert encoded["xyz"] == {"srid": 9157, "x": 1, "y": 2, "z": 3}
    assert encoded["shape"] == {"values": [0.1, 0.2, 0.3]}
    manifest = types.to_manifest()
    assert manifest["vectors"] == {"shape": 3}
    assert manifest["dates"] == ["day"]
    assert manifest["datetimes"] == ["at"]
    assert manifest["local_datetimes"] == ["local"]
    assert manifest["times"] == ["t"]
    assert manifest["local_times"] == ["lt"]
    assert manifest["durations"] == ["span"]
    assert manifest["points"] == ["loc", "xyz"]


def test_python_temporals_are_encoded() -> None:
    types = TypeMap()
    encoded = encode_props(
        {"d": dt.date(2026, 1, 2), "ldt": dt.datetime(2026, 1, 2, 3, 4), "lt": dt.time(5, 6)}, types, "x"
    )
    assert encoded == {"d": "2026-01-02", "ldt": "2026-01-02T03:04:00", "lt": "05:06:00"}
    assert types.kinds == {"d": "dates", "ldt": "local_datetimes", "lt": "local_times"}


def test_plain_values_pass_through_and_non_finite_floats_become_null() -> None:
    types = TypeMap()
    encoded = encode_props({"n": 3, "f": math.nan, "tags": ["a", "b"], "m": {"k": [1.5]}}, types, "x")
    assert encoded == {"f": None, "m": {"k": [1.5]}, "n": 3, "tags": ["a", "b"]}
    assert types.plain == {"n", "f", "tags", "m"}
    assert types.to_manifest()["floats"] == ["f"]


def test_float_keys_accept_integers_but_not_text() -> None:
    types = TypeMap()
    encode_props({"area": 12.5}, types, "A a")
    encode_props({"area": 12}, types, "B b")
    assert types.to_manifest()["floats"] == ["area"]
    with pytest.raises(ExportError, match="holds floats"):
        encode_props({"area": "large"}, types, "C c")


@pytest.mark.parametrize(
    ("first", "second", "match"),
    [
        ({"k": dt.date(2026, 1, 1)}, {"k": "2026-01-01"}, "plain value"),
        ({"k": "text"}, {"k": dt.date(2026, 1, 1)}, "plain value elsewhere"),
    ],
)
def test_inconsistent_types_are_rejected(
    first: dict[str, object], second: dict[str, object], match: str
) -> None:
    types = TypeMap()
    encode_props(first, types, "A a")
    with pytest.raises(ExportError, match=match):
        encode_props(second, types, "B b")


def test_a_temporal_and_a_non_temporal_kind_never_mix() -> None:
    types = TypeMap()
    encode_props({"k": dt.date(2026, 1, 1)}, types, "A a")
    with pytest.raises(ExportError, match="dates in one entity and durations"):
        encode_props(_props("{k: duration('PT1H')}"), types, "B b")


def test_vector_dimensions_must_agree() -> None:
    types = TypeMap()
    encode_props(_props("{v: vector([1, 2], 2, FLOAT32)}"), types, "A a")
    with pytest.raises(ExportError, match="dimensions"):
        encode_props(_props("{v: vector([1, 2, 3], 3, FLOAT32)}"), types, "B b")


def test_unsupported_values_are_rejected() -> None:
    with pytest.raises(ExportError, match="no browser encoding"):
        encode_props({"blob": b"\x00"}, TypeMap(), "A a")


def test_temporal_kinds_may_differ_by_entity() -> None:
    """An Event's start can be a datetime and an Intervention's a date: each value keeps its kind."""
    types = TypeMap()
    event = encode_props({"start": dt.datetime(2026, 3, 1, 18, tzinfo=dt.UTC)}, types, "Event e")
    intervention = encode_props({"start": dt.date(2026, 3, 2)}, types, "Intervention i")
    plain = encode_props({"day": dt.date(2026, 3, 3)}, types, "Probe p")
    types.seal()
    assert event["start"] == {"kind": "datetimes", "text": "2026-03-01T18:00:00+00:00"}
    assert intervention["start"] == {"kind": "dates", "text": "2026-03-02"}
    assert plain["day"] == "2026-03-03"
    manifest = types.to_manifest()
    assert manifest["mixed_temporals"] == ["start"]
    assert (manifest["dates"], manifest["datetimes"]) == (["day"], [])
