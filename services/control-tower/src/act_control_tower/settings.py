"""Control Tower settings, read from environment variables at start-up (fail fast).

Secrets (the signing key and the service tokens) come from SSM in the cloud (ADR-0022, step 7) and
from a git-ignored `.env` file made by `make dev-secrets` locally. They are never in git or images.
"""

from __future__ import annotations

import base64
import binascii
import os
from collections.abc import Mapping
from dataclasses import dataclass, field

PROFILES = ("dev", "test", "demo")


@dataclass(frozen=True)
class Settings:
    # DATABASE_URL: SQLAlchemy URL, for example postgresql+psycopg://act@db:5432/act
    database_url: str
    # CT_SIGNING_KEY: base64 of the 32-byte Ed25519 private key seed that signs policy bundles
    signing_key_seed: bytes = field(repr=False)
    # CT_ADMIN_TOKEN: service token for the UI and admin scripts (ADR-0008, ADR-0010)
    admin_token: str = field(repr=False)
    # CT_GATEWAY_TOKEN: service token the gateways use to fetch bundles (ADR-0008)
    gateway_token: str = field(repr=False)
    # ACT_PROFILE: dev, test or demo (L1)
    profile: str = "dev"
    # OTEL_EXPORTER_OTLP_TRACES_ENDPOINT: where traces go (the OTel Collector); none when unset
    otlp_endpoint: str | None = None
    # CT_TRACE_SAMPLE_RATIO: share of new traces kept, 0 to 1 (N12: 1.0 in the demo)
    trace_sample_ratio: float = 1.0
    # ACT_LOG_JSON: JSON logs on stdout (ADR-0020); tests turn it off
    json_logs: bool = True

    def __post_init__(self) -> None:
        if self.profile not in PROFILES:
            raise ValueError(f"ACT_PROFILE must be one of {', '.join(PROFILES)}")
        if len(self.signing_key_seed) != 32:
            raise ValueError("CT_SIGNING_KEY must be base64 of exactly 32 bytes")
        for name, token in (
            ("CT_ADMIN_TOKEN", self.admin_token),
            ("CT_GATEWAY_TOKEN", self.gateway_token),
        ):
            if len(token) < 32:
                raise ValueError(f"{name} must be at least 32 characters")
        if self.admin_token == self.gateway_token:
            raise ValueError("CT_ADMIN_TOKEN and CT_GATEWAY_TOKEN must differ")
        if not 0 <= self.trace_sample_ratio <= 1:
            raise ValueError("CT_TRACE_SAMPLE_RATIO must be from 0 to 1")

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        source: Mapping[str, str] = os.environ if env is None else env
        missing = [
            name
            for name in ("DATABASE_URL", "CT_SIGNING_KEY", "CT_ADMIN_TOKEN", "CT_GATEWAY_TOKEN")
            if not source.get(name)
        ]
        if missing:
            raise ValueError(f"missing required settings: {', '.join(missing)}")
        try:
            seed = base64.b64decode(source["CT_SIGNING_KEY"], validate=True)
        except binascii.Error:
            raise ValueError("CT_SIGNING_KEY must be base64") from None
        return cls(
            database_url=source["DATABASE_URL"],
            signing_key_seed=seed,
            admin_token=source["CT_ADMIN_TOKEN"],
            gateway_token=source["CT_GATEWAY_TOKEN"],
            profile=source.get("ACT_PROFILE", "dev"),
            otlp_endpoint=source.get("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT") or None,
            trace_sample_ratio=_ratio(source.get("CT_TRACE_SAMPLE_RATIO", "1")),
            json_logs=source.get("ACT_LOG_JSON", "1") not in ("0", "false", "no"),
        )


def _ratio(raw: str) -> float:
    try:
        return float(raw)
    except ValueError:
        raise ValueError("CT_TRACE_SAMPLE_RATIO must be a number from 0 to 1") from None
