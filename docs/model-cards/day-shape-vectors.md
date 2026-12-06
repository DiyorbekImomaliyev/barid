# Day-shape vectors ("Days like this")

## Model details

- What it is: not a learned model. A descriptor: each DayProfile carries a vector of the day's hourly share of its chilled-water energy (one value per local hour, summing to one), and a vector index returns the days of the same building whose shape is nearest by cosine similarity. It answers "which other days looked like this one", for example whether a Friday ran like a teaching day.
- Code: `src/barid/twin/campus.py` (`day_profile_rows`), `src/barid/schema/schema.cypher` (index `day_profile_shape`), catalogue query `agent_similar_days` in `queries/catalog/`; for the federation clients, typical days per month and day type in `src/barid/federated/stores.py`.
- Version: Barid 0.1.0 (`pyproject.toml`).
- Data source: simulated for the campus and hotel twins (`simulated: true` on every profile); real for the BDG2 client stores (typical days).
- Licence: code under the repository `LICENSE`.

## Intended use

Retrieval for a person or the agent: show comparable days beside a day under review, with their day type and energy. A day with no use gets a flat shape and is marked idle.

**Not for:** forecasting, anomaly scoring or any claim of accuracy: no metric is claimed because nothing is predicted. Shape ignores magnitude, so energy is always shown beside it.

## Data

Dimension: 24<!--=src/barid/schema/vocabulary.py#DAY_PROFILE_DIM:d--> hourly values per day (`src/barid/schema/vocabulary.py`). One profile per chilled-water meter and local day, built from that day's own readings only.

## Method

Share of the day's energy per local hour (negative readings are floored at zero before the division). The index carries building, season and day of week as filter fields, and the query filters by building, so a match comes from the same building. Similarity is cosine, rescaled to a unit range by the engine.

## Metrics

None. A descriptor has no error to measure, and no evaluation of how useful the matches are to a reader is committed.

## Slices

Not applicable: there is no metric to cut. The profile carries its day type, season and building so a match can be read by slice.

## Failure cases

- An idle day (no use) has a flat shape; every idle day is a perfect match for every other.
- Shape ignores size: a quiet and a busy day with the same shape match. Energy is shown beside each hit for that reason.
- Matches never cross buildings: the query filters by building, so a day with no similar day in its own building returns only poor matches.
- A building with few days (a short history, the typical-day profiles of the federation stores) returns few and less varied neighbours.

## Privacy

No personal data. Profiles are aggregates of one meter's day; the federation stores hold monthly typical days only.

## Leakage checks

`tests/test_leakage.py`: a day's shape depends on that day's readings only (altering other days leaves it unchanged; a shape scaled by another day's value trips the guard) and sums to one. The profiles are never inputs to a model fit; the federated client signature reads no DayProfile (see the federated forecaster card).

## Reproduce

```
uv run barid stores build qa-doh-campus
uv run pytest tests/test_leakage.py tests/twin
```
