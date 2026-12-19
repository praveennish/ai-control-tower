#!/usr/bin/env bash
# Install a pinned k6 release, verified against a checksum recorded here (ADR-0028, 012 S5).
# The checksum is pinned in this file rather than read from the same release, so a tampered
# release fails the install instead of passing it. To upgrade: change both lines, in one commit.
set -euo pipefail

K6_VERSION="2.4.0"
K6_SHA256="5a5ecf23529ccf93135bc7e5b0c1cd5126ecf5f2672e22eed1556a0ab74abb87" # linux-amd64

dest="${1:-$HOME/.local/bin}"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

tarball="k6-v${K6_VERSION}-linux-amd64.tar.gz"
curl -fsSL -o "$tmp/$tarball" \
  "https://github.com/grafana/k6/releases/download/v${K6_VERSION}/${tarball}"
echo "${K6_SHA256}  $tmp/$tarball" | sha256sum -c -
tar -xzf "$tmp/$tarball" -C "$tmp"
mkdir -p "$dest"
install -m 0755 "$tmp/k6-v${K6_VERSION}-linux-amd64/k6" "$dest/k6"
"$dest/k6" version
