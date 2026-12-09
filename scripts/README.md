# Scripts

Release, check and report scripts. Each file opens with a docstring or comment that says what it
does and how to run it. Python scripts run with `uv run python scripts/<name>.py`.

| Script | What it does | Run by |
|---|---|---|
| [`install-relate.sh`](install-relate.sh) | Installs the pinned Relate CLI, with its signature and checksum verified | `make relate`, every workflow |
| [`ensure-relate.sh`](ensure-relate.sh) | Installs Relate only when the one on `PATH` is missing or not the pinned release | the dev container |
| [`readme-runner.py`](readme-runner.py) | Runs every README shell block marked `readme-run`, so none of them can rot | `judge-path.yml` |
| [`judge-path.sh`](judge-path.sh) | The five-minute judge path from a fresh clone, timed, stopping at the first error | `judge-path.yml` |
| [`judge_queries.py`](judge_queries.py) | Runs three catalogue queries through the stock `relate` CLI on a committed store | `judge-path.sh` |
| [`ci-gate.sh`](ci-gate.sh) | Runs every store check in `queries/checks` on every committed store | `ci.yml` |
| [`export-diff.sh`](export-diff.sh) | Checks that the committed browser bundles equal a fresh export of the stores | `ci.yml` |
| [`size-budget.mjs`](size-budget.mjs) | Fails the app build if its first download grows past the budget | `web.yml` |
| [`demo.sh`](demo.sh) | The offline story in one command: the agent replay and the live twin | `make demo` |
| [`live.sh`](live.sh) | The live twin over MQTT, end to end, with a local broker | `make live`, `live.yml` |
| [`live-serve.sh`](live-serve.sh) | The live twin from a replay, served for the app's Live screen | `make live-serve` |
| [`push-portfolio.sh`](push-portfolio.sh) | Pushes the portfolio store to Neo4j Aura and reads it back; serves it locally if Aura is not reached | `make aura` |
| [`query_plans.py`](query_plans.py) | Profiles every catalogue query on both sites and writes [`reports/relate/query-plans.md`](../reports/relate/query-plans.md) | by hand, after a catalogue change |
| [`scaling.py`](scaling.py) | Runs five queries on 1, 10 and 100 hotel towers and writes [`reports/relate/scaling.md`](../reports/relate/scaling.md) | by hand |
| [`data_model_tables.py`](data_model_tables.py) | Writes the generated tables of [`docs/data-model.md`](../docs/data-model.md) from the schema | by hand, after a schema change |
| [`command_parity.py`](command_parity.py) | Writes the fixture that checks Python and the browser apply a command the same way | by hand |
| [`search_parity.py`](search_parity.py) | Writes the fixture that checks Python and the browser search the same way | by hand |
| [`compare_unexplained_energy.py`](compare_unexplained_energy.py) | Scores a simple comparator beside the unexplained-energy detector | by hand |
