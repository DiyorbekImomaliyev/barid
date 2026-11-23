"""Downloads are atomic and verified, retried on transient errors, and archives are read by range."""

from __future__ import annotations

import hashlib
import io
import zipfile
import zlib
from pathlib import Path

import pytest
from _fakeweb import FakeWeb

from barid.data.remote import (
    ChecksumError,
    Digest,
    HttpRangeFile,
    check,
    digest,
    download,
    extract_member,
    http_get,
    remote_zip,
)

BODY = b"timestamp,value\n" + b"2024-01-01T00:00:00Z,1.0\n" * 100


def test_digest_matches_the_standard_library(tmp_path: Path) -> None:
    path = tmp_path / "f.csv"
    path.write_bytes(BODY)
    found = digest(path)
    assert found == Digest(
        len(BODY),
        hashlib.sha256(BODY).hexdigest(),
        hashlib.md5(BODY, usedforsecurity=False).hexdigest(),
        zlib.crc32(BODY),
    )


def test_check_compares_only_pinned_fields(tmp_path: Path) -> None:
    path = tmp_path / "f.csv"
    path.write_bytes(BODY)
    assert check(path, Digest()).bytes == len(BODY)
    with pytest.raises(ChecksumError, match="bytes"):
        check(path, Digest(bytes=1))
    with pytest.raises(ChecksumError, match="sha256"):
        check(path, Digest(bytes=len(BODY), sha256="0" * 64))


def test_download_writes_only_a_verified_file(web: FakeWeb, tmp_path: Path) -> None:
    url = web.serve("https://example.org/f.csv", BODY)
    dest = tmp_path / "deep" / "f.csv"
    download(url, dest, Digest(bytes=len(BODY), sha256=hashlib.sha256(BODY).hexdigest()))
    assert dest.read_bytes() == BODY
    with pytest.raises(ChecksumError):
        download(url, tmp_path / "bad.csv", Digest(sha256="0" * 64))
    assert sorted(p.name for p in tmp_path.iterdir()) == ["deep"]  # no .part, no bad file


def test_transient_errors_are_retried_then_reported(web: FakeWeb, tmp_path: Path) -> None:
    url = web.serve("https://example.org/f.csv", BODY)
    web.failures[url] = 2
    download(url, tmp_path / "f.csv", Digest(bytes=len(BODY)))
    assert len(web.calls) == 3
    web.failures[url] = 10
    with pytest.raises(OSError, match="failed after 4 attempts"):
        http_get(url)


def test_only_https_is_accepted(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="https"):
        download("http://example.org/f.csv", tmp_path / "f.csv", Digest())


def test_http_get_returns_the_body(web: FakeWeb) -> None:
    assert http_get(web.serve("https://example.org/api", b"{}")) == b"{}"


def _archive() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("data/wanted.csv", BODY)
        archive.writestr("data/huge.csv", bytes(range(256)) * 4000)
    return buffer.getvalue()


def test_one_member_is_extracted_by_range_reads(web: FakeWeb, tmp_path: Path) -> None:
    url = web.serve("https://example.org/a.zip", _archive())
    archive = remote_zip(url)
    assert archive.namelist() == ["data/wanted.csv", "data/huge.csv"]
    dest = tmp_path / "wanted.csv"
    extract_member(archive, "data/wanted.csv", dest, Digest(bytes=len(BODY), crc32=zlib.crc32(BODY)))
    assert dest.read_bytes() == BODY
    assert all(ranged is not None for _url, ranged in web.calls)
    with pytest.raises(ChecksumError):
        extract_member(archive, "data/wanted.csv", tmp_path / "x.csv", Digest(bytes=1))
    assert not (tmp_path / "x.csv.part").exists()


def test_servers_that_ignore_ranges_are_refused(web: FakeWeb) -> None:
    web.ranges = False
    with pytest.raises(OSError, match="Range"):
        HttpRangeFile(web.serve("https://example.org/a.zip", _archive()))


def test_range_file_seeks_like_a_file(web: FakeWeb) -> None:
    handle = HttpRangeFile(web.serve("https://example.org/b", b"0123456789"))
    assert handle.readable() and handle.seekable()
    assert handle.seek(-3, io.SEEK_END) == 7 and handle.read() == b"789"
    assert handle.read(2) == b""
    handle.seek(2)
    assert handle.seek(3, io.SEEK_CUR) == 5 and handle.tell() == 5
    buffer = bytearray(2)
    assert handle.readinto(buffer) == 2 and bytes(buffer) == b"56"
    with pytest.raises(ValueError, match="whence"):
        handle.seek(0, 9)
