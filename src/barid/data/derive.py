"""Files Barid derives locally from downloaded ones (tidy CSVs from weather API responses).

The raw JSON responses are kept verbatim so the derivation can be re-run and audited; the
CSVs are what the rest of Barid reads. JSON is parsed as data only. Each deriver writes to
``<name>.part`` and renames, so a failed run never leaves a half-written CSV.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd

from barid.data.registry import DataFile

__all__ = ["DERIVERS", "nasa_power_csv", "open_meteo_csv"]

POWER_FILL_BELOW = -900.0
"""NASA POWER marks a missing hour with -999; any value below this is treated as missing."""


def _payload(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def _write_csv(frame: pd.DataFrame, dest: Path, *, index: bool) -> None:
    part = dest.with_name(dest.name + ".part")
    frame.to_csv(part, index=index)
    part.replace(dest)


def open_meteo_csv(directory: Path, spec: DataFile) -> None:
    """One Open-Meteo archive response to an hourly CSV keyed by ``timestamp_utc``."""
    (source,) = spec.inputs
    payload = _payload(directory / source)
    if "hourly" not in payload:
        msg = f"{source}: not an Open-Meteo hourly response"
        raise ValueError(msg)
    frame = pd.DataFrame(payload["hourly"]).rename(columns={"time": "timestamp_utc"})
    frame["timestamp_utc"] = pd.to_datetime(frame["timestamp_utc"], utc=True)
    _write_csv(frame, directory / spec.path, index=False)


def nasa_power_csv(directory: Path, spec: DataFile) -> None:
    """Yearly NASA POWER responses to one hourly CSV, with fill values blanked."""
    frames: list[pd.DataFrame] = []
    for source in spec.inputs:
        payload = _payload(directory / source)
        frame = pd.DataFrame(payload["properties"]["parameter"])
        frame.index = pd.to_datetime(frame.index, format="%Y%m%d%H", utc=True)
        frames.append(frame)
    joined = pd.concat(frames).sort_index()
    joined = joined.where(joined > POWER_FILL_BELOW)
    joined.index.name = "timestamp_utc"
    _write_csv(joined, directory / spec.path, index=True)


DERIVERS: dict[str, Callable[[Path, DataFile], None]] = {
    "open_meteo_csv": open_meteo_csv,
    "nasa_power_csv": nasa_power_csv,
}
