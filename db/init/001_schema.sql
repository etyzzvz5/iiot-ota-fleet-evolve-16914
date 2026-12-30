-- PostgreSQL 16.4 schema for the IIoT OTA fleet controller.
-- Synthetic data only. The script is idempotent so it can run again
-- against an already initialised database without error.

CREATE TABLE IF NOT EXISTS abi_variants (
    abi TEXT PRIMARY KEY,
    description TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS slot_states (
    state TEXT PRIMARY KEY,
    terminal BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS gateways (
    id TEXT PRIMARY KEY,
    zone TEXT NOT NULL,
    hardware_abi TEXT NOT NULL REFERENCES abi_variants (abi),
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
    accepted BOOLEAN NOT NULL DEFAULT FALSE,
    reason TEXT,
    decided_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS heartbeats (
    id BIGSERIAL PRIMARY KEY,
    gateway_id TEXT NOT NULL REFERENCES gateways (id),
    ok BOOLEAN NOT NULL,
    watchdog_resets INTEGER NOT NULL DEFAULT 0 CHECK (watchdog_resets >= 0),
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS slot_commands (
    command_id TEXT PRIMARY KEY,
    gateway_id TEXT NOT NULL REFERENCES gateways (id),
    state TEXT NOT NULL REFERENCES slot_states (state),
    origin_slot CHAR(1) NOT NULL CHECK (origin_slot IN ('A', 'B')),
    target_slot CHAR(1) NOT NULL CHECK (target_slot IN ('A', 'B')),
    idempotency_key TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (gateway_id, idempotency_key)
);

CREATE TABLE IF NOT EXISTS rollout_plans (
    id BIGSERIAL PRIMARY KEY,
    eligible_total INTEGER NOT NULL CHECK (eligible_total >= 0),
    deferred_count INTEGER NOT NULL CHECK (deferred_count >= 0),
    quotas JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS plan_waves (
    plan_id BIGINT NOT NULL REFERENCES rollout_plans (id) ON DELETE CASCADE,
    wave_index INTEGER NOT NULL CHECK (wave_index >= 0),
    gateway_id TEXT NOT NULL REFERENCES gateways (id),
    PRIMARY KEY (plan_id, gateway_id)
);

CREATE TABLE IF NOT EXISTS audit_events (
    id BIGSERIAL PRIMARY KEY,
    kind TEXT NOT NULL,
    subject TEXT NOT NULL,
    detail TEXT NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_gateways_zone ON gateways (zone, id);
CREATE INDEX IF NOT EXISTS idx_gateways_abi ON gateways (hardware_abi, id);
CREATE INDEX IF NOT EXISTS idx_heartbeats_gateway ON heartbeats (gateway_id, id);
CREATE INDEX IF NOT EXISTS idx_slot_commands_gateway
    ON slot_commands (gateway_id, command_id);
CREATE INDEX IF NOT EXISTS idx_plan_waves_plan
    ON plan_waves (plan_id, wave_index);
CREATE INDEX IF NOT EXISTS idx_audit_events_subject
    ON audit_events (subject, id);

INSERT INTO abi_variants (abi, description) VALUES
    ('abi-v2', 'second generation gateway hardware ABI'),
    ('abi-v3', 'third generation gateway hardware ABI')
ON CONFLICT (abi) DO NOTHING;

INSERT INTO slot_states (state, terminal) VALUES
    ('PENDING', FALSE),
    ('FLASHING', FALSE),
    ('VERIFIED', TRUE),
    ('ROLLED_BACK', TRUE)
ON CONFLICT (state) DO NOTHING;
