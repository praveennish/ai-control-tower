"""Control Tower API: catalog (A1), consumer keys (B3), suspensions (A5), audit, system, and the
signed policy bundle for gateways (UC-3).

Every change is written to the audit log with the acting user and raises the catalog version, so
gateways pick it up at their next poll (at most 15 s).
"""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from act_control_tower import __version__
from act_control_tower.bundle import build_payload, catalog_version, heartbeat_payload
from act_control_tower.db import (
    Agent,
    AuditEvent,
    Base,
    CatalogState,
    Consumer,
    ConsumerKey,
    GatewayPoll,
    McpServer,
    Model,
    Provider,
    Route,
    RouteTarget,
    Suspension,
    Team,
    UsageEvent,
    utcnow,
)
from act_control_tower.money import nano_to_usd, today
from act_control_tower.schemas import (
    AgentIn,
    AgentOut,
    AuditEventOut,
    CapUpdate,
    ConsumerIn,
    ConsumerOut,
    ConsumerSpend,
    EntitlementsUpdate,
    GatewayStatus,
    KeyIssued,
    KeyOut,
    LifecycleChange,
    McpServerIn,
    McpServerOut,
    ModelIn,
    ModelOut,
    ProviderIn,
    ProviderOut,
    ProviderSpend,
    RouteIn,
    RouteOut,
    RouteUpdate,
    SpendOut,
    SuspensionIn,
    SuspensionOut,
    SystemOut,
    TeamIn,
    TeamOut,
    UsageBatchIn,
    UsageBatchOut,
)
from act_control_tower.security import Actor, Admin, GatewayCaller
from act_control_tower.signing import Signer

KEY_PREFIX = "act_live_"
APPROVED = "approved"


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.sessionmaker() as session:
        yield session


DB = Annotated[Session, Depends(get_session)]
router = APIRouter(prefix="/api/v1")

# --- helpers ------------------------------------------------------------------------------------


def record(
    session: Session, actor: str, action: str, kind: str, asset_id: str, **detail: Any
) -> None:
    """Write an audit event and raise the catalog version, in the caller's transaction."""
    session.add(
        AuditEvent(actor=actor, action=action, asset_kind=kind, asset_id=asset_id, detail=detail)
    )
    session.execute(
        update(CatalogState).where(CatalogState.id == 1).values(version=CatalogState.version + 1)
    )


def get_or_404[T: Base](session: Session, orm: type[T], asset_id: str) -> T:
    row = session.get(orm, asset_id)
    if row is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"{orm.__tablename__} '{asset_id}' not found"
        )
    return row


def ensure_new(session: Session, orm: type[Base], asset_id: str) -> None:
    if session.get(orm, asset_id) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"'{asset_id}' already exists")


def ensure_team(session: Session, team_id: str) -> None:
    if session.get(Team, team_id) is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"team '{team_id}' does not exist"
        )


def unprocessable(message: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, message)


def new_audited[T: Base](orm: type[T], body: BaseModel, actor: str, **extra: Any) -> T:
    now = utcnow()
    fields = body.model_dump(mode="json") | extra
    return orm(
        **fields,
        lifecycle_state="draft",
        created_by=actor,
        updated_by=actor,
        created_at=now,
        updated_at=now,
    )


def touch(row: Any, actor: str) -> None:
    row.updated_by = actor
    row.updated_at = utcnow()


def route_out(route: Route) -> RouteOut:
    data = {c: getattr(route, c) for c in RouteOut.model_fields if c != "targets"}
    return RouteOut(**data, targets=[t.model_id for t in route.targets])


# --- teams --------------------------------------------------------------------------------------


@router.post("/teams", status_code=201, response_model=TeamOut, tags=["catalog"])
def create_team(body: TeamIn, session: DB, actor: Actor) -> Team:
    ensure_new(session, Team, body.id)
    team = Team(**body.model_dump(), created_by=actor, created_at=utcnow())
    session.add(team)
    record(session, actor, "create", "team", body.id)
    session.commit()
    return team


@router.get("/teams", response_model=list[TeamOut], tags=["catalog"])
def list_teams(session: DB, _: Admin) -> list[Team]:
    return list(session.scalars(select(Team).order_by(Team.id)))


# --- simple assets: providers, models, agents, MCP servers -------------------------------------


def _check_provider(session: Session, body: ProviderIn) -> dict[str, Any]:
    return {"base_url": str(body.base_url).rstrip("/")}


def _check_model(session: Session, body: ModelIn) -> dict[str, Any]:
    get_or_404(session, Provider, body.provider_id)
    return {}


def _check_agent(session: Session, body: AgentIn) -> dict[str, Any]:
    get_or_404(session, Consumer, body.consumer_id)
    return {}


def _check_mcp(session: Session, body: McpServerIn) -> dict[str, Any]:
    return {"url": str(body.url)}


def _approve_model(session: Session, model: Model) -> None:
    if model.provider.lifecycle_state != APPROVED:
        raise unprocessable(f"provider '{model.provider_id}' must be approved first")
    priced = model.price_in_per_mtok_usd > 0 or model.price_out_per_mtok_usd > 0
    if priced and model.provider.daily_cap_usd is None:
        # No cap, no paid traffic (L4, UC-4): a priced model needs a capped provider.
        raise unprocessable(
            f"provider '{model.provider_id}' needs a daily_cap_usd before a priced model is "
            "approved"
        )


def _no_check(session: Session, row: Any) -> None:
    return None


def asset_routes(
    path: str,
    kind: str,
    orm: type[Any],
    body_type: type[Any],
    out_type: type[BaseModel],
    check_create: Callable[[Session, Any], dict[str, Any]],
    check_approve: Callable[[Session, Any], None] = _no_check,
) -> None:
    """Register create, list, get, approve and retire for one typed asset kind (ADR-0005)."""

    def create(body: Any, session: DB, actor: Actor) -> Any:
        ensure_new(session, orm, body.id)
        ensure_team(session, body.team_id)
        row = new_audited(orm, body, actor, **check_create(session, body))
        session.add(row)
        record(session, actor, "create", kind, body.id)
        session.commit()
        return row

    def list_all(session: DB, _: Admin) -> list[Any]:
        return list(session.scalars(select(orm).order_by(orm.id)))

    def get_one(asset_id: str, session: DB, _: Admin) -> Any:
        return get_or_404(session, orm, asset_id)

    def change_state(verb: str, target: str) -> Callable[..., Any]:
        def change(
            asset_id: str, session: DB, actor: Actor, body: LifecycleChange | None = None
        ) -> Any:
            row = get_or_404(session, orm, asset_id)
            if target == APPROVED:
                check_approve(session, row)
            row.lifecycle_state = target
            touch(row, actor)
            record(session, actor, verb, kind, asset_id, reason=body.reason if body else "")
            session.commit()
            return row

        return change

    # FastAPI reads the body type from the annotation, so the generic
    # `create` gets this kind's request model here.
    create.__annotations__["body"] = body_type
    router.add_api_route(
        f"/{path}",
        create,
        methods=["POST"],
        status_code=201,
        response_model=out_type,
        tags=["catalog"],
    )
    list_model: Any = list[out_type]  # type: ignore[valid-type]
    router.add_api_route(
        f"/{path}", list_all, methods=["GET"], response_model=list_model, tags=["catalog"]
    )
    router.add_api_route(
        f"/{path}/{{asset_id}}", get_one, methods=["GET"], response_model=out_type, tags=["catalog"]
    )
    for verb, state in (("approve", APPROVED), ("retire", "retired")):
        router.add_api_route(
            f"/{path}/{{asset_id}}/{verb}",
            change_state(verb, state),
            methods=["POST"],
            response_model=out_type,
            tags=["catalog"],
        )


asset_routes("providers", "provider", Provider, ProviderIn, ProviderOut, _check_provider)
asset_routes("models", "model", Model, ModelIn, ModelOut, _check_model, _approve_model)
asset_routes("agents", "agent", Agent, AgentIn, AgentOut, _check_agent)
asset_routes("mcp-servers", "mcp_server", McpServer, McpServerIn, McpServerOut, _check_mcp)


@router.put("/providers/{provider_id}/cap", response_model=ProviderOut, tags=["spend"])
def set_cap(provider_id: str, body: CapUpdate, session: DB, actor: Actor) -> Provider:
    """Change a provider's daily cap (L4). It reaches every gateway at the next poll."""
    provider = get_or_404(session, Provider, provider_id)
    if body.daily_cap_usd is None:
        priced = session.scalars(
            select(Model).where(
                Model.provider_id == provider_id,
                Model.lifecycle_state == APPROVED,
                (Model.price_in_per_mtok_usd > 0) | (Model.price_out_per_mtok_usd > 0),
            )
        ).first()
        if priced is not None:
            raise unprocessable(f"approved priced model '{priced.id}' needs this provider's cap")
    before = provider.daily_cap_usd
    provider.daily_cap_usd = body.daily_cap_usd
    touch(provider, actor)
    record(
        session, actor, "set_cap", "provider", provider_id, before=before, after=body.daily_cap_usd
    )
    session.commit()
    return provider


# --- routes (alias → targets, versioned) ------------------------------------------------------


def _set_targets(session: Session, route: Route, model_ids: list[str]) -> None:
    for model_id in model_ids:
        get_or_404(session, Model, model_id)
    route.targets.clear()
    session.flush()
    route.targets.extend(RouteTarget(position=i, model_id=m) for i, m in enumerate(model_ids))


def _load_route(session: Session, route_id: str) -> Route:
    route = session.scalars(
        select(Route)
        .where(Route.id == route_id)
        .options(selectinload(Route.targets).selectinload(RouteTarget.model))
    ).one_or_none()
    if route is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"routes '{route_id}' not found")
    return route


@router.post("/routes", status_code=201, response_model=RouteOut, tags=["catalog"])
def create_route(body: RouteIn, session: DB, actor: Actor) -> RouteOut:
    ensure_new(session, Route, body.id)
    ensure_team(session, body.team_id)
    if session.scalars(select(Route).where(Route.alias == body.alias)).first():
        raise HTTPException(status.HTTP_409_CONFLICT, f"alias '{body.alias}' is already routed")
    route = new_audited(Route, body.model_copy(update={"targets": []}), actor, version=1)
    session.add(route)
    _set_targets(session, route, body.targets)
    record(session, actor, "create", "route", body.id, targets=body.targets)
    session.commit()
    return route_out(_load_route(session, body.id))


@router.get("/routes", response_model=list[RouteOut], tags=["catalog"])
def list_routes(session: DB, _: Admin) -> list[RouteOut]:
    routes = session.scalars(
        select(Route).options(selectinload(Route.targets)).order_by(Route.alias)
    )
    return [route_out(r) for r in routes]


@router.get("/routes/{route_id}", response_model=RouteOut, tags=["catalog"])
def get_route(route_id: str, session: DB, _: Admin) -> RouteOut:
    return route_out(_load_route(session, route_id))


@router.put("/routes/{route_id}", response_model=RouteOut, tags=["catalog"])
def update_route(route_id: str, body: RouteUpdate, session: DB, actor: Actor) -> RouteOut:
    """New limits or targets make a new route version, shown to callers in X-ACT-Route."""
    route = _load_route(session, route_id)
    route.max_tokens, route.default_max_tokens = body.max_tokens, body.default_max_tokens
    _set_targets(session, route, body.targets)
    route.version += 1
    touch(route, actor)
    record(session, actor, "update", "route", route_id, version=route.version, targets=body.targets)
    session.commit()
    return route_out(_load_route(session, route_id))


@router.post("/routes/{route_id}/approve", response_model=RouteOut, tags=["catalog"])
def approve_route(
    route_id: str, session: DB, actor: Actor, body: LifecycleChange | None = None
) -> RouteOut:
    route = _load_route(session, route_id)
    for target in route.targets:
        if target.model.lifecycle_state != APPROVED:
            raise unprocessable(f"model '{target.model_id}' must be approved first")
    route.lifecycle_state = APPROVED
    touch(route, actor)
    record(session, actor, "approve", "route", route_id, reason=body.reason if body else "")
    session.commit()
    return route_out(route)


@router.post("/routes/{route_id}/retire", response_model=RouteOut, tags=["catalog"])
def retire_route(
    route_id: str, session: DB, actor: Actor, body: LifecycleChange | None = None
) -> RouteOut:
    route = _load_route(session, route_id)
    route.lifecycle_state = "retired"
    touch(route, actor)
    record(session, actor, "retire", "route", route_id, reason=body.reason if body else "")
    session.commit()
    return route_out(route)


# --- consumers and keys -------------------------------------------------------------------------


def _check_aliases(session: Session, aliases: list[str]) -> list[str]:
    unique = sorted(set(aliases))
    approved = set(
        session.scalars(
            select(Route.alias).where(Route.alias.in_(unique), Route.lifecycle_state == APPROVED)
        )
    )
    missing = [a for a in unique if a not in approved]
    if missing:
        raise unprocessable(f"entitled aliases must be approved routes: {', '.join(missing)}")
    return unique


def _check_consumer(session: Session, body: ConsumerIn) -> dict[str, Any]:
    return {"entitled_aliases": _check_aliases(session, body.entitled_aliases)}


asset_routes("consumers", "consumer", Consumer, ConsumerIn, ConsumerOut, _check_consumer)


@router.put("/consumers/{consumer_id}/entitlements", response_model=ConsumerOut, tags=["consumers"])
def set_entitlements(
    consumer_id: str, body: EntitlementsUpdate, session: DB, actor: Actor
) -> Consumer:
    consumer = get_or_404(session, Consumer, consumer_id)
    consumer.entitled_aliases = _check_aliases(session, body.entitled_aliases)
    touch(consumer, actor)
    record(
        session,
        actor,
        "entitle",
        "consumer",
        consumer_id,
        entitled_aliases=consumer.entitled_aliases,
    )
    session.commit()
    return consumer


@router.post(
    "/consumers/{consumer_id}/keys", status_code=201, response_model=KeyIssued, tags=["consumers"]
)
def issue_key(consumer_id: str, session: DB, actor: Actor) -> KeyIssued:
    """A 256-bit random key. The secret is returned once; only its SHA-256 hash is stored (UC-2)."""
    get_or_404(session, Consumer, consumer_id)
    secret = KEY_PREFIX + secrets.token_urlsafe(32)
    key = ConsumerKey(
        id="key_" + secrets.token_hex(8),
        consumer_id=consumer_id,
        key_hash=hashlib.sha256(secret.encode()).hexdigest(),
        prefix=secret[: len(KEY_PREFIX) + 4],
        created_by=actor,
        created_at=utcnow(),
    )
    session.add(key)
    record(session, actor, "issue_key", "consumer", consumer_id, key_id=key.id)
    session.commit()
    return KeyIssued(**KeyOut.model_validate(key).model_dump(), secret=secret)


@router.get("/consumers/{consumer_id}/keys", response_model=list[KeyOut], tags=["consumers"])
def list_keys(consumer_id: str, session: DB, _: Admin) -> list[ConsumerKey]:
    return get_or_404(session, Consumer, consumer_id).keys


@router.delete("/consumers/{consumer_id}/keys/{key_id}", response_model=KeyOut, tags=["consumers"])
def revoke_key(consumer_id: str, key_id: str, session: DB, actor: Actor) -> ConsumerKey:
    key = session.get(ConsumerKey, key_id)
    if key is None or key.consumer_id != consumer_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"key '{key_id}' not found")
    if key.revoked_at is None:
        key.revoked_at, key.revoked_by = utcnow(), actor
        record(session, actor, "revoke_key", "consumer", consumer_id, key_id=key_id)
        session.commit()
    return key


# --- suspensions (kill switch, A5 / UC-6) ------------------------------------------------------

_SUSPENDABLE: dict[str, Callable[[Session, str], bool]] = {
    "consumer": lambda s, i: s.get(Consumer, i) is not None,
    "route": lambda s, i: s.get(Route, i) is not None,
    "alias": lambda s, i: s.scalars(select(Route).where(Route.alias == i)).first() is not None,
    "global": lambda s, i: True,
}


@router.post("/suspensions", status_code=201, response_model=SuspensionOut, tags=["kill switch"])
def suspend(body: SuspensionIn, session: DB, actor: Actor) -> Suspension:
    if not _SUSPENDABLE[body.asset_kind](session, body.asset_id):
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"{body.asset_kind} '{body.asset_id}' not found"
        )
    active = session.scalars(
        select(Suspension).where(
            Suspension.asset_kind == body.asset_kind,
            Suspension.asset_id == body.asset_id,
            Suspension.resumed_at.is_(None),
        )
    ).first()
    if active is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"already suspended by {active.id}")
    suspension = Suspension(
        id="sus_" + secrets.token_hex(8), **body.model_dump(), created_by=actor, created_at=utcnow()
    )
    try:
        session.add(suspension)
        record(
            session,
            actor,
            "suspend",
            body.asset_kind,
            body.asset_id,
            reason=body.reason,
            suspension_id=suspension.id,
        )
        session.commit()
    except IntegrityError:
        # Another request suspended the same asset a moment earlier: the partial unique index
        # allows one active suspension per asset, even when two requests race.
        session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "already suspended") from None
    return suspension


@router.get("/suspensions", response_model=list[SuspensionOut], tags=["kill switch"])
def list_suspensions(
    session: DB, _: Admin, include_resumed: Annotated[bool, Query()] = False
) -> list[Suspension]:
    query = select(Suspension).order_by(Suspension.created_at)
    if not include_resumed:
        query = query.where(Suspension.resumed_at.is_(None))
    return list(session.scalars(query))


@router.delete("/suspensions/{suspension_id}", response_model=SuspensionOut, tags=["kill switch"])
def resume(suspension_id: str, session: DB, actor: Actor) -> Suspension:
    suspension = get_or_404(session, Suspension, suspension_id)
    if suspension.resumed_at is None:
        suspension.resumed_at, suspension.resumed_by = utcnow(), actor
        record(
            session,
            actor,
            "resume",
            suspension.asset_kind,
            suspension.asset_id,
            suspension_id=suspension_id,
        )
        session.commit()
    return suspension


# --- audit and system ---------------------------------------------------------------------------


@router.get("/audit-events", response_model=list[AuditEventOut], tags=["audit"])
def list_audit_events(
    session: DB, _: Admin, limit: Annotated[int, Query(ge=1, le=500)] = 100
) -> list[AuditEvent]:
    return list(session.scalars(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit)))


@router.get("/system", response_model=SystemOut, tags=["system"])
def system(request: Request, session: DB, _: Admin) -> SystemOut:
    now = datetime.now(UTC)
    signer: Signer = request.app.state.signer
    gateways = [
        GatewayStatus(
            gateway_id=g.gateway_id,
            last_poll_at=g.last_poll_at,
            last_version=g.last_version,
            last_status=g.last_status,
            seconds_since_poll=round((now - g.last_poll_at).total_seconds(), 1),
        )
        for g in session.scalars(select(GatewayPoll).order_by(GatewayPoll.gateway_id))
    ]
    return SystemOut(
        service="control-tower",
        version=__version__,
        profile=request.app.state.settings.profile,
        catalog_version=catalog_version(session),
        signing_key_id=signer.key_id,
        signing_public_key=signer.public_key_b64,
        gateways=gateways,
    )


# --- policy bundle for gateways (UC-3, ADR-0006) -----------------------------------------------


@router.get(
    "/gateway/bundle",
    tags=["gateway"],
    responses={304: {"description": "Unchanged; signed heartbeat in headers"}},
)
def get_bundle(
    request: Request,
    response: Response,
    session: DB,
    _: GatewayCaller,
    if_none_match: Annotated[str | None, Header()] = None,
    x_gateway_id: Annotated[str | None, Header()] = None,
) -> Any:
    """The signed bundle, or `304` with a signed heartbeat if the gateway has this version already.

    A 304 response has no body (RFC 9110), so the heartbeat travels in headers. It proves freshness
    even when nothing changed, so an unchanged catalog never looks stale (UC-3).
    """
    signer: Signer = request.app.state.signer
    # One consistent snapshot: the version and the contents must come from the same moment.
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    now = datetime.now(UTC)
    version = catalog_version(session)
    etag = f'"{version}"'
    gateway_id = (x_gateway_id or "unknown")[:128]

    if if_none_match == etag:
        request.app.state.metrics.bundles.labels("304").inc()
        beat = signer.sign(heartbeat_payload(version, now))
        _note_poll(session, gateway_id, version, 304, now)
        return Response(
            status_code=304,
            headers={
                "ETag": etag,
                "X-ACT-Key-Id": beat.key_id,
                "X-ACT-Heartbeat": beat.payload_b64,
                "X-ACT-Heartbeat-Signature": beat.signature_b64,
            },
        )

    request.app.state.metrics.bundles.labels("200").inc()
    payload = build_payload(session, profile=request.app.state.settings.profile, issued_at=now)
    _note_poll(session, gateway_id, version, 200, now)
    response.headers["ETag"] = etag
    return signer.sign(payload).envelope()


@router.post("/gateway/usage-events", response_model=UsageBatchOut, tags=["gateway"])
def ingest_usage(
    request: Request, body: UsageBatchIn, session: DB, _: GatewayCaller
) -> UsageBatchOut:
    """Usage events from a gateway (UC-4 steps 7 and 8). Idempotent: an event already stored (same
    gateway instance and sequence number) is ignored, so the gateway can safely resend a batch."""
    rows = [
        {**event.model_dump(), "gateway_instance": body.gateway_instance, "received_at": utcnow()}
        for event in body.events
    ]
    inserted = session.execute(
        pg_insert(UsageEvent)
        .values(rows)
        .on_conflict_do_nothing(index_elements=["gateway_instance", "seq"])
        .returning(UsageEvent.cost_nano_usd)
    ).all()
    if any(cost > 0 for (cost,) in inserted):
        # Spend changed: raise the bundle version so every gateway gets the new totals.
        session.execute(
            update(CatalogState)
            .where(CatalogState.id == 1)
            .values(version=CatalogState.version + 1)
        )
    session.commit()
    metrics = request.app.state.metrics
    metrics.usage.labels("accepted").inc(len(inserted))
    metrics.usage.labels("duplicate").inc(len(rows) - len(inserted))
    return UsageBatchOut(
        accepted=len(inserted),
        duplicates=len(rows) - len(inserted),
        last_seq=max(event.seq for event in body.events),
    )


@router.get("/spend", response_model=SpendOut, tags=["spend"])
def spend(session: DB, _: Admin, day: Annotated[date | None, Query()] = None) -> SpendOut:
    """Spend for one Asia/Dubai day (default today): per provider against its cap, per consumer."""
    the_day = day or today()
    by_provider = {
        row.provider_id: row
        for row in session.execute(
            select(
                UsageEvent.provider_id,
                func.sum(UsageEvent.cost_nano_usd).label("cost"),
                func.count().label("requests"),
            )
            .where(UsageEvent.day == the_day)
            .group_by(UsageEvent.provider_id)
        )
    }
    providers = []
    for provider in session.scalars(select(Provider).order_by(Provider.id)):
        row = by_provider.get(provider.id)
        spent = nano_to_usd(int(row.cost)) if row else 0.0
        cap = provider.daily_cap_usd
        providers.append(
            ProviderSpend(
                provider_id=provider.id,
                daily_cap_usd=cap,
                spent_usd=spent,
                remaining_usd=None if cap is None else max(cap - spent, 0.0),
                requests=int(row.requests) if row else 0,
            )
        )
    consumers = [
        ConsumerSpend(
            consumer_id=row.consumer_id,
            spent_usd=nano_to_usd(int(row.cost)),
            requests=int(row.requests),
            tokens_in=int(row.tokens_in),
            tokens_out=int(row.tokens_out),
        )
        for row in session.execute(
            select(
                UsageEvent.consumer_id,
                func.sum(UsageEvent.cost_nano_usd).label("cost"),
                func.count().label("requests"),
                func.sum(UsageEvent.tokens_in).label("tokens_in"),
                func.sum(UsageEvent.tokens_out).label("tokens_out"),
            )
            .where(UsageEvent.day == the_day)
            .group_by(UsageEvent.consumer_id)
            .order_by(UsageEvent.consumer_id)
        )
    ]
    return SpendOut(day=the_day, providers=providers, consumers=consumers)


def _note_poll(
    session: Session, gateway_id: str, version: str, status_code: int, now: datetime
) -> None:
    poll = session.get(GatewayPoll, gateway_id)
    if poll is None:
        poll = GatewayPoll(gateway_id=gateway_id)
        session.add(poll)
    poll.last_poll_at, poll.last_version, poll.last_status = now, version, status_code
    session.commit()


def spend_by_provider(sessionmaker: Any) -> list[tuple[str, float | None, float]]:
    """(provider, cap_usd, spent_usd today) for every provider, for the spend metrics."""
    day = today()
    with sessionmaker() as session:
        spent = dict(
            session.execute(
                select(UsageEvent.provider_id, func.sum(UsageEvent.cost_nano_usd))
                .where(UsageEvent.day == day)
                .group_by(UsageEvent.provider_id)
            ).all()
        )
        return [
            (p.id, p.daily_cap_usd, nano_to_usd(int(spent.get(p.id) or 0)))
            for p in session.scalars(select(Provider).order_by(Provider.id))
        ]
