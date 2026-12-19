# Scripts

| Script (Milestone 1) | Purpose |
|---|---|
| `secrets.sh` | Generates the cloud secrets and writes them to SSM Parameter Store: `/act/runtime/*` for the instance, `/act/demo/*` (UI demo passwords) for people. Never through Terraform (ADR-0022). Built in step 7a. |
| `seed.py` | Seeds the demo catalog through the Control Tower API (UC-0 step 5) |
