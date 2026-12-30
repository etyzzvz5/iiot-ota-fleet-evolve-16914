"""Live Postgres, Redis and HTTP integration checks.

The suite runs when REQUIRE_LIVE_INFRA=1 or PGHOST is present, which is
the docker compose verify configuration. It talks to Postgres through
pg8000, to Redis through redis.Redis and to the api service through
urllib.request, then cross-checks the durable rows and cache keys
those calls produced.
"""

import contextlib
import hashlib
import json
import os
import unittest
import urllib.error
import urllib.request
import uuid

from environment.app.manifest_guard import (
    canonical_manifest_bytes,
    ed25519_public_key,
    ed25519_sign,
)
from environment.app.postgres_store import PostgresFleetStore
from environment.app.redis_cache import RedisFleetCache

LIVE = os.environ.get("REQUIRE_LIVE_INFRA") == "1" or bool(os.environ.get("PGHOST"))
API_BASE_URL = os.environ.get("API_BASE_URL", "http://api:8080").rstrip("/")
SEED_BYTES = bytes(range(32))


@contextlib.contextmanager
def pg_cursor():
    import pg8000.dbapi

    connection = pg8000.dbapi.connect(
        host=os.environ["PGHOST"],
        port=int(os.environ.get("PGPORT") or 5432),
        database=os.environ.get("PGDATABASE") or "ota_fleet",
        user=os.environ.get("PGUSER") or "ota",
        password=os.environ.get("PGPASSWORD") or None,
        timeout=5,
    )
    cursor = None
    try:
        cursor = connection.cursor()
        yield cursor
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


@contextlib.contextmanager
def redis_client():
    import redis

    client = redis.Redis(
        host=os.environ["REDIS_HOST"],
        port=int(os.environ.get("REDIS_PORT") or 6379),
        db=int(os.environ.get("REDIS_DB") or 0),
        password=os.environ.get("REDIS_PASSWORD") or None,
        decode_responses=True,
        socket_connect_timeout=5,
        socket_timeout=5,
    )
    try:
        yield client
    finally:
        client.close()


def http_json(method, path, payload=None):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(
        API_BASE_URL + path, data=data, headers=headers, method=method
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def signed_bundle(bundle_id, abi=("abi-v2", "abi-v3")):
    manifest = {
        "bundle_id": bundle_id,
        "version": "2.0.0",
        "hardware_abi": list(abi),
        "payload_sha256": hashlib.sha256(b"firmware-image").hexdigest(),
    }
    signature = ed25519_sign(SEED_BYTES, canonical_manifest_bytes(manifest))
    public = ed25519_public_key(SEED_BYTES)
    return manifest, signature.hex(), public.hex()


@unittest.skipUnless(LIVE, "live infrastructure is not configured")
class TestLiveIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.suffix = uuid.uuid4().hex[:12]

    def test_01_health_reports_real_postgres_and_redis(self):
        status, body = http_json("GET", "/health")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["status"], "ok")
        self.assertGreaterEqual(len(body["modules"]), 27)
        self.assertEqual(body["postgres"]["select_1"], 1)
        self.assertGreaterEqual(body["postgres"]["counts"]["gateways"], 320)
        self.assertTrue(body["redis"]["ping"])
        self.assertGreater(body["redis"]["stats"]["total_commands_processed"], 0)
        with pg_cursor() as cursor:
            cursor.execute("SELECT 1")
            self.assertEqual(cursor.fetchone()[0], 1)
        with redis_client() as client:
            self.assertTrue(client.ping())

    def test_02_postgres_schema_and_seeded_registry(self):
        with pg_cursor() as cursor:
            cursor.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public'"
            )
            tables = {row[0] for row in cursor.fetchall()}
            self.assertLessEqual(
                {
                    "gateways",
                    "abi_variants",
                    "slot_states",
                    "manifests",
                    "heartbeats",
                    "slot_commands",
                    "rollout_plans",
                    "plan_waves",
                    "audit_events",
                },
                tables,
            )
            cursor.execute(
                "SELECT indexname FROM pg_indexes WHERE schemaname = 'public'"
            )
            indexes = {row[0] for row in cursor.fetchall()}
            for name in (
                "idx_gateways_zone",
                "idx_heartbeats_gateway",
                "idx_slot_commands_gateway",
                "idx_plan_waves_plan",
            ):
                self.assertIn(name, indexes)
            cursor.execute("SELECT count(*) FROM gateways")
            self.assertEqual(cursor.fetchone()[0], 320)
            cursor.execute(
                "SELECT count(*) FROM gateways WHERE zone = %s", ("zone-1",)
            )
            self.assertEqual(cursor.fetchone()[0], 40)
            cursor.execute(
                "SELECT count(*) FROM gateways WHERE safety_interlock"
            )
            self.assertEqual(cursor.fetchone()[0], 42)
            cursor.execute("SELECT count(*) FROM abi_variants")
            self.assertGreaterEqual(cursor.fetchone()[0], 2)
            cursor.execute("SELECT count(*) FROM slot_states")
            self.assertGreaterEqual(cursor.fetchone()[0], 2)
            cursor.execute("SET LOCAL enable_seqscan = off")
            cursor.execute(
                "EXPLAIN SELECT id, active_slot FROM gateways "
                "WHERE zone = %s ORDER BY id",
                ("zone-1",),
            )
            plan = "\n".join(row[0] for row in cursor.fetchall())
            self.assertIn("idx_gateways_zone", plan)
            self.assertNotIn("Seq Scan on gateways", plan)
        counts = PostgresFleetStore().counts()
        self.assertTrue(counts["enabled"])
        self.assertEqual(counts["gateways"], 320)

    def test_03_plan_persists_waves_and_cache_state(self):
        with redis_client() as client:
            commands_before = int(client.info("stats")["total_commands_processed"])
        status, body = http_json("POST", "/api/v1/plan", {})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["quotas"], [14, 70, 278])
        self.assertEqual([len(wave) for wave in body["waves"]], [14, 56, 208])
        self.assertEqual(len(body["deferred"]), 42)
        self.assertEqual(body["eligible_total"], 278)
        self.assertIsNotNone(body["plan_id"])
        scheduled = [gid for wave in body["waves"] for gid in wave]
        self.assertEqual(len(scheduled), len(set(scheduled)))
        self.assertTrue(set(scheduled).isdisjoint(body["deferred"]))
        with pg_cursor() as cursor:
            cursor.execute(
                "SELECT eligible_total, deferred_count, quotas "
                "FROM rollout_plans WHERE id = %s",
                (body["plan_id"],),
            )
            row = cursor.fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row[0], 278)
            self.assertEqual(row[1], 42)
            quotas = row[2] if isinstance(row[2], list) else json.loads(row[2])
            self.assertEqual(quotas, [14, 70, 278])
            cursor.execute(
                "SELECT wave_index, count(*) FROM plan_waves "
                "WHERE plan_id = %s GROUP BY wave_index ORDER BY wave_index",
                (body["plan_id"],),
            )
            self.assertEqual(
                [(row[0], row[1]) for row in cursor.fetchall()],
                [(0, 14), (1, 56), (2, 208)],
            )
        with redis_client() as client:
            raw = client.get("ota:gateway-state:plan-latest")
            self.assertIsNotNone(raw)
            self.assertEqual(json.loads(raw)["quotas"], [14, 70, 278])
            ttl = client.ttl("ota:gateway-state:plan-latest")
            self.assertGreater(ttl, 0)
            self.assertLessEqual(ttl, 3600)
            self.assertEqual(len(client.smembers("ota:zone-members:zone-1")), 40)
            commands_after = int(client.info("stats")["total_commands_processed"])
            self.assertGreater(commands_after, commands_before)

    def test_04_manifest_gate_persists_decisions(self):
        status, gateways = http_json("GET", "/api/v1/gateways")
        self.assertEqual(status, 200)
        gateway = gateways["gateways"][0]
        bundle_id = "fw-live-" + self.suffix
        manifest, signature, public = signed_bundle(bundle_id)
        status, body = http_json(
            "POST",
            "/api/v1/manifests",
            {
                "gateway_id": gateway["id"],
                "manifest": manifest,
                "signature_hex": signature,
                "public_key_hex": public,
            },
        )
        self.assertEqual(status, 200, body)
        self.assertTrue(body["accepted"])
        with pg_cursor() as cursor:
            cursor.execute(
                "SELECT accepted, reason FROM manifests WHERE bundle_id = %s",
                (bundle_id,),
            )
            row = cursor.fetchone()
            self.assertIsNotNone(row)
            self.assertTrue(row[0])
        with redis_client() as client:
            state = client.get("ota:gateway-state:" + gateway["id"])
            self.assertEqual(state, "manifest-accepted:" + bundle_id)
            self.assertGreater(client.ttl("ota:gateway-state:" + gateway["id"]), 0)

        other_abi = "abi-v3" if gateway["hardware_abi"] == "abi-v2" else "abi-v2"
        rejected_id = "fw-live-rejected-" + self.suffix
        manifest, signature, public = signed_bundle(
            rejected_id, abi=(other_abi,)
        )
        status, body = http_json(
            "POST",
            "/api/v1/manifests",
            {
                "gateway_id": gateway["id"],
                "manifest": manifest,
                "signature_hex": signature,
                "public_key_hex": public,
            },
        )
        self.assertEqual(status, 422, body)
        self.assertEqual(body["error"], "abi_mismatch")
        with pg_cursor() as cursor:
            cursor.execute(
                "SELECT accepted, reason FROM manifests WHERE bundle_id = %s",
                (rejected_id,),
            )
            row = cursor.fetchone()
            self.assertIsNotNone(row)
            self.assertFalse(row[0])
            self.assertEqual(row[1], "abi_mismatch")

    def test_05_heartbeats_persist_and_halt_promotion(self):
        gateway_id = "gw-0007"
        with pg_cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM heartbeats WHERE gateway_id = %s",
                (gateway_id,),
            )
            before = cursor.fetchone()[0]
        for _ in range(3):
            status, body = http_json(
                "POST",
                "/api/v1/heartbeats",
                {"gateway_id": gateway_id, "ok": True, "watchdog_resets": 0},
            )
            self.assertEqual(status, 200, body)
            self.assertIsNotNone(body["heartbeat_id"])
        with pg_cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM heartbeats WHERE gateway_id = %s",
                (gateway_id,),
            )
            self.assertEqual(cursor.fetchone()[0], before + 3)
        with redis_client() as client:
            self.assertEqual(
                client.get("ota:gateway-state:" + gateway_id), "heartbeat-ok"
            )
            self.assertIn(
                gateway_id, client.smembers("ota:zone-members:zone-7")
            )
        body = {}
        for index in range(40):
            status, body = http_json(
                "POST",
                "/api/v1/heartbeats",
                {"gateway_id": "gw-%04d" % (index + 1), "ok": False},
            )
            self.assertEqual(status, 200, body)
        self.assertFalse(body["can_promote"])
        self.assertTrue(body["stats"]["halted"])

    def test_06_rollback_command_persists_slot_flip(self):
        status, gateways = http_json("GET", "/api/v1/gateways")
        self.assertEqual(status, 200)
        gateway = next(g for g in gateways["gateways"] if g["id"] == "gw-0011")
        key = "live-" + self.suffix
        status, command = http_json(
            "POST",
            "/api/v1/rollback",
            {"action": "begin", "gateway_id": "gw-0011",
             "idempotency_key": key},
        )
        self.assertEqual(status, 200, command)
        status, again = http_json(
            "POST",
            "/api/v1/rollback",
            {"action": "begin", "gateway_id": "gw-0011",
             "idempotency_key": key},
        )
        self.assertEqual(status, 200, again)
        self.assertEqual(again["command_id"], command["command_id"])
        status, body = http_json(
            "POST",
            "/api/v1/rollback",
            {"command_id": command["command_id"], "to_state": "VERIFIED"},
        )
        self.assertEqual(status, 409, body)
        status, body = http_json(
            "POST",
            "/api/v1/rollback",
            {"command_id": command["command_id"], "to_state": "FLASHING"},
        )
        self.assertEqual(status, 200, body)
        status, body = http_json(
            "POST",
            "/api/v1/rollback",
            {"command_id": command["command_id"], "to_state": "VERIFIED"},
        )
        self.assertEqual(status, 200, body)
        self.assertNotEqual(body["active_slot"], gateway["active_slot"])
        with pg_cursor() as cursor:
            cursor.execute(
                "SELECT state, gateway_id FROM slot_commands "
                "WHERE command_id = %s AND idempotency_key = %s",
                (command["command_id"], key),
            )
            row = cursor.fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row[0], "VERIFIED")
            cursor.execute(
                "SELECT active_slot FROM gateways WHERE id = %s", ("gw-0011",)
            )
            self.assertEqual(cursor.fetchone()[0], body["active_slot"])
        with redis_client() as client:
            state = client.get("ota:gateway-state:gw-0011")
            self.assertEqual(state, "slot-" + body["active_slot"] + ":VERIFIED")

    def test_07_direct_cache_round_trip_and_metrics(self):
        cache = RedisFleetCache(capacity=50, ttl_seconds=120)
        subject = "live-" + self.suffix
        cache.put_gateway_state(subject, "probe", zone="zone-1")
        self.assertEqual(cache.get_gateway_state(subject), "probe")
        self.assertGreater(cache.ttl(subject), 0)
        self.assertIn(subject, cache.zone_members("zone-1"))
        self.assertTrue(cache.invalidate(subject, zone="zone-1"))
        self.assertIsNone(cache.get_gateway_state(subject))
        self.assertNotIn(subject, cache.zone_members("zone-1"))
        status, body = http_json("GET", "/metrics")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["fleet"]["gateways"], 320)
        self.assertTrue(body["postgres"]["enabled"])
        self.assertTrue(body["redis"]["enabled"])


if __name__ == "__main__":
    unittest.main()
