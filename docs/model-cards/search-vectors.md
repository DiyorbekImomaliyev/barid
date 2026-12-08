# Search vectors (hashed text, not a learned model)

## Model details

- What it is: a hashing function, not a trained model. Text is lowercased and split into words and character trigrams; each feature is hashed to one of a fixed number of buckets with a sign, the counts are normalised, and two texts are compared by cosine similarity. It measures shared words and word pieces, not meaning: "chillers" finds "chiller", `1108` finds `Z1108`. It is the same kind of embedder as the `hash-384` of Relate's hybrid-recall recipe.
- Where it is used: Ask Barid's hybrid search fuses a BM25 word list and this vector list by reciprocal rank fusion, in one catalogue statement that Relate runs (`queries/catalog/agent_search.cypher`). The hashing is in `src/barid/agent/search.py`.
- Code: `src/barid/agent/search.py`.
- Version: Barid 0.1.0 (`pyproject.toml`).
- Data source: the text of the store's own entries (fault codes, names, notes), simulated in the twins. No external corpus, no training data.
- Licence: code under the repository `LICENSE`.

## Intended use

Find a named thing from a misspelt or partial name inside one store, offline, with no model download and no key.

**Not for:** semantic search ("which unit is wasting the most") or any question that needs meaning; those go to the catalogue queries.

## Data

None is learned from. The vector has 384<!--=src/barid/schema/vocabulary.py#SEARCH_DIM:d--> dimensions (`src/barid/schema/vocabulary.py`). The fusion constant and the depth each list is cut at are literals of the search statement (`queries/catalog/agent_search.cypher`), so the statement is their one source.

## Method

BM25 over lowercased words, and cosine over hashed word and trigram features, merged by reciprocal rank fusion inside the search statement; equal fused scores order by id. A name or tag that is, or starts with, the words typed ranks first. Each entry also carries the building trade's words for its label, so "fan coil" finds a unit whose own text says only `FCU`.

The search finds nothing rather than the nearest spelling when the words are not in the site: a typed number no entry holds (a room number the campus does not have), or no word found anywhere and no vector score above the floor written in the search statement (`queries/catalog/agent_search.cypher`). The labelled set's negative cases hold both (`tests/agent/search_labelled.yaml`).

## Metrics

Recall of each list and of the fusion, and the fusion's mean reciprocal rank, are measured on a labelled set of manager questions (`tests/agent/search_labelled.yaml`) and held above a floor by `tests/agent/test_search.py`. The set is small and written against the twins: it is a regression floor, not a claim about search in general, and no figure from it is stated here.

## Slices

By site: the labelled set holds campus questions and hotel questions, and the test reads both stores.

## Failure cases

- Words that share no letters but mean the same ("cooler", "chiller") do not match.
- Short queries of common word pieces match many entries; fusion with BM25 is what ranks them.
- A misspelling that matches no word is found only when its vector is that close: "ballrom" finds the hotel's ballroom, "recepton" finds nothing on the campus.
- The vector is built from an entry's name, not its long summary, so a detail only in the summary is found by the word list alone.

## Privacy

No personal data is hashed: the entries are equipment, faults and rooms of the twins.

## Leakage checks

`tests/test_leakage.py`: an embedding is a pure function of its text; adding other documents to a corpus does not change it, so nothing was fitted on a corpus (a corpus-weighted embedder trips the guard). With nothing fitted, there is no train and test split to leak across.

## Reproduce

```
uv run pytest tests/test_leakage.py tests/agent -k "search or embed"
```
