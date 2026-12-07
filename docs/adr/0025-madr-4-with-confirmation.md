---
status: accepted
date: 2026-12-07
decision-makers: Barid maintainers
---
# ADR 0025: Decision records use MADR 4 with a Confirmation section

## Context and problem statement

Records 0001 to 0008 state context, decision and consequences, but not the options weighed or what
keeps the decision true. A reader cannot tell which test fails when the code drifts from a record,
and a record can claim more than was built.

## Considered options

1. Keep the short format of 0001 to 0008.
2. MADR 4: front matter with the status, then context and problem statement, considered options,
   decision outcome, consequences, confirmation and more information. Add a Confirmation section to
   0001 to 0008 without rewriting them.
3. Nygard's original format.

## Decision outcome

Chosen option: 2, because the Confirmation section ties each decision to a test or a CI job.

* Status is `accepted` only when the code and a confirming test exist. A decision built in part is
  `accepted, partly built`, and the record says what is missing. A decision not built is `proposed`.
  A record the build has overtaken is `superseded by` the record that replaced it, and keeps its
  text as history.
* Every test named in a record is a real file and, where named, a real test function.
* The [index](README.md) lists every record with its status and one line.

### Consequences

* Good, because a removed or renamed test breaks the docs test, not just the record.
* Bad, because a record takes longer to write.

### Confirmation

* `tests/test_docs_architecture.py::test_a_record_states_its_status_and_its_confirmation`
* `tests/test_docs_architecture.py::test_the_index_lists_every_record_in_order`
* `tests/test_docs_architecture.py::test_every_name_in_a_code_span_exists`: every test path and
  test name in a record exists.

## More information

MADR 4.0: <https://adr.github.io/madr/>.
