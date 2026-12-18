"""Database tables (SQLAlchemy 2.0) for the catalog, keys, suspensions and audit.

Schema changes go through Alembic migrations (`migrations/`); tests run them, so a model that
drifts from its migration fails CI.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any, ClassVar

from sqlalchemy import (
    JSON,
    BigInteger,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    create_engine,
    text,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    type_annotation_map: ClassVar[dict[Any, Any]] = {dict[str, Any]: JSON, list[str]: JSON}


class Audited:
    """Ownership and change tracking every catalog asset carries (002 section 4)."""

    owner: Mapped[str] = mapped_column(String(128))
    team_id: Mapped[str] = mapped_column(ForeignKey("teams.id"))
    risk_tier: Mapped[str] = mapped_column(String(16))
    lifecycle_state: Mapped[str] = mapped_column(String(16), default="draft")
    created_by: Mapped[str] = mapped_column(String(128))
    updated_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Team(Base):
    __tablename__ = "teams"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    cost_centre: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Provider(Audited, Base):
    __tablename__ = "providers"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    type: Mapped[str] = mapped_column(String(32))
    base_url: Mapped[str] = mapped_column(String(512))
    secret_ref: Mapped[str] = mapped_column(String(256))
    region: Mapped[str] = mapped_column(String(64))
    resident: Mapped[bool]
    # Hard daily cap for paid providers (L4, UC-4). Required before a priced model is approved.
    daily_cap_usd: Mapped[float | None]


class Model(Audited, Base):
    __tablename__ = "models"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider_id: Mapped[str] = mapped_column(ForeignKey("providers.id"))
    provider_model_id: Mapped[str] = mapped_column(String(128))
    max_data_class: Mapped[str] = mapped_column(String(16))
    price_in_per_mtok_usd: Mapped[float]
    price_out_per_mtok_usd: Mapped[float]
    supports_sampling: Mapped[bool]
    supports_forced_tool_choice: Mapped[bool]
    provider: Mapped[Provider] = relationship()


class Route(Audited, Base):
    __tablename__ = "routes"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    alias: Mapped[str] = mapped_column(String(128), unique=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    max_tokens: Mapped[int]
    default_max_tokens: Mapped[int]
    targets: Mapped[list[RouteTarget]] = relationship(
        order_by="RouteTarget.position", cascade="all, delete-orphan"
    )


class RouteTarget(Base):
    __tablename__ = "route_targets"
    __table_args__ = (UniqueConstraint("route_id", "position"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    route_id: Mapped[str] = mapped_column(ForeignKey("routes.id", ondelete="CASCADE"))
    position: Mapped[int]
    model_id: Mapped[str] = mapped_column(ForeignKey("models.id"))
    model: Mapped[Model] = relationship()


class Consumer(Audited, Base):
    __tablename__ = "consumers"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    entitled_aliases: Mapped[list[str]]
    keys: Mapped[list[ConsumerKey]] = relationship(order_by="ConsumerKey.created_at")


class ConsumerKey(Base):
    __tablename__ = "consumer_keys"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    consumer_id: Mapped[str] = mapped_column(ForeignKey("consumers.id"))
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    prefix: Mapped[str] = mapped_column(String(24))
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by: Mapped[str | None] = mapped_column(String(128))


class Agent(Audited, Base):
    """Registered in Milestone 1 (A1, CN-001); enforced from Milestone 2 (B13)."""

    __tablename__ = "agents"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    consumer_id: Mapped[str] = mapped_column(ForeignKey("consumers.id"))
    purpose: Mapped[str] = mapped_column(String(1024))
    models_used: Mapped[list[str]]
    allowed_tools: Mapped[list[str]]
    datasets: Mapped[list[str]]
    mcp_servers: Mapped[list[str]]


class McpServer(Audited, Base):
    """Registered in Milestone 1 (A1); enforced by the MCP gateway from Milestone 2."""

    __tablename__ = "mcp_servers"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    url: Mapped[str] = mapped_column(String(512))
    region: Mapped[str] = mapped_column(String(64))
    tools: Mapped[list[str]]


class Suspension(Base):
    __tablename__ = "suspensions"
    # At most one active suspension per asset, enforced by the database even under concurrency.
    __table_args__ = (
        Index(
            "uq_suspensions_active_asset",
            "asset_kind",
            "asset_id",
            unique=True,
            postgresql_where=text("resumed_at IS NULL"),
        ),
    )
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    asset_kind: Mapped[str] = mapped_column(String(16))
    asset_id: Mapped[str] = mapped_column(String(64), default="")
    reason: Mapped[str] = mapped_column(String(1024))
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resumed_by: Mapped[str | None] = mapped_column(String(128))


class AuditEvent(Base):
    """Who did what, when and why. Hash-chained in Milestone 2 (F1)."""

    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    actor: Mapped[str] = mapped_column(String(128))
    action: Mapped[str] = mapped_column(String(64))
    asset_kind: Mapped[str] = mapped_column(String(32))
    asset_id: Mapped[str] = mapped_column(String(64))
    detail: Mapped[dict[str, Any]]


class UsageEvent(Base):
    """One provider call, metered by a gateway (H1 foundation). Never prompt or reply text."""

    __tablename__ = "usage_events"
    __table_args__ = (
        UniqueConstraint("gateway_instance", "seq"),
        Index("ix_usage_events_day_provider", "day", "provider_id"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    gateway_instance: Mapped[str] = mapped_column(String(160))
    seq: Mapped[int] = mapped_column(BigInteger)
    request_id: Mapped[str] = mapped_column(String(64))
    consumer_id: Mapped[str] = mapped_column(String(64))
    alias: Mapped[str] = mapped_column(String(128))
    route_version: Mapped[int]
    provider_id: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(128))
    tokens_in: Mapped[int]
    tokens_out: Mapped[int]
    cost_nano_usd: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[int]
    latency_ms: Mapped[int]
    day: Mapped[date] = mapped_column(Date)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    trace_id: Mapped[str | None] = mapped_column(String(32))  # links a cost to its trace (E1)


class CatalogState(Base):
    """One row. `version` goes up with every change that affects the policy bundle."""

    __tablename__ = "catalog_state"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    version: Mapped[int] = mapped_column(Integer, default=1)


class GatewayPoll(Base):
    """Each gateway's last bundle fetch, for the System API and the staleness demo."""

    __tablename__ = "gateway_polls"
    gateway_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    last_poll_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_version: Mapped[str] = mapped_column(String(32))
    last_status: Mapped[int]


def make_engine(url: str) -> Engine:
    return create_engine(url, pool_pre_ping=True)


def make_sessionmaker(engine: Engine) -> sessionmaker[Any]:
    return sessionmaker(bind=engine, expire_on_commit=False)
