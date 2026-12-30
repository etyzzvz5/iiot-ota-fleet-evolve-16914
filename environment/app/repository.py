"""SQL query shapes for the Postgres fleet store.

Every statement uses bound parameters. The store module executes these
shapes; keeping them here lets diagnostics and checks inspect the SQL
surface without a live database.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class QuerySpec:
    """One parameterised SQL statement and its bound values."""

    name: str
    sql: str
    params: tuple = ()

    def describe(self):
        return {"name": self.name, "sql": self.sql, "params": list(self.params)}


def gateway_upsert_query(gateway):
    """Insert or refresh one gateway registry row."""
    return QuerySpec(
        "gateway_upsert",
        "INSERT INTO gateways (id, zone, hardware_abi, safety_interlock, "
        "active_slot, firmware) VALUES (%s, %s, %s, %s, %s, %s) "
        "ON CONFLICT (id) DO UPDATE SET zone = EXCLUDED.zone, "
        "hardware_abi = EXCLUDED.hardware_abi, "
        "safety_interlock = EXCLUDED.safety_interlock, "
        "firmware = EXCLUDED.firmware",
        (
            gateway["id"],
            gateway["zone"],
            gateway["hardware_abi"],
            bool(gateway["safety_interlock"]),
            gateway["active_slot"],
            gateway["firmware"],),)


def gateways_by_zone_query(zone):
    """Gateway identifiers and slots for one zone."""
    return QuerySpec(
        "gateways_by_zone",
        "SELECT id, active_slot FROM gateways WHERE zone = %s ORDER BY id",
        (str(zone),),)


def heartbeat_insert_query(gateway_id, ok, watchdog_resets):
    """Append one heartbeat observation row."""
    return QuerySpec(
        "heartbeat_insert",
        "INSERT INTO heartbeats (gateway_id, ok, watchdog_resets) "
        "VALUES (%s, %s, %s) RETURNING id",
        (str(gateway_id), bool(ok), int(watchdog_resets)),)


def heartbeat_window_query(gateway_id, limit=100):
    """Recent heartbeat rows for one gateway, newest first."""
    return QuerySpec(
        "heartbeat_window",
        "SELECT ok, watchdog_resets FROM heartbeats WHERE gateway_id = %s "
        "ORDER BY id DESC LIMIT %s",
        (str(gateway_id), int(limit)),)


def manifest_insert_query(manifest, signature_hex, accepted, reason):
    """Record one manifest admission decision."""
    return QuerySpec(
        "manifest_insert",
        "INSERT INTO manifests (bundle_id, version, hardware_abi, "
        "payload_sha256, signature_hex, accepted, reason) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s) "
        "ON CONFLICT (bundle_id) DO UPDATE SET accepted = EXCLUDED.accepted, "
        "reason = EXCLUDED.reason",
        (
            manifest["bundle_id"],
            manifest["version"],
            list(manifest["hardware_abi"]),
            manifest["payload_sha256"],
            str(signature_hex),
            bool(accepted),
            reason,),)


def slot_command_upsert_query(command):
    """Insert or refresh one slot switch command row."""
    return QuerySpec(
        "slot_command_upsert",
        "INSERT INTO slot_commands (command_id, gateway_id, state, "
        "origin_slot, target_slot, idempotency_key) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        (
            command["command_id"],
            command["gateway_id"],
            command["state"],
            command["origin_slot"],
            command["target_slot"],
            command["idempotency_key"],),)


def slot_command_update_query(command):
    """Advance the persisted state of an existing slot command row."""
    return QuerySpec(
        "slot_command_update",
        "UPDATE slot_commands SET state = %s, updated_at = now() "
        "WHERE command_id = %s",
        (command["state"], command["command_id"]),)


def zone_rollup_query():
    """Gateway and interlock counts grouped by zone."""
    return QuerySpec(
        "zone_rollup",
        "SELECT zone, count(*), sum(CASE WHEN safety_interlock THEN 1 ELSE 0 END) "
        "FROM gateways GROUP BY zone ORDER BY zone",
        (),)


def expected_indexes():
    """Index names the init schema is expected to create."""
    return [
        "idx_gateways_zone",
        "idx_gateways_abi",
        "idx_heartbeats_gateway",
        "idx_slot_commands_gateway",
        "idx_plan_waves_plan",
        "idx_audit_events_subject",]


def parse_explain_plan(plan_text):
    """Summarise an EXPLAIN text block into scan counts."""
    text = str(plan_text)
    index_scans = text.count("Index Scan") + text.count("Index Only Scan")
    seq_scans = text.count("Seq Scan")
    rows = []
    for token in text.replace("(", " ").replace(")", " ").split():
        if token.startswith("rows="):
            try:
                rows.append(int(token.split("=", 1)[1]))
            except ValueError:
                pass
    return {
        "index_scans": index_scans,
        "seq_scans": seq_scans,
        "max_rows": max(rows) if rows else 0,
        "uses_expected_index": any(name in text for name in expected_indexes()),}
