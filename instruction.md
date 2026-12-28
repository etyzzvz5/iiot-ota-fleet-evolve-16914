# IIoT canary-ring OTA evolution

## Starting point (V1)

`environment/app/` holds a working V1 flat-broadcast OTA controller for a
synthetic fleet of 320 gateways in 8 zones (`seed_fleet.py`, seed=516914).
V1 broadcasts to every gateway at once, accepts every manifest, never
halts on telemetry, and tracks slot switches without guarantees.
`GET /api/v1/gateways` (see `api.FleetController.get_gateways`) is the V1
parity surface: its response shape must not change.

## Required evolution

Evolve the four modules in place, keeping their public interfaces:

1. `ring_planner.plan_waves(gateways, fractions=(0.05, 0.25, 1.0))`
   Cumulative canary waves over the eligible fleet. Gateways with
   `safety_interlock=true` are deferred out of every wave; backfill so
   each cumulative quota `ceil(fraction * eligible)` is met exactly.
   Waves are disjoint, their union is the eligible fleet, ordering is
   deterministic, and invalid fractions raise `ValueError`.
2. `manifest_guard.verify_manifest(manifest, signature_hex, public_key_hex, gateway_abi)`
   Validate required fields, a non-empty hardware ABI matrix containing
   the gateway ABI, a 64-hex payload digest, and an Ed25519 signature
   over the canonical JSON manifest. Any failure raises
   `ManifestRejected` with `status_code == 422` before dispatch and a
   machine-readable `reason`: `missing_field:<name>`, `abi_matrix_empty`,
   `abi_mismatch`, `payload_digest_malformed`, `signature_encoding`, or
   `signature_invalid`.
   `ed25519_public_key`, `ed25519_sign`, and `ed25519_verify` must be
   real RFC 8032 operations.
3. `health_watcher.HealthWatcher`
   `record(gateway_id, ok, watchdog_resets=0)` feeds post-flash
   telemetry. Promotion freezes (`can_promote()` false, `halted` true)
   when the failure rate exceeds 4% over at least 10 samples, or when
   cumulative watchdog resets reach 10. The halt latches until
   `reset()`; `stats()` reports samples, failures, failure rate,
   watchdog resets, halted flag, and halt reason
   (`failure_rate` or `watchdog_spike`).
4. `rollback_mgr.RollbackManager`
   A/B slot-switch commands follow PENDING -> FLASHING ->
   VERIFIED|ROLLED_BACK; illegal moves raise `InvalidTransition`.
   `begin(gateway_id, idempotency_key)` is idempotent per key. The
   active slot flips to the target only on VERIFIED and is restored on
   ROLLED_BACK. The manager must stay consistent under 16 concurrent
   updates.

## Constraints

- Python 3.12 standard library only inside the four evolved modules.
- No network access, no live gateways, no real credentials or data.
- Keep `api.py` and `seed_fleet.py` behaviour unchanged.
- The seeded fleet digest must stay reproducible from seed=516914.

## Verification

`python3 -m unittest discover -s tests -v` (or pytest) must pass.
Docker path: `docker compose up --build`, then
`curl localhost:8000/api/v1/gateways`.
