"""The guarded diagnostic agent (ADR-006).

A language model reads the twin only through Relate's read-only MCP server, and a hook lets
a statement through only when it is a catalogue entry. Facts (severity, savings, row
digests) come from code; the model contributes the judgment (ADR-005). Every session is
recorded so it can be replayed and verified without an API key, and its judgments go into
the graph's ledger, where M&V later grades them.
"""
