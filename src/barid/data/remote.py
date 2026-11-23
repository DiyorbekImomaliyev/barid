"""Verified, atomic downloads and selective extraction from remote ZIP archives.

Every download streams to ``<name>.part`` and is renamed only after its size and
checksums match, so an interrupted run never leaves a truncated file that looks valid.
Downloaded files are untrusted data: nothing here imports, unpickles, evaluates or
executes their content; it is only hashed, copied and decompressed.

Large archives (BDG2 on Zenodo, BTS on Figshare, LBNL SDAHU) are read through HTTP
``Range`` requests, so only the members Barid uses are transferred.
"""

from __future__ import annotations

import hashlib
import io
import shutil
import time
import urllib.error
import urllib.request
import zipfile
import zlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

__all__ = [
    "USER_AGENT",
    "ChecksumError",
    "Digest",
    "HttpRangeFile",
    "digest",
    "download",
    "extract_member",
    "http_get",
    "remote_zip",
]

USER_AGENT = "barid-data/1.0 (python-urllib)"
CHUNK = 1 << 20
RETRIES = 4


class ChecksumError(RuntimeError):
    """A file's size or checksum does not match the pinned value."""


@dataclass(frozen=True)
class Digest:
    """What a manifest can pin about a file; ``None`` means not pinned."""

    bytes: int | None = None
    sha256: str | None = None
    md5: str | None = None
    crc32: int | None = None


def digest(path: Path) -> Digest:
    """Size, SHA-256, MD5 and CRC-32 of a local file, in one streamed pass."""
    sha, md5, crc = hashlib.sha256(), hashlib.md5(usedforsecurity=False), 0
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(CHUNK), b""):
            sha.update(block)
            md5.update(block)
            crc = zlib.crc32(block, crc)
    return Digest(path.stat().st_size, sha.hexdigest(), md5.hexdigest(), crc)


def check(path: Path, expected: Digest) -> Digest:
    """Compare ``path`` with every pinned field of ``expected``; return its digest."""
    actual = digest(path)
    for name in ("bytes", "sha256", "md5", "crc32"):
        want = getattr(expected, name)
        if want is not None and getattr(actual, name) != want:
            msg = f"{path}: {name} {getattr(actual, name)} != pinned {want}"
            raise ChecksumError(msg)
    return actual


def _request(url: str, headers: Mapping[str, str] | None = None) -> urllib.request.Request:
    if not url.startswith("https://"):
        msg = f"only https downloads are allowed: {url}"
        raise ValueError(msg)
    return urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})  # noqa: S310


def _retry[T](action: Callable[[], T], what: str) -> T:
    last: Exception | None = None
    for attempt in range(RETRIES):
        try:
            return action()
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            last = exc
            time.sleep(2**attempt)
    msg = f"{what} failed after {RETRIES} attempts"
    raise OSError(msg) from last


def http_get(url: str, *, timeout: float = 300.0) -> bytes:
    """GET a small payload (an API response) fully into memory."""

    def get() -> bytes:
        with urllib.request.urlopen(_request(url), timeout=timeout) as response:  # noqa: S310
            body: bytes = response.read()
            return body

    return _retry(get, f"GET {url}")


def download(url: str, dest: Path, expected: Digest, *, timeout: float = 300.0) -> Digest:
    """Stream ``url`` to ``dest`` atomically and verify it against ``expected``."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")

    def get() -> Digest:
        with urllib.request.urlopen(_request(url), timeout=timeout) as response, part.open("wb") as out:  # noqa: S310
            shutil.copyfileobj(response, out, CHUNK)
        return check(part, expected)

    try:
        found = _retry(get, f"download {url}")
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    part.replace(dest)
    return found


class HttpRangeFile(io.RawIOBase):
    """A read-only, seekable file backed by HTTP ``Range`` requests (enough for :mod:`zipfile`)."""

    def __init__(self, url: str, *, timeout: float = 120.0) -> None:
        super().__init__()
        self.url, self.timeout, self._pos = url, timeout, 0

        def probe() -> int:
            # A one-byte ranged GET rather than HEAD: pre-signed redirects (Figshare) reject HEAD.
            with urllib.request.urlopen(_request(url, {"Range": "bytes=0-0"}), timeout=timeout) as response:  # noqa: S310
                content_range = response.headers.get("Content-Range", "")
                if response.status != 206 or "/" not in content_range:
                    msg = f"server does not honour Range requests: {url}"
                    raise OSError(msg)
                response.read()
                return int(content_range.rsplit("/", 1)[1])

        self.size = _retry(probe, f"probe {url}")

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        base = {io.SEEK_SET: 0, io.SEEK_CUR: self._pos, io.SEEK_END: self.size}.get(whence)
        if base is None:
            msg = f"bad whence {whence}"
            raise ValueError(msg)
        self._pos = base + offset
        return self._pos

    def read(self, size: int | None = -1) -> bytes:
        if self._pos >= self.size:
            return b""
        end = self.size - 1 if size is None or size < 0 else min(self._pos + size, self.size) - 1

        def get() -> bytes:
            request = _request(self.url, {"Range": f"bytes={self._pos}-{end}"})
            with urllib.request.urlopen(request, timeout=self.timeout) as response:  # noqa: S310
                if response.status != 206:
                    msg = f"expected 206 Partial Content, got {response.status}"
                    raise OSError(msg)
                body: bytes = response.read()
                return body

        data = _retry(get, f"range read {self.url}")
        self._pos += len(data)
        return data

    def readinto(self, buffer: bytearray | memoryview) -> int:  # type: ignore[override]
        data = self.read(len(buffer))
        buffer[: len(data)] = data
        return len(data)


def remote_zip(url: str) -> zipfile.ZipFile:
    """Open a remote ZIP archive for listing and selective extraction."""
    return zipfile.ZipFile(io.BufferedReader(HttpRangeFile(url), buffer_size=CHUNK))


def extract_member(archive: zipfile.ZipFile, member: str, dest: Path, expected: Digest) -> Digest:
    """Stream one member to ``dest`` atomically (zipfile checks CRC-32) and verify it.

    The member name never becomes a filesystem path (no zip-slip): the caller picks ``dest``.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    try:
        with archive.open(member) as source, part.open("wb") as out:
            shutil.copyfileobj(source, out, CHUNK)
        found = check(part, expected)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    part.replace(dest)
    return found
