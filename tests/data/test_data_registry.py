"""The committed manifests are consistent, and fetch is idempotent across every method."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from _fakeweb import BODIES, DERIVED, FakeWeb

from barid.data.derive import DERIVERS
from barid.data.registry import DATASETS, DataFile, Dataset, fetch, present_variant, verify

SHA256 = re.compile(r"[0-9a-f]{64}")


def _upper(directory: Path, spec: DataFile) -> None:
    (directory / spec.path).write_bytes((directory / spec.inputs[0]).read_bytes().upper())


DERIVE = {"upper": _upper}


@pytest.mark.parametrize("dataset_id", sorted(DATASETS))
def test_committed_manifest_is_consistent(dataset_id: str) -> None:
    dataset = DATASETS[dataset_id]
    assert re.fullmatch(r"D\d{3}", dataset.id) and dataset.default_variant in dataset.variants
    for variant in dataset.variants.values():
        seen: set[str] = set()
        volatile = {f.path for f in variant.files if f.volatile}
        for spec in variant.files:
            assert not spec.path.startswith("/") and ".." not in Path(spec.path).parts
            assert spec.path not in seen
            if spec.method in {"http", "zip"}:
                assert spec.url.startswith("https://")
            if spec.method == "zip":
                assert spec.member and spec.crc32 is not None
            if spec.method == "derived":
                assert spec.derive in DERIVERS and set(spec.inputs) <= seen
                assert spec.volatile or not set(spec.inputs) & volatile
            if not spec.volatile:
                assert spec.bytes and spec.sha256 and SHA256.fullmatch(spec.sha256)
            seen.add(spec.path)


def test_bdg2_defaults_to_the_cc_by_zenodo_release() -> None:
    bdg2 = DATASETS["D001"]
    zenodo, github = bdg2.variant(), bdg2.variant("github-9b97ccb")
    assert bdg2.default_variant == "zenodo-v1.0" and zenodo.licence == "CC BY 4.0"
    assert github.licence == "CC BY-SA 4.0"
    same = {f.path for f in zenodo.files} & {f.path for f in github.files}
    identical = {f.path for f in zenodo.files if f.sha256 in {g.sha256 for g in github.files}}
    assert same == {f.path for f in zenodo.files}
    assert same - identical == {"weather/weather.csv", "meters/cleaned/electricity_cleaned.csv"}


def test_licences_that_forbid_committing_say_so() -> None:
    for dataset_id in ("D002", "D006", "D007"):
        assert "local use only" in DATASETS[dataset_id].redistribution


def test_fetch_obtains_each_file_once(synthetic: Dataset, web: FakeWeb, tmp_path: Path) -> None:
    first = {r.path: r.status for r in fetch(synthetic, tmp_path, DERIVE)}
    assert first == {
        "plain.csv": "fetched",
        "sub/inner.csv": "fetched",
        "api.json": "fetched",
        "api.upper.json": "fetched",
        "extract.parquet": "external",
    }
    directory = tmp_path / synthetic.directory_name
    assert (directory / "sub" / "inner.csv").read_bytes() == BODIES["inner.csv"]
    assert (directory / "api.upper.json").read_bytes() == DERIVED
    assert all(ranged is not None for url, ranged in web.calls if url.endswith(".zip"))
    calls = len(web.calls)
    second = {r.path: r.status for r in fetch(synthetic, tmp_path, DERIVE)}
    assert len(web.calls) == calls
    assert set(second.values()) == {"ok", "external"}


def test_a_corrupt_file_is_replaced(synthetic: Dataset, web: FakeWeb, tmp_path: Path) -> None:
    list(fetch(synthetic, tmp_path, DERIVE))
    target = tmp_path / synthetic.directory_name / "plain.csv"
    target.write_bytes(b"a,b\n9,9\n")  # same size, different content
    assert {r.path: r.status for r in verify(synthetic, tmp_path, quick=True)}["plain.csv"] == "ok"
    assert {r.path: r.status for r in verify(synthetic, tmp_path)}["plain.csv"] == "mismatch"
    assert {r.path: r.status for r in fetch(synthetic, tmp_path, DERIVE)}["plain.csv"] == "fetched"
    assert target.read_bytes() == BODIES["plain.csv"]


def test_volatile_files_are_kept_and_reported(synthetic: Dataset, web: FakeWeb, tmp_path: Path) -> None:
    web.serve("https://example.org/api", b'{"v": 22}')  # the provider re-serialised it
    fetched = {r.path: r for r in fetch(synthetic, tmp_path, DERIVE)}
    assert fetched["api.json"].status == "fetched" and "pinned" in fetched["api.json"].detail
    assert fetched["api.upper.json"].status == "fetched" and fetched["api.upper.json"].detail
    calls = len(web.calls)
    again = {r.path: r.status for r in fetch(synthetic, tmp_path, DERIVE)}
    assert again["api.json"] == "changed" and len(web.calls) == calls


def test_external_files_are_verified_not_fetched(synthetic: Dataset, tmp_path: Path) -> None:
    list(fetch(synthetic, tmp_path, DERIVE))
    (tmp_path / synthetic.directory_name / "extract.parquet").write_bytes(b"PAR")
    assert {r.path: r.status for r in verify(synthetic, tmp_path)}["extract.parquet"] == "ok"


def test_the_variant_on_disk_is_kept(synthetic: Dataset, tmp_path: Path) -> None:
    assert present_variant(synthetic, tmp_path) is None
    (tmp_path / synthetic.directory_name).mkdir()
    (tmp_path / synthetic.directory_name / "plain.csv").write_bytes(b"x")
    assert present_variant(synthetic, tmp_path) == "alt"
    assert [r.path for r in verify(synthetic, tmp_path)] == ["plain.csv"]
    with pytest.raises(KeyError, match="unknown variant"):
        synthetic.variant("nope")
    assert synthetic.total_bytes("alt") == 1


def test_misdeclared_files_fail_loudly(synthetic: Dataset, tmp_path: Path) -> None:
    with pytest.raises(KeyError, match="no deriver"):
        list(fetch(synthetic, tmp_path, {}))
    broken = synthetic.model_copy(
        update={
            "variants": {
                "main": synthetic.variant().model_copy(
                    update={
                        "files": (
                            DataFile(path="z.csv", method="zip", url="https://example.org/archive.zip"),
                        )
                    }
                )
            }
        }
    )
    with pytest.raises(ValueError, match="without a member"):
        list(fetch(broken, tmp_path, DERIVE))
