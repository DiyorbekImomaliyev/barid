"""``proofs.json``: the measured proof figures every bundle carries beside its graph.

The explorer shows how far a savings interval can be trusted. Those figures are computed once
by the M&V calibration (:mod:`barid.mv.calibrate`, committed under ``reports/mv/calibration/``)
and copied here unchanged, so the browser never recomputes a statistic and every figure it
shows traces to a committed report and the code that wrote it. A missing report fails the
export, rather than shipping a bundle without its proof.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from barid.export.wire import ExportError
from barid.mv.calibrate import COMMAND, REPORT_DIR, REPORT_JSON
from barid.paths import repo_root

__all__ = ["FILENAME", "FORMAT", "build_proofs", "proofs_json", "write_proofs"]

FORMAT = "barid-proofs/1"
"""Bumped when the explorer must read ``proofs.json`` differently."""
FILENAME = "proofs.json"
REPORT = REPORT_DIR / REPORT_JSON


def build_proofs(report: Mapping[str, Any]) -> dict[str, Any]:
    """The proof figures, taken from the calibration report without changing a number."""
    data = report["data"]
    return {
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


def proofs_json(report: Path = REPORT) -> bytes:
    """``proofs.json`` as deterministic bytes (sorted keys, no whitespace, one trailing newline)."""
    if not report.exists():
        msg = f"{report}: no calibration report; run `{COMMAND}` and commit its reports first"
        raise ExportError(msg)
    proofs = build_proofs(json.loads(report.read_text(encoding="utf-8")))
    text = json.dumps(proofs, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return (text + "\n").encode()


def write_proofs(out: Path, report: Path = REPORT) -> Path:
    """Write ``proofs.json`` into the bundle folder ``out`` and return its path."""
    out.mkdir(parents=True, exist_ok=True)
    path = out / FILENAME
    path.write_bytes(proofs_json(report))
    return path
