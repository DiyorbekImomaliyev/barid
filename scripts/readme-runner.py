#!/usr/bin/env python3
"""Run the shell commands of the README, so none of them can rot.

    python3 scripts/readme-runner.py [--fresh] [--list] [--strict] [--only N] [FILE ...]

A fenced shell block runs when the line above it (blank lines allowed) is a marker comment:

    <!-- readme-run -->                            run it
    <!-- readme-run: skip needs a model key -->    do not run it, and list it with its reason

Blocks run in file order, each in its own `bash -euo pipefail` shell started in the repository
root, so a block must not rely on the directory or the variables an earlier block left behind.
`--fresh` first clones the repository (committed files only) into a temporary folder and runs
there, which is the judge's view; otherwise the blocks run in the working tree.

A shell block (bash, sh, shell, console or no language that looks like a command) with no marker
is reported as unmarked; `--strict` turns that, and a README with no runnable block, into a
failure, so a new command cannot be added without deciding whether it runs. Lines that start
with `$ ` lose the prompt.

Exit status: 0 when every marked block passed, 1 when one failed (or, with --strict, was unmarked).
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TIMEOUT_S = 1800
SHELL_LANGUAGES = {"bash", "sh", "shell", "console", "zsh", ""}

_MARKER = re.compile(r"^\s*<!--\s*readme-run(?::\s*skip(?P<reason>[^>]*?))?\s*-->\s*$")
_FENCE = re.compile(r"^(?P<indent>\s*)(?P<fence>`{3,}|~{3,})\s*(?P<lang>[A-Za-z0-9_+-]*)\s*$")


@dataclass(frozen=True)
class Block:
    """One fenced block: where it is, what it holds and whether a marker says to run it."""

    file: Path
    line: int
    language: str
    body: str
    marked: bool
    skip_reason: str | None

    @property
    def runnable(self) -> bool:
        return self.marked and self.skip_reason is None

    @property
    def label(self) -> str:
        return f"{self.file.name}:{self.line}"


def parse(path: Path) -> list[Block]:
    """The shell blocks of a Markdown file, each with the marker above it if there is one."""
    lines = path.read_text(encoding="utf-8").splitlines()
    blocks: list[Block] = []
    marker: re.Match[str] | None = None
    i = 0
    while i < len(lines):
        line = lines[i]
        if found := _MARKER.match(line):
            marker = found
            i += 1
            continue
        fence = _FENCE.match(line)
        if fence is None:
            if line.strip():
                marker = None
            i += 1
            continue
        start, indent, closing = i + 1, fence["indent"], fence["fence"]
        body: list[str] = []
        i += 1
        while i < len(lines) and not lines[i].strip().startswith(closing):
            body.append(lines[i].removeprefix(indent))
            i += 1
        i += 1
        language = fence["lang"].lower()
        text = "\n".join(re.sub(r"^\$ ", "", b) for b in body)
        if marker is not None or (language in SHELL_LANGUAGES and _looks_like_commands(text, language)):
            reason = None
            if marker is not None and marker["reason"] is not None:
                reason = marker["reason"].strip(" :") or "marked skip"
            blocks.append(Block(path, start, language, text, marker is not None, reason))
        marker = None
    return blocks


def _looks_like_commands(text: str, language: str) -> bool:
    """A block with no language counts as shell only when its first word is a command, not prose or output."""
    if language:
        return True
    first = text.strip().splitlines()[0].split()[0] if text.strip() else ""
    return first in {"make", "uv", "git", "npm", "cd", "scripts/judge-path.sh", "relate", "curl", "docker"}


def run(block: Block, cwd: Path) -> tuple[bool, float]:
    """Run one block in its own shell; True when it exits 0."""
    env = {**os.environ, "DO_NOT_TRACK": "1", "RELATE_AGENT_MODE": "0"}
    env["PATH"] = f"{Path.home() / '.local' / 'bin'}{os.pathsep}{env['PATH']}"
    started = time.monotonic()
    try:
        done = subprocess.run(  # noqa: S603 - the commands are the README's own, run on purpose
            [shutil.which("bash") or "bash", "-euo", "pipefail", "-c", block.body],
            cwd=cwd,
            env=env,
            check=False,
            timeout=TIMEOUT_S,
        )
        ok = done.returncode == 0
    except subprocess.TimeoutExpired:
        ok = False
    return ok, time.monotonic() - started


def _first_line(block: Block) -> str:
    return block.body.strip().splitlines()[0] if block.body.strip() else ""


def _list(runnable: list[Block], skipped: list[Block], unmarked: list[Block]) -> None:
    for n, block in enumerate(runnable, 1):
        print(f"{n:>3}  run   {block.label}  {_first_line(block)}")
    for block in skipped:
        print(f"     skip  {block.label}  ({block.skip_reason})")
    for block in unmarked:
        print(f"     ?     {block.label}  unmarked: {_first_line(block)}")


def _run_all(runnable: list[Block], fresh: bool) -> list[tuple[Block, bool, float]]:
    """Run the blocks in order, in the working tree or a fresh clone; stop at the first failure."""
    workdir, scratch = ROOT, None
    if fresh:
        scratch = Path(tempfile.mkdtemp(prefix="barid-readme-"))
        workdir = scratch / "repo"
        subprocess.run(["git", "clone", "--quiet", str(ROOT), str(workdir)], check=True)  # noqa: S603, S607
    results: list[tuple[Block, bool, float]] = []
    try:
        for n, block in enumerate(runnable, 1):
            print(f"\n[{n}/{len(runnable)}] {block.label}: {_first_line(block)}", flush=True)
            ok, seconds = run(block, workdir)
            results.append((block, ok, seconds))
            if not ok:
                break
    finally:
        if scratch is not None:
            shutil.rmtree(scratch, ignore_errors=True)
    return results


def _table(results: list[tuple[Block, bool, float]], skipped: list[Block], unmarked: list[Block]) -> str:
    lines = ["| Block | Result | Seconds |", "| --- | --- | ---: |"]
    lines += [f"| {b.label} | {'passed' if ok else 'FAILED'} | {s:.0f} |" for b, ok, s in results]
    lines += [f"| {b.label} | skipped: {b.skip_reason} | |" for b in skipped]
    lines += [f"| {b.label} | unmarked shell block | |" for b in unmarked]
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("files", nargs="*", type=Path, help="Markdown files (default: README.md)")
    parser.add_argument("--fresh", action="store_true", help="clone the repository to a temp folder first")
    parser.add_argument("--list", action="store_true", help="list the blocks and stop")
    parser.add_argument("--strict", action="store_true", help="fail on unmarked shell blocks")
    parser.add_argument("--only", type=int, action="append", help="run only the Nth marked block (1-based)")
    args = parser.parse_args(argv)

    files = [f if f.is_absolute() else ROOT / f for f in (args.files or [Path("README.md")])]
    blocks = [b for f in files for b in parse(f)]
    unmarked = [b for b in blocks if not b.marked]
    skipped = [b for b in blocks if b.marked and b.skip_reason is not None]
    runnable = [b for b in blocks if b.runnable]
    if args.only:
        runnable = [b for n, b in enumerate(runnable, 1) if n in args.only]
    if args.list:
        _list(runnable, skipped, unmarked)
        return 0

    results = _run_all(runnable, args.fresh)
    table = _table(results, skipped, unmarked)
    print(f"\n{table}")
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(summary).open("a", encoding="utf-8") as handle:
            handle.write(f"### README commands\n\n{table}\n")

    problems = [
        (any(not ok for _, ok, _ in results), "a README command block failed"),
        (args.strict and bool(unmarked), f"{len(unmarked)} shell block(s) carry no readme-run marker"),
        (args.strict and not runnable, "no runnable block found: mark one with <!-- readme-run -->"),
    ]
    for failed, message in problems:
        if failed:
            print(f"\n{message}", file=sys.stderr)
    return int(any(failed for failed, _ in problems))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
