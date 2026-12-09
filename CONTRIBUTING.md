# Contributing

Thank you for helping. Issues and pull requests are welcome.

## Set up

Follow [Setup and run](README.md#setup-and-run), or open the repository in the
[dev container](.devcontainer/devcontainer.json), which installs Relate, uv and Node.js.

## Before a pull request

```bash
make check                                                  # lint, import layers, types and the Python tests
uv run barid check-stores                                   # every graph check on every committed store
(cd web && npm run typecheck && npm run lint && npm test)   # the app: types, lint, unit tests
```

## How the code is organised

- **Every read is a catalogue query.** Add a query as one `.cypher` file in
  [`queries/catalog`](queries/catalog), with its header (id, parameters, what it returns). Code
  calls it by id; tests run it on every store and hold it to a db-hit ceiling.
- **Layers import down.** [`importlinter.toml`](importlinter.toml) states which package may
  import which; `make imports` checks it.
- **Stores are built, not edited.** Never open a committed `.rl` store read-write; change the
  inputs or the build in `src/barid/stores/`, then run `make reproduce` and `make web-data`.
- **Every figure has a source.** A number in the README or docs links to the report or
  dataset it comes from. A simulated saving is always called simulated.
- **Commits** use the [Conventional Commits](https://www.conventionalcommits.org/) style,
  such as `fix(web): ...` or `docs(readme): ...`.
