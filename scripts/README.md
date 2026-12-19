# Scripts

| Script (Milestone 1) | Purpose |
|---|---|
| `secrets.sh` | Generates the cloud secrets and writes them to SSM Parameter Store: `/act/runtime/*` for the instance, `/act/demo/*` (UI demo passwords) for people. Never through Terraform (ADR-0022). Built in step 7a. |
| `leftovers.sh` | After `terraform destroy`, lists anything still tagged `project=ai-control-tower` (only the state bucket should remain; L5) |
| Seeding | The demo catalog is loaded with `act_control_tower seed-demo` (on the instance: `sudo act-compose exec control-tower python -m act_control_tower seed-demo`) |
