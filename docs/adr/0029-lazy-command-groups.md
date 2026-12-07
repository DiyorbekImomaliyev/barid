---
status: accepted
date: 2026-12-07
decision-makers: Barid maintainers
---
# ADR 0029: Command groups load only when they are used

## Context and problem statement

`barid` has fourteen command groups and commands, from data download to onboarding a building. Several pull in heavy libraries
(LightGBM, scikit-learn, SciPy, pvlib, the agent SDK). Importing every stage to draw `barid -h`
made the first command a visitor types slow, and an optional extra that was not installed broke
the whole listing.

## Considered options

1. Import every stage at start-up.
2. A table of stages, each a module, an attribute and a one-line summary; the group or command is
   imported only when it runs.
3. Separate console scripts per stage.

## Decision outcome

Chosen option: 2, because `barid -h` and `barid --version` stay fast, and a missing extra only
affects the stage that needs it.

* `_STAGES` in [`cli.py`](../../src/barid/cli.py) maps each stage to its module, the attribute (a
  Typer app or a single command function) and its summary. The listing is drawn from the table.
* A new command is one line in the table.
* A missing optional library names the extra to install.

### Consequences

* Good, because start-up imports no stage and none of the analytics libraries.
* Bad, because the summary lives in the table, apart from the group's own help, so a test holds the
  two together.

### Confirmation

* `tests/test_cli.py::test_start_up_loads_no_stage`
* `tests/test_cli.py::test_start_up_does_not_import_the_analytics_libraries`
* `tests/test_cli.py::test_one_stage_loads_only_itself`
* `tests/test_cli.py::test_the_command_tree_is_what_the_stage_table_says`
* `tests/test_cli.py::test_a_missing_optional_library_names_the_extra`

## More information

[Architecture: containers](../architecture.md#containers).
