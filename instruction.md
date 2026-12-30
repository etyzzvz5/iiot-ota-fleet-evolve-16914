# IIoT canary ring OTA evolution

## Starting point

`environment/app/` holds the OTA fleet controller for a synthetic fleet
of 320 gateways in 8 zones (`seed_fleet.py`, seed 516914). The service
runs on Python 3.12 with two pinned runtime drivers declared in
`requirements.lock`: `pg8000==1.31.2` for PostgreSQL and
`redis==5.2.1` for Redis. The Compose stack in `docker-compose.yml`
runs five services on an internal bridge network: `db`
(postgres:16.4-alpine), `cache` (redis:7.2-alpine), `api` (the HTTP
controller on port 8080), `solve` (starting source only) and `verify`
(the full suite with `REQUIRE_LIVE_INFRA=1`).

The `api` service serves a real TCP HTTP interface through
`ThreadingHTTPServer`. `GET /health` reports runtime diagnostics plus
live dependency state: a Postgres `SELECT 1` through `pg8000.dbapi`
when `PGHOST` is set, and a Redis `PING` through `redis.Redis` when
`REDIS_HOST` is set. `GET /api/v1/gateways` is the long lived parity
surface: its response shape must not change. Plans, manifest
decisions, heartbeats and slot commands persist to Postgres and
mirror posture into Redis when those services are configured.

Evolve the four core modules in place, keeping their public
interfaces. Supporting modules already provide configuration, fleet
indexing, metrics, audit chaining, dispatch queueing, rate limiting,
reporting, the Postgres store, the Redis cache, the HTTP transport
and the main entry point with runtime diagnostics.

## Required evolution

1. `ring_planner.plan_waves(gateways, fractions=(0.05, 0.25, 1.0))`
   Cumulative canary waves over the eligible fleet. Gateways with
   `safety_interlock=true` are deferred out of every wave; backfill so
   each cumulative quota `ceil(fraction * eligible)` is met exactly.
   Waves are disjoint, their union is the eligible fleet, ordering is
   deterministic under input shuffling, and invalid fractions raise
   `ValueError`. Fractions must be non-empty numbers inside (0, 1],
   strictly increasing, and end at exactly 1.0. The result carries
   `waves`, `quotas`, `deferred` and `eligible_total`.
2. `manifest_guard.verify_manifest(manifest, signature_hex, public_key_hex, gateway_abi)`
   Validate required fields, a non-empty hardware ABI matrix
   containing the gateway ABI, a 64 hex character payload digest, and
   an Ed25519 signature over the canonical JSON manifest. Any failure
   raises `ManifestRejected` with `status_code == 422` before
   dispatch and a machine-readable `reason`: `missing_field:<name>`,
   `abi_matrix_empty`, `abi_mismatch`, `payload_digest_malformed`,
   `signature_encoding`, or `signature_invalid`.
   `ed25519_public_key`, `ed25519_sign`, and `ed25519_verify` must be
   real RFC 8032 operations over 32 byte seeds and keys.
3. `health_watcher.HealthWatcher`
   `record(gateway_id, ok, watchdog_resets=0)` feeds post-flash
   telemetry. Promotion freezes (`can_promote()` false, `halted`
   true) when the failure rate exceeds 4% over at least 10 samples,
   or when cumulative watchdog resets reach 10. Exactly 4% does not
   halt. The halt latches until `reset()`; `stats()` reports
   samples, failures, failure rate, watchdog resets, halted flag,
   and halt reason (`failure_rate` or `watchdog_spike`). Recording
   must stay consistent under concurrent callers.
4. `rollback_mgr.RollbackManager`
   A/B slot-switch commands follow PENDING to FLASHING to VERIFIED or
   ROLLED_BACK; illegal moves raise `InvalidTransition`.
   `begin(gateway_id, idempotency_key)` is idempotent per gateway and
   key. The active slot flips to the target only on VERIFIED and is
   restored on ROLLED_BACK. The manager must stay consistent under
   16 concurrent updates.

## Behaviour contract

1. Wave planning is deterministic: the same fleet in any input order
   yields the same wave membership sets and the same deferred set.
2. A manifest decision is made before dispatch: a rejected bundle
   returns HTTP 422 from `POST /api/v1/manifests` and never reaches
   a gateway, while the decision row still lands in Postgres.
3. Heartbeats posted to `POST /api/v1/heartbeats` persist one row
   each, mirror gateway posture into Redis, and answer with the
   current promotion state.
4. Slot commands posted to `POST /api/v1/rollback` persist their
   state, mirror the active slot into the gateway registry row, and
   answer HTTP 409 for an illegal transition.
5. `POST /api/v1/plan` persists the plan and its wave membership
   rows and caches the quota summary in Redis.
6. The seeded fleet digest must stay reproducible from seed 516914,
   with 278 eligible gateways, 42 interlock deferred gateways and
   cumulative quotas 14, 70 and 278 at the default fractions.

## Constraints

1. Keep the public interfaces of the four core modules and the
   gateway parity response shape unchanged.
2. Application imports stay inside the Python standard library plus
   the pinned `pg8000` and `redis` drivers and the `environment`
   package. The four evolved modules need only the standard library.
3. No live gateways, no real credentials and no personal data. Every
   identifier in the fleet, fixtures and checks is synthetic.
4. Database access goes through `pg8000.dbapi` with bound parameters
   and connections closed in `finally` blocks. Cache access goes
   through `redis.Redis` with the same closing discipline.

## Verification

Offline suite, live checks skipped without infrastructure variables:

```bash
python3 -B -m unittest discover -s tests -v
bash audit/verify_all.sh
```

Live Compose suite with real Postgres, Redis and HTTP checks:

```bash
docker compose up --build -d db cache api
docker compose run --rm verify
```

The verify service sets `REQUIRE_LIVE_INFRA=1`, `PGHOST=db`,
`REDIS_HOST=cache` and `API_BASE_URL=http://api:8080`, so the live
integration checks run against the real database rows, cache keys
and TCP HTTP endpoints rather than in process stand-ins.
