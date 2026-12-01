"""Barid's import contracts hold, and every rule in ``importlinter.toml`` can still fail.

``lint-imports`` checks the contracts (``make check`` runs it too). A rule that can no longer
fail is as bad as no rule, so each probe plants one import the rule forbids in a scratch copy
of the package and expects exactly the contract that states the rule to break. The probes
are the imports the six moves of the layering removed.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "importlinter.toml"
PACKAGE = ROOT / "src" / "barid"

LAYERS = "Layers: imports point down; layers talk through the graph"
SIMULATOR = "Analytics and the agent never import the simulator; evaluation may read its ground truth"

NOT_THE_SIMULATOR = {"barid.twin", "barid.twin.brick", "barid.twin.brick_classes", "barid.twin.cli"}
"""The modules of ``barid.twin`` that are not the simulator: the Brick importer, and the package
and its command line, whose own imports of the simulator the contract follows anyway."""

needs_import_linter = pytest.mark.skipif(
    importlib.util.find_spec("importlinter") is None, reason="import-linter is a dev dependency (uv sync)"
)


def _lint(src: Path) -> tuple[int, str]:
    """``lint-imports`` over the ``barid`` package under ``src``: its exit code and its report."""
    path = os.pathsep.join(filter(None, (str(src), os.environ.get("PYTHONPATH"))))
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from importlinter.cli import lint_imports_command; lint_imports_command()",
            "--no-cache",
            "--no-logo",
            str(CONFIG),
        ],
        cwd=src,
        env={**os.environ, "PYTHONPATH": path},
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode, result.stdout + result.stderr


def _verdict(report: str, contract: str) -> str:
    """KEPT or BROKEN for one contract (the report wraps long names, so whitespace is folded)."""
    text = " ".join(report.split())
    verdicts = [verdict for verdict in ("KEPT", "BROKEN") if f"{contract} {verdict}" in text]
    assert len(verdicts) == 1, report
    return verdicts[0]


def _python_only(directory: str, names: list[str]) -> set[str]:
    """``shutil.copytree`` filter: the import graph needs the package's Python files and nothing else."""
    return {
        name
        for name in names
        if name == "__pycache__" or not (name.endswith(".py") or (Path(directory) / name).is_dir())
    }


@needs_import_linter
def test_both_contracts_are_kept() -> None:
    code, report = _lint(PACKAGE.parent)
    assert code == 0, report
    assert (_verdict(report, LAYERS), _verdict(report, SIMULATOR)) == ("KEPT", "KEPT")


PROBES = {
    "the fault rules read the twin's timetable": (
        "fdd/probe.py",
        "from barid.twin.timetable import day_calendar",
        SIMULATOR,
    ),
    "a data source calls analytics": ("twin/probe.py", "from barid.fdd.cli import run", LAYERS),
    "one analytics package imports another": ("mv/probe.py", "from barid.federated import dataset", LAYERS),
    "a new package has no layer": ("unplaced/__init__.py", "", LAYERS),
}


@needs_import_linter
@pytest.mark.parametrize(("module", "source", "contract"), PROBES.values(), ids=list(PROBES))
def test_a_forbidden_import_breaks_its_contract(
    tmp_path: Path, module: str, source: str, contract: str
) -> None:
    src = tmp_path / "src"
    shutil.copytree(PACKAGE, src / "barid", ignore=_python_only)
    probe = src / "barid" / module
    probe.parent.mkdir(exist_ok=True)
    probe.write_text(f"{source}\n", encoding="utf-8")
    code, report = _lint(src)
    other = SIMULATOR if contract == LAYERS else LAYERS
    assert code == 1, report
    assert (_verdict(report, contract), _verdict(report, other)) == ("BROKEN", "KEPT")


def test_every_twin_module_is_forbidden_or_named_as_not_the_simulator() -> None:
    """A new module in ``barid.twin`` (a second building's twin, say) is the simulator until
    ``importlinter.toml`` forbids it or this file names it as not the simulator."""
    contracts = tomllib.loads(CONFIG.read_text(encoding="utf-8"))["tool"]["importlinter"]["contracts"]
    forbidden = next(c for c in contracts if c["name"] == SIMULATOR)["forbidden_modules"]
    modules = {
        ".".join(("barid", *path.relative_to(PACKAGE).with_suffix("").parts)).removesuffix(".__init__")
        for path in (PACKAGE / "twin").rglob("*.py")
    }
    assert modules >= NOT_THE_SIMULATOR
    unlisted = sorted(
        module
        for module in modules - NOT_THE_SIMULATOR
        if not any(module == name or module.startswith(f"{name}.") for name in forbidden)
    )
    assert not unlisted, f"forbid these in importlinter.toml or name them as not the simulator: {unlisted}"
