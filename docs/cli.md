# The `barid` command line

`barid -h` lists every command with a one-line summary; `barid <command> -h` shows its options and
one example. `barid --version` prints the package, schema, Relate engine and Relate CLI versions.

A stage's libraries load only when its command runs, so `barid -h` and `barid --version` answer at
once. `barid check-stores` needs no optional extra; `barid demo`, `barid live demo` and `barid audit verify` need the `ml`, `domain` and `agent` extras (`uv sync --extra ml --extra domain --extra agent`): the agent extra brings the MCP client a replay uses to send each recorded call to Relate, and no model or key is used. None of them needs the MQTT client.

## Exit codes

| Code | Meaning | Example |
| --- | --- | --- |
| 0 | ok | |
| 1 | a check failed: the command ran and found something wrong | `barid check-stores` finds a violation; `barid audit verify` finds a broken chain |
| 2 | usage: a wrong option, argument or combination | `barid no-such-command` |
| 3 | missing data, store or credentials | `barid audit verify no/such.rl`; `barid agent ask` with no key |
| 4 | refused: a paid call not agreed to, or an unsafe request | `barid agent ask` with no terminal and no `--yes` |

## Errors are three lines

```text
error: no store at no/such.rl
  why: the path does not exist
  next: build it with `barid stores build`
```

What failed, why, and what to do next, on standard error. No traceback reaches the terminal; set
`BARID_DEBUG=1` to see it. A missing optional library names the extra to install, for example
`uv sync --extra ml`.

## Commands that cost money

`barid agent ask` reaches a model (`barid agent record` and `barid agent eval --live` do too). Each prints
the model, the expected and the maximum cost, and asks before the first call; `--yes` agrees in
advance, and with no terminal and no `--yes` the command exits 4 without sending anything. With no
credentials (`ANTHROPIC_API_KEY` unset and Claude Code not logged in) it explains in three lines how to
set one and that `barid demo` needs none. The expected figure is the median of the recorded sessions
on the same model; the maximum is `--budget` per session.

## `--json`

Every command that prints a table also takes `--json`: the result goes to standard output as one JSON
document, indented, with the keys below. Keys are only ever added to.

| Command | Result |
| --- | --- |
| `barid version --json` | object: `barid`, `schema`, `relate_engine`, `relate_cli` (strings; `null` when absent) |
| `barid catalog --json` | list of `{kind, id, title}` |
| `barid check-stores --json` | list of `{store, check, violations}`; exit 1 when any `violations` is above 0 |
| `barid data list --json` | list of `{id, title, variant_on_disk, files, bytes, licence}` |
| `barid stores list --json` | list of `{id, bundle, bytes, licence, title}`; `bytes` is `null` when not built |
| `barid stores fingerprint --json` | as `barid stores fingerprint -h` |
| `barid agent findings SESSION --json` | `{session, as_of, findings: [{finding, digest, saving, proposes, claim}]}` |
| `barid agent ledger --json` | list of the accuracy rows per model |
| `barid audit verify --json` | list of `{store, ok, events, head, published_head, first_bad, problem}`; exit 1 when any `ok` is false |
| `barid inbox list --json` | list of cards (`queries/contract/inbox_card.schema.json`) |
| `barid live status --json` | `{state, streams: [{health, streams}], stream_health: [...]}` |

For the commands that write reports (`fdd`, `mv`, `federated`, `twin`), the report files are the
machine-readable output.
