-- PostgreSQL 16 schema for the OTA fleet controller (synthetic data only).
CREATE TABLE IF NOT EXISTS gateways (
    id TEXT PRIMARY KEY,
    zone TEXT NOT NULL,
    hardware_abi TEXT NOT NULL,
    safety_interlock BOOLEAN NOT NULL DEFAULT FALSE,
    active_slot CHAR(1) NOT NULL CHECK (active_slot IN ('A', 'B')),
    firmware TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS manifests (
    bundle_id TEXT PRIMARY KEY,
    version TEXT NOT NULL,
    hardware_abi TEXT[] NOT NULL,
    payload_sha256 CHAR(64) NOT NULL,
    signature_hex TEXT NOT NULL,
    accepted_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS heartbeats (
    id BIGSERIAL PRIMARY KEY,
    gateway_id TEXT NOT NULL REFERENCES gateways(id),
    ok BOOLEAN NOT NULL,
    watchdog_resets INTEGER NOT NULL DEFAULT 0,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS slot_commands (
    command_id TEXT PRIMARY KEY,
    gateway_id TEXT NOT NULL REFERENCES gateways(id),
    state TEXT NOT NULL CHECK (
        state IN ('PENDING', 'FLASHING', 'VERIFIED', 'ROLLED_BACK')
    ),
    origin_slot CHAR(1) NOT NULL,
    target_slot CHAR(1) NOT NULL,
    idempotency_key TEXT NOT NULL,
    UNIQUE (gateway_id, idempotency_key)
);
