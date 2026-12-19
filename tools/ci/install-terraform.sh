#!/usr/bin/env bash
# Install a pinned Terraform release, verified against a checksum recorded here (ADR-0017).
# The checksum is pinned in this file rather than read from the same release, so a tampered
# release fails the install instead of passing it. To upgrade: change both lines, in one commit.
set -euo pipefail

TERRAFORM_VERSION="1.17.3"
TERRAFORM_SHA256="c020da3e2b9e6ab1484119034bfe4233aa2b1669fc10e2455edded020ccd0510" # linux_amd64

dest="${1:-$HOME/.local/bin}"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

zip="terraform_${TERRAFORM_VERSION}_linux_amd64.zip"
curl -fsSL -o "$tmp/$zip" "https://releases.hashicorp.com/terraform/${TERRAFORM_VERSION}/${zip}"
echo "${TERRAFORM_SHA256}  $tmp/$zip" | sha256sum -c -
python3 -c "import sys, zipfile; zipfile.ZipFile(sys.argv[1]).extract('terraform', sys.argv[2])" \
  "$tmp/$zip" "$tmp"
mkdir -p "$dest"
install -m 0755 "$tmp/terraform" "$dest/terraform"
CHECKPOINT_DISABLE=1 "$dest/terraform" version | head -1
