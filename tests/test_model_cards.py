"""Every model has a card, every figure in a card is read from a report file, and the sections are there."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

from barid.stats import cards

REPO = Path(__file__).resolve().parents[1]
CARDS = REPO / "docs" / "model-cards"

# model card -> the files of the model (every one must exist; the scan below must find no other)
MODELS: dict[str, tuple[str, ...]] = {
    "savings-baseline": ("src/barid/mv/towt.py", "src/barid/mv/savings.py"),
    "calibrated-interval": ("src/barid/mv/calibrate.py",),
    "unexplained-energy": ("src/barid/mv/anomaly.py",),
    "federated-forecast": (
        "src/barid/federated/model.py",
        "src/barid/federated/gbm.py",
        "src/barid/federated/signature.py",
        "src/barid/federated/strategies.py",
        "src/barid/federated/experiment.py",
    ),
    "day-shape-vectors": ("src/barid/twin/campus.py", "src/barid/federated/stores.py"),
    "search-vectors": ("src/barid/agent/search.py",),
    "fault-cost-estimate": ("src/barid/fdd/estimate.py",),
}
# fits or predicts, but is not a model of its own: the reason says which card covers it
COVERED = {
    "src/barid/mv/campus.py": "uses the savings baseline and the calibrated interval",
    "src/barid/mv/bdg2_quality.py": "scores the savings baseline on BDG2",
    "src/barid/mv/plan.py": "freezes the candidates of the savings baseline",
    "src/barid/federated/evaluation.py": "scores the federated forecaster",
    "src/barid/stats/metrics.py": "the Guideline 14 metrics, a formula",
    "src/barid/stats/report.py": "evaluation, not a model",
    "src/barid/export/sample.py": "reads the savings baseline's fit metrics",
}
# what makes a file part of a model: a solver, a trainer, a vector, a detector or an estimator
MODEL_SIGNS = re.compile(
    r"\blstsq\b|\bimport lightgbm\b|scipy\.cluster|\bdef train\(|\bdef embed\(|\bdef conformal_bounds\("
    r"|\bclass OnlineScorer\b|\bBASELINE_DAYS\b|\bdef day_profile_rows\(|\bdef _typical_days\("
)


def _cards() -> list[Path]:
    return sorted(p for p in CARDS.glob("*.md") if p.name != "README.md")


def test_every_model_has_a_card_and_every_card_a_model() -> None:
    assert {p.stem for p in _cards()} == set(MODELS)
    index = (CARDS / "README.md").read_text(encoding="utf-8")
    assert all(f"{slug}.md" in index for slug in MODELS)


def test_the_files_of_each_model_exist_and_no_unlisted_file_looks_like_a_model() -> None:
    listed = {path for paths in MODELS.values() for path in paths} | set(COVERED)
    for path in listed:
        assert (REPO / path).is_file(), path
    found = {
        str(p.relative_to(REPO))
        for p in (REPO / "src" / "barid").rglob("*.py")
        if MODEL_SIGNS.search(p.read_text(encoding="utf-8"))
    }
    assert found <= listed, f"code that fits or predicts, with no card: {sorted(found - listed)}"


@pytest.mark.parametrize("card", _cards(), ids=lambda p: p.stem)
def test_a_card_has_its_sections_and_every_figure_is_read_from_a_report(card: Path) -> None:
    assert cards.check(card.read_text(encoding="utf-8"), REPO) == []


@pytest.mark.parametrize("card", _cards(), ids=lambda p: p.stem)
def test_a_card_is_up_to_date_with_its_reports(card: Path) -> None:
    text = card.read_text(encoding="utf-8")
    assert cards.fill(text, REPO) == text, "run `uv run python -m barid.stats.cards`"


@pytest.mark.parametrize("card", _cards(), ids=lambda p: p.stem)
def test_a_card_names_the_version_and_only_real_paths(card: Path) -> None:
    text = card.read_text(encoding="utf-8")
    version = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    assert f"Version: Barid {version}" in text
    paths = re.findall(r"`((?:src|tests|reports|docs|queries)/[\w./-]+)`", text)
    assert paths
    missing = [p for p in paths if not (REPO / p).exists()]
    assert not missing, missing


@pytest.mark.parametrize("card", _cards(), ids=lambda p: p.stem)
def test_a_card_makes_no_claim_the_code_does_not_check(card: Path) -> None:
    text = card.read_text(encoding="utf-8")
    outside_code = re.sub(r"`[^`]*`", "", re.sub(r"```.*?```", "", text, flags=re.DOTALL))
    assert not re.search(r"\b(proven|proof|proves)\b", outside_code, re.IGNORECASE)
    assert "verified" not in outside_code.lower()
    assert "/Users/" not in text


def test_the_federated_card_keeps_one_block_for_privacy_figures() -> None:
    text = (CARDS / "federated-forecast.md").read_text(encoding="utf-8")
    start, end = "<!-- privacy-figures:start -->", "<!-- privacy-figures:end -->"
    assert text.count(start) == 1
    assert text.count(end) == 1
    assert text.index("## Privacy") < text.index(start) < text.index(end) < text.index("## Leakage checks")


def test_the_checker_catches_a_typed_figure_a_wrong_binding_and_a_missing_source() -> None:
    good = (CARDS / "search-vectors.md").read_text(encoding="utf-8")
    assert cards.check(good, REPO) == []
    typed = good.replace("## Slices", "A recall of 93 % was measured.\n\n## Slices")
    assert any("has no source" in p for p in cards.check(typed, REPO))
    wrong = good.replace("384<!--", "385<!--", 1)
    assert any("should be 384" in p for p in cards.check(wrong, REPO))
    unsourced = good.replace("(`src/barid/schema/vocabulary.py`)", "(the module)")
    assert any("not named on the line" in p for p in cards.check(unsourced, REPO))
    assert any(
        "missing section" in p for p in cards.check(good.replace("## Failure cases", "## Other"), REPO)
    )
