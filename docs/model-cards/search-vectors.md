# Search vectors (hashed text, not a learned model)

## Model details

- What it is: a hashing function, not a trained model. Text is lowercased and split into words and character trigrams; each feature is hashed to one of a fixed number of buckets with a sign, the counts are normalised, and two texts are compared by cosine similarity. It measures shared words and word pieces, not meaning: "chillers" finds "chiller", `1108` finds `Z1108`. It is the same kind of embedder as the `hash-384` of Relate's hybrid-recall recipe.
- Where it is used: Ask Barid's hybrid search fuses a BM25 word list and this vector list by reciprocal rank fusion (`src/barid/agent/search.py`).
- Code: `src/barid/agent/search.py`.
- Version: Barid 0.1.0 (`pyproject.toml`).
- Data source: the text of the store's own entries (fault codes, names, notes), simulated in the twins. No external corpus, no training data.
- Licence: code under the repository `LICENSE`.

## Intended use

Find a named thing from a misspelt or partial name inside one store, offline, with no model download and no key.

**Not for:** semantic search ("which unit is wasting the most") or any question that needs meaning; those go to the catalogue queries.

## Data

None is learned from. The vector has 384<!--=src/barid/agent/search.py#DIMENSIONS:d--> dimensions (`src/barid/agent/search.py`); the fusion constant is 60<!--=src/barid/agent/search.py#RRF_CONSTANT:d--> and each list is cut at 50<!--=src/barid/agent/search.py#DEPTH:d--> (`src/barid/agent/search.py`).

## Method

BM25 over lowercased words, and cosine over hashed word and trigram features, merged by reciprocal rank fusion as Relate defines it; equal fused scores order by id. Each entry also carries the building trade's words for its label, so "fan coil" finds a unit whose own text says only `FCU`.

## Metrics

None claimed. There is no labelled retrieval set, so no precision or recall figure exists, and none is stated here. The behaviour that is tested is in `tests/agent/`.

## Slices

Not applicable: no metric to cut.

## Failure cases

- Words that share no letters but mean the same ("cooler", "chiller") do not match.
- Short queries of common word pieces match many entries; fusion with BM25 is what ranks them.
- The vector is built from an entry's name, not its long summary, so a detail only in the summary is found by the word list alone.

## Privacy

No personal data is hashed: the entries are equipment, faults and rooms of the twins.

## Leakage checks

`tests/test_leakage.py`: an embedding is a pure function of its text; adding other documents to a corpus does not change it, so nothing was fitted on a corpus (a corpus-weighted embedder trips the guard). With nothing fitted, there is no train and test split to leak across.

## Reproduce

```
uv run pytest tests/test_leakage.py tests/agent -k "search or embed"
```
