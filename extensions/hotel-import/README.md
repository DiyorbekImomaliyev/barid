# hotel-import

A Relate extension that loads what a hotel's property-management system (PMS) knows about its
rooms into a Barid store, without any guest identity: which rooms were rented on which nights,
which were out of order, and which function rooms were booked. Barid's expected-use query
(`queries/catalog/agent_expected_use.cypher`) turns these into the state of each room for each
hour, which is what the guest-room rules of ASHRAE 90.1-2019 addendum bk (a reference standard,
not local law) and the ballroom rules act on.

The package is `extension.json` (the manifest), `hotel_import.py` (the executable: a
standard-library MCP client; the Relate host owns the store and is the server) and `samples/`
(two invented feeds, used by the tests and by `barid onboard hotel`).

In one command, from the repository: `uv run barid onboard hotel [ROOMS] [--events EVENTS]`
checks and installs the extension into a private config folder, runs it into a copy of the
simulated hotel's store under `stores/work/onboard/` (never the committed bundle), runs every
store check on the result, and prints what changed. With no file it loads the samples.

## Install

```bash
relate extension check extensions/hotel-import
relate extension install hotel-import --from extensions/hotel-import
```

## Run

```bash
relate run hotel-import rooms.csv --events events.csv -d STORE
```

The store must already hold the hotel: its building, floors, zones and rooms (a store built by
the hotel twin, or by `brick-import`). Any python3 from 3.9 on runs it, with no packages.

| Flag | Default | Meaning |
|---|---|---|
| `FILE` (positional) | | The nightly room-status feed: CSV with a header, or a `.json` array of objects |
| `--events` | none | The function-space bookings feed, in the same two shapes |
| `--building` | the store's one hotel | The building whose rooms the feeds name |
| `-d`, `--database` | `:memory:` | The store to import into |

It prints a one-line summary (the host prints `report_output` text as one line), for example:

```
hotel-import: QA-DOH-HTL from rooms.csv (sha256 …): 29 rows read, 24 accepted, 5 rejected; fields dropped by the allow-list: card_last4, company, …. rejected 1: room_id names no guest room of the building (rows 25). …. stays: 6 new, 0 updated, 3 ended, 0 removed, 0 unchanged; 6 rooms' known nights widened
```

## The allow-list

Each row passes an allow-list before anything else reads it. A field not on the list is
dropped on the spot, whatever it holds, and only its name is counted in the summary.

| Feed | Field | Becomes |
|---|---|---|
| rooms | `room_id` | the guest room, matched on its `number` (or its Barid id) |
| rooms | `business_date` | the night the row is about |
| rooms | `status` | `vacant` or `rented` |
| rooms | `arrival_date`, `departure_date` | the stay's dates (`RoomStay.arrive`, `.depart`) |
| rooms | `ooo` | out of order: a vacant night becomes part of an out-of-order block |
| rooms | `adults`, `children` | summed into the stay's head count (`RoomStay.guests`) |
| events | `space_id` | the function room (its Barid id) |
| events | `start`, `end` | the booking's times, with their UTC offset |
| events | `type` | `banquet`, `conference` or `wedding` (`Event.kind`) |
| events | `attendance` | a head count |

Column names are matched case-insensitively, with spaces read as `_` (`Room ID` is `room_id`).
So a guest's name, a confirmation or booking number, an email address, a phone number, a
nationality, a passport number, a date of birth, a company, payment data and free-text notes
never reach the store. Nor does an event's name, since a wedding is named after the couple.
A rejection reason never quotes a value either, only the row number.

## What it writes

| Node | Id | Properties |
|---|---|---|
| `RoomStay` `-[:IN_ROOM]->` `GuestRoom` | `RS-<room id>-<arrive>` | `status` (`rented`, `out_of_order`), `arrive`, `depart`, `guests` |
| `Event` `-[:BOOKS]->` `Room` | `EV-<room id>-<start, local>` | `kind`, `start`, `end`, `first_day`, `last_day`, `attendance` |
| `GuestRoom` (updated) | | `stays_from`, `stays_until`: the nights the store knows this room's stays for |

**A stay's id is the room and the arrival date.** It is never built from the booking number,
not even from a hash of one: confirmation numbers are short and sequential, so a hash of one
is reversed by trying them all. The room and the date are what the stay is about, and one
room has at most one stay arriving on a day.

**A vacant night is the absence of a stay.** The room's known nights (`stays_from` to
`stays_until`) are what tell a vacant night from one nobody has imported yet, so the
expected-use query states `vacant` only inside them.

## What a feed means

For each room it lists, a room feed is the PMS's record of the nights from its first to its
last business date. Inside that span the nights are the truth: a stay runs over the nights the
room was rented under it, so a guest who changed rooms or left early ends where the rows end.
At the span's edges the PMS's own dates carry on: a stay already in the room on the first
night arrived on its `arrival_date`, and one still there on the last night departs on its
latest `departure_date`, so an extension wins.

The import makes the store agree with the feed for those rooms and nights. A stay the feed no
longer shows is ended where the feed starts (if it began earlier) or removed. A feed that
would leave unknown nights between what the store knows and what it states is refused, and
nothing is written. An events feed is likewise the record of each space's bookings from its
first to its last booked day.

## What it guarantees

* **One transaction.** `commit: whole-import`: a refused feed leaves the store as it was.
* **Idempotent.** It reads the store first and writes only the difference, so a second run of
  the same feed writes nothing and reports every stay `unchanged`.
* **Rejected rows are counted, not fatal.** Each has a reason: an unknown room, a date that is
  not `YYYY-MM-DD`, a status other than `vacant` or `rented`, a rented night marked out of
  order, a night outside its own stay, a head count that is not a whole number, or a second
  row for the same room and night.
* **Nothing unvetted in the query text.** Every value travels as a parameter.

## Feed shapes

CSV, one row per room and night:

```csv
room_id,business_date,status,arrival_date,departure_date,ooo,adults,children
1201,2026-11-01,rented,2026-11-01,2026-11-06,false,2,0
1203,2026-11-01,vacant,,,true,,
```

JSON, the same rows as objects: `[{"room_id": "1201", "business_date": "2026-11-01", ...}]`.
Events: `space_id,start,end,type,attendance`, with `start` and `end` as ISO 8601 date-times
with an offset (`2026-11-03T18:00:00+03:00`).

The shipped sample (`samples/`) runs 2026-11-01 to 2026-11-04, so it continues the simulated hotel's last known night, 2026-10-31.

## Tests

`tests/extensions/test_hotel_import.py` covers the allow-list, validation, stay planning and
the difference with a fake host; imports the samples into a copy of the simulated hotel store
and reads them back through `agent_room_stays` and `agent_expected_use`; proves that the store
check `no_personal_data` passes after the import and fails when a personal field is written by
hand; and, with the Relate CLI on `PATH`, runs the import through the real host twice.

Not legal advice: the hotel remains the controller of its guests' data.
