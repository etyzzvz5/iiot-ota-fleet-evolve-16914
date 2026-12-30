"""Offline runtime wiring for the main entry point and HTTP transport."""

import json
import pathlib
import sys
import threading
import unittest
import urllib.error
import urllib.request

from environment.app.http_server import create_server, supported_routes
from environment.app.main import MODULES, build_controller, runtime_diagnostics
from environment.app.postgres_store import PostgresFleetStore
from environment.app.redis_cache import RedisFleetCache


class TestRuntimeDiagnostics(unittest.TestCase):
    def test_diagnostics_cover_every_module_without_live_infra(self):
        diagnostics = runtime_diagnostics(env={})
        self.assertEqual(diagnostics["status"], "ok")
        self.assertEqual(diagnostics["modules"], MODULES)
        self.assertGreaterEqual(len(MODULES), 27)
        app_files = {
            path.stem
            for path in (
                pathlib.Path(__file__).resolve().parent.parent
                / "environment" / "app"
            ).glob("*.py")
        }
        self.assertLessEqual(set(MODULES), app_files)
        self.assertEqual(set(MODULES), app_files - {"__init__"})
        self.assertEqual(diagnostics["postgres"]["status"], "disabled")
        self.assertEqual(diagnostics["redis"]["status"], "disabled")
        self.assertEqual(diagnostics["api"]["gateways_count"], 320)
        self.assertIn("GET /health", diagnostics["routes"])
        self.assertEqual(supported_routes(), diagnostics["routes"])

    def test_runtime_trace_reaches_every_module(self):
        app_dir = (
            pathlib.Path(__file__).resolve().parent.parent / "environment" / "app"
        ).resolve()
        seen = set()

        def tracer(frame, event, arg):
            filename = pathlib.Path(frame.f_code.co_filename).resolve()
            if filename.parent == app_dir:
                seen.add(filename.stem)
            return tracer

        previous = sys.gettrace()
        sys.settrace(tracer)
        try:
            diagnostics = runtime_diagnostics(env={})
        finally:
            sys.settrace(previous)
        self.assertEqual(diagnostics["status"], "ok")
        self.assertEqual(set(MODULES) - seen, set())

    def test_dependency_stores_report_disabled_without_env(self):
        postgres = PostgresFleetStore({})
        cache = RedisFleetCache(capacity=3, ttl_seconds=60, env={})
        self.assertFalse(postgres.enabled)
        self.assertEqual(postgres.ping()["status"], "disabled")
        self.assertEqual(postgres.counts(), {"enabled": False})
        self.assertFalse(cache.enabled)
        self.assertEqual(cache.ping()["status"], "disabled")
        cache.put_gateway_state("gw-0001", "slot-A:1.4.0", zone="zone-1")
        self.assertEqual(cache.get_gateway_state("gw-0001"), "slot-A:1.4.0")
        self.assertEqual(cache.zone_members("zone-1"), ["gw-0001"])
        self.assertGreater(cache.ttl("gw-0001"), 0)
        self.assertTrue(cache.invalidate("gw-0001", zone="zone-1"))
        self.assertIsNone(cache.get_gateway_state("gw-0001"))
        self.assertEqual(cache.zone_members("zone-1"), [])

    def test_build_controller_without_env_keeps_local_components(self):
        controller = build_controller({})
        self.assertFalse(controller.postgres.enabled)
        self.assertFalse(controller.cache.enabled)
        self.assertEqual(controller.health_state()["status"], "ok")
        self.assertEqual(controller.metrics_snapshot()["fleet"]["gateways"], 320)


class TestHttpTransport(unittest.TestCase):
    def setUp(self):
        self.controller = build_controller({})
        self.server = create_server(
            "127.0.0.1",
            0,
            self.controller,
            health_provider=lambda: runtime_diagnostics(self.controller, {}),
        )
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def request(self, method, path, payload=None):
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(
            "http://127.0.0.1:%d%s" % (self.port, path),
            data=data,
            headers=headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_health_gateways_metrics_over_tcp(self):
        status, body = self.request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "ok")
        self.assertGreaterEqual(len(body["modules"]), 27)
        self.assertEqual(body["postgres"]["status"], "disabled")
        self.assertEqual(body["redis"]["status"], "disabled")

        status, body = self.request("GET", "/api/v1/gateways")
        self.assertEqual(status, 200)
        self.assertEqual(body["count"], 320)
        self.assertEqual(
            set(body["gateways"][0]),
            {"id", "zone", "hardware_abi", "safety_interlock",
             "active_slot", "firmware"},
        )

        status, body = self.request(
            "POST", "/api/v1/heartbeats", {"gateway_id": "gw-0001", "ok": True}
        )
        self.assertEqual(status, 200)
        self.assertTrue(body["can_promote"])

        status, body = self.request("GET", "/metrics")
        self.assertEqual(status, 200)
        self.assertEqual(body["fleet"]["gateways"], 320)
        self.assertGreaterEqual(body["metrics"]["served_count"], 3)

    def test_unknown_route_and_gateway_over_tcp(self):
        status, body = self.request("GET", "/missing")
        self.assertEqual(status, 404)
        self.assertEqual(body["error"], "not_found")
        status, body = self.request(
            "POST", "/api/v1/manifests",
            {"gateway_id": "gw-9999", "manifest": {},
             "signature_hex": "ab", "public_key_hex": "cd"},
        )
        self.assertEqual(status, 404)
        status, body = self.request(
            "POST", "/api/v1/rollback",
            {"action": "begin", "gateway_id": "gw-9999",
             "idempotency_key": "k"},
        )
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
