# ADR-0022: Secrets in SSM Parameter Store, never in Terraform state

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-09 | security | [UC-0](../hld/uc-00-environment-lifecycle.md) |

## Context

Terraform state stores resource attributes in plain text, including secret values it creates. Images are public.

## Decision

Secrets (Anthropic key, service token, Ed25519 signing key) are written to **SSM SecureString** by a script, not by Terraform. Services read them at start through the instance role. Nothing secret is baked into images, env files or state.

## Consequences

No secrets in state, git or images. One manual step per account, which is scripted.

## Alternatives considered

Terraform-managed secrets (land in state); Secrets Manager (cost per secret, not needed).
