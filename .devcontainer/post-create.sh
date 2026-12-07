#!/usr/bin/env bash
# Runs once when the dev container is created: after it, `make demo` works with no further step.
# Versions are pinned here and in the repository (uv.lock, web/package-lock.json, the Relate release).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

UV_VERSION="0.13.7"

# The Relate installer verifies a signature with ssh-keygen.
command -v ssh-keygen >/dev/null || { sudo apt-get update -qq && sudo apt-get install -y -qq openssh-client; }

python3 -m pip install --quiet --user "uv==${UV_VERSION}"
export PATH="$HOME/.local/bin:$PATH"

scripts/ensure-relate.sh
# `make demo` needs the ml, domain and agent extras (the agent extra brings the MCP client the replay
# talks to Relate through); run `uv sync --all-extras` to also run the tests.
uv sync --locked --extra ml --extra domain --extra agent
(cd web && npm ci --no-audit --no-fund)

echo
echo "Ready. Start with:  make demo"
