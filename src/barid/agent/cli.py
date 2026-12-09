"""``barid agent``: ask, record, accept, replay, demo, approve, grade, ledger and eval.

``ask`` and ``record`` are the only commands that call a model (``record --dry-run`` does not).
Everything else works offline: replay and eval re-run recorded sessions against the store, and the
ledger commands read and write the store's judgment ledger.

``barid`` imports every stage's CLI on start, and the Claude Agent SDK and MCP client take
over half a second to import, so the runner and the MCP client are imported only by the
commands that use them.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import shutil
import statistics
import tempfile
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Any, NoReturn

import relate
import typer
from rich.console import Console
from rich.table import Table

from barid.agent.acceptance import Verdict, accept
from barid.agent.approvals import ApprovalError, claim_digest, judgment_for, load_approvals
from barid.agent.audit import DECISIONS, clone_decisions, verify
from barid.agent.commands import REASON_CODES, CommandError, Preview, apply, card_for, parse, preview
from barid.agent.diagnosis import Diagnosis
from barid.agent.digest import digest
from barid.agent.eval import evaluate, load_questions, summarise, write_report
from barid.agent.inbox import read_cards
from barid.agent.ledger import approve, grade, write_judgments
from barid.agent.pack import PackError, build_pack, pack_name, verify_pack
from barid.agent.recording import (
    PLAN,
    Plan,
    PlanError,
    Run,
    cache_measurement,
    load_plan,
    record_plan,
    report_markdown,
    write_follow_ups,
)
from barid.agent.rehearsal import REHEARSAL_MODEL, promote, rehearse
from barid.agent.rehearsal import render as render_rehearsal
from barid.agent.render import (
    render_diagnosis,
    render_inbox,
    render_ledger,
    render_replay,
    render_trail,
    render_usage,
)
from barid.agent.replay import ReplayResult, replay, resolve_session, resolve_store
from barid.agent.scope import saving_views
from barid.agent.session import SessionRecord, load_session, save_session
from barid.agent.settings import (
    APPROVALS,
    CAMPUS_BUNDLE,
    CAMPUS_STORES,
    HOTEL_BUNDLE,
    LEDGER_STORES,
    MODEL_ENV,
    QUERIES,
    REPO_ROOT,
    REPORTS,
    SESSIONS,
    SNAPSHOT,
    AgentSettings,
    model_from_env,
    store_label,
)
from barid.catalog import Catalog
from barid.consent import PaidCall, YesOption, require_consent, require_credentials
from barid.errors import EXIT_MISSING, EXIT_REFUSED, EXIT_USAGE, fail
from barid.output import JsonOption, emit_json
from barid.store import clone, open_store
from barid.twin.scenario import load_scenario

app = typer.Typer(add_completion=False, no_args_is_help=True)
console = Console()

StoreOption = Annotated[Path, typer.Option(help="Store: a folder store, or a .rl bundle (read-only).")]
WritableStore = Annotated[Path, typer.Option(help="Folder store holding the judgment ledger.")]


def _harness(store: Path, *, write: bool) -> relate.Connection:
    """The harness's own connection: a writer on a folder store when the ledger is written."""
    if write:
        if store.suffix == ".rl":
            msg = f"{store} is a read-only bundle; clone it to a folder store first (relate clone)"
            raise typer.BadParameter(msg)
        return open_store(store)
    return relate.connect(str(store), read_only=True)


def _model_or_usage() -> str:
    """The configured model; a name outside the allow-list is a usage error, not a crash."""
    try:
        return model_from_env()
    except ValueError as err:
        fail(
            str(err),
            "the model name is checked against a short allow-list",
            f"unset {MODEL_ENV} to use the default",
            code=EXIT_USAGE,
        )


def expected_session_cost(model: str) -> tuple[float | None, str]:
    """What one session on ``model`` usually costs: the median of the recorded sessions that name it."""
    costs = [
        cost
        for path in SESSIONS.glob("*.json")
        if (record := load_session(path)).model == model and (cost := record.usage.cost_usd)
    ]
    if not costs:
        return None, ""
    return statistics.median(costs), f"median of {len(costs)} recorded sessions"


@app.command("ask")
def ask_command(
    question: Annotated[str, typer.Argument(help="The question, as a facility manager would ask it.")],
    *,
    store: StoreOption = SNAPSHOT,
    explore: Annotated[bool, typer.Option(help="Allow free read-only Cypher (server in --safe).")] = False,
    record: Annotated[bool, typer.Option(help="Save the session to the packaged recordings.")] = False,
    ledger: Annotated[bool, typer.Option(help="Write the judgments to a folder store's ledger.")] = True,
    question_id: Annotated[
        str | None, typer.Option(help="Session id, e.g. s1 (default: ask-<time>).")
    ] = None,
    max_turns: Annotated[int, typer.Option(help="Turn cap.")] = 40,
    budget: Annotated[float, typer.Option(help="Spend cap per session, USD.")] = 3.0,
    yes: YesOption = False,
) -> None:
    """Ask the guarded agent a question (calls the model and costs money; asks first unless --yes).

    The model comes from BARID_AGENT_MODEL. The command shows the model, the expected cost and the
    cap, and waits for a yes; with no terminal it needs --yes.
    """
    from barid.agent.runner import auth_status, run_session, sign_in  # noqa: PLC0415 - the SDK is slow to import

    settings = AgentSettings(
        model=_model_or_usage(), explore=explore, max_turns=max_turns, max_budget_usd=budget
    )
    require_credentials(logged_in=auth_status)
    console.print(f"Signed in with {sign_in()}; model {settings.model}.", highlight=False)
    expected, basis = expected_session_cost(settings.model)
    require_consent(
        PaidCall(model=settings.model, max_usd=budget, expected_usd=expected, basis=basis), yes=yes
    )
    if explore:
        console.print(
            "[bold yellow]EXPLORE MODE[/]: free read-only Cypher is allowed; the server runs with --safe."
        )
    write = ledger and store.suffix != ".rl"
    db = _harness(store, write=write)
    try:
        try:
            session = asyncio.run(
                run_session(
                    question,
                    store=store,
                    db=db,
                    catalog=Catalog.load(QUERIES),
                    settings=settings,
                    question_id=question_id,
                )
            )
        except Exception as exc:  # the SDK raises its own types; a provider refusal is ours to explain
            refusal = _provider_refusal(exc)
            if refusal is None:
                raise
            fail(*refusal, code=EXIT_MISSING)
        render_diagnosis(console, session.diagnosis)
        render_usage(console, session)
        if record:
            console.print(f"recorded {save_session(session, SESSIONS)}")
        if write:
            ids = write_judgments(db, session)
            console.print(f"wrote {len(ids)} judgments to the ledger of {store}: {', '.join(ids)}")
        elif ledger:
            console.print(f"[dim]{store} is read-only; no judgments written.[/dim]")
    finally:
        db.close()


_KEY_REJECTED = ("invalid api key", "invalid x-api-key", "authentication_error", "fix external api key")
_NO_CREDIT = ("credit balance is too low",)


def _provider_refusal(exc: Exception) -> tuple[str, str, str] | None:
    """What, why and next when Anthropic refuses the key or the account; None for anything else."""
    text = str(exc)
    low = text.lower()
    said = text.split("error result:", 1)[-1].split("(exit code", 1)[0].strip() or text
    if any(k in low for k in _KEY_REJECTED):
        return (
            "the model provider rejected the key",
            f"Anthropic said: {said}",
            "check ANTHROPIC_API_KEY (a key from console.anthropic.com starts with sk-ant-), or unset it and "
            "run `claude auth login`; `barid demo` replays a recorded answer with no key",
        )
    if any(k in low for k in _NO_CREDIT):
        return (
            "the model provider refused the request",
            f"Anthropic said: {said}",
            "add credit to that Anthropic account or use another key; `barid demo` needs no key",
        )
    return None


def _replay(name: str, store: Path | None, *, ledger: bool = False) -> bool:
    """Replay a session and render it; with ``ledger``, a clean replay also writes its judgments."""
    from barid.agent.mcp import McpExecutor  # noqa: PLC0415 - the MCP client is slow to import

    try:
        record = load_session(resolve_session(name))
    except FileNotFoundError as exc:
        console.print(f"[red]{exc}; record it with `barid agent record`[/red]")
        raise typer.Exit(1) from exc
    target = resolve_store(record, store)
    db = _harness(target, write=ledger)

    async def run() -> ReplayResult:
        async with McpExecutor.open(target) as executor:
            return await replay(record, db=db, catalog=Catalog.load(QUERIES), executor=executor, store=target)

    try:
        result = asyncio.run(run())
        render_diagnosis(console, result.diagnosis)
        render_replay(console, result)
        if ledger and result.ok:
            ids = write_judgments(db, record)
            console.print(f"wrote {len(ids)} judgments to the ledger of {target}: {', '.join(ids)}")
    finally:
        db.close()
    return result.ok


@app.command("replay")
def replay_command(
    session: Annotated[
        str, typer.Argument(help="Session id (packaged recording) or path to a session JSON.")
    ],
    *,
    store: Annotated[
        Path | None, typer.Option(help="Store to replay against (default: the recorded one).")
    ] = None,
    ledger: Annotated[
        bool, typer.Option(help="After a clean replay, write the judgments to the (folder) store's ledger.")
    ] = False,
) -> None:
    """Re-run a recorded session against the store and verify every result digest (no API key)."""
    if not _replay(session, store, ledger=ledger):
        raise typer.Exit(1)


@app.command("demo")
def demo_command(store: Annotated[Path | None, typer.Option(help="Store to replay against.")] = None) -> None:
    """Replay the flagship session, then show what became of its approved finding: the loop, offline."""
    if not _replay("flagship", store):
        raise typer.Exit(1)
    _show_approved("flagship")


def _show_approved(session: str) -> None:
    """The trail of each approved finding of ``session`` in the 2026 campus, where M&V graded it."""
    record = load_session(resolve_session(session))
    approved = [a for a in load_approvals(APPROVALS).approvals if a.session == record.id]
    if not approved or not CAMPUS_BUNDLE.exists():
        return
    statement = Catalog.load(QUERIES).get("agent_judgment_trace").statement
    db = relate.connect(str(CAMPUS_BUNDLE), read_only=True)
    try:
        for approval in approved:
            rows = db.execute(statement, {"judgment": judgment_for(approval, record)}).fetchall()
            if not rows:
                console.print(
                    f"[yellow]{store_label(CAMPUS_BUNDLE)} does not carry finding {approval.finding}.[/]"
                )
                continue
            render_trail(console, approval.finding, dict(rows[0]), store_label(CAMPUS_BUNDLE))
    except ApprovalError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc
    finally:
        db.close()


@app.command("approve")
def approve_command(
    judgment: Annotated[str, typer.Argument(help="Judgment id, e.g. J-1a2b3c4d5e6f.")],
    *,
    store: WritableStore,
    by: Annotated[str, typer.Option(help="Who approves (a role, not a personal name).")] = "facility-manager",
    applied_on: Annotated[str | None, typer.Option(help="Date the work was applied, YYYY-MM-DD.")] = None,
    work_order: Annotated[str | None, typer.Option(help="Id the work is verified under, e.g. I1.")] = None,
    action: Annotated[
        str | None,
        typer.Option(help="What a new work order carries out; needed when the finding has no estimate."),
    ] = None,
) -> None:
    """Record a person's approval of a judgment's recommendation.

    Any judgment can be approved. One with no saving estimate needs --work-order, and --action
    too when that work order is new.
    """

    db = _harness(store, write=True)
    try:
        day = None if applied_on is None else dt.date.fromisoformat(applied_on)
        target = approve(db, judgment, by=by, applied_on=day, work_order=work_order, action=action)
    except (LookupError, ValueError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc
    finally:
        db.close()
    console.print(f"approved {judgment}: intervention {target}")


@app.command("findings")
def findings_command(
    session: Annotated[
        str, typer.Argument(help="Session id (packaged recording) or path to a session JSON.")
    ],
    as_json: JsonOption = False,
) -> None:
    """List a session's findings with the claim digests approvals.yaml names them by (no store)."""
    try:
        record = load_session(resolve_session(session))
    except FileNotFoundError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc
    table = Table(title=f"{record.id}: findings, as of {record.as_of or 'unknown'}", title_justify="left")
    for column in ("finding", "claim", "saving", "proposes", "text"):
        table.add_column(column)
    findings = record.diagnosis.findings
    rows: list[dict[str, Any]] = []
    for number, (finding, view) in enumerate(zip(findings, saving_views(findings), strict=True), 1):
        rows.append(
            {
                "finding": number,
                "digest": claim_digest(finding.claim),
                "saving": None if view is None else f"{view.estimate.estimate_id}: {view.status}",
                "proposes": view is not None and view.carried,
                "claim": finding.claim,
            }
        )
        table.add_row(
            str(number),
            claim_digest(finding.claim),
            "" if view is None else f"{view.estimate.estimate_id}: {view.status}",
            "yes" if view is not None and view.carried else "no",
            finding.claim[:100],
        )
    if as_json:
        emit_json({"session": record.id, "as_of": record.as_of, "findings": rows})
        return
    console.print(table)


@app.command("grade")
def grade_command(store: WritableStore) -> None:
    """Copy each M&V Outcome's verdict onto the judgments that recommended it."""

    db = _harness(store, write=True)
    try:
        grades = grade(db)
        for item in grades:
            verdict = item.verdict or "not graded"
            measured = "" if item.measured_kwh is None else f", {item.measured_kwh:,.0f} {item.unit}"
            console.print(f"{item.judgment} via {item.intervention}: {verdict}{measured}. {item.reason}")
        if not grades:
            console.print("no judgment recommends an intervention with an Outcome yet")
        accuracy = Catalog.load(QUERIES).get("agent_ledger_accuracy").statement
        render_ledger(console, [dict(r) for r in db.execute(accuracy, {"model": None}).fetchall()])
    finally:
        db.close()


@app.command("ledger")
def ledger_command(
    store: StoreOption = CAMPUS_BUNDLE,
    judgment: Annotated[str | None, typer.Option(help="Show this judgment's full trail.")] = None,
    as_json: JsonOption = False,
) -> None:
    """Show the ledger's accuracy per model, or one judgment's trail from claim to outcome.

    The default store is the 2026 campus, where approved work orders are graded by M&V.
    """

    catalog = Catalog.load(QUERIES)
    db = _harness(store, write=False)
    try:
        if judgment is None:
            rows = db.execute(catalog.get("agent_ledger_accuracy").statement, {"model": None}).fetchall()
            if as_json:
                emit_json([dict(r) for r in rows])
                return
            render_ledger(console, [dict(r) for r in rows])
            return
        rows = db.execute(catalog.get("agent_judgment_trace").statement, {"judgment": judgment}).fetchall()
        if not rows:
            console.print(f"[red]no judgment {judgment}[/red]")
            raise typer.Exit(1)
        console.print_json(json.dumps(dict(rows[0]), default=str))
    finally:
        db.close()


def _ship_ledger(store: Path) -> dict[str, int]:
    """Write the packaged sessions' ledger into ``store``; a .rl bundle is rebuilt from a working copy.

    A session recorded against ``store`` is verified on it, any other on the store it was recorded
    against; the committed approvals are applied where their work falls within the store's horizon.
    """
    from barid.agent.build import ledger_from_sessions  # noqa: PLC0415 - replays need the slow MCP client

    label = store_label(store)
    if store.suffix != ".rl":
        return ledger_from_sessions(store, SESSIONS, label=label)
    with tempfile.TemporaryDirectory(prefix="barid-agent-ledger-") as scratch:
        work = clone(store, Path(scratch) / "campus")
        counts = ledger_from_sessions(work, SESSIONS, label=label)
        clone(work, store, overwrite=True)
    return counts


def _ship_all(stores: list[Path]) -> None:
    for store in stores:
        counts = _ship_ledger(store)
        console.print(f"ledger in {store}: {counts}")
        if counts["agent_sessions_stale"]:
            console.print(
                f"[yellow]{counts['agent_sessions_stale']} sessions do not verify for {store}; "
                "record them again.[/]"
            )


def _evaluate(store: Path | None, out: Path) -> None:
    from barid.agent.mcp import McpExecutor  # noqa: PLC0415 - the MCP client is slow to import

    catalog = Catalog.load(QUERIES)
    opened: dict[Path, relate.Connection] = {}

    def own(record: SessionRecord) -> Path:
        """The store a session is replayed and scored on: the one it was recorded on, unless told."""
        return store if store is not None else REPO_ROOT / record.store

    def db_of(record: SessionRecord) -> relate.Connection:
        path = own(record)
        if path not in opened:
            opened[path] = _harness(path, write=False)
        return opened[path]

    async def replayer(record: SessionRecord) -> tuple[Diagnosis, bool]:
        path = own(record)
        async with McpExecutor.open(path) as executor:
            result = await replay(record, db=db_of(record), catalog=catalog, executor=executor, store=path)
        return result.diagnosis, result.ok

    try:
        scores = asyncio.run(
            evaluate(
                load_questions(),
                SESSIONS,
                campus=load_scenario(),
                db=db_of,
                catalog=catalog,
                replayer=replayer,
            )
        )
    finally:
        for db in opened.values():
            db.close()
    if not scores:
        console.print("[red]no recorded sessions to evaluate; run `barid agent record` first[/red]")
        raise typer.Exit(1)
    records = [load_session(SESSIONS / f"{s.id}.json") for s in scores]
    models = sorted({r.model for r in records})
    days = sorted({r.as_of for r in records if r.as_of is not None})
    stores = sorted({store_label(store) if store is not None else r.store for r in records})
    summary = summarise(
        scores, model=", ".join(models), store=", ".join(stores), as_of=", ".join(days) or None
    )
    paths = write_report(summary, out)
    head = summary["headline"]
    console.print(
        f"{summary['replayed_ok']}/{summary['questions']} replayed; precision {head['precision']}, recall "
        f"{head['recall']}, compliance {head['compliance']}, evidence {head['evidence_completeness']}, "
        f"hallucinated {head['hallucination_rate']}; wrote {paths[0]} and {paths[1]}"
    )
    if summary["replayed_ok"] != summary["questions"]:
        raise typer.Exit(1)


REBUILD = (
    "uv run barid stores build qa-doh-campus-2025   # then qa-doh-campus, then qa-doh-hotel, in that order",
    "uv run barid mv verify --intervention I1       # and I2: the M&V reports beside the stores",
    "uv run barid audit decisions                   # the decisions clone under stores/decisions",
    "uv run barid audit verify                      # every store's hash chain",
    "make web-data                                  # the browser bundles under web/public/data",
    "uv run barid agent accept                      # the acceptance checks again, judgments included",
)


def _consent(run: Run, *, model: str, yes: bool, api_key: bool = False) -> bool:
    """Before the first call of a recording run: the sign-in, then the cost block and a yes.

    A recording draws on the Claude Code login. With ``ANTHROPIC_API_KEY`` set the CLI would bill
    the key instead, so the run is refused unless ``api_key`` says that is meant.
    """
    from barid.agent.runner import auth_status, sign_in  # noqa: PLC0415 - the SDK is slow to import

    require_credentials(logged_in=auth_status)
    how = str(sign_in())
    if "API key" in how and not api_key:
        fail(
            "a recording run draws on the Claude Code login, and ANTHROPIC_API_KEY is set",
            "with a key in the environment the CLI bills the key, not the login",
            "unset ANTHROPIC_API_KEY (`claude auth status` shows the login), or pass --api-key to "
            "spend API credit",
            code=EXIT_REFUSED,
        )
    console.print(f"Signed in with {how}; model {model}.", highlight=False)
    if "login" in how:
        console.print(
            "The run draws on the login's plan; its dollar figures are list-price equivalents of that "
            "usage, not a bill.",
            highlight=False,
        )
    todo = sum(1 for r in run.rows if not r.done)
    require_consent(
        PaidCall(
            model=model,
            sessions=todo,
            max_usd=run.session_cap,
            expected_usd=run.expected / todo if todo else 0.0,
            basis="the plan's estimate for each session (barid.agent.recording)",
            total_cap_usd=run.total_cap,
            hard_max_usd=run.hard_maximum,
        ),
        yes=yes,
    )
    return True


def _show_verdicts(verdicts: list[Verdict]) -> list[str]:
    failed = [v.session for v in verdicts if not v.ok]
    for verdict in verdicts:
        mark = "[green]ok[/green]" if verdict.ok else "[red]FAIL[/red]"
        console.print(f"{mark} {verdict.session}", highlight=False)
        for problem in verdict.problems:
            console.print(f"    [red]{problem}[/red]", highlight=False)
        for note in verdict.notes:
            console.print(f"    {note}", highlight=False)
    if failed:
        console.print(
            f"[red]{len(failed)} sessions fail acceptance.[/red] Record them again, alone, once agreed: "
            + " ".join(f"--only {s}" for s in failed),
            highlight=False,
        )
    return failed


def _show_cache(ids: Sequence[str], sessions: Path = SESSIONS) -> None:
    """The prompt cache's measured hit rate over the recorded sessions among ``ids``."""
    records = [load_session(sessions / f"{i}.json") for i in ids if (sessions / f"{i}.json").exists()]
    if records:
        console.print("Prompt cache, as the API returned it:", highlight=False)
        for line in cache_measurement(records):
            console.print(f"  {line}", highlight=False, markup=False)


REHEARSAL_OUT = Path("build/rehearsal")
"""Where a rehearsal records and builds by default (``build/`` is git-ignored)."""


@app.command("record")
def record_command(
    *,
    plan: Annotated[Path, typer.Option(help="The recording plan.")] = PLAN,
    only: Annotated[list[str] | None, typer.Option(help="Record only these sessions (repeatable).")] = None,
    session_cap: Annotated[
        float | None, typer.Option(help="Spend cap per session, USD (default: the plan's).")
    ] = None,
    total_cap: Annotated[
        float | None, typer.Option(help="Spend cap for the whole run, USD (default: the plan's).")
    ] = None,
    dry_run: Annotated[bool, typer.Option(help="Plan and estimate every session; call no model.")] = False,
    report: Annotated[
        Path | None, typer.Option(help="Also write the plan and its cost as Markdown here (with --dry-run).")
    ] = None,
    yes: Annotated[
        bool, typer.Option(help="Answer the spend question with yes (it is still printed).")
    ] = False,
    api_key: Annotated[
        bool,
        typer.Option(
            "--api-key",
            help="Allow the run to bill ANTHROPIC_API_KEY; without it a set key is refused and the run "
            "draws on the Claude Code login.",
        ),
    ] = False,
    rehearsal: Annotated[
        bool,
        typer.Option(
            help="Rehearse: record the plan on --model into --out, never the committed sessions, then run "
            "the follow-ups, store builds and acceptance on copies there and print the verdicts."
        ),
    ] = False,
    model: Annotated[
        str | None,
        typer.Option(
            help=f"With --rehearsal: the model to record on (default {REHEARSAL_MODEL}); "
            "a run uses the plan's."
        ),
    ] = None,
    out: Annotated[Path, typer.Option(help="The rehearsal's scratch folder (git-ignored).")] = REHEARSAL_OUT,
    promote: Annotated[
        Path | None,
        typer.Option(
            help="Copy sessions recorded by a rehearsal in this folder into the committed sessions, as "
            "recorded (each keeps its model); use --only to choose them."
        ),
    ] = None,
    force: Annotated[
        bool, typer.Option(help="With --promote: copy a session that fails acceptance.")
    ] = False,
) -> None:
    """Record the plan's sessions with the model (costs money), within a per-session and a total cap.

    Prints every session with its expected cost, then the expected total, the caps and the hard
    maximum, and asks once before the first call. Sessions already recorded under today's prompt
    (on any allowed model) are skipped, so a stopped run resumes where it stopped. After recording
    it writes the people's approvals and commands into approvals.yaml (the store build applies and
    grades them), runs the acceptance checks, and prints the rebuild steps.

    ``--rehearsal`` records the same plan on a cheaper model into a scratch folder first and checks
    the whole chain there; ``--promote`` then copies the sessions worth keeping, and a normal run
    records only the rest.
    """
    if promote is not None:
        _promote(plan, promote, only=only, force=force)
        return
    if rehearsal:
        _rehearse(
            plan,
            model=model or REHEARSAL_MODEL,
            out=out,
            only=only,
            dry_run=dry_run,
            yes=yes,
            api_key=api_key,
        )
        return
    if model is not None:
        _fail(
            "record",
            "--model is for a rehearsal",
            "a run records on the plan's model: set it in recordings.yaml",
        )
    try:
        loaded = load_plan(plan)
        run = record_plan(
            loaded,
            root=REPO_ROOT,
            sessions=SESSIONS,
            session_cap=session_cap or loaded.session_cap_usd,
            total_cap=total_cap or loaded.total_cap_usd,
            only=only,
            dry_run=dry_run,
            consent=lambda r: _consent(r, model=loaded.model, yes=yes, api_key=api_key),
            say=lambda line: console.print(line, highlight=False, markup=False, soft_wrap=True),
            catalog=Catalog.load(QUERIES),
        )
    except PlanError as exc:
        _fail("record", str(exc), "fix recordings.yaml or the stores, then run again with --dry-run")
    if report is not None:
        report.write_text(report_markdown(run, loaded, listing_chars=run.listing_chars), encoding="utf-8")
        console.print(f"wrote {report}", highlight=False)
    if dry_run or not run.recorded:
        return
    console.print(f"Recorded {len(run.recorded)} sessions for ${run.spent:.2f}.", highlight=False)
    if run.not_started:
        console.print(f"Not started (total cap): {', '.join(run.not_started)}", highlight=False)
    _after_recording(loaded, run.recorded)


def _say(line: str) -> None:
    console.print(line, highlight=False, markup=False, soft_wrap=True)


def _rehearse(
    plan: Path, *, model: str, out: Path, only: list[str] | None, dry_run: bool, yes: bool, api_key: bool
) -> None:
    try:
        rehearsed = rehearse(
            load_plan(plan),
            out=out,
            model=model,
            root=REPO_ROOT,
            catalog=Catalog.load(QUERIES),
            say=_say,
            consent=lambda r: _consent(r, model=model, yes=yes, api_key=api_key),
            only=only,
            dry_run=dry_run,
            campus=load_scenario(),
        )
    except PlanError as exc:
        _fail("rehearsal", str(exc), "choose another --out, or remove the sessions recorded on another model")
    if not rehearsed.chained:
        return
    for line in render_rehearsal(rehearsed):
        _say(line)
    if not rehearsed.pipeline_ok:
        raise typer.Exit(1)


def _promote(plan: Path, source: Path, *, only: list[str] | None, force: bool) -> None:
    loaded = load_plan(plan)
    try:
        lines = promote(
            loaded,
            source=source,
            sessions=SESSIONS,
            only=only,
            force=force,
            root=REPO_ROOT,
            catalog=Catalog.load(QUERIES),
        )
    except PlanError as exc:
        _fail("promote", str(exc), "rehearse first: barid agent record --rehearsal")
    for line in lines:
        _say(line)
    promoted = [line.split()[1] for line in lines if line.startswith("promoted ")]
    if promoted:
        _after_recording(loaded, promoted)
    if any(line.startswith("refused ") for line in lines):
        raise typer.Exit(1)


def _after_recording(loaded: Plan, recorded: list[str]) -> None:
    """Write the follow-ups once every graded session is in, check the new sessions, print the rebuild."""
    have = {p.stem for p in SESSIONS.glob("*.json")}
    if all(s.id in have for s in loaded.sessions if any(step.graded for step in s.after)):
        try:
            approvals = write_follow_ups(loaded, SESSIONS, APPROVALS, root=REPO_ROOT)
        except PlanError as exc:
            _fail("approvals", str(exc), "record that session again, alone, once agreed")
        console.print(
            f"approvals.yaml: {len(approvals.approvals)} approvals, {len(approvals.commands)} commands",
            highlight=False,
        )
    failed = _show_verdicts(
        accept(loaded, sessions=SESSIONS, root=REPO_ROOT, catalog=Catalog.load(QUERIES), only=recorded)
    )
    _show_cache(recorded)
    console.print("Then rebuild:\n  " + "\n  ".join(REBUILD), highlight=False, markup=False)
    if failed:
        raise typer.Exit(1)


@app.command("accept")
def accept_command(
    *,
    plan: Annotated[Path, typer.Option(help="The recording plan.")] = PLAN,
    only: Annotated[list[str] | None, typer.Option(help="Check only these sessions (repeatable).")] = None,
    built: Annotated[
        bool, typer.Option(help="Also check the judgments in the plan's stores that carry them.")
    ] = True,
) -> None:
    """Run the acceptance checks on the recorded sessions (no model); exit 1 if any fails."""
    loaded = load_plan(plan)
    stores = {s.store: REPO_ROOT / s.store for s in loaded.sessions} if built else None
    verdicts = accept(
        loaded, sessions=SESSIONS, root=REPO_ROOT, catalog=Catalog.load(QUERIES), only=only, built=stores
    )
    failed = _show_verdicts(verdicts)
    _show_cache([v.session for v in verdicts])
    if failed:
        raise typer.Exit(1)


@app.command("ship-ledger")
def ship_ledger_command(
    store: Annotated[
        list[Path] | None,
        typer.Option(help="Store to ship into (repeatable; default: the snapshot and the 2026 campus)."),
    ] = None,
) -> None:
    """Replace the stores' agent ledger with the packaged sessions' judgments and approvals (no model)."""
    _ship_all(store or list(CAMPUS_STORES))


@app.command("eval")
def eval_command(
    *,
    store: Annotated[
        Path | None,
        typer.Option(help="Replay every session on this store instead of the one it was recorded on."),
    ] = None,
    out: Annotated[Path, typer.Option(help="Report folder.")] = REPORTS,
) -> None:
    """Score the recorded sessions against the planted scenarios by replay; writes eval.{json,md}.

    No model is called: `barid agent record` records the sessions first.
    """
    _evaluate(store, out)


# --- The inbox and the audit ----------------------------------------------------------------------------

inbox_app = typer.Typer(add_completion=False, no_args_is_help=True)
audit_app = typer.Typer(add_completion=False, no_args_is_help=True)
app.add_typer(inbox_app, name="inbox", help="The inbox: list the cards, preview and apply commands.")
app.add_typer(audit_app, name="audit", help="Verify the hash-chained ledger; refresh the decisions clone.")

CommandStore = Annotated[
    Path, typer.Option(help="Folder store the command is applied to; a .rl bundle is read only by --preview.")
]
RoleOption = Annotated[str, typer.Option(help="The role that acts, never a person's name.")]
AtOption = Annotated[str | None, typer.Option(help="When, as an instant with an offset (default: now).")]
IdOption = Annotated[str | None, typer.Option("--id", help="Command id (default: derived from its content).")]
PreviewOption = Annotated[
    bool, typer.Option("--preview", help="Show what would change and the graph diff; write nothing.")
]
ReasonOption = Annotated[str | None, typer.Option(help="Why, in free text.")]


def _fail(what: str, why: str, todo: str, *, code: int = 1) -> NoReturn:
    """Three lines, as every Barid error reads: what failed, why, and what to do."""
    fail(what, why, todo, code=code)


@contextmanager
def _command_store(store: Path, *, preview_only: bool) -> Generator[relate.Connection]:
    """A writable connection: a scratch copy of a bundle for a preview, else the folder store itself."""
    if not store.exists():
        _fail(f"no store at {store}", "the path does not exist", "build it with `barid stores build`", code=3)
    if store.suffix != ".rl" or not preview_only:
        db = _harness(store, write=True)
        try:
            yield db
        finally:
            db.close()
        return
    with tempfile.TemporaryDirectory(prefix="barid-preview-") as scratch:
        copy = Path(scratch) / store.name
        shutil.copyfile(store, copy)
        db = relate.connect(str(copy))
        try:
            yield db
        finally:
            db.close()


def _issue(store: Path, data: dict[str, Any], *, preview_only: bool) -> None:
    """Preview or apply one command given as its JSON object; a judgment id names its card."""
    catalog = Catalog.load(QUERIES)
    data = {k: v for k, v in data.items() if v is not None}
    data.setdefault("at", dt.datetime.now(dt.UTC).astimezone().isoformat(timespec="seconds"))
    data.setdefault("id", f"cmd-{data.get('kind')}-{digest(data).removeprefix('sha256:')[:12]}")
    with _command_store(store, preview_only=preview_only) as db:
        try:
            if str(data.get("target", "")).startswith("J-"):
                data["target"] = card_for(db, str(data["target"]))
            command = parse(data)
            outcome = preview(db, catalog, command) if preview_only else apply(db, catalog, command)
        except CommandError as exc:
            _fail(f"{data.get('kind')} {data.get('target')} was not applied", str(exc), _NEXT_STEP)
    if isinstance(outcome, Preview):
        console.print(outcome.text(), highlight=False)
        for change in outcome.changes:
            console.print("\n".join(change.lines()), style="dim", highlight=False)
        if outcome.refused:
            raise typer.Exit(1)
        return
    event = outcome.event
    console.print(
        f"{command.kind} {command.target}: applied; ledger {event.id} {event.hash}", highlight=False
    )
    if outcome.follow_up is not None:
        console.print("Expected use: this note would suppress the next card with a reason. Edit it, save it")
        console.print("as a .json file and run `barid agent inbox apply <file>`:")
        console.print_json(json.dumps(outcome.follow_up.payload()))


_NEXT_STEP = (
    "Check the card's state with `barid agent inbox list`, then fix the command or pick another card."
)


@inbox_app.command("list")
def inbox_list_command(
    store: StoreOption = CAMPUS_BUNDLE,
    building: Annotated[str | None, typer.Option(help="Only this building's cards.")] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Print the cards as JSON.")] = False,
) -> None:
    """The inbox in rank order: electricity in kWh first, then why, what to do and what approval does."""
    if not store.exists():
        _fail(f"no store at {store}", "the path does not exist", "build it with `barid stores build`", code=3)
    db = _harness(store, write=False)
    try:
        cards = read_cards(db, Catalog.load(QUERIES), building=building)
    finally:
        db.close()
    if as_json:
        console.print_json(json.dumps(cards, default=str))
        return
    render_inbox(console, cards)


@inbox_app.command("approve")
def inbox_approve_command(
    card: Annotated[str, typer.Argument(help="Card id (C-...) or the judgment id that explains it.")],
    *,
    store: CommandStore,
    role: RoleOption = "facility-manager",
    at: AtOption = None,
    command_id: IdOption = None,
    reason: ReasonOption = None,
    work_order: Annotated[str | None, typer.Option(help="Another work order than the card's.")] = None,
    action: Annotated[str | None, typer.Option(help="What a new work order carries out.")] = None,
    preview_only: PreviewOption = False,
) -> None:
    """Approve the card's recommended action: its work order is authorised and measured."""
    data = {"kind": "approve", "target": card, "role": role, "at": at, "id": command_id, "reason": reason}
    _issue(store, data | {"work_order": work_order, "action": action}, preview_only=preview_only)


@inbox_app.command("dismiss")
def inbox_dismiss_command(
    card: Annotated[str, typer.Argument(help="Card id (C-...) or the judgment id that explains it.")],
    *,
    store: CommandStore,
    reason_code: Annotated[str, typer.Option(help=f"One of: {', '.join(REASON_CODES)}.")],
    role: RoleOption = "facility-manager",
    at: AtOption = None,
    command_id: IdOption = None,
    reason: ReasonOption = None,
    preview_only: PreviewOption = False,
) -> None:
    """Dismiss the card with a reason from the pick-list; expected use prefills a note."""
    data = {"kind": "dismiss", "target": card, "role": role, "at": at, "id": command_id, "reason": reason}
    _issue(store, data | {"reason_code": reason_code}, preview_only=preview_only)


@inbox_app.command("withdraw")
def inbox_withdraw_command(
    card: Annotated[str, typer.Argument(help="An approved card's id.")],
    *,
    store: CommandStore,
    reason: Annotated[str, typer.Option(help="Why the approval is undone.")],
    role: RoleOption = "facility-manager",
    at: AtOption = None,
    command_id: IdOption = None,
    preview_only: PreviewOption = False,
) -> None:
    """Undo an approval: a withdrawal supersedes it, and both stay in the graph."""
    data = {"kind": "withdraw", "target": card, "role": role, "at": at, "id": command_id, "reason": reason}
    _issue(store, data, preview_only=preview_only)


@inbox_app.command("note")
def inbox_note_command(
    card: Annotated[str, typer.Argument(help="Card id (C-...) the note is written from.")],
    *,
    store: CommandStore,
    reason: Annotated[str, typer.Option(help="The note's text.")],
    scope: Annotated[str, typer.Option(help="site, building, zone or unit.")],
    kind: Annotated[
        str, typer.Option(help="note, expect (expected use) or confirm (a real fault).")
    ] = "note",
    review_at: Annotated[str | None, typer.Option(help="Date it asks 'still true?', YYYY-MM-DD.")] = None,
    valid_to: Annotated[str | None, typer.Option(help="When it stops being in force.")] = None,
    rule: Annotated[list[str] | None, typer.Option(help="A rule it silences; repeat for more.")] = None,
    role: RoleOption = "facility-manager",
    at: AtOption = None,
    command_id: IdOption = None,
    preview_only: PreviewOption = False,
) -> None:
    """Write a note about the card's entity, in force until an end or a review date."""
    data = {"kind": kind, "target": card, "role": role, "at": at, "id": command_id, "reason": reason}
    data |= {"scope": scope, "review_at": review_at, "valid_to": valid_to, "rule_ids": rule or None}
    _issue(store, data, preview_only=preview_only)


@inbox_app.command("retract")
def inbox_retract_command(
    note: Annotated[str, typer.Argument(help="The note's id (F-...).")],
    *,
    store: CommandStore,
    reason: Annotated[str, typer.Option(help="Why the note no longer holds.")],
    role: RoleOption = "facility-manager",
    at: AtOption = None,
    command_id: IdOption = None,
    preview_only: PreviewOption = False,
) -> None:
    """Retract a note: it closes and stays in the graph; a card it suppressed opens again."""
    data = {"kind": "retract", "target": note, "role": role, "at": at, "id": command_id, "reason": reason}
    _issue(store, data, preview_only=preview_only)


@inbox_app.command("apply")
def inbox_apply_command(
    files: Annotated[list[Path], typer.Argument(help="Command JSON files, applied in order.")],
    *,
    store: CommandStore,
    preview_only: PreviewOption = False,
) -> None:
    """Apply command files (queries/contract/command.schema.json), as the browser's queue does."""
    for path in files:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            _fail(f"cannot read the command {path}", str(exc), "Pass a command JSON file.", code=3)
        _issue(store, dict(data), preview_only=preview_only)


@audit_app.command("decisions")
def audit_decisions_command(
    stores: Annotated[
        list[Path] | None, typer.Argument(help="Stores to clone (default: the campus and the hotel).")
    ] = None,
    out: Annotated[Path, typer.Option(help="Where the clones go, one folder per site.")] = DECISIONS,
) -> None:
    """Refresh the decisions clone: each store's decision subgraph in the json codec, for `git diff`."""
    for store in stores or [CAMPUS_BUNDLE, HOTEL_BUNDLE]:
        if not store.exists():
            _fail(
                f"no store at {store}",
                "the path does not exist",
                "build it with `barid stores build`",
                code=3,
            )
        target = clone_decisions(store, out)
        console.print(f"cloned the decisions of {store} to {target}", highlight=False)


@audit_app.command("pack")
def audit_pack_command(
    site: Annotated[
        str, typer.Argument(help="The site's store: a committed store id (qa-doh-hotel) or a path.")
    ],
    out: Annotated[
        Path | None, typer.Option(help="The pack to write (default: <store id>.audit.tar here).")
    ] = None,
) -> None:
    """Write a site's audit pack: its decisions and their proof as one tar a third party can check.

    The pack holds the hash chain, the judgments with their evidence digests, the cards and
    decisions, the work orders with their frozen M&V plans and outcomes, the rules, the store's
    fingerprint and every file's SHA-256, as a Relate store in the open json codec.
    """
    store = Path(site) if Path(site).exists() else REPO_ROOT / "stores" / f"{site}.rl"
    if not store.exists():
        _fail(
            f"no store {site}",
            "it is neither a path nor a committed store id",
            "build it with `barid stores build`",
            code=3,
        )
    target = out or Path(pack_name(store.name.removesuffix(".rl")))
    try:
        pack = build_pack(store, target)
    except PackError as exc:
        _fail(f"cannot pack {store}", str(exc), "Check that the relate CLI is installed (make relate).")
    summary = pack.summary()
    console.print(
        f"wrote {target} ({pack.bytes / 1e3:.0f} kB): {summary['events']} ledger events, "
        f"head {summary['head']}; store fingerprint {summary['store_fingerprint']}",
        highlight=False,
        soft_wrap=True,
    )


def _verify_pack(pack: Path, stores: list[Path]) -> None:
    if len(stores) > 1:
        _fail(
            "give one store with --pack",
            "a pack comes from one store",
            "Name the store the pack was made from.",
            code=2,
        )
    if not pack.is_file():
        _fail(
            f"no pack at {pack}", "the path is not a file", "Make one with `barid audit pack <site>`.", code=3
        )
    checks = verify_pack(pack, store=stores[0] if stores else None)
    for check in checks:
        mark = "ok  " if check.ok else "[red]FAIL[/red]"
        console.print(f"{mark} {check.name:<8} {check.detail}", highlight=False, soft_wrap=True)
    if not all(check.ok for check in checks):
        raise typer.Exit(1)


@audit_app.command("verify")
def audit_verify_command(
    stores: Annotated[
        list[Path] | None,
        typer.Argument(
            help="Stores to verify (default: every store with a ledger); with --pack, the pack's store."
        ),
    ] = None,
    pack: Annotated[
        Path | None,
        typer.Option("--pack", help="Verify an audit pack on its own: files, graph, chain and claims."),
    ] = None,
    as_json: JsonOption = False,
) -> None:
    """Recompute each store's ledger chain from its genesis; name the first event that breaks it.

    With ``--pack``, check an audit pack instead, and the store's fingerprint when it is given.
    """
    if pack is not None:
        _verify_pack(pack, stores or [])
        return
    failed = 0
    results: list[dict[str, Any]] = []
    for store in stores or list(LEDGER_STORES):
        if not store.exists():
            _fail(
                f"no store at {store}",
                "the path does not exist",
                "build it with `barid stores build`",
                code=3,
            )
        db = relate.connect(str(store), read_only=True)
        try:
            verdict = verify(db)
        finally:
            db.close()
        results.append(
            {
                "store": str(store),
                "ok": verdict.ok,
                "events": verdict.events,
                "head": None if verdict.head is None else verdict.head.hash,
                "published_head": verdict.published,
                "first_bad": verdict.first_bad,
                "problem": verdict.problem,
            }
        )
        if as_json:
            failed += not verdict.ok
            continue
        if not verdict.ok:
            failed += 1
            console.print(f"[red]FAIL[/red] {store}: first bad event {verdict.first_bad}: {verdict.problem}")
            continue
        if verdict.head is None:
            console.print(f"ok {store}: no ledger events")
            continue
        last = verdict.head
        published = {
            None: "no published head (Bundle.ledger_head)",
            last.hash: "the published head is the head",
        }.get(verdict.published, "the published head is an earlier event")
        console.print(
            f"ok {store}: {verdict.events} events, head {last.id} {last.hash}; {published}", highlight=False
        )
    if as_json:
        emit_json(results)
    if failed:
        raise typer.Exit(1)
