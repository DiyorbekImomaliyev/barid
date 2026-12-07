"""The architecture pack says only what the repository holds.

The pack is ``docs/architecture.md``, ``docs/data-model.md``, ``docs/ml-design.md``,
``docs/ai-design.md``, ``docs/threat-model.md`` and the decision records in ``docs/adr/``. A
design page that names a file, a test, a query, a label or a symbol that does not exist misleads
more than no page, so every such name is checked here, with no network and in seconds:

* every relative link and anchor resolves;
* every repository path, ``tests/...::test_name``, workflow, catalogue id and ``barid.*`` module
  named in a code span exists;
* every other identifier in a code span (a label, a relationship type, a class, a constant)
  appears in the code, and every ``:Label`` or ``:TYPE`` written with a colon is in a schema;
* the generated tables of the data model equal a fresh render of the schema, and every edge
  drawn in its diagrams is a pair the schema allows;
* the decision-record index lists every record, and every record states its status and how it
  is confirmed;
* every page opens with a sentence and ends with one "Next" link.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from functools import cache
from pathlib import Path
from types import ModuleType

import pytest

from barid.catalog import Catalog
from barid.schema.labels import NOT_ADDRESSABLE
from barid.schema.portfolio import PortfolioLabel, PortfolioRel
from barid.schema.vocabulary import Label, Rel

REPO = Path(__file__).resolve().parents[1]
DOCS = REPO / "docs"
ADR = DOCS / "adr"
DESIGN_PAGES = ("architecture.md", "data-model.md", "ml-design.md", "ai-design.md", "threat-model.md")
PAGES = [DOCS / name for name in DESIGN_PAGES] + sorted(ADR.glob("*.md"))
RECORDS = sorted(ADR.glob("[0-9][0-9][0-9][0-9]-*.md"))

TOP_LEVEL = ("src", "tests", "scripts", "queries", "docs", "reports", "web", "extensions", "stores", "deploy")
RUNTIME_PATHS = ("stores/work", "stores/live", "data/raw")
"""Folders a build or a run creates, which a checkout does not hold."""
CATALOGUE_PREFIXES = ("agent_", "fdd_", "fl_", "web_")
"""Prefixes only catalogue ids use: a name with one must be an entry in ``queries/``."""
SECOND_LABELS = {"GuestRoom": "Room", "Fault": "Finding", "Anomaly": "Finding", "DataGap": "Finding"}
"""The second label a node of each label always carries (checks guest_room_is_room, finding_has_label)."""
CORPUS_ROOTS = ("src", "scripts", "queries", "tests", "extensions", "deploy", "web/src", "web/e2e", ".github")
CORPUS_FILES = ("Makefile", "importlinter.toml", "pyproject.toml", "web/package.json", "web/vite.config.ts")
TEXT_SUFFIXES = {
    ".py",
    ".cypher",
    ".yaml",
    ".yml",
    ".toml",
    ".json",
    ".ts",
    ".tsx",
    ".sh",
    ".mjs",
    ".md",
    ".ttl",
}


def _tables() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "data_model_tables", REPO / "scripts" / "data_model_tables.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("data_model_tables", module)
    spec.loader.exec_module(module)
    return module


def _text(page: Path) -> str:
    return page.read_text("utf-8")


def _prose(text: str) -> str:
    """The page without its fenced blocks (diagrams and commands are checked on their own)."""
    return re.sub(r"^```.*?^```", "", text, flags=re.DOTALL | re.MULTILINE)


def _spans(text: str) -> list[str]:
    return [span.strip() for span in re.findall(r"`([^`\n]+)`", _prose(text))]


def _id(page: Path) -> str:
    return str(page.relative_to(REPO))


# --- the pages exist and have their shape ---------------------------------------------------------


def test_the_pack_is_there() -> None:
    missing = [name for name in DESIGN_PAGES if not (DOCS / name).is_file()]
    assert not missing, f"pages missing from docs/: {missing}"
    assert len(RECORDS) >= 25, "decision records 0001 to 0025 at least"


@pytest.mark.parametrize("name", DESIGN_PAGES)
def test_a_page_says_what_it_is_for_and_ends_with_next(name: str) -> None:
    text = _text(DOCS / name)
    lines = [line for line in text.splitlines() if line.strip()]
    assert lines[0].startswith("# "), "a page opens with its title"
    assert not lines[1].startswith(("#", "|", "-", "*", "```")), "then one sentence on what it is for"
    tail = text.rsplit("\n## ", 1)[1]
    assert tail.startswith("Next\n"), "the last section is Next"
    assert len(re.findall(r"\]\(", tail)) == 1, "Next has one link"


# --- links ----------------------------------------------------------------------------------------


def _slug(heading: str) -> str:
    """GitHub's anchor for a heading: lower case, punctuation dropped, spaces to hyphens."""
    text = re.sub(r"[`*_]", "", heading.strip().lower()) if "`" in heading else heading.strip().lower()
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


@cache
def _anchors(path: Path) -> frozenset[str]:
    seen: dict[str, int] = {}
    anchors: set[str] = set()
    for heading in re.findall(r"^#{1,6} (.+)$", _prose(path.read_text("utf-8")), flags=re.MULTILINE):
        slug = _slug(heading)
        count = seen.get(slug, 0)
        anchors.add(slug if count == 0 else f"{slug}-{count}")
        seen[slug] = count + 1
    return frozenset(anchors)


@pytest.mark.parametrize("page", PAGES, ids=_id)
def test_every_relative_link_and_anchor_resolves(page: Path) -> None:
    broken: list[str] = []
    for target in re.findall(r"\]\(([^)\s]+)\)", _prose(_text(page))):
        if re.match(r"^[a-z]+:", target):
            continue
        path, _, anchor = target.partition("#")
        resolved = (page.parent / path).resolve() if path else page
        if not resolved.exists() or (
            anchor and resolved.suffix == ".md" and anchor not in _anchors(resolved)
        ):
            broken.append(target)
    assert not broken, f"{_id(page)}: links that do not resolve: {broken}"


# --- names in code spans --------------------------------------------------------------------------


@cache
def _corpus() -> frozenset[str]:
    """Every identifier written anywhere in the code, the queries, the tests and the workflows."""
    words: set[str] = set()
    files = [REPO / name for name in CORPUS_FILES]
    for root in CORPUS_ROOTS:
        files += [
            p for p in (REPO / root).rglob("*") if p.suffix in TEXT_SUFFIXES and "node_modules" not in p.parts
        ]
    for path in files:
        if path.is_file():
            words.update(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", path.read_text("utf-8", errors="ignore")))
    return frozenset(words)


@cache
def _catalogue_ids() -> frozenset[str]:
    return frozenset(query.id for query in Catalog.load(REPO / "queries"))


@cache
def _schema_names() -> frozenset[str]:
    return frozenset({*map(str, Label), *map(str, Rel), *map(str, PortfolioLabel), *map(str, PortfolioRel)})


def _path_problem(span: str) -> str | None:
    if span.startswith(RUNTIME_PATHS) or any(char in span for char in "<>*{} $"):
        return None
    if re.fullmatch(r"[\w-]+\.yml", span):
        return None if (REPO / ".github" / "workflows" / span).is_file() else "no such workflow"
    if not span.startswith(tuple(f"{root}/" for root in (*TOP_LEVEL, ".github"))):
        return None
    path, _, test = span.partition("::")
    if not (REPO / path).exists():
        return "no such path"
    if test:
        source = (REPO / path).read_text("utf-8")
        for name in test.split("::"):
            if not re.search(
                rf"^\s*(?:async )?(?:def|class) {re.escape(name)}\b", source, flags=re.MULTILINE
            ):
                return f"{path} defines no {name}"
    return None


def _module_problem(span: str) -> str | None:
    """``barid.a.b.name``: the longest module prefix exists, and the rest is named in the code."""
    parts = span.split(".")
    for cut in range(len(parts), 1, -1):
        base = REPO / "src" / Path(*parts[:cut])
        if base.with_suffix(".py").is_file() or (base / "__init__.py").is_file():
            missing = [name for name in parts[cut:] if name not in _corpus()]
            return f"{'.'.join(missing)} is not in the code" if missing else None
    return "no such module"


def _name_problem(span: str) -> str | None:
    if span.startswith("barid."):
        return _module_problem(span)
    if span.startswith((":", "(", "[", "-[")):  # Cypher: (:GuestRoom:Room), [:DETECTED_BY]
        named = re.findall(r"(?<!:):(?!:)([A-Za-z_]\w*)", span)
        unknown = [name for name in named if name not in _schema_names()]
        return f":{unknown[0]} is in no schema" if unknown else None
    if not re.fullmatch(r"[A-Za-z_]\w*", span) or {span, f"check_{span}"} & _catalogue_ids():
        return None
    if span.startswith(CATALOGUE_PREFIXES) and span.islower():
        return "no such catalogue entry"
    return None if span in _corpus() else "not in the code"


@pytest.mark.parametrize("page", PAGES, ids=_id)
def test_every_name_in_a_code_span_exists(page: Path) -> None:
    problems: list[str] = []
    for span in _spans(_text(page)):
        problem = _path_problem(span) or _name_problem(span)
        if problem:
            problems.append(f"`{span}`: {problem}")
    assert not problems, f"{_id(page)}:\n" + "\n".join(problems)


@pytest.mark.parametrize("page", PAGES, ids=_id)
def test_every_check_named_in_prose_is_a_check(page: Path) -> None:
    checks = {
        query_id.removeprefix("check_") for query_id in _catalogue_ids() if query_id.startswith("check_")
    }
    named: list[str] = []
    for run in re.findall(r"\b[Cc]hecks? ((?:`\w+`(?:,? and |, | or )?)+)", _prose(_text(page))):
        named += re.findall(r"`(\w+)`", run)
    unknown = [name for name in named if name.removeprefix("check_") not in checks]
    assert not unknown, f"{_id(page)}: no such check: {unknown}"


# --- the data model -------------------------------------------------------------------------------


def test_the_data_model_tables_are_the_schema() -> None:
    page = _text(DOCS / "data-model.md")
    fresh = _tables().render(page)
    assert fresh == page, "docs/data-model.md is stale: run `uv run python scripts/data_model_tables.py`"


def _allowed_pairs(portfolio: bool) -> dict[str, tuple[set[str], set[str] | None]]:
    tables = _tables()
    if portfolio:
        edges = tables.portfolio_graph_type().edges
    else:
        edges = tables.site_edges()
        for _, members in tables.vocabulary_groups("Rel"):
            for member in members:  # a pair only stated in vocabulary.py still names two labels
                edge = edges[member.value]
                if not edge.enforced_by and "->" in member.note:
                    source, target = (side.strip() for side in member.note.split("->", 1))
                    edge.sources, edge.targets = [source], [target]
    return {t: (set(e.sources), None if e.targets is None else set(e.targets)) for t, e in edges.items()}


def _labels_of(label: str) -> set[str]:
    labels = {label, "Addressable"} if label not in {str(x) for x in NOT_ADDRESSABLE} else {label}
    if label in SECOND_LABELS:
        labels.add(SECOND_LABELS[label])
    return labels


def _diagrams() -> list[tuple[bool, list[str]]]:
    blocks = re.findall(r"```mermaid\n(.*?)```", _text(DOCS / "data-model.md"), flags=re.DOTALL)
    return [("%% graph: portfolio" in block, block.splitlines()) for block in blocks]


def test_every_edge_in_a_data_model_diagram_is_allowed() -> None:
    labels = _schema_names()
    wrong: list[str] = []
    diagrams = _diagrams()
    assert len(diagrams) >= 8, "one diagram per sub-graph"
    for portfolio, lines in diagrams:
        allowed = _allowed_pairs(portfolio)
        for line in lines:
            if also := re.fullmatch(r"\s*(\w+) -\. is also \.-> (\w+)\s*", line):
                source, target = also.groups()
                if target not in _labels_of(source) - {source}:
                    wrong.append(line.strip())
                continue
            edge = re.fullmatch(r"\s*(\w+) -- (\w+) --> (\w+)\s*", line)
            if edge is None:
                continue
            source, type_, target = edge.groups()
            sources, targets = allowed.get(type_, (set[str](), set[str]()))
            if (
                not {source, target} <= labels
                or not _labels_of(source) & sources
                or (targets is not None and not _labels_of(target) & targets)
            ):
                wrong.append(line.strip())
    assert not wrong, f"edges the schema does not allow: {wrong}"


# --- decision records -----------------------------------------------------------------------------


def test_the_index_lists_every_record_in_order() -> None:
    index = _text(ADR / "README.md")
    listed = re.findall(r"\]\((\d{4}-[\w-]+\.md)\)", index)
    assert listed == [record.name for record in RECORDS], "docs/adr/README.md lists every record, in order"


@pytest.mark.parametrize("record", RECORDS, ids=lambda record: record.name[:4])
def test_a_record_states_its_status_and_its_confirmation(record: Path) -> None:
    text = _text(record)
    status = re.search(r"^status: (.+)$", text, flags=re.MULTILINE) or re.search(
        r"^\*\*Status:\*\* (.+)$", text, flags=re.MULTILINE
    )
    assert status, f"{record.name} states no status"
    assert re.match(r"(accepted|proposed|rejected|deprecated|superseded by)", status.group(1).lower()), (
        status.group(1)
    )
    assert re.search(r"^#{2,3} Confirmation$", text, flags=re.MULTILINE), f"{record.name} has no Confirmation"
    number = record.name[:4]
    index_row = re.search(
        rf"^\|[^\n]*\({re.escape(record.name)}\)[^\n]*$", _text(ADR / "README.md"), re.MULTILINE
    )
    assert index_row and number in index_row.group(0)
