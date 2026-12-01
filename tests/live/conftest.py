"""Fixtures for the live twin's tests: the tiny committed store, a working folder, a reference run.

Nothing here needs a network service: a run reads a replay file, or the in-process broker
stand-in (``_broker``) when a test is about MQTT itself.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest
from _twin import build_committed, feed, fingerprint, run, workspace, write_replay

from barid.live.workspace import Workspace


@pytest.fixture(scope="session")
def committed(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The committed ``stores/`` folder holding the tiny store and its series (never written to)."""
    return build_committed(tmp_path_factory.mktemp("stores"))


@pytest.fixture
def space(committed: Path, tmp_path: Path) -> Workspace:
    """A fresh working folder: the live copy of the tiny store."""
    return workspace(committed, tmp_path / "work")


@pytest.fixture(scope="session")
def reference(committed: Path, tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """The fingerprint of the feed delivered once, in order, with nothing going wrong."""
    root = tmp_path_factory.mktemp("reference")
    space = workspace(committed, root / "work")
    run(space, write_replay(root / "feed.jsonl", feed()))
    found = fingerprint(space)
    shutil.rmtree(root)
    return found
