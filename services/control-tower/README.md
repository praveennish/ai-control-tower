# Control Tower service

Layer 2 of the IBM four-layer model (ADR-0026): the catalog of AI assets and their owners, consumer
keys, the kill switch, the audit log, and the **Ed25519-signed policy bundle** that every gateway
enforces (UC-3). Design notes: [009](../../docs/discussions/009-control-tower-service.md).

## Run with Docker Compose

```bash
make dev-secrets
```

```bash
make up
```

```bash
make seed
```

`make seed` prints one synthetic key per demo consumer, once. API docs: <http://localhost:8000/docs>.

## Run locally (without Docker)

```bash
uv run python -m act_control_tower dev-secrets > .env.local
```

```bash
set -a && . ./.env.local && set +a && export DATABASE_URL=postgresql+psycopg://act@127.0.0.1:5432/act
```

```bash
uv run python -m act_control_tower migrate && uv run python -m act_control_tower seed-demo
```

```bash
uv run uvicorn act_control_tower.app:create_app --factory --port 8000
```

## Settings

| Variable | Meaning |
|---|---|
| `DATABASE_URL` | SQLAlchemy URL, for example `postgresql+psycopg://act:…@db:5432/act` |
| `CT_SIGNING_KEY` | base64 of the 32-byte Ed25519 seed that signs bundles. Its public key goes to gateways as `GATEWAY_BUNDLE_PUBLIC_KEY`. |
| `CT_ADMIN_TOKEN` | Service token for the UI and admin scripts |
| `CT_GATEWAY_TOKEN` | Service token gateways use to fetch bundles (it can do nothing else) |
| `ACT_PROFILE` | `dev`, `test` or `demo` (L1) |
| `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` | Where traces go (the OTel Collector); optional |
| `CT_TRACE_SAMPLE_RATIO` | Share of new traces kept, 0 to 1 (default 1) |
| `ACT_LOG_JSON` | JSON logs on stdout with trace IDs (default on; ADR-0020) |

All are required, and the service refuses to start without them. In the cloud they come from SSM
(ADR-0022, step 7).

## Calling the API

```bash
curl -s localhost:8000/api/v1/suspensions -H "Authorization: Bearer $CT_ADMIN_TOKEN" \
  -H 'X-Acting-User: alice.admin' -H 'content-type: application/json' \
  -d '{"asset_kind":"alias","asset_id":"bank-chat-standard","reason":"demo"}'
```

Every change needs `X-Acting-User` (the person acting through the UI); it goes to the audit log.

Spend: `GET /api/v1/spend` (today, or `?day=YYYY-MM-DD`, Asia/Dubai) shows spend per provider against
its cap and per consumer. `PUT /api/v1/providers/{id}/cap` changes a cap; gateways apply it within one poll.

## Tests

The tests need PostgreSQL. Point `ACT_TEST_DATABASE_URL` at an empty database (the default is
`postgresql+psycopg://act@127.0.0.1:5433/act_test`); CI uses a service container.
`tests/test_bundle_contract.py` keeps a signed fixture in sync with the gateway's Go tests.
