# AI Gateway

The runtime control plane: every model call from a bank app or agent passes through here and is
governed by the policy bundle, with no call to the Control Tower on the request path (D-001).
Go 1.24, standard library only (ADR-0024). Design notes: [008](../docs/discussions/008-gateway-core.md).

## Run it

The gateway needs the Control Tower (for signed policy bundles) and a provider. The easy way:

```bash
make dev-secrets
```

```bash
make up
```

```bash
make seed
```

`make seed` prints a synthetic key for each demo consumer, once. To run the gateway outside Docker,
set the variables below (the public key and gateway token are in `deploy/compose/.env`) and use
`cd gateway && go run ./cmd/gateway`.

## Call it

Any OpenAI SDK works. Use a key printed by `make seed`.

```bash
curl -s localhost:8080/v1/chat/completions -H "Authorization: Bearer $ACT_KEY" \
  -d '{"model":"bank-chat-standard","messages":[{"role":"user","content":"Hello"}]}'
```

```python
import os

from openai import OpenAI

client = OpenAI(api_key=os.environ["ACT_KEY"], base_url="http://localhost:8080/v1")
client.chat.completions.create(
    model="bank-chat-standard", messages=[{"role": "user", "content": "Hello"}]
)
```

| Demo consumer | Aliases |
|---|---|
| dispute-assistant | `bank-chat-standard` (Sonnet route), `bank-chat-fast` (Haiku route), `bank-chat-premium` (priced, USD 0.05 daily cap: call it repeatedly to see `429 spend_cap_exceeded`) |
| branch-faq-bot | `bank-chat-fast` |

Try `[mock:status=529]` or `[mock:latency=70000]` in a message to see `502` and `504`.
Suspend an alias through the Control Tower API (`POST /api/v1/suspensions`) to see the kill switch
take effect within 15 s.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `GATEWAY_PORT` | `8080` | Listen port |
| `GATEWAY_CT_URL` | required | Control Tower base URL, for example `http://control-tower:8000` |
| `GATEWAY_CT_TOKEN` | required | Gateway service token (ADR-0008) |
| `GATEWAY_BUNDLE_PUBLIC_KEY` | required | base64 Ed25519 public key; bundles signed by any other key are rejected |
| `GATEWAY_ID` | hostname | Shown in the Control Tower's System API |
| `GATEWAY_BUNDLE_REFRESH` | `15s` | How often the bundle is polled (`304` + signed heartbeat when unchanged) |
| `POLICY_MAX_STALENESS` | `5m` | No verified bundle or heartbeat for longer → fail closed with 503 (D-001) |
| `GATEWAY_PROVIDER_TIMEOUT` | `60s` | Then `504 upstream_timeout` |
| `GATEWAY_MAX_BODY_BYTES` | `1048576` | Larger bodies → 400 |
| `GATEWAY_USAGE_FLUSH` | `5s` | How often usage events (cost, tokens; no prompt text) go to the Control Tower |
| *provider `secret_ref`* | — | The bundle names an environment variable holding each provider's key |

## Packages

| Package | Job |
|---|---|
| `internal/bundle` | Bundle types and validation, signature checks, the Control Tower client, the Store (snapshot, staleness clock, replay checks) |
| `internal/auth` | Bearer key extraction and SHA-256 hashing |
| `internal/openai` | The consumer contract: types, strict decoding, validation |
| `internal/router` | Alias → route, entitlement, route limits (ADR-0027) |
| `internal/provider` | Neutral provider interface; `anthropic/` is the Messages API adapter |
| `internal/httpapi` | Handlers in the contract's check order, error envelope, request IDs, access log |
| `internal/config` | Environment settings, fail fast |
| `internal/spend` | Spend cap: reservation, settlement, usage events and their delivery (UC-4) |
| `internal/telemetry` | Step 6 |
