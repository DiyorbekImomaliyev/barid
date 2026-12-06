"""The committed stores are read, never written: each has its FINGERPRINTS line and keeps every byte.

A committed ``.rl`` bundle is what every reader opens, so checking it must not change it. Each test
records every file under ``stores/`` (its digest, size and modification time) before reading a
bundle, and after; a lock file, a checkpoint or a touched bundle fails the test.
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import pytest

from barid.agent.pack import build_pack, verify_pack
from barid.stores.fingerprint import committed_bundles, describe, read_entries

REPO = Path(__file__).resolve().parents[2]
STORES = REPO / "stores"
FINGERPRINTS = STORES / "FINGERPRINTS"
BUNDLES = committed_bundles(REPO)


def _state(folder: Path) -> dict[str, tuple[str, int, int]]:
    """Every file under ``folder``: its SHA-256, size and modification time in nanoseconds."""
    return {
        p.relative_to(folder).as_posix(): (
            hashlib.sha256(p.read_bytes()).hexdigest(),
            p.stat().st_size,
            p.stat().st_mtime_ns,
        )
        for p in sorted(folder.rglob("*"))
        if p.is_file() and "work" not in p.relative_to(folder).parts
    }


@pytest.mark.parametrize("bundle", BUNDLES, ids=[b.name for b in BUNDLES])
def test_a_committed_store_has_its_fingerprint_and_keeps_every_byte(bundle: Path) -> None:
    if not FINGERPRINTS.is_file():
        pytest.skip("stores/FINGERPRINTS not generated")
    before = _state(STORES)
    entry, _ = describe(bundle)
    assert _state(STORES) == before, f"fingerprinting {bundle.name} changed a file under stores/"
    expected = read_entries(FINGERPRINTS).get(bundle.name)
    assert expected == entry, (
        f"{bundle.name} is not the store stores/FINGERPRINTS states: rebuild it, or run "
        "`barid stores fingerprint --write` after a deliberate change"
    )


@pytest.mark.cli
@pytest.mark.skipif(shutil.which("relate") is None, reason="relate CLI not installed")
def test_packing_and_verifying_a_committed_store_keeps_every_byte(tmp_path: Path) -> None:
    store = STORES / "qa-doh-campus-2025.rl"
    if not store.is_file():
        pytest.skip("campus snapshot not built")
    before = _state(STORES)
    pack = build_pack(store, tmp_path / "snapshot.audit.tar")
    assert all(check.ok for check in verify_pack(pack.path, store=store))
    assert _state(STORES) == before
