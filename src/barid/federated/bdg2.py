"""Building Data Genome 2 (BDG2): readers, meter selection and the federated clients.

BDG2 (Miller et al., 2020, Scientific Data 7:368; CC BY 4.0 via Zenodo 10.5281/zenodo.3887306)
supplies two years of hourly chilled-water meters at university and commercial sites. This
module turns the downloaded CSVs into tidy, typed frames; it is shared by the M&V baseline
check and the federated experiment so both select meters the same way.

Selection rule (data card, section 10): a chilled-water meter is usable when at most 20 % of
its hours are missing in the cleaned file. A meter must also have a positive mean in the
training year, because every target is normalised by that mean.

Licence: only the Zenodo v1.0 release is CC BY 4.0 (the later GitHub copy is CC BY-SA 4.0
and differs in ``weather.csv``). :func:`require_zenodo` checks the files this package reads
against the Zenodo pins before anything is built for commit, and :data:`PROVENANCE` is what
the stores record about their source.

Units: BDG2 labels every meter kWh, but Eagle's chilled-water values are about 250 times
larger than any other site's, so they are not kWh. Nothing downstream compares raw values
across meters; targets are divided by each meter's own training-year mean.
"""

from __future__ import annotations

import functools
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from barid.data.registry import DATASETS, verify
from barid.features import relative_humidity_from_dew_point

__all__ = [
    "BDG2_DIR",
    "CACHE_DIR",
    "CLIENTS",
    "PROVENANCE",
    "SPAN",
    "ZENODO_VARIANT",
    "Bdg2",
    "ClientSpec",
    "Provenance",
    "client",
    "require_zenodo",
    "unit_of",
]

REPO_ROOT = Path(__file__).resolve().parents[3]
BDG2_DIR = REPO_ROOT / "data" / "raw" / "D001_bdg2"
CACHE_DIR = REPO_ROOT / "data" / "processed" / "bdg2"
"""Parquet copies of the CSVs (gitignored, rebuilt on demand from data/raw)."""

SPAN = pd.date_range("2016-01-01 00:00", "2017-12-31 23:00", freq="h")
TRAIN_YEAR = 2016
TEST_YEAR = 2017
MAX_MISSING = 0.20
MAX_WEATHER_GAP_H = 6

SITE_TIMEZONES = {
    "Fox": "US/Mountain",
    "Bull": "US/Central",
    "Panther": "US/Eastern",
    "Cockatoo": "US/Eastern",
    "Eagle": "US/Eastern",
}
SITE_STATES = {"Fox": "AZ", "Bull": "TX", "Panther": "FL", "Cockatoo": "NY"}


@dataclass(frozen=True, slots=True)
class ClientSpec:
    """One federated client: a BDG2 site, optionally split by primary space use."""

    id: str
    site: str
    climate: str
    role: str
    education: bool | None = None
    """True keeps only Education buildings, False excludes them, None keeps all."""

    def selects(self, primary_use: str) -> bool:
        if self.education is None:
            return True
        return (primary_use == "Education") == self.education


CLIENTS: tuple[ClientSpec, ...] = (
    ClientSpec("fox_edu", "Fox", "hot-dry", "core hot client, campus", education=True),
    ClientSpec("fox_other", "Fox", "hot-dry", "core hot client, offices and residences", education=False),
    ClientSpec("bull_edu", "Bull", "hot-humid", "core hot client, campus", education=True),
    ClientSpec("bull_other", "Bull", "hot-humid", "core hot client, mixed use", education=False),
    ClientSpec("panther", "Panther", "hot-humid", "small hot client, tests FedAvg weighting"),
    ClientSpec("cockatoo", "Cockatoo", "cold", "non-IID climate stressor"),
    ClientSpec("eagle", "Eagle", "temperate", "scale stressor: chilled-water values not in kWh"),
)


def client(client_id: str) -> ClientSpec:
    for spec in CLIENTS:
        if spec.id == client_id:
            return spec
    msg = f"unknown client {client_id!r}; choose from {[c.id for c in CLIENTS]}"
    raise KeyError(msg)


def unit_of(site: str) -> str:
    """The unit a site's chilled-water meters can honestly be labelled with."""
    return "unverified" if site == "Eagle" else "kWh"


def _cached(csv: Path, parquet: Path, **read_csv: Any) -> pd.DataFrame:
    if parquet.exists() and parquet.stat().st_mtime >= csv.stat().st_mtime:
        return pd.read_parquet(parquet)
    frame = pd.read_csv(csv, **read_csv)
    parquet.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(parquet)
    return frame


ZENODO_VARIANT = "zenodo-v1.0"
USED_FILES = ("metadata/metadata.csv", "weather/weather.csv", "meters/cleaned/chilledwater_cleaned.csv")
"""The BDG2 files this package reads; the ones the licence check verifies by checksum."""


@dataclass(frozen=True, slots=True)
class Provenance:
    source: str
    licence: str


PROVENANCE = Provenance(
    source=(
        "Building Data Genome 2 v1.0, Zenodo record 3887306 (doi:10.5281/zenodo.3887306); Miller C. et al. "
        "(2020), Scientific Data 7, 368, doi:10.1038/s41597-020-00712-x. Real metered buildings."
    ),
    licence=DATASETS["D001"].variant(ZENODO_VARIANT).licence,
)
"""What every BDG2-derived store records as its source and licence (CC BY 4.0)."""


@functools.cache
def require_zenodo(root: Path = BDG2_DIR) -> Provenance:
    """Check, by checksum, that the BDG2 files this package reads are the Zenodo v1.0 release.

    Sizes cannot tell the variants apart (both ``weather.csv`` copies are 19,457,782 bytes),
    so the used files are hashed. Raises ``RuntimeError`` naming the files that differ.
    """
    dataset = DATASETS["D001"]
    statuses = verify(dataset, root.parent, variant=ZENODO_VARIANT)
    bad = [f"{s.path} ({s.status})" for s in statuses if s.path in USED_FILES and s.status != "ok"]
    if bad:
        msg = (
            f"BDG2 under {root} is not the CC BY 4.0 {ZENODO_VARIANT} release: {', '.join(bad)}. "
            f"Run `barid data fetch D001 --variant {ZENODO_VARIANT}` before building stores to commit."
        )
        raise RuntimeError(msg)
    return PROVENANCE


class Bdg2:
    """Lazy access to the downloaded BDG2 subset, with Parquet caching."""

    def __init__(self, root: Path = BDG2_DIR, cache: Path = CACHE_DIR) -> None:
        if not (root / "metadata" / "metadata.csv").exists():
            msg = f"BDG2 not found under {root}; run `make data` first"
            raise FileNotFoundError(msg)
        self.root = root
        self.cache = cache
        self._chw: pd.DataFrame | None = None
        self._weather: pd.DataFrame | None = None
        self._meta: pd.DataFrame | None = None

    @property
    def metadata(self) -> pd.DataFrame:
        """One row per building, indexed by ``building_id``."""
        if self._meta is None:
            self._meta = pd.read_csv(self.root / "metadata" / "metadata.csv").set_index("building_id")
        return self._meta

    @property
    def chilled_water(self) -> pd.DataFrame:
        """Cleaned hourly chilled-water meters: wide, one column per building, on :data:`SPAN`."""
        if self._chw is None:
            frame = _cached(
                self.root / "meters" / "cleaned" / "chilledwater_cleaned.csv",
                self.cache / "chilledwater_cleaned.parquet",
                parse_dates=["timestamp"],
                index_col="timestamp",
            )
            self._chw = frame.reindex(SPAN)
        return self._chw

    @property
    def weather(self) -> pd.DataFrame:
        if self._weather is None:
            self._weather = _cached(
                self.root / "weather" / "weather.csv",
                self.cache / "weather.parquet",
                parse_dates=["timestamp"],
                usecols=["timestamp", "site_id", "airTemperature", "dewTemperature"],
            )
        return self._weather

    def usable_meters(self, site: str | None = None) -> list[str]:
        """Chilled-water meters with at most 20 % missing hours and a positive training mean."""
        chw = self.chilled_water
        missing = chw.isna().mean()
        train_mean = chw.loc[str(TRAIN_YEAR)].mean()
        ok = (missing <= MAX_MISSING) & (train_mean > 0)
        meters = [str(m) for m in chw.columns[ok.to_numpy()]]
        meters = [m for m in meters if m in self.metadata.index]
        return [m for m in meters if site is None or m.split("_", 1)[0] == site]

    def client_meters(self, spec: ClientSpec) -> list[str]:
        uses = self.metadata["primaryspaceusage"].fillna("Other")
        return [m for m in self.usable_meters(spec.site) if spec.selects(str(uses[m]))]

    def site_weather(self, site: str) -> pd.DataFrame:
        """The site's own hourly weather on :data:`SPAN`: ``temperature_c``, ``dew_point_c``,
        ``rh_pct``. Gaps up to six hours are interpolated; longer gaps stay missing."""
        raw = self.weather[self.weather["site_id"] == site].set_index("timestamp").sort_index()
        raw = raw[~raw.index.duplicated()].reindex(SPAN)
        frame = pd.DataFrame(index=SPAN)
        for source, name in (("airTemperature", "temperature_c"), ("dewTemperature", "dew_point_c")):
            frame[name] = pd.Series(raw[source]).interpolate(limit=MAX_WEATHER_GAP_H, limit_area="inside")
        frame["rh_pct"] = relative_humidity_from_dew_point(frame["temperature_c"], frame["dew_point_c"])
        return frame

    def sites(self, meters: Iterable[str]) -> list[str]:
        return sorted({m.split("_", 1)[0] for m in meters})
