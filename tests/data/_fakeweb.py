"""An in-process stand-in for the web, so fetch paths run without the network.

``FakeWeb`` replaces :func:`urllib.request.urlopen`: it serves registered bodies, honours
``Range`` (as Zenodo, Figshare and LBNL do), can fail a URL a set number of times to
exercise the retries, and records every request so tests can assert that nothing was
downloaded twice.
"""

from __future__ import annotations

import hashlib
import io
import urllib.error
import urllib.request
import zipfile
import zlib
from types import TracebackType

from barid.data.registry import Dataset


class _Response:
    def __init__(self, body: bytes, status: int, headers: dict[str, str]) -> None:
        self._body = io.BytesIO(body)
        self.status = status
        self.headers = headers

    def read(self, size: int = -1) -> bytes:
        return self._body.read(size)

    def __enter__(self) -> _Response:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, err: BaseException | None, tb: TracebackType | None
    ) -> None:
        return None


class FakeWeb:
    def __init__(self) -> None:
        self.bodies: dict[str, bytes] = {}
        self.failures: dict[str, int] = {}
        self.calls: list[tuple[str, str | None]] = []
        self.ranges = True

    def serve(self, url: str, body: bytes) -> str:
        self.bodies[url] = body
        return url

    def urlopen(self, request: urllib.request.Request, timeout: float | None = None) -> _Response:
        url, ranged = request.full_url, request.get_header("Range")
        self.calls.append((url, ranged))
        if self.failures.get(url, 0) > 0:
            self.failures[url] -= 1
            raise urllib.error.URLError("transient failure")
        if url not in self.bodies:
            raise urllib.error.URLError("404")
        body = self.bodies[url]
        if ranged is None or not self.ranges:
            return _Response(body, 200, {})
        start, end = (int(x) for x in ranged.removeprefix("bytes=").split("-"))
        return _Response(body[start : end + 1], 206, {"Content-Range": f"bytes {start}-{end}/{len(body)}"})


def _zip(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, body in members.items():
            archive.writestr(name, body)
    return buffer.getvalue()


def _pins(body: bytes) -> dict[str, object]:
    return {"bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}


BODIES = {
    "plain.csv": b"a,b\n1,2\n",
    "inner.csv": b"x\n" * 500,
    "api.json": b'{"v": 1}',
}
ARCHIVE = _zip({"pkg/inner.csv": BODIES["inner.csv"], "pkg/other.csv": b"unused" * 2000})
DERIVED = b'{"V": 1}'


def synthetic_dataset(web: FakeWeb) -> Dataset:
    """A dataset using every method: http, zip member, volatile API file, derived, external."""
    web.serve("https://example.org/plain.csv", BODIES["plain.csv"])
    web.serve("https://example.org/archive.zip", ARCHIVE)
    web.serve("https://example.org/api", BODIES["api.json"])
    inner = BODIES["inner.csv"]
    files = [
        {
            "path": "plain.csv",
            "method": "http",
            "url": "https://example.org/plain.csv",
            **_pins(BODIES["plain.csv"]),
        },
        {
            "path": "sub/inner.csv",
            "method": "zip",
            "url": "https://example.org/archive.zip",
            "member": "pkg/inner.csv",
            "crc32": zlib.crc32(inner),
            **_pins(inner),
        },
        {
            "path": "api.json",
            "method": "http",
            "url": "https://example.org/api",
            "volatile": True,
            **_pins(BODIES["api.json"]),
        },
        {
            "path": "api.upper.json",
            "method": "derived",
            "derive": "upper",
            "inputs": ["api.json"],
            "volatile": True,  # made from a volatile response, so it cannot be stabler
            **_pins(DERIVED),
        },
        {
            "path": "extract.parquet",
            "method": "external",
            "note": "run the other tool",
            "volatile": True,
            "bytes": 3,
        },
    ]
    alt = [{"path": "plain.csv", "method": "http", "url": "https://example.org/alt.csv", "bytes": 1}]
    return Dataset.model_validate(
        {
            "id": "T001",
            "slug": "synthetic",
            "title": "Synthetic",
            "homepage": "https://example.org",
            "citation": "none",
            "redistribution": "test only",
            "default_variant": "main",
            "variants": {
                "main": {"licence": "CC BY 4.0", "source": "example", "files": files},
                "alt": {"licence": "CC0", "source": "example", "files": alt},
            },
        }
    )
