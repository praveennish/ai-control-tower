"""Request and response bodies for the Control Tower API (code-first, ADR-0011).

Unknown fields are rejected, as on the consumer API (C1).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator

Slug = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{1,63}$")]
Alias = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]*$", max_length=128)]
RiskTier = Literal["low", "medium", "high"]
DataClass = Literal["public", "internal", "confidential", "restricted"]
Lifecycle = Literal["draft", "approved", "retired"]
Name = Annotated[str, Field(min_length=1, max_length=128)]
Owner = Annotated[str, Field(min_length=1, max_length=128)]
CapUsd = Annotated[float, Field(ge=0, le=100_000)]
Price = Annotated[float, Field(ge=0, le=10_000)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)


class TeamIn(Strict):
    id: Slug
    name: Name
    cost_centre: Annotated[str, Field(min_length=1, max_length=64)]


class TeamOut(TeamIn):
    created_by: str
    created_at: datetime


class AssetIn(Strict):
    """Ownership every asset needs: no owner, no service (UC-2)."""

    owner: Owner
    team_id: Slug
    risk_tier: RiskTier


class AssetOut(Strict):
    owner: str
    team_id: str
    risk_tier: str
    lifecycle_state: Lifecycle
    created_by: str
    updated_by: str
    created_at: datetime
    updated_at: datetime


class ProviderIn(AssetIn):
    id: Slug
    type: Literal["mock", "anthropic"]
    base_url: HttpUrl
    secret_ref: Annotated[str, Field(pattern=r"^[A-Za-z0-9_/.-]{1,256}$")]
    region: Annotated[str, Field(min_length=1, max_length=64)]
    resident: bool
    daily_cap_usd: CapUsd | None = None


class ProviderOut(AssetOut):
    id: str
    type: str
    base_url: str
    secret_ref: str
    region: str
    resident: bool
    daily_cap_usd: float | None


class CapUpdate(Strict):
    """Change a provider's daily cap. `null` removes it (only if no priced model is approved)."""

    daily_cap_usd: CapUsd | None


class ModelIn(AssetIn):
    id: Slug
    provider_id: Slug
    provider_model_id: Annotated[str, Field(min_length=1, max_length=128)]
    max_data_class: DataClass
    price_in_per_mtok_usd: Price
    price_out_per_mtok_usd: Price
    supports_sampling: bool
    supports_forced_tool_choice: bool


class ModelOut(AssetOut):
    id: str
    provider_id: str
    provider_model_id: str
    max_data_class: str
    price_in_per_mtok_usd: float
    price_out_per_mtok_usd: float
    supports_sampling: bool
    supports_forced_tool_choice: bool


class RouteLimits(Strict):
    max_tokens: Annotated[int, Field(ge=1, le=8192)]
    default_max_tokens: Annotated[int, Field(ge=1, le=8192)]
    targets: Annotated[list[Slug], Field(min_length=1, max_length=5)]

    @model_validator(mode="after")
    def _check(self) -> RouteLimits:
        if self.default_max_tokens > self.max_tokens:
            raise ValueError("default_max_tokens must not exceed max_tokens")
        if len(set(self.targets)) != len(self.targets):
            raise ValueError("targets must not repeat a model")
        return self


class RouteIn(AssetIn, RouteLimits):
    id: Slug
    alias: Alias


class RouteUpdate(RouteLimits):
    """Changing limits or targets creates a new route version."""


class RouteOut(AssetOut):
    id: str
    alias: str
    version: int
    max_tokens: int
    default_max_tokens: int
    targets: list[str]


class ConsumerIn(AssetIn):
    id: Slug
    name: Name
    entitled_aliases: Annotated[list[Alias], Field(max_length=64)] = []


class EntitlementsUpdate(Strict):
    entitled_aliases: Annotated[list[Alias], Field(max_length=64)]


class ConsumerOut(AssetOut):
    id: str
    name: str
    entitled_aliases: list[str]


class KeyOut(Strict):
    id: str
    consumer_id: str
    prefix: str
    created_by: str
    created_at: datetime
    revoked_at: datetime | None
    revoked_by: str | None


class KeyIssued(KeyOut):
    secret: str = Field(description="Shown once. Only its SHA-256 hash is stored.")


Tools = Annotated[list[Annotated[str, Field(min_length=1, max_length=128)]], Field(max_length=128)]


class AgentIn(AssetIn):
    id: Slug
    name: Name
    consumer_id: Slug
    purpose: Annotated[str, Field(min_length=1, max_length=1024)]
    models_used: Tools = []
    allowed_tools: Tools = []
    datasets: Tools = []
    mcp_servers: Tools = []


class AgentOut(AssetOut):
    id: str
    name: str
    consumer_id: str
    purpose: str
    models_used: list[str]
    allowed_tools: list[str]
    datasets: list[str]
    mcp_servers: list[str]


class McpServerIn(AssetIn):
    id: Slug
    name: Name
    url: HttpUrl
    region: Annotated[str, Field(min_length=1, max_length=64)]
    tools: Tools = []


class McpServerOut(AssetOut):
    id: str
    name: str
    url: str
    region: str
    tools: list[str]


class LifecycleChange(Strict):
    reason: Annotated[str, Field(max_length=1024)] = ""


class SuspensionIn(Strict):
    asset_kind: Literal["consumer", "alias", "route", "global"]
    asset_id: Annotated[str, Field(max_length=128)] = ""
    reason: Annotated[str, Field(min_length=3, max_length=1024)]

    @model_validator(mode="after")
    def _check(self) -> SuspensionIn:
        if self.asset_kind == "global" and self.asset_id:
            raise ValueError("a global suspension has no asset_id")
        if self.asset_kind != "global" and not self.asset_id:
            raise ValueError("asset_id is required")
        return self


class SuspensionOut(Strict):
    id: str
    asset_kind: str
    asset_id: str
    reason: str
    created_by: str
    created_at: datetime
    resumed_at: datetime | None
    resumed_by: str | None


class AuditEventOut(Strict):
    id: int
    at: datetime
    actor: str
    action: str
    asset_kind: str
    asset_id: str
    detail: dict[str, object]


class GatewayStatus(Strict):
    gateway_id: str
    last_poll_at: datetime
    last_version: str
    last_status: int
    seconds_since_poll: float


class SystemOut(Strict):
    service: str
    version: str
    profile: str
    catalog_version: str
    signing_key_id: str
    signing_public_key: str
    gateways: list[GatewayStatus]


class UsageEventIn(Strict):
    """One provider call, as metered by the gateway. No prompt or reply content (C7)."""

    seq: Annotated[int, Field(ge=1)]
    request_id: Annotated[str, Field(min_length=1, max_length=64)]
    consumer_id: Annotated[str, Field(min_length=1, max_length=64)]
    alias: Annotated[str, Field(min_length=1, max_length=128)]
    route_version: Annotated[int, Field(ge=1)]
    provider_id: Annotated[str, Field(min_length=1, max_length=64)]
    model: Annotated[str, Field(min_length=1, max_length=128)]
    tokens_in: Annotated[int, Field(ge=0)]
    tokens_out: Annotated[int, Field(ge=0)]
    cost_nano_usd: Annotated[int, Field(ge=0)]
    status: Annotated[int, Field(ge=100, le=599)]
    latency_ms: Annotated[int, Field(ge=0)]
    day: date
    at: datetime
    trace_id: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")] | None = None


class UsageBatchIn(Strict):
    gateway_instance: Annotated[str, Field(pattern=r"^[A-Za-z0-9._:/-]{1,160}$")]
    events: Annotated[list[UsageEventIn], Field(min_length=1, max_length=1000)]


class UsageBatchOut(Strict):
    accepted: int
    duplicates: int
    last_seq: int


class ProviderSpend(Strict):
    provider_id: str
    daily_cap_usd: float | None
    spent_usd: float
    remaining_usd: float | None
    requests: int


class ConsumerSpend(Strict):
    consumer_id: str
    spent_usd: float
    requests: int
    tokens_in: int
    tokens_out: int


class SpendOut(Strict):
    day: date
    providers: list[ProviderSpend]
    consumers: list[ConsumerSpend]
