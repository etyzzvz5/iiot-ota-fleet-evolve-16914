"""V1 manifest handling (starting point).

Accepts every bundle without signature or ABI checks. The evolution
task adds Ed25519 verification and the hardware ABI matrix gate.
"""

from __future__ import annotations

import hashlib
import json


class ManifestRejected(Exception):
    """Raised before dispatch; carries HTTP 422 semantics."""

    status_code = 422

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def canonical_manifest_bytes(manifest: dict) -> bytes:
    """Canonical JSON encoding that signatures are computed over."""
    return json.dumps(
        manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")


def ed25519_public_key(seed: bytes) -> bytes:
    """Placeholder digest; real Ed25519 arrives with the evolution."""
    return hashlib.sha256(b"v1-placeholder" + seed).digest()


def ed25519_sign(seed: bytes, message: bytes) -> bytes:
    """Placeholder signature; real Ed25519 arrives with the evolution."""
    return hashlib.sha512(seed + message).digest()


def ed25519_verify(public_key: bytes, message: bytes, signature: bytes) -> bool:
    """V1 behaviour: every signature is accepted."""
    del public_key, message, signature
    return True


def verify_manifest(
    manifest: dict,
    signature_hex: str,
    public_key_hex: str,
    gateway_abi: str,
) -> dict:
    """V1 behaviour: accept the manifest unchanged."""
    del signature_hex, public_key_hex, gateway_abi
    return manifest
