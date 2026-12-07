#!/usr/bin/env bash
# Check that the committed browser bundles are what `make web-data` produces from the committed stores.
#
#   scripts/export-diff.sh
#
# The bundles under web/public/data are generated, then committed. This regenerates them, compares
# the result with the committed copy (git HEAD) and lists every file that differs, is missing or is
# extra. Your working copy of web/public/data is put back as it was, so the script is safe to run
# on a tree with edits. Exit codes: 0 same, 1 differences, 2 cannot run.
#
# Needs: git, make, tar, and the Python environment `make web-data` uses (uv).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
DATA="web/public/data"

command -v git >/dev/null || { echo "export-diff: git is required" >&2; exit 2; }
git rev-parse --is-inside-work-tree >/dev/null 2>&1 || { echo "export-diff: not a git checkout" >&2; exit 2; }
git ls-files --error-unmatch "$DATA/index.json" >/dev/null 2>&1 ||
  { echo "export-diff: $DATA is not committed; nothing to compare" >&2; exit 2; }

WORK="$(mktemp -d)"
restore() {
  # Put the working copy back, whatever happened.
  if [[ -d "$WORK/mine" ]]; then
    rm -rf "$DATA"
    cp -R "$WORK/mine" "$DATA"
  fi
  rm -rf "$WORK"
}
trap restore EXIT

mkdir -p "$WORK/committed"
git archive HEAD "$DATA" | tar -x -C "$WORK/committed"
cp -R "$DATA" "$WORK/mine"

echo "export-diff: regenerating with make web-data"
make web-data >"$WORK/make.log" 2>&1 || {
  echo "export-diff: make web-data failed; last lines:" >&2
  tail -n 20 "$WORK/make.log" >&2
  exit 2
}

if diff -rq "$WORK/committed/$DATA" "$DATA" >"$WORK/diff.txt"; then
  echo "export-diff: ok, $(find "$DATA" -type f | wc -l | tr -d ' ') files, none differ"
  exit 0
fi

echo "export-diff: the committed bundles are not what the committed stores produce:" >&2
sed -e "s#$WORK/committed/##g" "$WORK/diff.txt" >&2
echo "export-diff: run \`make web-data\` and commit the result (on its own, as a build commit)" >&2
exit 1
