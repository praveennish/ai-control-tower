"""Build the policy bundle from the catalog (UC-3).

Only approved, owned assets and active keys go in: anything absent from the bundle is refused by
the gateway (A2). The payload shape is schema version 1; the Go gateway decodes it strictly, and
`tests/test_bundle_contract.py` keeps a signed fixture that the gateway's tests verify.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from act_control_tower.db import CatalogState, Consumer, Provider, Route, RouteTarget, Suspension

SCHEMA_VERSION = 1
APPROVED = "approved"


def utc_iso(value: datetime) -> str:
    """RFC 3339 in UTC with microseconds and a Z, for example 2026-12-11T08:00:00.000000Z."""
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def catalog_version(session: Session) -> str:
    state = session.get(CatalogState, 1)
    return str(state.version if state else 0)


def build_payload(session: Session, *, profile: str, issued_at: datetime) -> dict[str, Any]:
    providers = {
        p.id: {
            "type": p.type,
            "base_url": p.base_url,
            "secret_ref": p.secret_ref,
            "region": p.region,
            "resident": p.resident,
        }
        for p in session.scalars(select(Provider).where(Provider.lifecycle_state == APPROVED))
    }

    routes: list[dict[str, Any]] = []
    query = (
        select(Route)
        .where(Route.lifecycle_state == APPROVED)
        .options(selectinload(Route.targets).selectinload(RouteTarget.model))
        .order_by(Route.alias)
    )
    for route in session.scalars(query):
        targets = [
            {
                "provider": t.model.provider_id,
                "model": t.model.provider_model_id,
                "supports_sampling": t.model.supports_sampling,
                "supports_forced_tool_choice": t.model.supports_forced_tool_choice,
            }
            for t in route.targets
            if t.model.lifecycle_state == APPROVED and t.model.provider_id in providers
        ]
        # A route is served only if every target is approved: a partly approved route could change
        # what a request means on failover, so it is left out entirely (fail closed).
        if not targets or len(targets) != len(route.targets):
            continue
        routes.append(
            {
                "id": route.id,
                "alias": route.alias,
                "version": route.version,
                "created_at": utc_iso(route.created_at),
                "max_tokens": route.max_tokens,
                "default_max_tokens": route.default_max_tokens,
                "targets": targets,
            }
        )
    served_aliases = {r["alias"] for r in routes}

    consumers: list[dict[str, Any]] = []
    query_c = (
        select(Consumer)
        .where(Consumer.lifecycle_state == APPROVED)
        .options(selectinload(Consumer.keys))
        .order_by(Consumer.id)
    )
    for consumer in session.scalars(query_c):
        hashes = sorted(k.key_hash for k in consumer.keys if k.revoked_at is None)
        if not hashes:
            continue
        consumers.append(
            {
                "id": consumer.id,
                "name": consumer.name,
                "team": consumer.team_id,
                "key_hashes": hashes,
                "entitled_aliases": sorted(
                    a for a in consumer.entitled_aliases if a in served_aliases
                ),
            }
        )

    suspensions = [
        {"asset_kind": s.asset_kind, "asset_id": s.asset_id, "since": utc_iso(s.created_at)}
        for s in session.scalars(
            select(Suspension)
            .where(Suspension.resumed_at.is_(None))
            .order_by(Suspension.created_at)
        )
    ]

    return {
        "kind": "bundle",
        "schema_version": SCHEMA_VERSION,
        "version": catalog_version(session),
        "issued_at": utc_iso(issued_at),
        "profile": profile,
        "providers": providers,
        "routes": routes,
        "consumers": consumers,
        "suspensions": suspensions,
    }


def heartbeat_payload(version: str, issued_at: datetime) -> dict[str, Any]:
    return {"kind": "heartbeat", "version": version, "issued_at": utc_iso(issued_at)}
