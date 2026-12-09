# Security

## Reporting a problem

Please report a security problem privately through GitHub's
[security advisories](https://github.com/DiyorbekImomaliyev/barid/security/advisories/new),
not in a public issue. Expect a first reply within a week.

## How Barid is built to be safe

- **It never controls equipment.** Barid reads data and proposes work orders; a person decides.
- **The agent can only read.** It reaches the graph through Relate's read-only MCP server in
  safe mode, behind a guard that admits only catalogue queries
  ([threat model](docs/threat-model.md)).
- **No keys in the repo.** A model key is entered by the person who runs the agent, through
  `ANTHROPIC_API_KEY` or `claude auth login`; the browser app needs none.
- **No guest data.** A hotel's guest names and contact details never enter a store; tests
  check it.
- **Decisions are tamper-evident.** Every approval, dismissal and note is chained into a
  hash-chained ledger that anyone can verify in the app or with `barid audit verify`.
