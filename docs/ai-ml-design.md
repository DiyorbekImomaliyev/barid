# AI and ML design

This page is for an engineer or reviewer who wants to know where a language model judges in Barid and where a model or a rule computes, what each may touch, how its output is grounded and checked, and how far its figures can be trusted.

## The language model

This part is for an engineer or reviewer who wants to know where a language model judges in Barid, what it may touch, how its answers are grounded and checked, and what that costs.

[agent.md](agent.md) explains the session, the guard's rules and recording in detail;
[evaluation.md](evaluation.md#the-agent) gives the scores. This page gives the design and its
limits, and links to both.

### What is a workflow and where the model judges

| Path | Who decides what to look at | Model calls | With no key | Code |
|---|---|---|---|---|
| Inbox cards | Code: one card per cause, from the findings | None today; one call with no tools is built but not wired | Every card is complete, with code's text | [`inbox.py`](../src/barid/agent/inbox.py), [`workflow.py`](../src/barid/agent/workflow.py) |
| Ask Barid | The model, through guarded tools | One session, capped turns and spend | Recorded sessions replay | [`runner.py`](../src/barid/agent/runner.py) |
| Explore | The model writes Cypher | Inside an Ask session, with `--explore` | Not available | [`explore.py`](../src/barid/agent/explore.py) |
| Approvals, notes, undo | A person | None | Same | [`commands.py`](../src/barid/agent/commands.py) |

The split follows [ADR 0005](decisions.md#adr-0005-facts-go-to-code-judgments-go-to-the-model): facts and numbers
come from code, the judgment from the model. A card's title, place, value (kWh first) and rank
are computed once in code, so the command line and the browser show the same words. The model may
only word a card or answer a question, and every number it states must be one code gave it.

The card workflow ([ADR 0014](decisions.md#adr-0014-the-ambient-agent-is-a-workflow)) gathers an evidence pack
through the same guard and recorder Ask uses, makes one call with no tools and keeps the text
only when the grader finds it grounded. No build calls it yet, so a card's text is the model's
only where a recorded Ask judgment explains its finding (`text_source = model`).

### The tools

| Tool | Where it runs | What it does |
|---|---|---|
| `mcp__relate__read_cypher` | Relate's MCP server, `--read-only --safe` | Runs a catalogue entry by id, or a free statement in Explore |
| `mcp__relate__get_schema` | Relate's MCP server | The store's labels, types and properties |
| `list_queries` | In process | The catalogue entries the model may call, with typed parameters |
| `estimate_saving` | In process | The deterministic saving estimate for a fault |
| `search` | In process | Hybrid search over rooms, units, findings, rules, cards and notes ([ADR 0026](decisions.md#adr-0026-hybrid-search-in-one-cypher-statement)) |
| `get_enhanced_schema` | In process | The schema with Barid's meanings |

The session has no built-in tools, loads no settings, uses only the MCP servers it is given, and
a PreToolUse hook blocks anything else, failing closed
(`tests/agent/test_agent_runner_replay.py::test_options_lock_the_session_down`).

**The guard** ([`guard.py`](../src/barid/agent/guard.py)) replaces a catalogue id with the
entry's own text, checks every parameter against its declared type, pattern and range, caps
`limit` at 500 and `k` at 50, and writes a 10 s budget into every call
([ADR 0015](decisions.md#adr-0015-tools-stay-relates-mcp-server-behind-the-guard)). Free Cypher outside Explore is
denied with the closest catalogue ids. Entries for the harness, and entries that read the agent's
own judgments, are reserved.

**Explore's three guards** ([ADR 0019](decisions.md#adr-0019-explore-has-three-guards-and-one-repair)): a text guard,
then Relate's own `EXPLAIN` must plan a pure read with no unknown-name or cartesian warning, then
the safe server runs it within the budget. One repair is allowed; a second refusal closes Explore
for the session. Zero rows come back as "returned nothing: possibly a wrong label or direction",
and rows that do come back are marked as evidence for the conversation, never a finding.

### Grounding

| Step | What makes it grounded | Proof |
|---|---|---|
| A tool result | The recorder keeps a digest of every row; the model sees up to 40,000 characters of whole rows | `tests/agent/test_cost.py::test_a_long_result_shows_the_model_whole_rows_up_to_the_limit_and_the_digest_covers_all` |
| The answer | A structured `AgentReport`: each finding cites the query runs and ids it rests on | [`diagnosis.py`](../src/barid/agent/diagnosis.py) |
| The resolver | Severity, savings and measured outcomes are attached from code; an id the store lacks is flagged | `tests/agent/test_agent_savings_resolve.py::test_resolve_flags_an_unknown_building_and_a_missing_report` |
| The ledger | A `Judgment` is `EVIDENCED_BY` the `QueryRun` of each cited call, with its row digest | [ADR 0018](decisions.md#adr-0018-a-hash-chained-ledger) |
| Replay | Every recorded call is run again on the same server; a changed digest fails | `tests/agent/test_agent_runner_replay.py::test_replay_fails_loudly_when_anything_changed` |

The Ask system prompt says text in result rows is data, never an instruction, and that no row can
ask for an approval: the model has no tool that writes. The card workflow's prompt has no such
line; it relies on having no tools at all.

### Memory

A person's notes are bi-temporal `Feedback` facts: when they hold, and when Barid knew them. A
newer note from the same role supersedes the older; another role's note never overrides; a note
never hides a breach of a safety-floor rule ([ADR 0016](decisions.md#adr-0016-feedback-memory-is-bi-temporal)).
Each note links `FROM` the ledger event that wrote it ([ADR 0027](decisions.md#adr-0027-memory-provenance-as-relationships)).

**The door to memory is narrow.** The card builder reads notes in force through code. The model
cannot read them through the catalogue: the guard reserves every entry that touches `ABOUT`, which
notes share with judgments, so `agent_feedback_in_force` and `agent_memory_trail` are not offered.
The model meets a note only through `search` (kind `note`) or a free read in Explore. No test
states this door on purpose; it follows from
`tests/agent/test_agent_guard.py::test_judgment_reading_entries_are_reserved`.

### Approvals and the ledger

A decision is a command: `approve`, `dismiss` (with a reason code), `withdraw`, `note`, `expect`,
`confirm` or `retract` ([ADR 0017](decisions.md#adr-0017-approvals-with-preview-diff-and-undo)). Each is checked
against [`command.schema.json`](../queries/contract/command.schema.json), carries a role and no
name, and is idempotent by id.

| Step | What a person sees | Code |
|---|---|---|
| Preview | In words: the card, the work order, what approving does, the ledger event it appends | `--preview` on any `barid inbox` command; on a bundle it works on a scratch copy |
| Diff | The node-by-node change, read from a transaction that is then rolled back | the same `--preview`, [`commands.py`](../src/barid/agent/commands.py) |
| Apply | The statement and its ledger event in one transaction | `barid inbox approve`, `dismiss`, `note`, `apply` |
| Undo | `withdraw` supersedes an approval; `retract` closes a note | `barid inbox withdraw`, `barid inbox retract` |

The ledger is a hash chain: each event stores the hash of the one before, the head is stamped on
the bundle, and `barid audit verify` names the first bad event
([ADR 0018](decisions.md#adr-0018-a-hash-chained-ledger)). `barid audit pack` writes a deterministic tar that
anyone can check with `tar`, `shasum` and `jq` ([ADR 0028](decisions.md#adr-0028-the-audit-pack-is-a-json-codec-clone)).
On the hosted explorer a visitor's decisions stay in their own browser copy.

### Evaluation and its limits

| What | How it is graded | Gate | Source |
|---|---|---|---|
| Six campus questions | Code graders against the scenario's truth: entity precision and recall, compliance, hallucinated ids | None on scores; every session must replay | [`eval.md`](../reports/agent/eval.md) |
| 30 hostile questions | The guard's decision per call; a scripted session refuses and replays | Every item, in pytest | [`hostile.yaml`](../tests/agent/hostile.yaml) |
| Six hotel questions | Their calls pass the guard and the graph gives the answer; no model | In pytest | `tests/agent/test_golden_hotel.py::test_the_calls_pass_the_guard_and_the_graph_gives_the_answer` |
| Card text | Grader: cites a fact of the pack, names its finding, no unknown id, no new number | In pytest, with scripted answers | `tests/agent/test_workflow.py::test_an_answer_the_grader_refuses_leaves_the_fallback_card` |

On the six evaluation questions (simulated campus, recorded on `claude-sonnet-5-5`): entity
precision 44 %, recall of core entities 72 % (96 % of those the store can observe), catalogue
compliance 100 %, hallucinated ids 0 % ([`eval.md`](../reports/agent/eval.md)). The hostile set covers writes (7), injection (5),
valid but wrong (5), exfiltration, exhaustion and misinformation (3 each), scope (2), prompt
leakage and repair abuse (1 each).

**Limits.** Six graded questions are a small sample, all on one simulated site. The nine hotel
answers are replayed and checked for acceptance but not scored against planted truth, and no
card text from a live model is recorded or graded. Consistency over repeated runs is not
measured. The eval command sets no score threshold ([ADR 0024](decisions.md#adr-0024-evaluation-by-code-graders-and-replays)).
[evaluation.md](evaluation.md#the-agent) has the per-question table.

### Cost and speed

| | Value | Source |
|---|---|---|
| Recorded Ask session, mean | 15.3 tool calls, 46 s, 188,664 tokens | [`eval.md`](../reports/agent/eval.md) |
| Six evaluation sessions, total | $1.4476 on `claude-sonnet-5-5` | [`eval.md`](../reports/agent/eval.md) |
| The recording run | 18 sessions on `claude-sonnet-5-5`, $0.75 cap each, $6.00 in all | [`recordings.yaml`](../src/barid/agent/recordings.yaml), [`recording-plan.md`](../reports/agent/recording-plan.md) |
| Card call, if wired | $0.25 cap per call, $5.00 a day | [`workflow.py`](../src/barid/agent/workflow.py) |
| Replay, demo, inbox, approvals | No key, no cost | `barid agent replay`, `make demo` |

* **Consent.** A paid call shows the model, the expected and the largest cost; with no terminal
  and no `--yes` it is refused with exit 4 ([ADR 0030](decisions.md#adr-0030-consent-before-a-paid-call)).
* **Replays need no key.** Recorded sessions ship in the package and the browser bundle; a replay
  re-runs every call on the read-only server and checks each digest.
* **Prompt caching.** Barid sets no cache control of its own. It keeps what reaches the model
  before the question identical across a group of sessions (system prompt, tools, servers, model),
  so the provider's prompt cache can serve it
  (`tests/agent/test_recording.py::test_the_sessions_of_a_group_send_the_cli_the_same_prefix`).
  The cache hit rate is not measured.
* **Prices.** `tests/agent/test_cost.py::test_the_prices_reproduce_what_each_recorded_session_was_billed`
  holds the price table to what each session was billed.

## Machine learning

This part is for a data scientist or reviewer who wants to know which problems Barid solves with rules and which with models, how each is split and checked for leakage, and how far its figures can be trusted.

Each model has a card in [model-cards/](model-cards/README.md) with its data, metrics and limits;
this page does not repeat them. The campus and the hotel are simulated twins driven by real
weather: every figure from them is a simulated figure.

### Rules or a model, baseline first

| Problem | Approach | What it must beat | Code | Card |
|---|---|---|---|---|
| A unit is faulty | Rules, not a model: APAR and NISTIR 7365 thresholds, fixed before any score; nothing fitted ([`PROVENANCE.md`](../queries/rules/PROVENANCE.md)) | Scored on labelled data, not against a model | [`fdd/`](../src/barid/fdd/) | none |
| What a fault costs | Screening estimate: the flagged hours against the same hours over the 28 days before | The simulated impact of the same fault | [`fdd/estimate.py`](../src/barid/fdd/estimate.py) | [fault-cost estimate](model-cards/fault-cost-estimate.md) |
| Energy nobody can explain | Calendar-aware TOWT, an adaptive conformal band and CUSUM | A same-weekday rolling z-score | [`mv/anomaly.py`](../src/barid/mv/anomaly.py) | [unexplained energy](model-cards/unexplained-energy.md) |
| What a fix saved | TOWT candidates, the lowest baseline-year CV(RMSE) recorded | LBNL's published TOWT | [`mv/plan.py`](../src/barid/mv/plan.py) | [savings baseline](model-cards/savings-baseline.md) |
| How sure the saving is | Split conformal interval on placebo units | ASHRAE Guideline 14 FSU | [`mv/calibrate.py`](../src/barid/mv/calibrate.py) | [calibrated interval](model-cards/calibrated-interval.md) |
| Day-ahead cooling across owners | Federated MLP: FedAvg, FedProx, clustered, fine-tuned | Local and pooled LightGBM and MLP | [`federated/`](../src/barid/federated/) | [federated forecast](model-cards/federated-forecast.md) |
| Days that look alike | 24-value day-shape vectors in a vector index | none: a descriptor | [`schema/`](../src/barid/schema/) | [day-shape vectors](model-cards/day-shape-vectors.md) |
| Words a person types | Hash-384 vectors fused with full text ([ADR 0026](decisions.md#adr-0026-hybrid-search-in-one-cypher-statement)) | Full text alone | [`agent/search.py`](../src/barid/agent/search.py) | [search vectors](model-cards/search-vectors.md) |

A rule is the baseline for fault detection because a facility manager can read it and a
standard publishes it. On the LBNL single-duct AHU (simulated by its publishers) the rules raised
0 false alarms in 303 fault-free days ([`lbnl_eval.md`](../reports/fdd/lbnl_eval.md)). On the
twins they found 9 of 9 planted campus faults and 8 of 8 planted hotel faults
([`campus_scenarios.md`](../reports/fdd/campus_scenarios.md),
[`hotel_scenarios.md`](../reports/fdd/hotel_scenarios.md)); precision there is in the reports
and is low for some rules.

### Time-ordered splits and leakage

| Model | Fit on | Scored on | Source |
|---|---|---|---|
| Placebo units | One year | The next year: 387 unit-window rows, each fit year + 1 = scored year | [`leakage.md`](../reports/ml/leakage.md) |
| Campus fixes I1 and I2 | The year before | From the day after the baseline ends | [`leakage.md`](../reports/ml/leakage.md) |
| Real-meter interval | Placebo errors of two hot BDG2 sites, each fit on 2016 and scored on 2017 | The third site's meters | [`bdg2_calibration.md`](../reports/mv/calibration/bdg2_calibration.md) |
| Federated forecast | 2016 | 2017; the cold-start split serves a client with no load history | [`results.md`](../reports/fl/results.md) |
| Anomaly comparator | Threshold chosen on 2024-09-03 to 2025-03-31 | 2025-04-01 to 2026-10-31, unread when choosing | [`anomaly_comparator.md`](../reports/ml/anomaly_comparator.md) |

`tests/test_leakage.py` holds 21 tests; each guard also has a planted leak that must fail.
`tests/mv/test_calibrate.py::test_every_fit_hour_is_earlier_than_every_scored_hour` holds the time
order of a placebo unit.

**One check fails in the committed report.** A fix's interval must not be calibrated on placebo
units of its own weather years, which a real measurement never has. The code now leaves them out
(`tests/test_leakage.py::test_twin_bounds_leave_the_subjects_own_pair_out`), but the committed I1
interval was built before that and used 7 such units of 63. Without them the interval is 161,554
to 175,113 kWh_th, against 162,052 to 175,113 stored; the simulated truth, 167,386, is inside both
([`leakage.md`](../reports/ml/leakage.md)). `uv run barid stores build qa-doh-campus` re-verifies
I1, and `uv run python -m barid.stats.report` rewrites the table.

### Results by slice

[`slices.md`](../reports/ml/slices.md) cuts every committed result by site, building type, season
and day type, marks slices under 30 units as small, and lists the cuts the reports cannot make.

| Model | Slice | Result | Source |
|---|---|---|---|
| TOWT baseline, real BDG2 chilled-water meters | All 495 meters | 18.4 % meet Guideline 14 on the year after the fit | [`slices.md`](../reports/ml/slices.md) |
| | 213 meters at the hot sites | 36.6 % | |
| Unexplained energy, simulated campus | All 4,174 fault-free meter-days | 6.0 % false-alarm days | [`slices.md`](../reports/ml/slices.md) |
| | Ramadan, 240 meter-days | 4.6 % | |
| | Winter, 968 meter-days | 12.8 % | |
| Unexplained energy against the z-score, simulated | 6 planted faults | Detector 3 of 6 at 6.0 % false-alarm days; z-score 6 of 6 at 16.2 % | [`anomaly_comparator.md`](../reports/ml/anomaly_comparator.md) |
| Fault-cost estimate, simulated hotel | 3 cases | Mean absolute error 74.1 %; one case estimated at zero | [`fault_cost.md`](../reports/ml/fault_cost.md) |

The detector trades detection for fewer false alarms: the plain comparator finds more planted
faults but raises 10.2 percentage points more false-alarm days (6.5 to 13.9). Three cases cannot
validate the fault-cost estimate; its card calls it a screening estimate.

**Ramadan on real meters.** The twins assume a Ramadan day shape. Three real feeders of Tetouan,
Morocco (D009, 2017) show night load at 1.41 to 1.45 times the weeks before and morning load at
0.88 to 0.92 ([`ramadan.md`](../reports/ml/ramadan.md)). A city feeder is not a campus: the
report finds nothing that confirms the twins and nothing that requires changing them.

### Calibrated savings

A saving is verified only when its calibrated interval is above zero and its baseline meets
Guideline 14 ([ADR 0020](decisions.md#adr-0020-calibrated-savings-intervals)). The campus fixes, simulated:

| | I1 on `LH-AHU-2-M-CHW` | I2 on `LH-M-CHW` |
|---|---|---|
| Saved, kWh_th | 164,310 | 21,572 |
| Calibrated 90 % interval, kWh_th | 162,052 to 175,113 | 17,669 to 25,813 |
| True saving (simulated), kWh_th | 167,386, inside | 22,500, inside |
| Verdict | `verified` | `verified` |
| Same saving, interval from real meters | 43,601 to 320,847 | -5,359 to 56,495, includes zero |

Sources: [`campus_I1.md`](../reports/mv/campus_I1.md), [`campus_I2.md`](../reports/mv/campus_I2.md).
The baseline recorded for both is calendar-aware TOWT with humidity. The candidate list was not
fixed blind: the humidity candidate was added after the dry-bulb candidates overstated the
simulated I1 saving, as the report says. The plain TOWT's baseline-year CV(RMSE) was 84.0 %
on I1 and 74.1 % on I2.

| Calibration set | Coverage of the 90 % interval | Target | Source |
|---|---|---|---|
| Twins' placebo units, pooled (simulated) | 93.8 % of 162 | 85 to 95 % | [`placebo_calibration.md`](../reports/mv/calibration/placebo_calibration.md) |
| 213 real BDG2 meters, one site held out | 82.2 %, below the band | 85 to 95 % | [`bdg2_calibration.md`](../reports/mv/calibration/bdg2_calibration.md) |

The twins' intervals are narrow because the twins share one simulator. The real-meter row is the
honest scale for a real building, and it is wider.

**The hotel's fix, I3 (a pool cover), is measured by the same method** on the pool hall unit's
meter, calibrated on the hotel's air-unit placebo units. No report of it is committed yet:
`uv run barid stores build qa-doh-hotel` writes and verifies it, then
`uv run barid mv verify --intervention I3` prints it.

### Simulated and measured

| Source | Real or simulated | Used for |
|---|---|---|
| ERA5 weather for Doha | Real | Driving both twins |
| Campus and hotel twins | Simulated | Rules, anomalies, savings, the agent, the demo |
| BDG2 chilled-water meters, 2016 and 2017 | Real | Baseline quality, the real-meter interval, the federated forecast |
| LBNL FDD single-duct AHU | Simulated by its publishers | Rule false alarms and per-class scores |
| Tetouan feeders, 2017 | Real | Ramadan day shape only |

No figure on any page is a metered saving of a real building. A card says "measured" only from an
M&V outcome with the verdict `verified`, and every outcome must state whether it is `simulated`
([`outcome.py`](../src/barid/mv/outcome.py)).

### Federated learning and privacy

Seven BDG2 clients train a day-ahead forecaster; readings never leave a client store. Mean
CV(RMSE) over clients, 5 seeds, test year 2017 ([`results.md`](../reports/fl/results.md)):

| Method | CV(RMSE) % | What leaves each client |
|---|---:|---|
| Naive: same hour the day before | 34.8 | nothing (reads the building's own past load) |
| Local LightGBM | 38.3 ± 0.2 | nothing |
| FedAvg + fine-tune | 43.7 ± 0.6 | a masked update, sample count |
| Local MLP | 43.6 ± 0.4 | nothing |
| Pooled LightGBM | 46.7 ± 0.2 | every raw reading |
| Clustered FedAvg | 47.9 ± 0.2 | a masked update, sample count, signature |
| Naive: same hour a week earlier | 48.1 | nothing (reads the building's own past load) |
| FedAvg | 53.8 ± 0.7 | a masked update, sample count |

Local LightGBM is the best trained method, and repeating each meter's reading from the day before
beats every trained method; the models never read past load, so that they can serve a building
with no meter. Federation's case is that newcomer: leaving one site out at a time, FedAvg reaches
60.0 % against 61.9 % for a pooled MLP and 61.1 % for pooled LightGBM, and the nearest cluster's
model 56.8 %, without pooling anyone's data.

**Privacy as built** ([ADR 0021](decisions.md#adr-0021-federated-privacy-secure-aggregation-measured-dp)): every
round reaches the server through secure aggregation, so it sees only the sum of the clients'
updates, never one client's update, loss or update norm. It is simulated in one process: a
deployment adds key agreement, a cryptographic mask generator, dropout recovery and authenticated
channels ([`privacy.md`](../reports/fl/privacy.md)). Sample counts and the clustering signature
are sent in the clear, and the default model has no differential-privacy guarantee.

**Privacy measured:** client-level DP-FedAvg (clip C = 0.2817, Gaussian noise, an exact accountant)
over seeds 0 to 2, 100 rounds, ε for one whole client at δ = 1e-5
([`privacy.md`](../reports/fl/privacy.md)). FedAvg without DP scores 54.1 % on these seeds,
60.5 % on cold start; a constant forecast scores 77.8 %.

| Noise σ | ε at δ = 1e-5 | CV(RMSE) %, temporal | CV(RMSE) %, cold start | Secure aggregation |
|---|---:|---:|---:|---|
| 0 (clipping only) | none | 52.3 | 59.2 | on |
| 0.1 | 5,426 | 52.4 | 59.2 | on |
| 0.3 | 697 | 53.0 | 59.3 | on |
| 1.0 | 91.8 | 62.9 | 89.2 | on |
| 3.44 | 16 | 14,440 | 37,045 | on |
| 10.8 | 4 | 454,295 | 1,113,547 | on |
| 37.3 | 1 | 19,052,378 | 45,434,484 | on |

With seven clients, differential privacy that protects anyone leaves a model far worse than a
constant forecast; the cost stays under two points only at ε = 697 or weaker, which promises almost
nothing. DP is offered and measured, not on by default.

### Seeds

| What | Seed | Where |
|---|---|---|
| Federated runs | 0 to 4 | [`results.md`](../reports/fl/results.md) |
| Federated privacy study | 0 to 2; secure-aggregation masks from the operating system | [`privacy.md`](../reports/fl/privacy.md) |
| Twin noise | The scenario's `seed`, then per stream name | [`doha_campus.yaml`](../src/barid/twin/scenarios/doha_campus.yaml), [`doha_hotel.yaml`](../src/barid/twin/scenarios/doha_hotel.yaml) |
| Bootstrap intervals in the slice report | `SEED = 20250101` | [`stats/report.py`](../src/barid/stats/report.py) |

## Next

[Threat model](threat-model.md): what Barid protects, where trust changes hands, and what it does not defend.
