---
status: accepted, partly built
date: 2026-12-07
decision-makers: Barid maintainers
---
# ADR 0030: A paid model call shows its cost and needs a yes

## Context and problem statement

`barid agent ask` and `barid agent record` call a model and spend the user's money. A script or a
CI job that runs them by mistake must not spend anything, and a person must see the cost before
agreeing. Everything else in Barid, including the demo, replays recordings and needs no key.

## Considered options

1. Spend caps only.
2. Show the model, the expected and the largest cost, and ask; `--yes` agrees in advance; with no
   terminal and no `--yes`, refuse.
3. Refuse every paid call unless an environment variable allows it.

## Decision outcome

Chosen option: 2, because the person sees the price at the moment of choice, and an unattended run
is refused by default.

* [`consent.py`](../../src/barid/consent.py) holds `PaidCall`, `require_credentials` and
  `require_consent`. With no credentials the command explains in three lines how to set one and that
  `barid demo` needs none. With no terminal and no `--yes` it exits 4 and sends nothing.
* `barid agent ask` goes through it, with the session cap as the largest cost.
* `barid agent record` prints the planned cost and asks its own spend question (`--yes` answers it),
  with a cap per session and for the run.

**Partly built:** only `agent ask` uses the shared module; `agent record` keeps its own question.

### Consequences

* Good, because no CI job, script or visitor spends money without a yes.
* Bad, because a person must pass `--yes` for every unattended recording.

### Confirmation

* `tests/test_cli.py::test_ask_without_a_terminal_and_without_yes_is_refused_and_shows_the_cost`
* `tests/test_cli.py::test_ask_with_yes_goes_ahead`
* `tests/test_cli.py::test_ask_asks_on_a_terminal`
* `tests/test_cli.py::test_the_cost_block_has_the_model_the_expected_and_the_maximum`
* `tests/test_cli.py::test_ask_with_no_credentials_explains_in_three_lines`

## More information

[AI design: cost and speed](../ai-design.md#cost-and-speed).
