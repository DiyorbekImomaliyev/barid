"""Fixtures for the data tests: a fake web in place of urllib, and a dataset using every method."""

from __future__ import annotations

import urllib.request
from collections.abc import Iterator

import pytest
from _fakeweb import FakeWeb, synthetic_dataset

from barid.data.registry import Dataset


def _no_sleep(_seconds: float) -> None:
    """Retries back off with real sleeps; the tests do not wait for them."""


@pytest.fixture
def web(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeWeb]:
    fake = FakeWeb()
    monkeypatch.setattr(urllib.request, "urlopen", fake.urlopen)
    monkeypatch.setattr("barid.data.remote.time.sleep", _no_sleep)
    yield fake


@pytest.fixture
def synthetic(web: FakeWeb) -> Dataset:
    return synthetic_dataset(web)
