"""Rich terminal rendering of a Diagnosis and of a replay.

Each finding shows the claim with what code attached to it: the rule-derived severity, the
graph path from the cooling plant, the query runs that back it (catalogue id, row count,
digest), the estimate and any measured Outcome, each with its label, so a reader can tell
the model's judgment from the graph's facts at a glance. An estimate reads as
:mod:`barid.agent.scope` decides: a number only where it is quantified for that finding,
with its scope when it covers fewer zones than it was asked about.
"""

from __future__ import annotations

from typing import Any

from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from barid.agent.diagnosis import Diagnosis, Finding
from barid.agent.digest import canonical
from barid.agent.replay import ReplayResult
from barid.agent.scope import SavingView, saving_views
from barid.agent.session import SessionRecord

__all__ = ["render_diagnosis", "render_ledger", "render_replay", "render_usage"]

_LEVEL_STYLE = {"critical": "bold red", "high": "red", "medium": "yellow", "low": "green"}


def render_diagnosis(console: Console, diagnosis: Diagnosis) -> None:
    title = Text.assemble(("Barid diagnosis", "bold"), "  ", (diagnosis.building or "", "cyan"))
    header = Group(
        Text(diagnosis.question.strip(), style="italic"),
        Text(""),
        Text(diagnosis.summary or "(no summary)"),
        Text(""),
        Text.assemble(("SIMULATED DATA", "black on yellow"), "  model ", (diagnosis.model, "dim")),
    )
    console.print(Panel(header, title=title, title_align="left", border_style="cyan"))
    for number, (finding, view) in enumerate(
        zip(diagnosis.findings, saving_views(diagnosis.findings), strict=True), start=1
    ):
        console.print(_finding_panel(number, finding, view))
    for issue in diagnosis.issues:
        console.print(Text(f"! {issue}", style="yellow"))
    if diagnosis.open_questions:
        console.print(Text("Open questions", style="bold"))
        for question in diagnosis.open_questions:
            console.print(Text(f"  ? {question}"))


def _finding_panel(number: int, finding: Finding, view: SavingView | None) -> Panel:
    rows = Table.grid(padding=(0, 1))
    rows.add_column(style="dim", no_wrap=True)
    rows.add_column()
    if finding.severity is not None:
        level = finding.severity_level or ""
        rows.add_row(
            "severity",
            Text.assemble(
                (f"{level} {finding.severity:.2f}", _LEVEL_STYLE.get(level, "")), (" from the rules", "dim")
            ),
        )
    else:
        rows.add_row("severity", Text("no rule fired for the cited ids", style="dim"))
    rows.add_row("confidence", f"{finding.confidence:.2f} (the model's)")
    if finding.path:
        rows.add_row("graph path", Text(" -> ".join(finding.path), style="cyan"))
    if finding.fault_ids:
        rows.add_row("faults", ", ".join(finding.fault_ids))
    for evidence in finding.evidence:
        if evidence.call is None:
            rows.add_row("evidence", Text(f"{evidence.query_id} (not run in this session)", style="yellow"))
        else:
            digest = (evidence.digest or "").removeprefix("sha256:")[:12]
            rows.add_row(
                "evidence",
                Text.assemble(
                    (evidence.query_id, "green"),
                    (f"({_params(evidence.params)})", "dim"),
                    f"  {evidence.row_count} rows  ",
                    (f"#{evidence.call} {digest}", "dim"),
                ),
            )
    rows.add_row("action", finding.recommended_action)
    if view is not None:
        saving = view.estimate
        if view.status == "quantified":
            spread = (
                ""
                if saving.kwh_low is None or saving.kwh_high is None
                else f" ({saving.kwh_low:,.0f} to {saving.kwh_high:,.0f})"
            )
            rows.add_row(
                "saving",
                Text.assemble(
                    (f"~{saving.kwh or 0:,.0f} {saving.unit}", "bold"),
                    f"{spread}, {saving.period}",
                    (f", covers {', '.join(view.covers)} only" if view.covers else "", "bold"),
                    (f"  {saving.label}, {saving.measure}, {saving.estimate_id}", "dim"),
                    ("  simulated" if saving.simulated else "", "yellow"),
                ),
            )
        else:
            rows.add_row("saving", Text(view.describe(), style="dim"))
    for outcome in finding.outcomes:
        rows.add_row(
            "measured",
            Text.assemble(
                (f"{outcome.intervention}: {outcome.verdict or 'no verdict'}", "bold magenta"),
                f"  {outcome.saved_kwh or 0:,.0f} {outcome.unit or ''}",
                (f"  {outcome.verdict_reason or ''}", "dim"),
            ),
        )
    for issue in (*finding.issues, *(f"not in the graph: {i}" for i in finding.unknown_ids)):
        rows.add_row("issue", Text(issue, style="yellow"))
    return Panel(rows, title=f"{number}. {finding.claim}", title_align="left", border_style="white")


def _params(params: dict[str, object]) -> str:
    shown = {k: v for k, v in params.items() if v is not None}
    text = ", ".join(f"{k}={canonical(v)}" for k, v in shown.items())
    return text if len(text) <= 80 else text[:77] + "..."


def render_usage(console: Console, record: SessionRecord) -> None:
    usage = record.usage
    denied = sum(1 for c in record.tool_calls if c.decision == "deny")
    cost = "n/a" if usage.cost_usd is None else f"${usage.cost_usd:.3f}"
    console.print(
        Text(
            f"{len(record.tool_calls)} tool calls ({denied} denied), {usage.num_turns} turns, "
            f"{usage.input_tokens + usage.cache_read_tokens + usage.cache_creation_tokens:,} input and "
            f"{usage.output_tokens:,} output tokens, {usage.duration_ms / 1000:.1f} s, {cost}",
            style="dim",
        )
    )


def render_replay(console: Console, result: ReplayResult) -> None:
    table = Table(title=f"Replay of {result.record.id}", title_justify="left")
    table.add_column("#", justify="right")
    table.add_column("tool")
    table.add_column("check")
    table.add_column("ok")
    for check in result.checks:
        table.add_row(
            str(check.n), check.tool, check.note, "yes" if check.ok else Text("NO", style="bold red")
        )
    console.print(table)
    verdict = "matches" if result.diagnosis_matches else "DIFFERS from"
    style = "green" if result.ok else "bold red"
    console.print(Text(f"Re-resolved diagnosis {verdict} the recording.", style=style))


def render_trail(console: Console, number: int, trace: dict[str, Any], store: str) -> None:
    """One approved finding's trail in ``store``: approval, work order, and M&V's grade as recorded."""
    judgment, work, outcome = trace["judgment"], trace["intervention"] or {}, trace["outcome"]
    lines = [
        Text(f"{judgment['id']}, as of {judgment.get('as_of') or 'unknown'}: {judgment['claim']}"),
        Text(
            f"Approved by {work.get('approved_by') or judgment.get('approved_by')} at "
            f"{judgment.get('approved_at')} as work order {work.get('id')}, applied {work.get('applied_on')}."
        ),
        Text(f"Estimate: {judgment.get('saving_note') or 'none cited'}", style="dim"),
    ]
    if outcome is None:
        lines.append(Text("No M&V Outcome yet; not graded.", style="yellow"))
    else:
        measured = outcome.get("saved_kwh")
        amount = "" if measured is None else f", {measured:,.0f} {outcome.get('unit')} saved"
        simulated = " (simulated)" if outcome.get("simulated") else ""
        lines.append(
            Text(f"M&V {outcome['id']}: {outcome.get('verdict')}{amount}{simulated}.", style="bold green")
        )
        lines.append(Text(str(outcome.get("verdict_reason") or ""), style="dim"))
        lines.append(Text(f"Graded {judgment.get('graded_at')} in {store}.", style="dim"))
    console.print(Panel(Group(*lines), title=f"Finding {number}, approved", title_align="left"))


_LEDGER_COLUMNS = (
    "model",
    "judgments",
    "approved",
    "graded",
    "verified",
    "verified_g14",
    "inconclusive",
    "refuted",
    "accuracy",
    "quantified",
    "not_quantified",
    "estimated_kwh",
    "measured_kwh",
)


def render_ledger(console: Console, rows: list[dict[str, object]]) -> None:
    table = Table(title="Judgment ledger accuracy", title_justify="left")
    for column in _LEDGER_COLUMNS:
        table.add_column(column)
    for row in rows:
        table.add_row(*("" if row.get(c) is None else str(row.get(c)) for c in _LEDGER_COLUMNS))
    console.print(table)
