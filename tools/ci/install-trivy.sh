#!/usr/bin/env bash
# Install a pinned Trivy release, verified against a checksum recorded here (I3, 012 S3).
# The checksum is pinned in this file rather than read from the same release, so a tampered
# release fails the install instead of passing it. To upgrade: change both lines, in one commit.
set -euo pipefail

TRIVY_VERSION="0.77.0"
TRIVY_SHA256="c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6" # Linux-64bit

dest="${1:-$HOME/.local/bin}"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

tarball="trivy_${TRIVY_VERSION}_Linux-64bit.tar.gz"
curl -fsSL -o "$tmp/$tarball" \
  "https://github.com/aquasecurity/trivy/releases/download/v${TRIVY_VERSION}/${tarball}"
echo "${TRIVY_SHA256}  $tmp/$tarball" | sha256sum -c -
tar -xzf "$tmp/$tarball" -C "$tmp" trivy
mkdir -p "$dest"
install -m 0755 "$tmp/trivy" "$dest/trivy"
"$dest/trivy" --version | head -1
