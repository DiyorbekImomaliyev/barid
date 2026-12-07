"""Write the generated tables of docs/data-model.md from the schema source, so the page cannot drift.

The sources, and what each one decides:

* ``src/barid/schema/vocabulary.py``: every node label and relationship type of a site store,
  their groups (the comment above each block) and the Brick class of each Brick-mapped label.
* ``src/barid/schema/graph_type.cypher``: the properties Relate enforces on each label, their
  types, which are keys or required, and the endpoints of each relationship type with one pair.
* ``queries/checks/undeclared_endpoints.cypher``: the allowed pairs of the relationship types
  that join several pairs, which the graph type cannot declare and the check enforces instead.
* ``src/barid/schema/schema.cypher``: the range, full-text and vector indexes.
* ``src/barid/schema/portfolio_graph_type.cypher`` and ``barid.schema.portfolio``: the portfolio
  store's labels and relationship types.
* ``queries/checks/``: the graph invariants, by id and title.

Each generated table sits between ``<!-- BEGIN GENERATED: <name> -->`` and
``<!-- END GENERATED: <name> -->`` in the page; the text around them is written by hand.
``tests/test_docs_architecture.py`` fails when the page and a fresh render differ.

Usage: uv run python scripts/data_model_tables.py [--check]
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

from barid.catalog import Catalog
from barid.schema import SCHEMA_VERSION, split_statements
from barid.schema import vocabulary as vocabulary_module
from barid.schema.portfolio import PortfolioLabel, PortfolioRel
from barid.schema.vocabulary import BRICK_CLASS, Label

REPO = Path(__file__).resolve().parents[1]
PAGE = REPO / "docs" / "data-model.md"
ENDPOINT_CHECK = REPO / "queries" / "checks" / "undeclared_endpoints.cypher"
PREFIXES = {"https://brickschema.org/schema/Brick#": "brick:", "https://barid.dev/schema#": "barid:"}
ANY = "any node"


@dataclass
class Prop:
    name: str
    type: str
    required: bool
    key: bool


@dataclass
class Edge:
    """The allowed pairs of one relationship type, and what enforces them."""

    type: str
    sources: list[str]
    targets: list[str] | None  # None: any node
    props: list[Prop] = field(default_factory=list)
    enforced_by: str = ""


@dataclass
class GraphType:
    labels: dict[str, list[Prop]]
    edges: dict[str, Edge]


# --- parsing -------------------------------------------------------------------------------------


def _split_top(text: str) -> list[str]:
    """Split on commas outside braces, brackets and parentheses."""
    parts: list[str] = []
    depth, start = 0, 0
    for i, char in enumerate(text):
        if char in "{[(":
            depth += 1
        elif char in "}])":
            depth -= 1
        elif char == "," and depth == 0:
            parts.append(text[start:i].strip())
            start = i + 1
    parts.append(text[start:].strip())
    return [part for part in parts if part]


def _props(text: str) -> list[Prop]:
    props: list[Prop] = []
    for part in _split_top(text):
        name, _, rest = (piece.strip() for piece in part.partition("::"))
        key = rest.endswith("IS KEY")
        rest = rest.removesuffix("IS KEY").strip()
        required = key or rest.endswith("NOT NULL")
        type_ = rest.removesuffix("NOT NULL").strip() if required and not key else rest
        props.append(Prop(name, type_, required, key))
    return props


_NODE = re.compile(r"^\((\w+):(\w+)\s*=>\s*\{(.*)\}\)$", re.DOTALL)
_EDGE = re.compile(r"^\((\w+)\)-\[:(\w+)(?:\s*=>\s*\{(.*)\})?\]->\((\w+)\)$", re.DOTALL)


def parse_graph_type(text: str) -> GraphType:
    """Read the labels, properties and declared endpoints of one ``ALTER CURRENT GRAPH TYPE SET``."""
    (statement,) = split_statements(text)
    body = statement[statement.index("{") + 1 : statement.rindex("}")]
    variables: dict[str, str] = {}
    labels: dict[str, list[Prop]] = {}
    edges: dict[str, Edge] = {}
    for element in _split_top(body):
        if node := _NODE.match(element):
            variable, label, props = node.groups()
            variables[variable] = label
            labels[label] = _props(props)
        elif edge := _EDGE.match(element):
            source, type_, props, target = edge.groups()
            edges[type_] = Edge(
                type_,
                [variables[source]],
                [variables[target]],
                _props(props) if props else [],
                "graph type",
            )
        else:  # pragma: no cover - a new element form must be taught here first
            raise ValueError(f"unrecognised graph type element: {element!r}")
    return GraphType(labels, edges)


def _list_expr(expr: str, names: dict[str, list[str]]) -> list[str] | None:
    expr = expr.strip()
    if expr == "null":
        return None
    out: list[str] = []
    for term in (term.strip() for term in expr.split("+")):
        out += re.findall(r"'(\w+)'", term) if term.startswith("[") else names[term]
    return out


def parse_endpoint_check(text: str) -> dict[str, Edge]:
    """Read the allowed pairs that ``check_undeclared_endpoints`` enforces."""
    body = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("//"))
    names = {
        name: re.findall(r"'(\w+)'", items) for items, name in re.findall(r"(\[[^\]]*\])\s+AS\s+(\w+)", body)
    }
    pairs = re.findall(r"(\w+):\s*\{sources:\s*([^}]*?),\s*targets:\s*([^}]*?)\}", body)
    edges: dict[str, Edge] = {}
    for type_, sources, targets in pairs:
        edges[type_] = Edge(type_, _list_expr(sources, names) or [], _list_expr(targets, names), [], "check")
    return edges


@dataclass
class Member:
    name: str
    value: str
    note: str


def vocabulary_groups(enum_name: str) -> list[tuple[str, list[Member]]]:
    """The members of ``Label`` or ``Rel`` in source order, grouped by the comment above each block."""
    source = Path(vocabulary_module.__file__).read_text("utf-8")
    block = source.split(f"class {enum_name}(StrEnum):", 1)[1]
    block = block.split("\nclass ", 1)[0].split("\n\n\n", 1)[0]
    groups: list[tuple[str, list[Member]]] = []
    for line in block.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            title = re.split(r"[:(]", stripped[2:], maxsplit=1)[0].strip()
            groups.append((title, []))
        elif member := re.match(r'(\w+) = "(\w+)"(?:\s*#\s*(.*))?$', stripped):
            name, value, note = member.groups()
            groups[-1][1].append(Member(name, value, (note or "").strip()))
    return groups


def site_graph_type() -> GraphType:
    return parse_graph_type(resources.files("barid.schema").joinpath("graph_type.cypher").read_text("utf-8"))


def portfolio_graph_type() -> GraphType:
    text = resources.files("barid.schema").joinpath("portfolio_graph_type.cypher").read_text("utf-8")
    return parse_graph_type(text)


def site_edges() -> dict[str, Edge]:
    """Every site relationship type with its allowed pairs: declared, checked, or only stated."""
    edges = parse_endpoint_check(ENDPOINT_CHECK.read_text("utf-8"))
    edges.update(site_graph_type().edges)
    for _, members in vocabulary_groups("Rel"):
        for member in members:
            if member.value not in edges:
                edges[member.value] = Edge(member.value, [], [], [], "")
    return edges


# --- rendering -----------------------------------------------------------------------------------


def _cell(text: str) -> str:
    """Text made safe for a Markdown table cell."""
    return text.replace("|", "\\|")


def _code(items: list[str]) -> str:
    return ", ".join(f"`{item}`" for item in items)


def _brick(label: str) -> str:
    try:
        iri = BRICK_CLASS[Label(label)]
    except (KeyError, ValueError):
        return ""
    for prefix, short in PREFIXES.items():
        iri = iri.replace(prefix, short)
    return f"`{iri}`"


def _required(props: list[Prop]) -> str:
    return ", ".join(f"`{p.name} :: {p.type}`" + (" (key)" if p.key else "") for p in props if p.required)


def _typed(props: list[Prop]) -> str:
    """Relationship properties as the graph type declares them."""
    return ", ".join(f"`{p.name} :: {p.type}{' NOT NULL' if p.required else ''}`" for p in props)


def _optional(props: list[Prop]) -> str:
    return _code([p.name for p in props if not p.required])


def _ends(names: list[str] | None) -> str:
    return ANY if names is None else " or ".join(f"`{name}`" for name in names)


def labels_table() -> str:
    declared = site_graph_type().labels
    out: list[str] = []
    for title, members in vocabulary_groups("Label"):
        out += [f"**{title}**", "", "| Label | Brick class | Required | Other declared properties | Note |"]
        out.append("|---|---|---|---|---|")
        for m in members:
            props = declared.get(m.value)
            required = _required(props) if props is not None else "not in the graph type"
            other = _optional(props) if props is not None else ""
            out.append(f"| `{m.value}` | {_brick(m.value)} | {required} | {other} | {_cell(m.note)} |")
        out.append("")
    return "\n".join(out).rstrip()


def relationships_table() -> str:
    edges = site_edges()
    enforced = {
        "graph type": "graph type",
        "check": "check `undeclared_endpoints`",
        "": "not enforced: stated in `vocabulary.py`",
    }
    out: list[str] = []
    for title, members in vocabulary_groups("Rel"):
        out += [
            f"**{title}**",
            "",
            "| Type | From | To | Properties | Enforced by |",
            "|---|---|---|---|---|",
        ]
        for m in members:
            edge = edges[m.value]
            if edge.enforced_by:
                ends = f"{_ends(edge.sources)} | {_ends(edge.targets)}"
            else:  # only the comment in vocabulary.py states the pair
                source, _, target = m.note.partition("->")
                ends = f"{_cell(source.strip())} | {_cell(target.strip())}"
            out.append(f"| `{m.value}` | {ends} | {_typed(edge.props)} | {enforced[edge.enforced_by]} |")
        out.append("")
    return "\n".join(out).rstrip()


_RANGE = re.compile(r"CREATE INDEX (\w+) IF NOT EXISTS FOR \(\w+:(\w+)\) ON \(\w+\.(\w+)\)")
_FULLTEXT = re.compile(r"CREATE FULLTEXT INDEX (\w+) IF NOT EXISTS FOR \(\w+:(\w+)\) ON EACH \[([^\]]*)\]")
_VECTOR = re.compile(
    r"CREATE VECTOR INDEX (\w+) IF NOT EXISTS\s+FOR \(\w+:(\w+)\) ON \w+\.(\w+)(?: WITH \[([^\]]*)\])?"
)


def _short(fields: str) -> list[str]:
    return [item.strip().split(".", 1)[1] for item in fields.split(",") if item.strip()]


def indexes_table() -> str:
    text = resources.files("barid.schema").joinpath("schema.cypher").read_text("utf-8")
    out = ["| Index | Kind | On | Options |", "|---|---|---|---|"]
    for statement in split_statements(text):
        flat = " ".join(statement.split())
        if match := _RANGE.match(flat):
            name, label, prop = match.groups()
            out.append(f"| `{name}` | range | `{label}.{prop}` | |")
        elif match := _FULLTEXT.match(flat):
            name, label, fields = match.groups()
            analyzer = re.search(r"`fulltext.analyzer`:\s*'([\w-]+)'", flat)
            options = f"analyzer `{analyzer.group(1)}`" if analyzer else "default analyzer"
            out.append(
                f"| `{name}` | full-text | {_code([f'{label}.{p}' for p in _short(fields)])} | {options} |"
            )
        elif match := _VECTOR.match(flat):
            name, label, prop, filters = match.groups()
            dims = re.search(r"`vector.dimensions`:\s*(\d+)", flat)
            similarity = re.search(r"`vector.similarity_function`:\s*'(\w+)'", flat)
            options = (
                f"{dims.group(1) if dims else '?'} dimensions, {similarity.group(1) if similarity else '?'}"
            )
            if filters:
                options += f"; filter on {_code(_short(filters))}"
            out.append(f"| `{name}` | vector | `{label}.{prop}` | {options} |")
        else:  # pragma: no cover - a new index form must be taught here first
            raise ValueError(f"unrecognised index statement: {flat!r}")
    return "\n".join(out)


def portfolio_labels_table() -> str:
    graph = portfolio_graph_type()
    own = {str(label) for label in PortfolioLabel}
    out = ["| Label | Only in the portfolio | Required | Other declared properties |", "|---|---|---|---|"]
    for label, props in graph.labels.items():
        out.append(
            f"| `{label}` | {'yes' if label in own else ''} | {_required(props)} | {_optional(props)} |"
        )
    return "\n".join(out)


def portfolio_relationships_table() -> str:
    graph = portfolio_graph_type()
    own = {str(rel) for rel in PortfolioRel}
    out = ["| Type | From | To | Properties | Only in the portfolio |", "|---|---|---|---|---|"]
    for edge in graph.edges.values():
        only = "yes" if edge.type in own else ""
        ends = f"{_ends(edge.sources)} | {_ends(edge.targets)}"
        out.append(f"| `{edge.type}` | {ends} | {_typed(edge.props)} | {only} |")
    return "\n".join(out)


def checks_table() -> str:
    checks = Catalog.load(REPO / "queries").of_kind("checks")
    out = ["| Check | Invariant |", "|---|---|"]
    for check in sorted(checks, key=lambda query: query.id):
        name = check.id.removeprefix("check_")
        out.append(f"| [`{name}`](../queries/checks/{check.path.name}) | {_cell(check.title)} |")
    return "\n".join(out)


def version_line() -> str:
    return f"Schema version: **{SCHEMA_VERSION}** (`barid.schema.SCHEMA_VERSION`; `barid version` prints it)."


TABLES = {
    "version": version_line,
    "labels": labels_table,
    "relationships": relationships_table,
    "indexes": indexes_table,
    "portfolio-labels": portfolio_labels_table,
    "portfolio-relationships": portfolio_relationships_table,
    "checks": checks_table,
}
"""Each generated block of the page, by its marker name."""


def render(page: str) -> str:
    """The page with every generated block replaced by a fresh render."""
    for name, table in TABLES.items():
        pattern = re.compile(
            rf"(<!-- BEGIN GENERATED: {re.escape(name)} -->\n).*?(<!-- END GENERATED: {re.escape(name)} -->)",
            re.DOTALL,
        )
        match = pattern.search(page)
        if match is None:
            raise ValueError(f"docs/data-model.md has no generated block named {name!r}")
        page = page[: match.end(1)] + table() + "\n" + page[match.start(2) :]
    return page


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").strip().split("\n")[0])
    parser.add_argument("--check", action="store_true", help="exit 1 when the page differs from the schema")
    args = parser.parse_args(argv)
    page = PAGE.read_text("utf-8")
    fresh = render(page)
    if args.check:
        if fresh != page:
            print(
                "docs/data-model.md differs from the schema: run scripts/data_model_tables.py",
                file=sys.stderr,
            )
            return 1
        return 0
    PAGE.write_text(fresh, "utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
