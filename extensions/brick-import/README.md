# brick-import

A Relate extension that loads a [Brick](https://brickschema.org) building model into a
Relate store, mapped onto Barid's graph type: `brick:feeds` becomes `CHW_SUPPLIES`,
`FEEDS` or `SERVES` depending on the equipment it joins, `brick:hasPart` becomes the
`HAS_FLOOR` / `HAS_ZONE` / `HAS_ROOM` place hierarchy, and points on fans, coils and
dampers are attached to their AHU with `part_class` set. Barid's fault rules bind through
exactly these hops, so they run unchanged on an imported model.

The package is `extension.json` (the manifest) and `brick_import.py` (the executable: a
standard-library MCP client; the Relate host owns the store and is the server).

## Install

```bash
relate extension check extensions/brick-import      # six stages, exit 0 when it would mount
relate extension install brick-import --from extensions/brick-import
```

## Run

From a Turtle model, inside the project's environment (the mapping uses rdflib through the
`barid` package):

```bash
uv run relate run brick-import data/raw/D003_bts/Site_A.ttl --building BTS-A -d stores/work/bts-a
```

From a JSON export, with any python3 3.9 or newer and no packages:

```bash
uv run barid twin brick-export data/raw/D003_bts/Site_A.ttl --building BTS-A --out site_a.json
relate run brick-import site_a.json -d stores/work/bts-a
```

Either prints one summary line and three starter queries, for example
`brick-import: BTS-A from Site_A.ttl (sha256 50f01e0af15c): 9451 nodes under 12 labels
(9451 new), 12309 relationships (12309 new)`.

| Flag | Default | Meaning |
|---|---|---|
| `FILE` (positional) | | A `.ttl` Brick model, or a `barid-brick-graph/1` JSON document |
| `--building` | the file stem | The building id; every node id is prefixed with it and every node gets `building` set to it. A JSON document is already prefixed, so a different value is refused |
| `-d`, `--database` | `:memory:` | The store to import into. A store Barid created already keys every label's `id` through its graph type; in any other store the extension indexes `id` on each label it writes |

## What it guarantees

* **One transaction.** The manifest declares `commit: whole-import`, so a model that fails
  part-way leaves the store as it was.
* **Idempotent.** Nodes are `MERGE`d on `id` and relationships on their endpoints, so a
  rerun reports `(0 new)` and changes nothing.
* **Nothing unvetted in the query text.** Labels and relationship types cannot be Cypher
  parameters, so each one is checked against the set Barid's mapper writes before any
  statement is built. Ids and properties are passed only as parameters.
* **No dangling hops.** Every relationship must join two nodes of the document, carrying
  the labels it names; a document that breaks this is refused before it is written.
* **Inside the host's caps.** Statements carry at most `maxRowsPerStatement` rows and
  calls stay under `maxStatements` and half of `maxRequestBytes`, all read from the
  handshake.

## Interchange format

`barid twin brick-export` writes the mapped model (`barid.twin.brick.to_interchange`):

```json
{
  "format": "barid-brick-graph/1",
  "building": "BTS-A",
  "source": {"file": "Site_A.ttl", "sha256": "50f01e0a..."},
  "nodes": [{"label": "AHU", "id": "BTS-A:...", "props": {"brick_class": "AHU"}}],
  "relationships": [{"type": "FEEDS", "src": "BTS-A:...", "src_label": "AHU",
                     "dst": "BTS-A:...", "dst_label": "VAV"}]
}
```

## Tests

`tests/twin/test_brick_import.py` covers validation, batching and the walk with a fake
host, and (marked `cli`) runs `extension check`, `install --from` and `run` through the
real Relate host into a Barid store, under a temporary `XDG_CONFIG_HOME` so your own
extensions are untouched. It checks that the import matches Barid's own writer node for
node and passes every store check.
