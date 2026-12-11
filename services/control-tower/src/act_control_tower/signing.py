"""Ed25519 signing for policy bundles and heartbeats (ADR-0006).

The signed bytes travel inside the envelope (base64), so the gateway verifies exactly what was
signed and never has to re-create canonical JSON in another language.

Envelope (200 response body):
    {"format": "act.signed.v1", "key_id": "...", "payload": "<base64>", "signature": "<base64>"}
Heartbeat (304 response, which has no body): the same three values in headers
    X-ACT-Key-Id, X-ACT-Heartbeat (base64 payload), X-ACT-Heartbeat-Signature.
Every payload names its `kind` ("bundle" or "heartbeat"), so one can't pass for the other.
"""

from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

ENVELOPE_FORMAT = "act.signed.v1"


def canonical_json(value: Any) -> bytes:
    """Deterministic JSON: sorted keys, no spaces, UTF-8. Same input, same bytes."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


@dataclass(frozen=True)
class Signed:
    key_id: str
    payload_b64: str
    signature_b64: str

    def envelope(self) -> dict[str, str]:
        return {
            "format": ENVELOPE_FORMAT,
            "key_id": self.key_id,
            "payload": self.payload_b64,
            "signature": self.signature_b64,
        }


class Signer:
    def __init__(self, seed: bytes) -> None:
        self._key = Ed25519PrivateKey.from_private_bytes(seed)
        self.public_key = self._key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        # The key ID lets a gateway tell which key signed a bundle during a key rotation.
        self.key_id = hashlib.sha256(self.public_key).hexdigest()[:16]

    @property
    def public_key_b64(self) -> str:
        return base64.b64encode(self.public_key).decode()

    def sign(self, payload: dict[str, Any]) -> Signed:
        data = canonical_json(payload)
        return Signed(
            key_id=self.key_id,
            payload_b64=base64.b64encode(data).decode(),
            signature_b64=base64.b64encode(self._key.sign(data)).decode(),
        )
