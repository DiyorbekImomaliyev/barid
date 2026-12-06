"""Model cards whose figures are read from report files, never typed.

A card (``docs/model-cards/<model>.md``) writes a figure as its text followed by a binding comment::

    53.8<!--=reports/fl/results.json#temporal.fedavg.cv_rmse.mean:.1f-->

The comment names a file, a path inside it and a format. :func:`fill` rewrites the text before each
comment from the file, so a regenerated report updates its cards with one command; :func:`check` finds
every figure that is wrong, unbound or without its source on the same line.

* ``.json`` sources: a dotted path (``temporal.fedavg.cv_rmse.mean``); a list is entered with a selector
  ``rows[model~savings baseline&slice=all sites]`` (``=`` equal, ``~`` contains, ``&`` joins), which must
  match exactly one item, or with an index (``own_pair_sensitivity.0``).
* any other source: the number assigned to a name (``SMALL_SLICE = 30``) in a code or config file.

A figure is a number in running text that is not a year, an ISO date, an identifier part or
``Guideline 14``. Text in code spans, code fences, links and comments is not scanned.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from barid.paths import repo_root

__all__ = ["BINDING", "REQUIRED_SECTIONS", "check", "fill", "main", "resolve"]

BINDING = re.compile(
    r"(?P<text>[-+]?\d+(?:,\d{3})*(?:\.\d+)?)<!--=(?P<src>[^#>]+)#(?P<key>[^:>]+)(?::(?P<fmt>[^>]*))?-->"
)
REQUIRED_SECTIONS = (
    "Model details",
    "Intended use",
    "Data",
    "Method",
    "Metrics",
    "Slices",
    "Failure cases",
    "Privacy",
    "Leakage checks",
    "Reproduce",
)
_FIGURE = re.compile(r"(?<![\w./#-])\d+(?:,\d{3})*(?:\.\d+)?(?![\w/-]|\.\d)")
_ALLOWED_BEFORE = re.compile(r"(Guideline|ASHRAE|IPMVP|Option|Table|Annex)\s*$")
_YEAR = re.compile(r"(19|20)\d\d")
_COMMENT = re.compile(r"<!--.*?-->")
_CODE_SPAN = re.compile(r"`[^`]*`")
_LINK_TARGET = re.compile(r"\]\([^)]*\)")


def _select(items: Sequence[Any], selector: str) -> Any:
    wanted = [part for part in selector.split("&") if part]
    matches = []
    for item in items:
        ok = True
        for part in wanted:
            exact = "=" in part and ("~" not in part or part.index("=") < part.index("~"))
            key, value = part.split("=" if exact else "~", 1)
            actual = str(item.get(key, ""))
            ok = ok and (actual == value if exact else value in actual)
        if ok:
            matches.append(item)
    if len(matches) != 1:
        msg = f"selector [{selector}] matched {len(matches)} items, not 1"
        raise LookupError(msg)
    return matches[0]


def _walk(node: Any, key: str) -> Any:
    for raw in re.findall(r"[^.\[]+(?:\[[^\]]*\])?", key):
        name, _, selector = raw.partition("[")
        if name:
            node = node[int(name)] if isinstance(node, list) else node[name]
        if selector:
            node = _select(node, selector.rstrip("]"))
    return node


def resolve(root: Path, source: str, key: str) -> Any:
    """The value a binding points at."""
    path = root / source
    if path.suffix == ".json":
        return _walk(json.loads(path.read_text(encoding="utf-8")), key)
    found = re.search(
        rf"^\s*{re.escape(key)}(?:\s*:[^=\n]+)?\s*=\s*[\"']?(-?[0-9][0-9_.]*)",
        path.read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    if found is None:
        msg = f"{source}: no number assigned to {key}"
        raise LookupError(msg)
    text = found.group(1).replace("_", "")
    return float(text) if "." in text else int(text)


def _format(value: Any, spec: str | None) -> str:
    return format(value, spec) if spec else str(value)


def fill(text: str, root: Path | None = None) -> str:
    """The card with the text before every binding rewritten from its source."""
    base = root or repo_root()

    def replace(match: re.Match[str]) -> str:
        value = resolve(base, match["src"], match["key"])
        return f"{_format(value, match['fmt'])}{match.group(0)[len(match['text']) :]}"

    return BINDING.sub(replace, text)


def _visible(line: str) -> str:
    return _COMMENT.sub("", line)


def _unbound_figures(line: str) -> list[str]:
    scanned = _LINK_TARGET.sub("]", _CODE_SPAN.sub("", _visible(line)))
    scanned = re.sub(r"^\s*(?:\d+\.|[-*])\s+", "", scanned)
    found = []
    for match in _FIGURE.finditer(scanned):
        token = match.group(0)
        if _YEAR.fullmatch(token) or _ALLOWED_BEFORE.search(scanned[: match.start()]):
            continue
        found.append(token)
    # a bound figure is also a match of the figure pattern: remove those before reporting
    bound = {m["text"] for m in BINDING.finditer(line)}
    return [t for t in found if t not in bound]


def check(text: str, root: Path | None = None) -> list[str]:
    """Every problem in a card: sections missing, figures wrong, unbound or without their source."""
    base = root or repo_root()
    problems: list[str] = []
    headings = {m.group(1).strip() for m in re.finditer(r"^## (.+)$", text, re.MULTILINE)}
    problems += [f"missing section: {s}" for s in REQUIRED_SECTIONS if s not in headings]
    for needle in ("Not for", "Data source:"):
        if needle not in text:
            problems.append(f"missing text: {needle}")
    if not re.search(r"Data source:.*\b(simulated|real)\b", text):
        problems.append("the data source line does not say simulated or real")
    in_fence = False
    for number, line in enumerate(text.splitlines(), start=1):
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence or line.startswith("#"):
            continue
        for match in BINDING.finditer(line):
            try:
                expected = _format(resolve(base, match["src"], match["key"]), match["fmt"])
            except (LookupError, KeyError, ValueError, FileNotFoundError) as error:
                problems.append(f"line {number}: {match['src']}#{match['key']} does not resolve ({error})")
                continue
            if expected != match["text"]:
                problems.append(f"line {number}: {match['text']} should be {expected} ({match['src']})")
            if match["src"] not in _visible(line):
                problems.append(f"line {number}: the source {match['src']} is not named on the line")
        problems += [f"line {number}: figure {t} has no source" for t in _unbound_figures(line)]
    return problems


def main(argv: Sequence[str] | None = None) -> int:
    """``python -m barid.stats.cards [--check]``: refill every card, or only report what is wrong."""
    args = list(sys.argv[1:] if argv is None else argv)
    folder = repo_root() / "docs" / "model-cards"
    failed = 0
    for path in sorted(folder.glob("*.md")):
        if path.name == "README.md":
            continue
        text = path.read_text(encoding="utf-8")
        if "--check" not in args:
            filled = fill(text)
            if filled != text:
                path.write_text(filled, encoding="utf-8")
                sys.stdout.write(f"updated {path.relative_to(repo_root())}\n")
            text = filled
        for problem in check(text):
            failed += 1
            sys.stdout.write(f"{path.name}: {problem}\n")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
