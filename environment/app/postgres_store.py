"""Postgres persistence for the OTA fleet controller.

When PGHOST is present the store opens a real pg8000 connection for
each operation, runs parameterised SQL inside a transaction where
writes are involved, and closes cursor and connection in a finally
block. When PGHOST is absent the store reports itself disabled and
callers keep the in memory working set only, which is the local unit
level configuration.
"""

import json
import os

from environment.app.repository import (
    expected_indexes,
    gateways_by_zone_query,
    heartbeat_insert_query,
    manifest_insert_query,
    slot_command_update_query,
    slot_command_upsert_query,
    zone_rollup_query,)

TABLES = (
    "gateways",
    "manifests",
    "heartbeats",
    "slot_commands",
    "rollout_plans",
    "plan_waves",
    "audit_events",)


class PostgresFleetStore:
    """Durable gateway, manifest, heartbeat and command records."""

    def __init__(self, env=None):
        source = os.environ if env is None else env
        self.host = source.get("PGHOST") or ""
        self.port = int(source.get("PGPORT") or 5432)
        self.database = source.get("PGDATABASE") or "ota_fleet"
        self.user = source.get("PGUSER") or "ota"
        self.password = source.get("PGPASSWORD") or None
        self.connect_timeout = int(source.get("PGCONNECT_TIMEOUT") or 5)
        self.operations = 0

    @property
    def enabled(self):
        return bool(self.host)

    def describe(self):
        """Connection shape without any credential material."""
        return {
            "enabled": self.enabled,
            "host": self.host or None,
            "port": self.port,
            "database": self.database,
            "user": self.user,
            "driver": "pg8000.dbapi",
            "expected_indexes": expected_indexes(),
            "operations": self.operations,}

    def _connect(self):
        if not self.enabled:
            raise RuntimeError("PGHOST is not configured")
        import pg8000.dbapi

        return pg8000.dbapi.connect(
            host=self.host,
            port=self.port,
            database=self.database,
            user=self.user,
            password=self.password,
            timeout=self.connect_timeout,)

    def _run(self, work, write=False):
        connection = self._connect()
        cursor = None
        try:
            cursor = connection.cursor()
            result = work(cursor)
            if write:
                connection.commit()
            self.operations += 1
            return result
        except Exception:
            try:
                connection.rollback()
            except Exception:
                pass
            raise
        finally:
            if cursor is not None:
                cursor.close()
            connection.close()

    def ping(self):
        """Real SELECT 1 round trip when the store is enabled."""
        if not self.enabled:
            return {"enabled": False, "status": "disabled"}

        def work(cursor):
            cursor.execute("SELECT 1")
            row = cursor.fetchone()
            return {"enabled": True, "status": "ok", "select_1": int(row[0])}

        return self._run(work)

    def seed_gateways(self, fleet):
        """Upsert the synthetic fleet registry in one transaction."""
        if not self.enabled:
            return {"enabled": False, "seeded": 0}

        def work(cursor):
            for gateway in fleet:
                cursor.execute(
                    "INSERT INTO gateways (id, zone, hardware_abi, "
                    "safety_interlock, active_slot, firmware) "
                    "VALUES (%s, %s, %s, %s, %s, %s) "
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
            cursor.execute("SELECT count(*) FROM gateways")
            return {"enabled": True, "seeded": int(cursor.fetchone()[0])}

        return self._run(work, write=True)

    def record_plan(self, plan):
        """Persist one rollout plan with its wave membership rows."""
        if not self.enabled:
            return {"enabled": False, "plan_id": None}

        def work(cursor):
            cursor.execute(
                "INSERT INTO rollout_plans (eligible_total, deferred_count, "
                "quotas) VALUES (%s, %s, %s::jsonb) RETURNING id",
                (
                    int(plan["eligible_total"]),
                    len(plan.get("deferred", [])),
                    json.dumps(list(plan.get("quotas", []))),),)
            plan_id = int(cursor.fetchone()[0])
            for wave_index, wave in enumerate(plan.get("waves", [])):
                for gateway_id in wave:
                    cursor.execute(
                        "INSERT INTO plan_waves (plan_id, wave_index, gateway_id) "
                        "VALUES (%s, %s, %s)",
                        (plan_id, wave_index, gateway_id),)
            return {
                "enabled": True,
                "plan_id": plan_id,
                "wave_rows": sum(len(wave) for wave in plan.get("waves", [])),}

        return self._run(work, write=True)

    def record_manifest(self, manifest, signature_hex, accepted, reason):
        """Persist one manifest admission decision."""
        if not self.enabled:
            return {"enabled": False, "bundle_id": manifest.get("bundle_id")}
        spec = manifest_insert_query(manifest, signature_hex, accepted, reason)

        def work(cursor):
            cursor.execute(spec.sql, spec.params)
            return {"enabled": True, "bundle_id": manifest["bundle_id"]}

        return self._run(work, write=True)

    def record_heartbeat(self, gateway_id, ok, watchdog_resets):
        """Append one heartbeat row and return its identifier."""
        if not self.enabled:
            return {"enabled": False, "heartbeat_id": None}
        spec = heartbeat_insert_query(gateway_id, ok, watchdog_resets)

        def work(cursor):
            cursor.execute(spec.sql, spec.params)
            return {"enabled": True, "heartbeat_id": int(cursor.fetchone()[0])}

        return self._run(work, write=True)

    def record_slot_command(self, command, active_slot=None):
        """Upsert one slot command and mirror the active slot when given."""
        if not self.enabled:
            return {"enabled": False, "command_id": command["command_id"]}
        insert_spec = slot_command_upsert_query(command)
        update_spec = slot_command_update_query(command)

        def work(cursor):
            cursor.execute(update_spec.sql, update_spec.params)
            if cursor.rowcount == 0:
                cursor.execute(insert_spec.sql, insert_spec.params)
            if active_slot is not None:
                cursor.execute(
                    "UPDATE gateways SET active_slot = %s WHERE id = %s",
                    (active_slot, command["gateway_id"]),)
            return {"enabled": True, "command_id": command["command_id"]}

        return self._run(work, write=True)

    def record_audit(self, kind, subject, detail):
        """Append one audit event row."""
        if not self.enabled:
            return {"enabled": False, "audit_id": None}

        def work(cursor):
            cursor.execute(
                "INSERT INTO audit_events (kind, subject, detail) "
                "VALUES (%s, %s, %s) RETURNING id",
                (str(kind), str(subject), str(detail)),)
            return {"enabled": True, "audit_id": int(cursor.fetchone()[0])}

        return self._run(work, write=True)

    def gateway_rows(self, zone):
        """Gateway identifiers and active slots for one zone."""
        if not self.enabled:
            return {"enabled": False, "rows": []}
        spec = gateways_by_zone_query(zone)

        def work(cursor):
            cursor.execute(spec.sql, spec.params)
            return {
                "enabled": True,
                "rows": [
                    {"id": row[0], "active_slot": row[1]}
                    for row in cursor.fetchall()
                ],}

        return self._run(work)

    def zone_rollup(self):
        """Per zone gateway and interlock counts from the registry."""
        if not self.enabled:
            return {"enabled": False, "rows": []}
        spec = zone_rollup_query()

        def work(cursor):
            cursor.execute(spec.sql, spec.params)
            return {
                "enabled": True,
                "rows": [
                    {
                        "zone": row[0],
                        "gateways": int(row[1]),
                        "safety_interlock": int(row[2]),}
                    for row in cursor.fetchall()
                ],}

        return self._run(work)

    def counts(self):
        """Row counts per table plus the live index list."""
        if not self.enabled:
            return {"enabled": False}

        def work(cursor):
            result = {"enabled": True}
            for table in TABLES:
                cursor.execute("SELECT count(*) FROM " + table)
                result[table] = int(cursor.fetchone()[0])
            cursor.execute(
                "SELECT indexname FROM pg_indexes WHERE schemaname = 'public' "
                "ORDER BY indexname")
            result["indexes"] = [row[0] for row in cursor.fetchall()]
            return result

        return self._run(work)

    def explain_zone_lookup(self, zone):
        """EXPLAIN lines for the indexed zone lookup."""
        if not self.enabled:
            return {"enabled": False, "plan": []}
        spec = gateways_by_zone_query(zone)

        def work(cursor):
            cursor.execute("SET LOCAL enable_seqscan = off")
            cursor.execute("EXPLAIN " + spec.sql, spec.params)
            return {"enabled": True, "plan": [row[0] for row in cursor.fetchall()]}

        return self._run(work)
