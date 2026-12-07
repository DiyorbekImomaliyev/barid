---
status: accepted, partly built
date: 2026-12-07
decision-makers: Barid maintainers
---
# ADR 0013: One schema for campus and hotel; expected use behind one query; occupancy only

## Context and problem statement

Barid added a 300-room hotel (simulated) beside the campus. A hotel's use comes from its property
management system (rooms rented, out of order, arriving), a campus's from its timetable. If every
rule tested the building type, every rule would fork. Hotel data is personal data unless guest
identity is kept out.

## Considered options

1. A separate hotel graph type and separate rules.
2. One graph type; the difference between building types behind one catalogue query of expected
   use; the hotel stores occupancy only.
3. One graph type with a building-type switch inside each rule.

## Decision outcome

Chosen option: 2, because rules ask "was this space meant to be in use?", which both building
types answer, and the hotel adds labels instead of forks.

* Guest rooms are `(:GuestRoom:Room)`, written with both labels. A declared endpoint matches the
  second label, so `HAS_ROOM` and `IN_ROOM` reach a guest room.
* A `RoomStay` holds `status`, `arrive`, `depart` and an optional guest count, `IN_ROOM` its room.
  The stay id is the room and the arrival date, never a booking number.
* [`agent_expected_use`](../../queries/catalog/agent_expected_use.cypher) states, interval by
  interval, what a room was expected to be used for: classes on campus, bookings in function rooms,
  stays and out-of-order blocks in guest rooms. The hotel's room rules read it through
  [`fdd/expected.py`](../../src/barid/fdd/expected.py).
* `hotel-import` keeps an allow-list of feed fields and drops every other field unread.

**Partly built:** the three campus timetable rules (`ahu_cooling_on_weekend`,
`ahu_cooling_ramadan_offhours`, `zone_overcooled_unscheduled`) still read `SCHEDULED_IN` in their
own bindings rather than through `agent_expected_use`.

### Consequences

* Good, because one rule engine, one M&V path and one app serve both sites.
* Good, because a store can be shown to hold no personal field.
* Bad, because a personal detail typed into a free-text field cannot be caught by its name.

### Confirmation

* `tests/test_schema.py::test_two_label_nodes_meet_declared_endpoints`
* Checks `guest_room_is_room` and `no_personal_data` on every committed store in CI; each is given a
  defect it must report in `tests/test_checks.py::test_each_check_reports_its_defect`.
* `tests/fdd/test_hotel_rules.py::test_each_room_rule_names_the_expected_use_states_it_binds_to`
* `tests/extensions/test_hotel_import.py::test_screening_drops_every_field_off_the_list_and_keeps_no_value_of_one`
  and `tests/extensions/test_hotel_import.py::test_the_store_check_and_the_allow_lists_agree`
* `tests/twin/test_hotel_store.py::test_no_guest_identity_in_the_graph`

## More information

[Data model: use and calendar](../data-model.md#use-and-calendar-timetable-stays-and-schedules),
[threat model](../threat-model.md).
