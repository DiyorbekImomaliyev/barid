"""``proofs.json``: the measured proof figures every bundle carries beside its graph.

The explorer shows how far a savings interval can be trusted. Those figures are computed once
by the M&V calibration (:mod:`barid.mv.calibrate`, committed under ``reports/mv/calibration/``)
and copied here unchanged, so the browser never recomputes a statistic and every figure it
shows traces to a committed report and the code that wrote it. Two proofs travel: the interval
on real meters (``savings_interval``) and the same interval on the twins' no-fix placebo units,
by meter role and by the window each frozen plan measures (``placebo_interval``, simulated). A
missing report fails the export, rather than shipping a bundle without its proof.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from barid.export.wire import ExportError
from barid.mv.calibrate import COMMAND, PLACEBO_COMMAND, PLACEBO_JSON, REPORT_DIR, REPORT_JSON
from barid.mv.plan import BUILDING, UNIT
from barid.paths import repo_root

__all__ = ["FILENAME", "FORMAT", "build_proofs", "placebo_proof", "proofs_json", "write_proofs"]

FORMAT = "barid-proofs/1"
"""Bumped when the explorer must read ``proofs.json`` differently."""
FILENAME = "proofs.json"
REPORT = REPORT_DIR / REPORT_JSON
PLACEBO = REPORT_DIR / PLACEBO_JSON


def build_proofs(report: Mapping[str, Any], placebo: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The proof figures, taken from the calibration reports without changing a number."""
    data = report["data"]
    proofs: dict[str, Any] = {
        "format": FORMAT,
        "savings_interval": {
            "title": report["title"],
            "source": REPORT.relative_to(repo_root()).as_posix(),
            "reproduce": report["reproduce"],
            "simulated": data["simulated"],
            "data": data["source"],
            "licence": data["licence"],
            "energy_unit": report["energy_unit"],
            "level_pct": report["level_pct"],
            "target": report["target"],
            "fit": report["fit"],
            "coverage": report["coverage"],
            "sensitivity": report["sensitivity"],
            "recovery": report["recovery"],
        },
    }
    if placebo is not None:
        proofs["placebo_interval"] = placebo_proof(placebo)
    return proofs


def placebo_proof(report: Mapping[str, Any]) -> dict[str, Any]:
    """The interval's coverage on the twins' placebo units, taken from their report unchanged.

    For every hour and for each frozen plan's window: the covered and total units and the share,
    on the building meters, the air-unit meters and both pooled, with the target band.
    """
    data = report["data"]
    return {
        "title": report["title"],
        "source": PLACEBO.relative_to(repo_root()).as_posix(),
        "reproduce": report["reproduce"],
        "simulated": data["simulated"],
        "data": data["source"],
        "method": report["method"],
        "validation": report["validation"],
        "level_pct": report["level_pct"],
        "target": report["target"],
        "windows": [
            {
                "window": w["key"],
                "plans": w["plans"],
                "coverage": {
                    BUILDING: w["by_role"].get(BUILDING),
                    UNIT: w["by_role"].get(UNIT),
                    "pooled": w["pooled"],
                },
            }
            for w in report["windows"]
        ],
    }


def proofs_json(report: Path = REPORT, placebo: Path = PLACEBO) -> bytes:
    """``proofs.json`` as deterministic bytes (sorted keys, no whitespace, one trailing newline)."""
    for path, command in ((report, COMMAND), (placebo, PLACEBO_COMMAND)):
        if not path.exists():
            msg = f"{path}: no calibration report; run `{command}` and commit its reports first"
            raise ExportError(msg)
    proofs = build_proofs(
        json.loads(report.read_text(encoding="utf-8")), json.loads(placebo.read_text(encoding="utf-8"))
    )
    text = json.dumps(proofs, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return (text + "\n").encode()


def write_proofs(out: Path, report: Path = REPORT, placebo: Path = PLACEBO) -> Path:
    """Write ``proofs.json`` into the bundle folder ``out`` and return its path."""
    out.mkdir(parents=True, exist_ok=True)
    path = out / FILENAME
    path.write_bytes(proofs_json(report, placebo))
    return path
