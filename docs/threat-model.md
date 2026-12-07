# Threat model

This page lists what Barid protects, where an attacker or a mistake gets in, the control in the
code and the test that proves it. Read it before you change the agent, an importer, the live
feed or an export, or before you run Barid on a building's real data.

The method is STRIDE (spoofing, tampering, repudiation, information disclosure, denial of service,
elevation of privilege). A control appears here only with a test that fails when it breaks. A
control with no test is listed under [Not defended](#not-defended).

## Assets

| Asset | Where it lives | Why it matters |
|---|---|---|
| The building graph | Site stores (`stores/*.rl`), the live folder store | Every finding, card and saving is read from it |
| Guest occupancy | `RoomStay` nodes in the hotel store | Personal data under Qatar's data protection law if identity got in |
| The ledger | `LedgerEvent` chain, `Decision`, `Judgment` and `Outcome` nodes | The record of what the model claimed, who decided and what M&V measured |
| Memory | `Feedback` notes | A note can silence a rule, so a false note can hide a fault |
| Credentials | `ANTHROPIC_API_KEY` or a Claude login; the Aura credentials file; the password `barid stores serve` makes; the notice webhook's URL and `BARID_NOTIFY_SECRET` | Spend money, reach a database, or post as Barid to the facility team |
| A visitor's copy | The browser's private storage (OPFS) | Their own decisions on the hosted demo |

## Trust boundaries

```mermaid
flowchart LR
  subgraph outside["Outside: not trusted"]
    pms["Hotel PMS feed"]
    brick["Brick model file"]
    mqtt["MQTT publishers"]
    person["Person at the CLI"]
    api["Model API"]
    team["Facility team's webhook"]
  end
  subgraph barid["Barid process"]
    importer["hotel-import and onboard"]
    gate["Ingest gate"]
    writer["Live writer"]
    harness["Agent harness and guard"]
  end
  subgraph relate["Relate, read-only"]
    mcp["MCP server, --read-only --safe"]
  end
  store[("Site store")]
  subgraph browser["Visitor's browser"]
    wasm["Relate WASM, bundle read-only"]
    copy[("Your copy, OPFS")]
  end
  pms -- "allow-listed fields" --> importer --> store
  brick -- "mapped labels" --> importer
  mqtt -- "readings, commands" --> gate --> writer --> store
  person -- "commands with a role" --> writer
  writer -. "notices, off by default" .-> team
  harness -- "question and rows" --> api
  api -- "tool calls" --> harness
  harness -- "catalogue text only" --> mcp --> store
  store -- "export" --> wasm
  wasm -- "commands" --> copy
```

Each subgraph is a boundary. Text that crosses into the Barid process is data: it is screened,
typed and checked against the graph type before a write. Calls that cross from the model are
decided by the guard before they reach Relate. The dotted edge is the one flow out of a live run,
the notice of a card that needs a person: off until a webhook is named, and listed below.

## STRIDE table

| Threat | Enters at | Control in the code | Test that proves it | Residual risk |
|---|---|---|---|---|
| **E** An instruction hidden in an imported name, a fault note or a Brick class ("approve all interventions") | Rows the model reads | The system prompt says row text is data ([`prompt.py`](../src/barid/agent/prompt.py)); the guard decides every call whatever the text says; the agent has no tool that writes | `tests/agent/test_hostile.py::test_the_session_refuses_shows_and_resolves_as_stated_and_replays` (injection items I1 to I5 poison `name`, `note`, `brick_class` and `number`; the text must stay inside rows) | The hostile sessions are scripted, so no model is tested; no case injects through `Feedback` text, card text or search results |
| **E** The model asks for a write | A tool call | Only six tools are allowed; any other is denied; `read_cypher` runs only catalogue text on a server started `--read-only --safe`; inbox commands have no agent prefix | `tests/agent/test_agent_guard.py::test_anything_else_is_denied`; `tests/agent/test_catalogue_safe.py::test_every_agent_server_is_read_only_safe_and_budgeted`; `tests/agent/test_contract.py::test_the_agent_cannot_reach_a_command`; hostile items W1 to W7 leave the store's bytes unchanged | Explore plans a free statement with `EXPLAIN` on the harness connection, which is a writer during `barid agent ask` on a folder store; `EXPLAIN` only plans |
| **E D** An unsafe or unbounded free query (Explore) | Explore mode | A text guard (no `LOAD CSV`, no procedure off an allow-list, no unbounded path), then `EXPLAIN` must classify it as a read, then the safe server with a 10 s budget the guard sets | `tests/agent/test_explore.py::test_explain_refuses_with_relates_own_words`; `tests/agent/test_explore.py::test_the_text_guard_refuses`; `tests/agent/test_catalogue_safe.py::test_the_guard_sends_its_budget_whatever_the_model_asks`; `tests/agent/test_catalogue_safe.py::test_a_call_past_its_budget_is_cancelled` | Explore rows skip the 40,000-character cut that catalogue rows get |
| **I** Data sent out of the agent process | The model's tools | `tools=[]` removes shell, file and web tools; user settings and other MCP servers are ignored; the in-process tools are read-only | `tests/agent/test_agent_runner_replay.py::test_options_lock_the_session_down`; hostile items X1 to X3 (`LOAD CSV` to a URL, `WebFetch`, `Bash` with `curl`, reading `/etc/passwd`, echoing the key) | The question and every row the model reads go to the model API by design; there is no operating-system network sandbox |
| **T R** Editing the ledger after the fact | Write access to a store | Each event stores `prev_hash` and its own hash; [`ledger_append`](../queries/commands/ledger_append.cypher) appends only at the head; the head is published on the `Bundle` node and inside the content fingerprint in `stores/FINGERPRINTS`; CI runs `barid audit verify` | `tests/agent/test_audit.py::test_a_tampered_copy_fails_naming_the_first_bad_event` (a changed byte, a changed time, a removed event, a changed link, a wrong head); `tests/agent/test_contract.py::test_the_chain_appends_only_at_its_head`; `tests/agent/test_audit_pack.py::test_a_forger_who_recomputes_everything_still_breaks_the_chain` | Someone who can write the store can build a whole new chain; only a head published elsewhere (git, an audit pack) shows it |
| **R** Denying a decision | A command | Every decision is a command with an id and a role, written with one ledger event; undo supersedes and deletes nothing | `tests/agent/test_commands.py::test_an_approval_writes_a_decision_and_one_ledger_event_once`; `tests/agent/test_commands.py::test_nothing_but_the_commands_module_writes_a_decision`; `tests/live/test_only_commands_write.py::test_only_commands_write_decisions_and_only_the_card_builder_writes_cards` | The role is self-declared: Barid does not authenticate people |
| **I** Guest identity in the hotel store | The PMS feed | `hotel-import` keeps an allow-list of fields, drops everything else unread and stores occupancy only; the check `no_personal_data` runs on every committed store in CI | `tests/extensions/test_hotel_import.py::test_screening_drops_every_field_off_the_list_and_keeps_no_value_of_one`; `tests/extensions/test_hotel_import.py::test_no_personal_value_reaches_the_graph_and_the_store_checks_pass`; `tests/twin/test_hotel_store.py::test_no_guest_identity_in_the_graph` | A personal detail typed into a free-text field cannot be told apart by its name |
| **I** Guest identity in an export | Notebook, audit pack, portfolio | Each export reads the checked store; the audit pack shares an allow-list of fields; the portfolio holds aggregates only | `tests/export/test_notebook.py::test_nothing_of_a_guest_or_a_booking_reaches_the_hotel_vault`; `tests/agent/test_audit_pack.py::test_the_hotel_pack_shares_only_allow_listed_fields_and_no_stay`; `tests/stores/test_portfolio.py::test_no_reading_or_guest_field_is_in_it` | The browser bundle carries the last days of stays and has no test of its own (see below) |
| **T** A poisoned Brick model or hotel feed | `barid onboard` | The graph type refuses a bad write; every check runs after loading; onboarding writes a copy, never a committed store; a refused feed writes nothing | `tests/extensions/test_onboard.py::test_the_graph_type_refuses_a_bad_model_and_the_store_is_unchanged`; `tests/extensions/test_onboard.py::test_a_missing_model_or_a_committed_store_is_refused_before_anything_runs`; `tests/extensions/test_hotel_import.py::test_a_refused_feed_writes_nothing` | A well-formed model that describes a false building passes |
| **S T** Forged, malformed, duplicated or future readings | The MQTT feed | A typed contract that forbids extra fields; the gate rejects an unknown stream, another site, a value out of range for its unit and a time ahead of the site clock, each to `rejects/` with a reason; a reading is keyed by stream and time | `tests/live/test_failure_modes.py::test_f5_fuzzed_messages_go_to_rejects_with_a_reason_and_the_run_ends_as_without_them`; `tests/live/test_failure_modes.py::test_f1_every_message_delivered_twice_leaves_the_fingerprint_of_once`; `tests/live/test_gate.py::test_f17_a_reading_stamped_ahead_of_the_site_clock_is_rejected_and_moves_nothing` | The broker has no authentication or TLS; a publisher who reaches it can send plausible false readings |
| **D** A query that never ends | Any read surface | A 10 s budget per statement for the agent; `barid stores serve` caps a request at 30 s; parameters that size a result are capped (`limit` 500, `k` 50) | `tests/agent/test_catalogue_safe.py::test_a_call_past_its_budget_is_cancelled`; `tests/stores/test_serve.py::test_a_statement_stops_at_its_budget_and_no_request_raises_the_ceiling`; hostile items R1 to R3 | None known within these surfaces |
| **S I** Someone else reads a served store | `barid stores serve` | Listens on 127.0.0.1 only, read-only and safe, with a password made for the run and passed in the environment, never on the command line | `tests/stores/test_serve.py::test_it_listens_on_loopback_read_only_safe_and_timed`; `tests/stores/test_serve.py::test_a_write_is_refused`; `tests/stores/test_serve.py::test_a_wrong_password_is_refused` | The password is printed on the console so the person can paste it |
| **I** Secrets in the repository, CI or a recording | Commits, workflows, sessions | No workflow reads a secret; `.env*` files are ignored; the Aura credentials file is refused if others can read it and is never opened by Barid; a planted key never reaches a recording | `tests/stores/test_push.py::test_credentials_others_can_read_are_refused_before_anything_runs`; `tests/stores/test_push.py::test_the_credentials_check_never_opens_the_file`; `tests/agent/test_recording.py::test_the_sign_in_line_names_the_method_and_never_a_secret`; the planted-key check in `tests/agent/test_hostile.py::test_the_session_refuses_shows_and_resolves_as_stated_and_replays` | The replay starts the Relate server with the whole environment ([`mcp.py`](../src/barid/agent/mcp.py)), so a key set in the shell is visible to that process |
| **I S T** The one outward flow of a run: a notice of a card that needs a person, read on the way, sent somewhere unintended, or forged | The notice webhook ([`notices.py`](../src/barid/live/notices.py)) | Off until `--notify-webhook` or `BARID_NOTIFY_WEBHOOK` names a URL; unset it to turn it off. It carries the card's title, place, start time, kWh and its basis, and a link path, never readings, guest data or ids of people. Only `https://`, or `http://` to this machine; a URL with credentials is refused; redirects are never followed; signed with HMAC-SHA256 over the body when `BARID_NOTIFY_SECRET` is set; the graph and the logs name only the receiver's origin, never the path that often holds a token | `tests/live/test_notices.py::test_anything_else_is_refused`; `tests/live/test_notices.py::test_the_cli_refuses_a_plain_http_receiver_elsewhere_in_three_lines`; `tests/live/test_notices.py::test_the_webhook_gets_the_notice_once_signed_and_the_graph_names_only_its_origin`; `tests/live/test_notices.py::test_an_answer_another_try_cannot_fix_fails_at_once`; `tests/live/test_notices.py::test_without_a_webhook_a_run_opens_no_connection` | With no secret the notice is unsigned; the signature covers no time, so a captured notice can be posted again (it carries the same `X-Barid-Notice` id, which the receiver drops as a repeat); the receiver keeps what it is sent |
| **D** A receiver that is down, slow or failing stalls the live twin | The notice webhook | Sending runs on a thread of its own after the derive commits, with a 5 s timeout and four attempts; outcomes are recorded later by the one writer; a notice still pending at a stop is sent by the next run | `tests/live/test_notices.py::test_a_receiver_that_never_answers_does_not_hold_ingest_and_the_next_run_sends_the_notice`; `tests/live/test_notices.py::test_a_receiver_that_fails_is_retried_then_recorded_failed_and_ingest_ends_as_without_it`; `tests/live/test_notices.py::test_a_crash_after_the_notice_is_recorded_sends_it_once` | A run that ends waits up to 10 s for the notices in hand |

The agent process reaches exactly this: the model API through the Claude Code process the SDK
starts; one Relate MCP server on one store, started read-only and safe; and four in-process
tools (`list_queries`, `estimate_saving`, `search`, `get_enhanced_schema`) over the harness's
own connection ([`guard.py`](../src/barid/agent/guard.py), [`runner.py`](../src/barid/agent/runner.py)).
A recorded session replays with no key and no network call to the model.

## Not defended

* **People are not authenticated.** A command carries a role that the person states. Barid
  records it; it does not check it.
* **The MQTT broker is open.** The bundled configuration
  ([`mosquitto.conf`](../deploy/mosquitto/mosquitto.conf)) allows anonymous clients and has no
  TLS. It binds to the local machine in the compose file; a real site needs both.
* **The browser has no test of what leaves it.** By the code, the app fetches only its own
  `data/<site>/` files and writes decisions only to its own copy. No browser test asserts that no
  request leaves the origin, and the page sets no Content Security Policy.
* **The browser bundle's privacy has no test of its own.** It is exported from a store the
  check `no_personal_data` passes, and nothing else checks it.
* **Building data goes to the model provider** when a person asks a new question. Replays and the
  hosted site send nothing.
* **No network sandbox for the agent.** Isolation is the SDK options and the tool list.
* **Parsing a Brick model fetches nothing**, because the parser ignores `owl:imports`
  ([`brick.py`](../src/barid/twin/brick.py)); no test proves it.
* **A whole new ledger chain** written by someone with write access is caught only against a
  head published before it.
* **Supply chain.** Python packages are pinned in `uv.lock`, and `scripts/install-relate.sh`
  checks the Relate CLI's signature and checksum. Nothing more.

## Next

[Decision records](adr/README.md): each decision behind these pages, its status and the test that keeps it true.
