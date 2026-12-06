# The recording plan and its cost

What `uv run barid agent record --dry-run` prints for `src/barid/agent/recordings.yaml`, explained.
Nothing below is spent until the owner answers yes to the question the command asks.

## The sessions

Fifteen sessions: the six campus evaluation questions, the six hotel golden questions, and three
that show what neither set asks for (Explore on each site, "days like this" on the hotel). Each
capability appears on both sites; fewer sessions would drop a golden question or a capability on
one site.

| session | site | store | role | Explore | must show | card its answer explains | expected |
|---|---|---|---|---|---|---|---|
| flagship | campus | end-2025 snapshot | facility manager | no | estimate, outcome | Lecture Hall break-day overcooling (Dec 2025) | $0.70 |
| s1 | campus | 2026 campus | facility manager | no | search, outcome | Lecture Hall L1 zones 3-4 (2024) | $0.64 |
| s2 | campus | 2026 campus | facility manager | no | search, affected | Library AHU-2 saturated (2025) | $0.60 |
| s3 | campus | 2026 campus | energy manager | no | - | Engineering AHU-1 weekend (2024) | $0.50 |
| s4 | campus | 2026 campus | energy manager | no | affected | Administration ETS low delta-T (2025) | $0.52 |
| s5 | campus | 2026 campus | facility manager | no | similar_days | Administration AHU-1 on Saturdays (Oct 2026) | $0.57 |
| campus-explore | campus | 2026 campus | facility manager | yes | explore_repair | Engineering L1 zone 2 too cold (Sep 2026) | $0.62 |
| h1 | hotel | hotel | chief engineer | no | estimate | unrented-room setback | $1.04 |
| h2 | hotel | hotel | chief engineer | no | search, affected | ballroom AHU with no event | $0.51 |
| h3 | hotel | hotel | chief engineer | no | shared_cause | levels 8-9 humidity | $0.62 |
| h4 | hotel | hotel | energy manager | no | estimate | unrented-room setback | $0.76 |
| h5 | hotel | hotel | chief engineer | no | search, affected | ETS low delta-T | $1.05 |
| h6 | hotel | hotel | energy manager | no | - | - | $0.78 |
| hotel-explore | hotel | hotel | chief engineer | yes | explore_repair | levels 8-9 humidity | $0.62 |
| hotel-days | hotel | hotel | chief engineer | no | similar_days | restaurants AHU heating and cooling (Jan 2026) | $0.57 |

What people do after the answers (applied by the store build, in time order):

- flagship: the facility manager approves the break-day finding as work order I2 on 4 January 2026;
  the 2026 campus grades it by I2's M&V Outcome on 1 November 2026.
- s5: the facility manager expects Saturday running for registration days (review 25 October); the
  energy manager confirms the fault on 13 October.
- campus-explore: a note for the exam setpoint, superseded by a revised note, which is then retracted.
- h3: the chief engineer approves turning unoccupied dehumidification back on for levels 8 and 9.

## The cost

| | |
|---|---|
| Model | claude-opus-5-5 for every session |
| Expected | $10.10 |
| Per-session cap | $1.50 |
| Total cap | $12.00 |
| Hard maximum | $12.99 |

Prices: $4 input, $20 output, $8 cache write (one hour), $0.20 cache read per million tokens
(`src/barid/agent/cost.py`). They reproduce what each of the six sessions recorded on 25 November
was billed, to the cent.

Expected: the cost of a session follows the characters its tools return (fitted on those six
sessions: about $0.0000070 a character, within 7 % of each). Today's query listing is 53,061
characters, against 25,326 when they were recorded, which adds about $0.20 a session. Hotel
questions read more: their golden calls return up to 81,572 characters at the 40,000-character
cut each result now gets.

Hard maximum: a session ends after the turn that crosses its cap, and a session starts only when
what is spent plus one session cap fits under the total cap. So the run cannot pass the total cap
by more than one turn: at most 16,000 output tokens, four full results written to the cache and a
150,000-token context read ($0.99).

Why one model: the answers are what the product shows and the ledger grades, and one model keeps
them comparable. Sonnet 5.5 would cost about half.

## Running it

```
uv run barid agent record --dry-run      # the table above; no call
uv run barid agent record                # prints the table, asks once, then records
```

A stopped run starts again where it stopped; a recorded session is never paid for twice. After
recording, the command writes `src/barid/agent/approvals.yaml`, runs the acceptance checks, and
prints the rebuild steps:

```
uv run barid stores build --all
uv run barid agent audit decisions
make web-data
uv run barid agent accept
```
