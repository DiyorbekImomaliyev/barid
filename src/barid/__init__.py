"""Barid: a graph twin of building cooling for hot climates, built on Relate."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("barid")
except PackageNotFoundError:  # pragma: no cover - running from a source tree without install
    __version__ = "0.0.0"

__all__ = ["__version__"]
