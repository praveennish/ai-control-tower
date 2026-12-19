#!/usr/bin/env bash
# After `terraform destroy`: list anything still tagged project=ai-control-tower (UC-0 step 6, L5).
# The bootstrap state bucket is expected to remain; anything else is a billable leftover.
set -euo pipefail
REGION="${AWS_REGION:-me-central-1}"
aws resourcegroupstaggingapi get-resources --region "$REGION" \
  --tag-filters Key=project,Values=ai-control-tower \
  --query 'ResourceTagMappingList[].ResourceARN' --output text | tr '\t' '\n' | sed '/^$/d' \
  | while read -r arn; do
      case "$arn" in
        arn:aws:s3:::act-tfstate-*) echo "kept (state bucket): $arn" ;;
        *) echo "LEFTOVER: $arn" ;;
      esac
    done
echo "Check done for $REGION. Any LEFTOVER line above is still billed; run terraform destroy again."
