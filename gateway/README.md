# AI Gateway

The runtime control plane: every model call from a bank app or agent passes through here and is
governed by the policy bundle, with no call to the Control Tower on the request path (D-001).
Go 1.24, standard library only (ADR-0024). Design notes: [008](../docs/discussions/008-gateway-core.md).

## Run locally (dev profile)

```bash
uv run uvicorn act_mock_provider.app:app --port 8002
```

```bash
sed 's#http://mock-provider:8002#http://127.0.0.1:8002#' deploy/compose/dev-bundle.json > /tmp/act-bundle.json
```

```bash
cd gateway && GATEWAY_BUNDLE_FILE=/tmp/act-bundle.json MOCK_PROVIDER_API_KEY=dev-mock-key go run ./cmd/gateway
```

Or start everything with `make up` (Docker Compose).

## Call it

Any OpenAI SDK works. The dev keys below are synthetic and exist only in the dev bundle (as hashes).

```bash
curl -s localhost:8080/v1/chat/completions -H 'Authorization: Bearer act_dev_alpha_0001' \
  -d '{"model":"bank-chat-standard","messages":[{"role":"user","content":"Hello"}]}'
```

```python
from openai import OpenAI

client = OpenAI(api_key="act_dev_alpha_0001", base_url="http://localhost:8080/v1")
client.chat.completions.create(
    model="bank-chat-standard", messages=[{"role": "user", "content": "Hello"}]
)
```

| Dev key | Consumer | Aliases |
|---|---|---|
| `act_dev_alpha_0001` | dispute-assistant | `bank-chat-standard` (Sonnet route), `bank-chat-fast` (Haiku route) |
| `act_dev_beta_0001` | branch-faq-bot | `bank-chat-fast` |

Try `[mock:status=529]` or `[mock:latency=70000]` in a message to see `502` and `504`.
Add `{"asset_kind":"global"}` to `suspensions` in the bundle file to see the kill switch within 15 s.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `GATEWAY_PORT` | `8080` | Listen port |
| `GATEWAY_BUNDLE_FILE` | required | Policy bundle file (dev stand-in until step 4) |
| `GATEWAY_BUNDLE_REFRESH` | `15s` | How often the bundle is re-read |
| `POLICY_MAX_STALENESS` | `5m` | Older bundle → fail closed with 503 (D-001) |
| `GATEWAY_PROVIDER_TIMEOUT` | `60s` | Then `504 upstream_timeout` |
| `GATEWAY_MAX_BODY_BYTES` | `1048576` | Larger bodies → 400 |
| *provider `secret_ref`* | — | The bundle names an environment variable holding each provider's key |

## Packages

| Package | Job |
|---|---|
| `internal/bundle` | Bundle types and validation, the Store (snapshot + staleness clock), the file source |
| `internal/auth` | Bearer key extraction and SHA-256 hashing |
| `internal/openai` | The consumer contract: types, strict decoding, validation |
| `internal/router` | Alias → route, entitlement, route limits (ADR-0027) |
| `internal/provider` | Neutral provider interface; `anthropic/` is the Messages API adapter |
| `internal/httpapi` | Handlers in the contract's check order, error envelope, request IDs, access log |
| `internal/config` | Environment settings, fail fast |
| `internal/spend`, `internal/telemetry` | Steps 5 and 6 |
