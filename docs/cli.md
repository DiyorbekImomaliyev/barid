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
`BARID_DEBUG=1` to see it. A mistake the parser catches itself, such as an unknown command or
option, prints the usage line and the error instead, with exit 2. A missing optional library names the extra to install, for example
`uv sync --extra ml`.

## Commands that cost money

`barid agent ask` reaches a model (`barid agent record` and `barid agent eval --live` do too). Each prints
the model, the expected and the maximum cost, and asks before the first call; `--yes` agrees in
advance, and with no terminal and no `--yes` the command exits 4 without sending anything. With no
credentials (`ANTHROPIC_API_KEY` unset and Claude Code not logged in) it explains in three lines how to
set one and that `barid demo` needs none. The expected figure is the median of the recorded sessions
on the same model; the maximum is `--budget` per session.

## Notices from the live twin

When `barid live run` posts a card that needs a person (the inbox's "Needs you": a note has not kept
it quiet), the facility team is told once. Every notice is a line of `notices/notices.jsonl` in the
live working folder. Nothing leaves the machine until you name a webhook:

| Option or variable | What it does |
| --- | --- |
| `--notify-webhook URL`, or `BARID_NOTIFY_WEBHOOK` | Also POST each notice to `URL` as JSON. Only `https://`, or `http://` to this machine (`localhost`, `127.0.0.1`, `[::1]`); anything else is refused in three lines with exit 4, before the run starts. Unset: off. `barid live demo` takes the option only, never the variable. |
| `BARID_NOTIFY_SECRET` | Sign each POST with this shared secret: `X-Barid-Signature-256: sha256=` and the hex HMAC-SHA256 of the body. An environment variable, so it never shows in a process list. |

A notice holds the card's `title`, `where`, `since` (when the fault began), `kwh` of electricity at
stake with `kwh_basis` (`estimate`, or `none` with `kwh_note` saying why), whether the data is
`simulated`, and `link`, a path into the app (`#/today?card=<card id>`). `text` says it in one line,
which a chat tool's incoming webhook shows as a message. Nothing below the card goes out: no
readings, no guest data, no ids of people.

A receiver checks the signature on the raw body, before parsing it:

```python
expected = "sha256=" + hmac.new(secret, raw_body, hashlib.sha256).hexdigest()
trusted = hmac.compare_digest(expected, request.headers["X-Barid-Signature-256"])
```

Sending never holds the live twin up: a thread of its own posts, waits 5 s for an answer, tries four
times (1, 2 and 4 s apart), retries a timeout, a lost connection, 408, 425, 429 and 5xx, and fails
a redirect or any other answer at once. Each delivery is a `Notice` node on its card
(`web_card_notices`), and `barid live status` counts them: sent, failed, pending. A run that ends
gives the notices in hand up to 10 s; one still pending is sent by the next run, so delivery is at
least once: every attempt carries `X-Barid-Notice: N-<card id>`, and a receiver drops a repeat by it.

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
| `barid whatif TARGET --json` | list of twin previews (`kind: "twin preview"`, `simulated: true`): by default the stored `TwinPreview` (`stored: true`, `source: "stored at build, as of <as_of>"`); with `--recompute`, or when the store holds none, the full preview with `seconds`, `cached`, `stored: false`, and `matches_stored: {stored_as_of, digest_matches, figures_match, differs}` when one is stored. With no target, the same keyed by site |
| `barid live status --json` | `{state, streams: [{health, streams}], stream_health: [...], notices: [{channel, state, notices}]}` |

For the commands that write reports (`fdd`, `mv`, `federated`, `twin`), the report files are the
machine-readable output.
