#!/usr/bin/env bash
# Write the cloud environment's secrets to SSM Parameter Store (ADR-0022, UC-0 step 1).
# Never through Terraform, so no secret ever reaches Terraform state, git or an image.
#
#   scripts/secrets.sh            create the secrets (refuses if they exist)
#   scripts/secrets.sh --rotate   replace them all (restart the instance afterwards)
#
# Run on the owner's machine with AWS credentials for the target account. Writes:
#   /act/runtime/<NAME>  read by the instance at boot: signing key, service tokens, database and
#                        Grafana passwords, UI session secret and password hashes, Anthropic key
#   /act/demo/<NAME>     the UI demo passwords, for people; the instance can't read them
set -euo pipefail

REGION="${AWS_REGION:-me-central-1}"
ROTATE="${1:-}"
cd "$(dirname "$0")/.."

command -v aws >/dev/null || { echo "needs the AWS CLI" >&2; exit 1; }
command -v uv >/dev/null || { echo "needs uv (make setup)" >&2; exit 1; }

existing=$(aws ssm get-parameters-by-path --region "$REGION" --path /act/runtime/ \
  --query 'length(Parameters)' --output text)
if [ "$existing" != "0" ] && [ "$ROTATE" != "--rotate" ]; then
  echo "SSM already holds $existing secrets under /act/runtime/. Use --rotate to replace them." >&2
  exit 1
fi

put() { # name value path
  aws ssm put-parameter --region "$REGION" --name "$3/$1" --value "$2" \
    --type SecureString --overwrite --no-cli-pager >/dev/null
  echo "  $3/$1"
}

echo "Generating secrets and writing them to SSM in $REGION:"
# The same generators as `make dev-secrets`, so local and cloud secrets have one definition.
while IFS='=' read -r name value; do
  case "$name" in
    "" | \#*) ;;
    UI_DEMO_PASSWORD_*) put "$name" "$value" /act/demo ;;
    *) put "$name" "$value" /act/runtime ;;
  esac
done < <(uv run --quiet --isolated --no-dev --package control-tower python -m act_control_tower dev-secrets
         uv run --quiet --isolated --no-dev --package ui python -m act_ui dev-secrets)

# The Anthropic key is only needed for the test and demo profiles (dev uses the mock).
read -r -s -p "Anthropic API key (Enter to skip; needed only for test and demo): " anthropic
echo
if [ -n "$anthropic" ]; then
  put ANTHROPIC_API_KEY "$anthropic" /act/runtime
fi

echo "Done. Demo logins: aws ssm get-parameters-by-path --region $REGION --path /act/demo/ --with-decryption"
