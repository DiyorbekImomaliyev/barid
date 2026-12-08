"""The audit pack: made from a committed store, the same bytes every time, checked without Barid.

A pack is only worth something if a forger cannot pass it off: each test here changes a pack
the way a forger would (an event's text, then also every file digest, then also the graph's
fingerprint) and expects the check that should catch it to fail. The hotel's pack must share no
field outside the allow-list and no stay. The stock-tool lines the pack's README gives are run
as written.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import subprocess
import tarfile
from pathlib import Path
from typing import Any

import pytest
import relate
from typer.testing import CliRunner

from barid.agent.cli import app
from barid.agent.fingerprint import fingerprint_store
from barid.agent.pack import (
    FIELDS,
    REFERENCE_FIELDS,
    REFERENCE_LABELS,
    Pack,
    build_pack,
    stock_check,
    verify_pack,
)
from barid.export.bundle import ExportOptions, export_store
from barid.stores.fingerprint import read_entries

REPO = Path(__file__).resolve().parents[2]
CAMPUS = REPO / "stores" / "qa-doh-campus.rl"
HOTEL = REPO / "stores" / "qa-doh-hotel.rl"
FINGERPRINTS = REPO / "stores" / "FINGERPRINTS"

pytestmark = [
    pytest.mark.cli,
    pytest.mark.skipif(shutil.which("relate") is None, reason="relate CLI not installed"),
]


def _pack(store: Path, folder: Path) -> Pack:
    if not store.is_file():
        pytest.skip(f"{store.name} not built")
    return build_pack(store, folder / f"{store.name.removesuffix('.rl')}.audit.tar")


@pytest.fixture(scope="module")
def campus(tmp_path_factory: pytest.TempPathFactory) -> Pack:
    return _pack(CAMPUS, tmp_path_factory.mktemp("campus"))


@pytest.fixture(scope="module")
def hotel(tmp_path_factory: pytest.TempPathFactory) -> Pack:
    return _pack(HOTEL, tmp_path_factory.mktemp("hotel"))


def _read(tar: tarfile.TarFile, member: tarfile.TarInfo) -> bytes | None:
    """A member's bytes; None for a folder."""
    handle = tar.extractfile(member) if member.isfile() else None
    return handle.read() if handle is not None else None


def _members(pack: Path) -> dict[str, bytes]:
    with tarfile.open(pack) as tar:
        return {m.name: data for m in tar.getmembers() if (data := _read(tar, m)) is not None}


def _rewrite(pack: Path, out: Path, change: dict[str, bytes]) -> Path:
    """The pack with some members' bytes replaced, everything else as it was."""
    with tarfile.open(pack) as source, tarfile.open(out, "w", format=tarfile.USTAR_FORMAT) as target:
        for member in source.getmembers():
            data = change.get(member.name) or _read(source, member)
            if data is not None:
                member.size = len(data)
            target.addfile(member, io.BytesIO(data) if data is not None else None)
    return out


def _failed(pack: Path) -> str:
    checks = verify_pack(pack)
    assert not all(c.ok for c in checks)
    return next(c.name for c in checks if not c.ok)


def test_a_pack_verifies_against_its_store(campus: Pack) -> None:
    checks = verify_pack(campus.path, store=CAMPUS)
    assert [c.name for c in checks] == ["archive", "files", "graph", "chain", "claims", "store"]
    assert all(c.ok for c in checks), [c.detail for c in checks if not c.ok]


def test_the_same_store_gives_the_same_bytes(campus: Pack, tmp_path: Path) -> None:
    again = build_pack(CAMPUS, tmp_path / campus.path.name)
    assert again.sha256 == campus.sha256


def test_the_manifest_states_the_store_and_its_chain(campus: Pack) -> None:
    manifest = campus.manifest
    assert manifest["store"]["id"] == "qa-doh-campus"
    assert manifest["store"]["fingerprint"] == fingerprint_store(CAMPUS).digest
    if FINGERPRINTS.is_file():
        assert manifest["store"]["fingerprint"] == read_entries(FINGERPRINTS)["qa-doh-campus.rl"].fingerprint
    db = relate.connect(str(CAMPUS), read_only=True)
    try:
        published = db.execute("MATCH (b:Bundle) RETURN b.ledger_head AS head").fetchall()[0]["head"]
    finally:
        db.close()
    assert manifest["ledger"]["head"]["hash"] == published == manifest["ledger"]["published_head"]
    assert manifest["site"]["simulated"] is True
    assert set(manifest["files"]) >= {"README.txt", "graph/graph.json", "graph/manifest.json"}
    plan = next(n for n in _graph_nodes(campus.path) if n["properties"]["id"] == "I1")["properties"]
    assert {"mv_plan", "mv_plan_digest", "plan_frozen_at"} <= set(plan)


def _graph_nodes(pack: Path) -> list[dict[str, Any]]:
    graph = next(v for k, v in _members(pack).items() if k.endswith("/graph/graph.json"))
    return json.loads(graph)["nodes"]


def _last_rank(graph: bytes) -> bytes:
    """The last card's rank as the graph writes it: a card the forger moves to the top."""
    ranks = [int(m) for m in re.findall(rb'"rank\\":(\d+)', graph)]
    assert ranks, "the pack holds cards"
    return b'"rank\\":' + str(max(ranks)).encode()


def test_a_changed_event_fails_the_file_digests(campus: Pack, tmp_path: Path) -> None:
    name, graph = next((k, v) for k, v in _members(campus.path).items() if k.endswith("/graph/graph.json"))
    last = _last_rank(graph)
    forged = _rewrite(campus.path, tmp_path / "forged.tar", {name: graph.replace(last, b'"rank\\":1', 1)})
    assert _failed(forged) == "files"


def _forge(pack: Pack, tmp_path: Path, *, refingerprint: bool) -> Path:
    """Change one event's payload and recompute every file digest (and the graph's fingerprint)."""
    members = _members(pack.path)
    top = next(iter(members)).split("/")[0]
    graph = members[f"{top}/graph/graph.json"]
    graph = graph.replace(_last_rank(graph), b'"rank\\":1', 1)
    manifest = json.loads(members[f"{top}/pack.json"])
    if refingerprint:
        folder = tmp_path / "graph"
        for name, data in members.items():
            if name.startswith(f"{top}/graph/"):
                path = folder / name.removeprefix(f"{top}/graph/")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(graph if name.endswith("graph.json") else data)
        manifest["graph"]["fingerprint"] = fingerprint_store(folder).digest
    changed = {f"{top}/graph/graph.json": graph}
    digests = {name: hashlib.sha256(changed.get(name, data)).hexdigest() for name, data in members.items()}
    manifest["files"] = {
        name.removeprefix(f"{top}/"): f"sha256:{d}"
        for name, d in digests.items()
        if not name.endswith(("/pack.json", "/SHA256SUMS"))
    }
    changed[f"{top}/pack.json"] = (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode()
    digests[f"{top}/pack.json"] = hashlib.sha256(changed[f"{top}/pack.json"]).hexdigest()
    sums = "".join(
        f"{d}  {n.removeprefix(f'{top}/')}\n"
        for n, d in sorted(digests.items())
        if not n.endswith("/SHA256SUMS")
    )
    changed[f"{top}/SHA256SUMS"] = sums.encode()
    return _rewrite(pack.path, tmp_path / "forged.tar", changed)


def test_recomputed_file_digests_still_fail_the_graph_fingerprint(campus: Pack, tmp_path: Path) -> None:
    assert _failed(_forge(campus, tmp_path, refingerprint=False)) == "graph"


def test_a_forger_who_recomputes_everything_still_breaks_the_chain(campus: Pack, tmp_path: Path) -> None:
    forged = _forge(campus, tmp_path, refingerprint=True)
    checks = verify_pack(forged)
    assert [(c.name, c.ok) for c in checks][-1] == ("chain", False)
    assert "was changed after it was written" in checks[-1].detail


def test_a_file_that_is_not_a_pack_is_refused(tmp_path: Path) -> None:
    junk = tmp_path / "junk.tar"
    junk.write_bytes(b"not a tar")
    assert [(c.name, c.ok) for c in verify_pack(junk)] == [("archive", False)]


@pytest.mark.skipif(
    not all(shutil.which(t) for t in ("jq", "shasum", "bash")), reason="needs jq, shasum and bash"
)
def test_the_stock_tool_lines_check_a_pack_and_catch_a_forgery(campus: Pack, tmp_path: Path) -> None:
    top = f"{campus.manifest['store']['id']}.audit"

    def run(pack: Path) -> subprocess.CompletedProcess[str]:
        """The README's lines as a person types them, in one shell, stopping at the first that fails."""
        folder = tmp_path / pack.stem
        folder.mkdir()
        shutil.copyfile(pack, folder / f"{top}.tar")
        lines = [f"tar -xf {top}.tar", *stock_check(top)]
        script = "\n".join(
            f'{line} || {{ echo "line {n} failed"; exit 1; }}' for n, line in enumerate(lines, 1)
        )
        return subprocess.run(
            ["bash", "-o", "pipefail", "-c", script], cwd=folder, capture_output=True, text=True, check=False
        )

    good = run(campus.path)
    assert good.returncode == 0, good.stdout + good.stderr
    assert "every event hashes to its stored hash" in good.stdout
    assert "the published head is an event of the chain" in good.stdout
    bad = run(_forge(campus, tmp_path, refingerprint=True))
    assert bad.returncode == 1
    assert bad.stdout.endswith("line 5 failed\n"), bad.stdout


def test_the_readme_gives_the_lines_the_tests_run(campus: Pack) -> None:
    readme = next(v for k, v in _members(campus.path).items() if k.endswith("/README.txt")).decode()
    for line in stock_check("qa-doh-campus.audit"):
        assert f"  {line}\n" in readme
    assert "simulated" in readme and "/Users/" not in readme


def test_the_docs_give_the_same_lines() -> None:
    docs = (REPO / "docs" / "reproducing.md").read_text("utf-8")
    block = "\n".join(["tar -xf qa-doh-hotel.audit.tar", *stock_check("qa-doh-hotel.audit")])
    assert f"```bash\n{block}\n```" in docs


def test_the_hotel_pack_shares_only_allow_listed_fields_and_no_stay(hotel: Pack) -> None:
    assert all(c.ok for c in verify_pack(hotel.path))
    for node in _graph_nodes(hotel.path):
        labels: set[str] = set(node["labels"])
        props: dict[str, Any] = node["properties"]
        primary = str(props.get("primary_label"))
        assert "RoomStay" not in labels and "Event" not in labels and "Course" not in labels
        allowed = REFERENCE_FIELDS if primary in REFERENCE_LABELS else FIELDS[primary]
        prefixes = tuple(f[:-1] for f in allowed if f.endswith("*"))
        extra = [k for k in props if k not in allowed and not (prefixes and k.startswith(prefixes))]
        assert not extra, f"{primary} shares {extra}"


def test_no_pack_file_names_a_local_path(campus: Pack, hotel: Pack) -> None:
    for pack in (campus, hotel):
        for name, data in _members(pack.path).items():
            for marker in (b"/Users/", b"/home/", b"/private/", b"/tmp/", str(pack.path.parent).encode()):
                assert marker not in data, f"{name} names a local path"


def test_the_cli_packs_and_verifies(campus: Pack, tmp_path: Path) -> None:
    runner = CliRunner()
    out = tmp_path / "cli.audit.tar"
    made = runner.invoke(app, ["audit", "pack", "qa-doh-campus", "--out", str(out)])
    assert made.exit_code == 0, made.output
    assert out.read_bytes() == campus.path.read_bytes()
    checked = runner.invoke(app, ["audit", "verify", "--pack", str(out), str(CAMPUS)])
    assert checked.exit_code == 0, checked.output
    assert checked.output.count("ok ") == 6
    wrong_store = runner.invoke(app, ["audit", "verify", "--pack", str(out), str(HOTEL)])
    assert wrong_store.exit_code == 1 and "FAIL store" in wrong_store.output
    assert runner.invoke(app, ["audit", "verify", "--pack", str(tmp_path / "none.tar")]).exit_code == 3
    assert runner.invoke(app, ["audit", "pack", "no-such-site"]).exit_code == 3


def test_the_export_ships_the_pack_with_its_fingerprint(campus: Pack, tmp_path: Path) -> None:
    out = tmp_path / "qa-doh-campus"
    manifest = export_store(CAMPUS, out, ExportOptions(audit_pack=True, update_index=False, sessions=None))
    assert manifest["audit_pack"] == campus.summary()
    assert (out / campus.path.name).read_bytes() == campus.path.read_bytes()
    lbnl = REPO / "stores" / "lbnl-ahu.rl"
    if lbnl.is_file():
        bare = export_store(lbnl, tmp_path / "lbnl-ahu", ExportOptions(audit_pack=True, update_index=False))
        assert "audit_pack" not in bare and not list((tmp_path / "lbnl-ahu").glob("*.tar"))


@pytest.mark.parametrize("site", ["qa-doh-campus", "qa-doh-hotel"])
def test_the_committed_pack_is_of_the_committed_store(site: str) -> None:
    pack = REPO / "web" / "public" / "data" / site / f"{site}.audit.tar"
    if not pack.is_file() or not FINGERPRINTS.is_file():
        pytest.skip("packs not exported")
    checks = verify_pack(pack)
    assert all(c.ok for c in checks), [c.detail for c in checks if not c.ok]
    stated = json.loads(next(v for k, v in _members(pack).items() if k.endswith("/pack.json")))
    assert stated["store"]["fingerprint"] == read_entries(FINGERPRINTS)[f"{site}.rl"].fingerprint, (
        f"{pack.name} is stale: run `make web-data` after a store build"
    )
    manifest = json.loads((pack.parent / "manifest.json").read_text("utf-8"))
    assert manifest["audit_pack"]["sha256"] == "sha256:" + hashlib.sha256(pack.read_bytes()).hexdigest()
    assert manifest["audit_pack"]["store_fingerprint"] == stated["store"]["fingerprint"]
