"""The ``barid`` command line as a user meets it: lazy loading, help, JSON, exit codes, consent.

Everything runs offline: the paid path is stopped by a stand-in for the model call, and no test
reads a network or a credential.
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import typer
import typer.main
from typer.testing import CliRunner

from barid import consent
from barid.cli import _STAGES, LazyGroup, _LazyStage, app
from barid.cli_examples import EXAMPLES
from barid.errors import (
    CheckFailedError,
    MissingError,
    RefusedError,
    UsageError,
)

runner = CliRunner()
HEAVY = ("lightgbm", "sklearn", "scipy", "pvlib")


def _leaves(command: Any, path: str = "barid") -> Iterator[tuple[str, Any]]:
    if isinstance(command, _LazyStage):
        command = command.load()
    children = getattr(command, "commands", None)
    if not children:
        yield path, command
        return
    for name, child in children.items():
        yield from _leaves(child, f"{path} {name}")


LEAVES = dict(_leaves(typer.main.get_command(app)))


# --- lazy stage loading ------------------------------------------------------------------------


def _loaded_after(*args: str) -> dict[str, Any]:
    code = (
        "import json, sys\n"
        "from barid.cli import app\n"
        f"try:\n    app(args={list(args)!r}, standalone_mode=False)\n"
        "except SystemExit:\n    pass\n"
        "stages = sorted(\n"
        "    m for m in sys.modules if m.startswith('barid.') and m.endswith('.cli') and m != 'barid.cli'\n"
        ")\n"
        f"heavy = [m for m in {HEAVY!r} if m in sys.modules]\n"
        "print(json.dumps({'heavy': heavy, 'stages': stages}))\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=120
    )
    return json.loads(done.stdout.splitlines()[-1])


@pytest.mark.parametrize("args", [["--version"], ["-h"], ["version"], ["stores", "-h"], ["catalog"]])
def test_start_up_does_not_import_the_analytics_libraries(args: list[str]) -> None:
    loaded = _loaded_after(*args)
    assert loaded["heavy"] == []


@pytest.mark.parametrize("args", [["--version"], ["-h"], ["version"]])
def test_start_up_loads_no_stage(args: list[str]) -> None:
    assert _loaded_after(*args)["stages"] == []


def test_one_stage_loads_only_itself() -> None:
    assert _loaded_after("data", "-h")["stages"] == ["barid.data.cli"]


def test_every_stage_resolves_and_is_listed_with_a_summary() -> None:
    top = runner.invoke(app, ["-h"])
    assert top.exit_code == 0
    for name, (_module, _attr, summary) in _STAGES.items():
        assert re.search(rf"\b{name}\b", top.output), name
        assert summary.split(";")[0].split(":")[0][:20] in top.output.replace("\n", " ").replace("│", " ")
        assert runner.invoke(app, [name, "-h"]).exit_code == 0, name


# --- -h, summaries and examples ------------------------------------------------------------------


def test_the_command_tree_is_what_the_stage_table_says() -> None:
    names = {path.split()[1] for path in LEAVES}
    assert set(_STAGES) <= names
    assert len(LEAVES) > 50


@pytest.mark.parametrize("path", sorted(LEAVES))
def test_every_command_has_a_summary_and_an_example_in_h(path: str) -> None:
    result = runner.invoke(app, [*path.split()[1:], "-h"])
    assert result.exit_code == 0, result.output
    command = LEAVES[path]
    assert (command.help or "").strip(), f"{path} has no help text"
    assert "Example: barid" in result.output.replace("\n", " "), f"{path} has no example"


@pytest.mark.parametrize("path", sorted(EXAMPLES))
def test_each_example_names_a_real_command_and_real_options(path: str) -> None:
    assert path in LEAVES, f"{path} is not a command"
    example = shlex.split(EXAMPLES[path])
    assert example[0] == "barid"
    known = {opt for param in LEAVES[path].params for opt in (*param.opts, *param.secondary_opts)}
    assert example[1 : 1 + len(path.split()) - 1] == path.split()[1:]
    for token in example[len(path.split()) :]:
        if token.startswith("--"):
            assert token in known, f"{token} is not an option of {path}"


def test_h_works_at_every_level_and_help_stays_available() -> None:
    assert runner.invoke(app, ["agent", "inbox", "-h"]).exit_code == 0
    assert runner.invoke(app, ["agent", "--help"]).exit_code == 0


# --- --version and --json -----------------------------------------------------------------------


def test_version_flag_names_the_package_schema_and_relate() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    first, second = result.stdout.splitlines()
    assert re.fullmatch(r"barid \S+ \(schema \d+\.\d+\.\d+\)", first)
    assert second.startswith("relate engine ") and "relate CLI " in second


def test_version_command_keeps_its_line_and_has_a_json_form() -> None:
    assert re.fullmatch(r"barid \S+ \(schema \S+\)\n", runner.invoke(app, ["version"]).stdout)
    data = json.loads(runner.invoke(app, ["version", "--json"]).stdout)
    assert set(data) == {"barid", "schema", "relate_engine", "relate_cli"}


def test_catalog_json_has_stable_keys() -> None:
    rows = json.loads(runner.invoke(app, ["catalog", "--json"]).stdout)
    assert rows and all(set(row) == {"kind", "id", "title"} for row in rows)
    checks = json.loads(runner.invoke(app, ["catalog", "--kind", "checks", "--json"]).stdout)
    assert checks and {row["kind"] for row in checks} == {"checks"}


def test_check_stores_json_with_no_bundles_is_an_empty_list(tmp_path: Path) -> None:
    result = runner.invoke(app, ["check-stores", "--stores", str(tmp_path), "--json"])
    assert result.exit_code == 0 and json.loads(result.stdout) == []


def test_check_stores_json_lists_one_row_per_store_and_check() -> None:
    result = runner.invoke(app, ["check-stores", "--json"])
    rows = json.loads(result.stdout)
    assert rows and all(set(row) == {"store", "check", "violations"} for row in rows)
    assert (result.exit_code == 0) == all(row["violations"] == 0 for row in rows)


def test_data_list_json_has_one_row_per_dataset() -> None:
    rows = json.loads(runner.invoke(app, ["data", "list", "--json"]).stdout)
    assert rows and all(
        set(row) == {"id", "title", "variant_on_disk", "files", "bytes", "licence"} for row in rows
    )


def test_stores_list_json_names_every_registered_store() -> None:
    rows = json.loads(runner.invoke(app, ["stores", "list", "--json"]).stdout)
    assert {row["id"] for row in rows} >= {"qa-doh-campus", "qa-doh-hotel"}
    assert all(set(row) == {"id", "bundle", "bytes", "licence", "title"} for row in rows)


def test_agent_findings_json_has_the_session_and_its_findings() -> None:
    data = json.loads(runner.invoke(app, ["agent", "findings", "s1", "--json"]).stdout)
    assert set(data) == {"session", "as_of", "findings"} and data["session"] == "s1"
    assert data["findings"]
    assert all(set(f) == {"finding", "digest", "saving", "proposes", "claim"} for f in data["findings"])


def test_audit_verify_json_reports_each_committed_ledger() -> None:
    result = runner.invoke(app, ["audit", "verify", "--json"])
    rows = json.loads(result.stdout)
    keys = {"store", "ok", "events", "head", "published_head", "first_bad", "problem"}
    assert rows and all(set(row) == keys for row in rows)
    assert (result.exit_code == 0) == all(row["ok"] for row in rows)


def test_a_missing_store_is_exit_3_with_three_lines() -> None:
    result = runner.invoke(app, ["audit", "verify", "no/such/store.rl"])
    assert result.exit_code == 3
    assert len(result.stderr.strip().splitlines()) == 3 and result.stderr.startswith("error: no store at")


# --- exit codes and three-line errors ---------------------------------------------------------


def _failing_app(error: BaseException) -> typer.Typer:
    failing = typer.Typer(cls=LazyGroup, add_completion=False)

    @failing.command()
    def boom() -> None:
        raise error

    @failing.command()
    def fine() -> None:
        typer.echo("ok")

    return failing


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (CheckFailedError("a check failed", "two rows broke it", "fix them"), 1),
        (UsageError("bad combination", "both are set", "pass one"), 2),
        (MissingError("no store", "the bundle is missing", "run barid stores build"), 3),
        (RefusedError("not agreed", "you said no", "pass --yes"), 4),
    ],
)
def test_each_error_class_has_its_exit_code_and_three_lines(error: Any, code: int) -> None:
    result = runner.invoke(_failing_app(error), ["boom"])
    assert result.exit_code == code
    lines = result.stderr.strip().splitlines()
    assert len(lines) == 3
    assert lines[0].startswith("error: ") and lines[1].startswith("  why: ")
    assert lines[2].startswith("  next: ")
    assert "Traceback" not in result.output


def test_an_unexpected_error_is_three_lines_and_debug_shows_the_traceback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    failing = _failing_app(RuntimeError("the disk said no"))
    result = runner.invoke(failing, ["boom"])
    assert result.exit_code == 1
    assert result.stderr.splitlines()[0] == "error: RuntimeError: the disk said no"
    assert len(result.stderr.strip().splitlines()) == 3
    monkeypatch.setenv("BARID_DEBUG", "1")
    debug = runner.invoke(failing, ["boom"])
    assert isinstance(debug.exception, RuntimeError)


def test_a_missing_optional_library_names_the_extra() -> None:
    result = runner.invoke(_failing_app(ModuleNotFoundError("no lightgbm", name="lightgbm")), ["boom"])
    assert result.exit_code == 3
    assert "uv sync --extra ml" in result.stderr


def test_usage_errors_exit_2() -> None:
    assert runner.invoke(app, ["no-such-command"]).exit_code == 2
    assert runner.invoke(app, ["catalog", "--no-such-option"]).exit_code == 2


def test_a_command_that_runs_cleanly_exits_0() -> None:
    result = runner.invoke(_failing_app(RuntimeError("unused")), ["fine"])
    assert result.exit_code == 0 and result.stdout == "ok\n"


# --- paid-call consent ---------------------------------------------------------------------------


@pytest.fixture
def paid(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Stand in for the model: a login that works and a session that records that it was reached."""
    from barid.agent import runner as agent_runner  # noqa: PLC0415

    reached: list[str] = []

    async def fake(question: str, **_: Any) -> None:
        reached.append(question)
        raise RuntimeError("stopped before the model")

    monkeypatch.setattr(agent_runner, "auth_status", lambda: True)
    monkeypatch.setattr(agent_runner, "run_session", fake)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    return reached


def test_ask_with_no_credentials_explains_in_three_lines(monkeypatch: pytest.MonkeyPatch) -> None:
    from barid.agent import runner as agent_runner  # noqa: PLC0415

    monkeypatch.setattr(agent_runner, "auth_status", lambda: False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    result = runner.invoke(app, ["agent", "ask", "Is anything wrong?", "--yes"])
    assert result.exit_code == 3
    lines = result.stderr.strip().splitlines()
    assert len(lines) == 3 and "ANTHROPIC_API_KEY" in lines[2] and "barid demo" in lines[2]
    assert "Traceback" not in result.output


def test_ask_without_a_terminal_and_without_yes_is_refused_and_shows_the_cost(
    paid: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from barid.agent.settings import MODEL_ENV  # noqa: PLC0415

    monkeypatch.setenv(MODEL_ENV, "claude-sonnet-5-5")  # the model the committed sessions were recorded on
    result = runner.invoke(app, ["agent", "ask", "Is anything wrong?"])
    assert result.exit_code == 4
    assert "model     claude-sonnet-5-5" in result.stderr
    assert re.search(r"expected  about \$0\.\d\d", result.stderr)
    assert "maximum   $3.00" in result.stderr
    assert "--yes" in result.stderr
    assert paid == []


def test_ask_with_yes_goes_ahead(paid: list[str]) -> None:
    result = runner.invoke(app, ["agent", "ask", "Is anything wrong?", "--yes", "--budget", "1.5"])
    assert paid == ["Is anything wrong?"]
    assert "maximum   $1.50" in result.stderr and "Agreed with --yes" in result.stderr
    assert result.exit_code == 1  # the stand-in stops the run, which is reported in three lines
    assert result.stderr.strip().splitlines()[-3].startswith("error: RuntimeError")


@pytest.mark.parametrize(("answer", "goes_ahead"), [("y\n", True), ("n\n", False), ("\n", False)])
def test_ask_asks_on_a_terminal(
    monkeypatch: pytest.MonkeyPatch, paid: list[str], answer: str, goes_ahead: bool
) -> None:
    monkeypatch.setattr(consent, "_interactive", lambda: True)
    result = runner.invoke(app, ["agent", "ask", "Why?"], input=answer)
    assert bool(paid) is goes_ahead
    assert (result.exit_code == 4) is (not goes_ahead)


def test_an_api_key_in_the_environment_counts_as_credentials(
    monkeypatch: pytest.MonkeyPatch, paid: list[str]
) -> None:
    from barid.agent import runner as agent_runner  # noqa: PLC0415

    monkeypatch.setattr(agent_runner, "auth_status", lambda: False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "set-for-the-test")
    result = runner.invoke(app, ["agent", "ask", "Why?", "--yes"])
    assert paid == ["Why?"], result.output


def test_a_model_outside_the_allow_list_is_a_usage_error(
    monkeypatch: pytest.MonkeyPatch, paid: list[str]
) -> None:
    monkeypatch.setenv("BARID_AGENT_MODEL", "gpt-17")
    result = runner.invoke(app, ["agent", "ask", "Why?", "--yes"])
    assert result.exit_code == 2 and "BARID_AGENT_MODEL" in result.stderr and paid == []


def test_the_cost_block_has_the_model_the_expected_and_the_maximum() -> None:
    call = consent.PaidCall(model="m", sessions=3, max_usd=3.0, expected_usd=0.4, basis="median of 6")
    text = "\n".join(call.lines())
    assert "m" in text and "about $1.20 (median of 6)" in text and "maximum   $9.00" in text
    unknown = consent.PaidCall(model="m", max_usd=1.0)
    assert "no recorded figure" in "\n".join(unknown.lines())


def test_a_single_command_registers_lazily_from_a_module_attribute(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(_STAGES, "probe", ("barid.cli", "version", "A probe summary."))
    listing = runner.invoke(app, ["-h"]).output
    assert "probe" in listing and "A probe summary." in listing
    assert set(json.loads(runner.invoke(app, ["probe", "--json"]).stdout)) >= {"barid", "schema"}


@pytest.mark.parametrize("args", [["catalog", "--bogus"], ["stores", "build", "--into", "x"], ["no-such"]])
def test_the_process_exits_2_on_a_usage_error(args: list[str]) -> None:
    """The process itself, as the ``barid`` script starts it: Click's exit code reaches the shell."""
    code = "import sys; from barid.cli import app; app()"
    done = subprocess.run(
        [sys.executable, "-c", code, *args], capture_output=True, text=True, check=False, timeout=120
    )
    assert done.returncode == 2
