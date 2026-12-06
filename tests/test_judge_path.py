"""The release scripts: the README runner's parser and the judge path's catalogue picker."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType

import pytest

from barid.catalog import Catalog

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def _load(name: str, file: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / file)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


runner = _load("readme_runner", "readme-runner.py")
queries = _load("judge_queries", "judge_queries.py")

README = """\
# Title

<!-- readme-run -->
```bash
$ echo one
echo two
```

Text between.

<!-- readme-run: skip needs a model key -->

```bash
uv run barid agent ask "x"
```

```bash
echo unmarked
```

```mermaid
graph TD
```

- a list item

  <!-- readme-run -->
  ```sh
  echo nested
  ```
"""


def test_parse_finds_marked_skipped_and_unmarked_blocks(tmp_path: Path) -> None:
    path = tmp_path / "README.md"
    path.write_text(README, encoding="utf-8")
    blocks = runner.parse(path)
    assert [(b.marked, b.skip_reason) for b in blocks] == [
        (True, None),
        (True, "needs a model key"),
        (False, None),
        (True, None),
    ]
    assert blocks[0].body == "echo one\necho two"
    assert blocks[3].body == "echo nested"
    assert [b.runnable for b in blocks] == [True, False, False, True]


def test_a_marker_does_not_reach_past_other_text(tmp_path: Path) -> None:
    path = tmp_path / "README.md"
    path.write_text("<!-- readme-run -->\nSome prose.\n\n```bash\necho x\n```\n", encoding="utf-8")
    assert [b.marked for b in runner.parse(path)] == [False]


def test_main_runs_marked_blocks_and_fails_on_a_failing_one(tmp_path: Path) -> None:
    good = tmp_path / "good.md"
    good.write_text("<!-- readme-run -->\n```bash\ntrue\n```\n", encoding="utf-8")
    bad = tmp_path / "bad.md"
    bad.write_text("<!-- readme-run -->\n```bash\nfalse\n```\n", encoding="utf-8")
    assert runner.main([str(good), "--strict"]) == 0
    assert runner.main([str(bad)]) == 1


def test_strict_fails_on_an_unmarked_shell_block(tmp_path: Path) -> None:
    path = tmp_path / "r.md"
    path.write_text("<!-- readme-run -->\n```bash\ntrue\n```\n\n```bash\ntrue\n```\n", encoding="utf-8")
    assert runner.main([str(path)]) == 0
    assert runner.main([str(path), "--strict"]) == 1


def test_every_judge_query_kind_has_a_catalogue_entry_with_usable_parameters() -> None:
    catalog = Catalog.load(Path(__file__).resolve().parent.parent / "queries")
    for kind in queries.KINDS:
        found = queries.candidates(catalog, kind)
        assert found, f"no catalogue query of kind {kind}"
        usable: list[str] = []
        for query in found:
            try:
                queries.arguments(query)
            except LookupError:
                continue
            usable.append(query.id)
        assert usable, f"no {kind} query has parameters the judge path can fill"


@pytest.mark.parametrize("script", ["demo.sh", "judge-path.sh", "ensure-relate.sh"])
def test_shell_scripts_are_executable_and_strict(script: str) -> None:
    path = SCRIPTS / script
    assert path.stat().st_mode & 0o111, f"{script} is not executable"
    assert re.search(r"^set -euo pipefail$", path.read_text(encoding="utf-8"), re.MULTILINE)
