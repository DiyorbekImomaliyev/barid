#!/usr/bin/env bash
# Make sure the pinned Relate CLI is on this machine: install it, signature-verified, only when
# the one on PATH is missing or is not the pinned release.
#
#   scripts/ensure-relate.sh        (installs to ~/.local/bin; add that folder to PATH)
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
export PATH="$HOME/.local/bin:$PATH"

pinned="$(sed -n 's/^VERSION="v\(.*\)"$/\1/p' scripts/install-relate.sh)"
if command -v relate >/dev/null && relate --version 2>/dev/null | head -1 | grep -qF "$pinned"; then
  echo "relate already installed: $(relate --version | head -1)"
else
  scripts/install-relate.sh
fi
