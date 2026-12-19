#!/usr/bin/env bash
# Supply-chain checks with Trivy (requirement I3, discussion 012 S3). Used by CI and `make scan`.
#
#   scan.sh deps                 dependency vulnerabilities (go.mod, uv.lock) and committed secrets
#   scan.sh config               misconfigurations in Dockerfiles (and Terraform, once it exists)
#   scan.sh image REF SBOM_FILE  vulnerabilities in a built image, and its CycloneDX SBOM
#
# The gate: fail on CRITICAL or HIGH vulnerabilities that have a fix available, on HIGH or
# CRITICAL misconfigurations, and on any secret. Accepted exceptions live in .trivyignore.yaml,
# each with a reason and an expiry date.
set -euo pipefail

cd "$(dirname "$0")/../.."
export TRIVY_SKIP_VERSION_CHECK=true TRIVY_DISABLE_TELEMETRY=true
trivy="${TRIVY:-trivy}"
common=(--quiet --exit-code 1 --severity HIGH,CRITICAL --ignorefile .trivyignore.yaml)

case "${1:-}" in
  deps)
    "$trivy" fs "${common[@]}" --scanners vuln,secret --ignore-unfixed \
      --skip-dirs .venv --skip-dirs "**/node_modules" --skip-files deploy/compose/.env .
    ;;
  config)
    "$trivy" config "${common[@]}" .
    ;;
  image)
    ref="${2:?image reference}" sbom="${3:?SBOM output file}"
    "$trivy" image "${common[@]}" --scanners vuln --ignore-unfixed "$ref"
    "$trivy" image --quiet --format cyclonedx --output "$sbom" "$ref"
    echo "SBOM written to $sbom ($(grep -o '"bom-ref"' "$sbom" | wc -l) components)"
    ;;
  *)
    echo "usage: $0 deps | config | image REF SBOM_FILE" >&2
    exit 2
    ;;
esac
