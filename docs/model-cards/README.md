# Model cards

One card per model that fits or predicts, in the short form of Mitchell et al. (2019): what it is for and not for, its data, method, metrics with intervals and the baseline it has to beat, slices, failure cases, privacy, leakage checks, how to reproduce it, and its version. `tests/test_model_cards.py` fails when a model has no card, when a required section is missing, or when a figure in a card is not read from a report file.

| Model | Card | Code | Data |
|---|---|---|---|
| Savings baseline (TOWT) and its savings estimate | [savings-baseline.md](savings-baseline.md) | `src/barid/mv/towt.py`, `src/barid/mv/savings.py` | real (BDG2) and simulated |
| Calibrated savings interval (split conformal) | [calibrated-interval.md](calibrated-interval.md) | `src/barid/mv/calibrate.py` | real (BDG2) and simulated |
| Unexplained-energy detector | [unexplained-energy.md](unexplained-energy.md) | `src/barid/mv/anomaly.py` | simulated |
| Federated chilled-water forecaster | [federated-forecast.md](federated-forecast.md) | `src/barid/federated/` | real (BDG2) |
| Day-shape vectors ("Days like this") | [day-shape-vectors.md](day-shape-vectors.md) | `src/barid/twin/campus.py`, `src/barid/federated/stores.py` | simulated and real |
| Search vectors (a hashing function, not learned) | [search-vectors.md](search-vectors.md) | `src/barid/agent/search.py` | simulated |
| Fault-cost screening estimate | [fault-cost-estimate.md](fault-cost-estimate.md) | `src/barid/fdd/estimate.py` | simulated |

Not a model, so no card: the fault-detection rules in `src/barid/fdd/` use fixed thresholds from published parameters (NISTIR 7365) and fit nothing; their results are in `docs/evaluation.md`.

## Where the numbers come from

A figure in a card is the text followed by a binding comment that names a report file and a path in it. `uv run python -m barid.stats.cards` rewrites every bound figure from its file; `--check` only reports what is wrong. A figure with no binding, a binding that disagrees with its file, or a bound line that does not name its source file fails the test. Results by slice (building type, season, day type and data source, with intervals and counts) are in [`reports/ml/slices.md`](../../reports/ml/slices.md), and the leakage checks on the committed reports in [`reports/ml/leakage.md`](../../reports/ml/leakage.md). Both are regenerated with `uv run python -m barid.stats.report`.

The federated card keeps one block for privacy figures, between the `privacy-figures` markers, so differential-privacy and secure-aggregation results are added in one place.
