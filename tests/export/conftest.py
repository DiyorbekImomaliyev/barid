"""Shared fixtures: the sample campus is built once per session and only ever read."""

from __future__ import annotations

from pathlib import Path

import pytest

from barid.export.sample import Sample, build_sample


@pytest.fixture(scope="session")
def sample(tmp_path_factory: pytest.TempPathFactory) -> Sample:
    return build_sample(tmp_path_factory.mktemp("stores") / "sample")


@pytest.fixture
def out(tmp_path: Path) -> Path:
    return tmp_path / "data" / "sample"
