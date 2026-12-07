---
status: accepted
date: 2026-12-07
decision-makers: Barid maintainers
---
# ADR 0026: Hybrid search is one Cypher statement over Relate's own indexes

## Context and problem statement

A person types "fan coil 1108" or "pool hall humid", not an id. The agent and the browser need the
same answer to the same words, with no model and no key. Relate 1.4 has full-text and vector
indexes but makes no embedding. Ranking in Python after the query would put a second ranking path
beside the engine, and the browser would need a port of it.

## Considered options

1. Full-text search alone.
2. Fetch candidates from both indexes, then rank in Python.
3. One catalogue statement that reads three ranked lists and fuses them by reciprocal rank, with a
   hash embedding made outside the engine.
4. A hosted embedding model.

## Decision outcome

Chosen option: 3, because the engine does the ranking, the browser runs the same statement, and the
embedding needs no model.

* [`agent_search`](../../queries/catalog/agent_search.cypher) reads the full-text index over the
  `SearchEntry` words (BM25), the vector index over their embeddings (cosine; only scores above 0.5
  count) and the full-text index over the words of notes. Each list keeps its best 50 of the kinds
  asked for; a hit earns 1 / (60 + rank) from each list it is in; equal sums order by id.
* A text's vector is made in [`search.py`](../../src/barid/agent/search.py): each lowercased word and
  each character trigram is hashed (BLAKE2b) to one of 384 signed buckets, then scaled to unit
  length. It measures shared words and word pieces, not meaning.
* A `SearchEntry` `DESCRIBES` one room, unit, finding, rule or card, with the trade's words for its
  label ("fan coil" for an FCU). A store build writes them last; the live twin rewrites the ones that
  changed.
* The entry is `audience: harness`: the model reaches it only through the in-process `search` tool,
  which builds the vector and checks the input.

### Consequences

* Good, because one statement serves Python, the agent and the browser.
* Good, because it needs no key and gives the same vector on every machine.
* Bad, because a hash embedding finds shared words, not synonyms; the trade words fill part of
  that gap.

### Confirmation

* `tests/agent/test_search.py::test_recall_on_the_labelled_manager_queries`: on 30 labelled
  queries (14 campus, 16 hotel) the fused recall must be at least 0.95 and the MRR at 5 at least 0.9.
* `tests/agent/test_search.py::test_equal_scores_rank_by_id` and
  `tests/agent/test_search.py::test_kinds_filter_inside_the_search`
* `tests/agent/test_search.py::test_notes_are_found_by_their_words_as_soon_as_they_are_written`
* `tests/agent/test_search_parity.py::test_the_fixture_is_what_the_stores_return_today`, with
  [`search_parity.py`](../../scripts/search_parity.py), holds the browser's port to the same hits.

## More information

[AI design: the tools](../ai-design.md#the-tools).
