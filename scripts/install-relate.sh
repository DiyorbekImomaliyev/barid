#!/usr/bin/env bash
# Install a pinned, verified Relate CLI.
#
#   scripts/install-relate.sh [install-dir]        (default: ~/.local/bin)
#
# Verification chain: SHA256SUMS is checked against its SSH signature using the pinned
# Relate release key, then the binary is checked against SHA256SUMS. Nothing is executed
# before both checks pass. Telemetry is disabled after install.
set -euo pipefail

VERSION="v1.4.0"
RELEASE_KEY="ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHgv/GHY5mtv/HopH/J/T7KrTT7eOVFEG2ueT4iRKwbK"
BASE="https://github.com/relatedb/relate/releases/download/${VERSION}"
DEST="${1:-$HOME/.local/bin}"

case "$(uname -s)-$(uname -m)" in
  Darwin-arm64) ASSET="relate-darwin-arm64" ;;
  Darwin-x86_64) ASSET="relate-darwin-amd64" ;;
  Linux-x86_64) ASSET="relate-linux-amd64" ;;
  Linux-aarch64 | Linux-arm64) ASSET="relate-linux-arm64" ;;
  *) echo "unsupported platform: $(uname -s)-$(uname -m)" >&2; exit 1 ;;
esac

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

for file in "$ASSET" SHA256SUMS SHA256SUMS.sig; do
  curl -sSfL --retry 3 -o "$WORK/$file" "$BASE/$file"
done

echo "relate-release ${RELEASE_KEY}" > "$WORK/allowed_signers"
ssh-keygen -Y verify -f "$WORK/allowed_signers" -I relate-release -n relate-release \
  -s "$WORK/SHA256SUMS.sig" < "$WORK/SHA256SUMS" >/dev/null
grep -q "^# relate-release-version: ${VERSION}$" "$WORK/SHA256SUMS"

expected="$(awk -v a="$ASSET" '$2 == a || $2 == "*"a {print $1}' "$WORK/SHA256SUMS")"
if command -v sha256sum >/dev/null; then
  actual="$(sha256sum "$WORK/$ASSET" | awk '{print $1}')"
else
  actual="$(shasum -a 256 "$WORK/$ASSET" | awk '{print $1}')"
fi
if [[ -z "$expected" || "$expected" != "$actual" ]]; then
  echo "checksum mismatch for $ASSET" >&2
  exit 1
fi

mkdir -p "$DEST"
install -m 0755 "$WORK/$ASSET" "$DEST/relate"
DO_NOT_TRACK=1 "$DEST/relate" telemetry off >/dev/null 2>&1 || true
echo "installed $("$DEST/relate" --version | head -1) to $DEST/relate (signature and checksum verified)"
