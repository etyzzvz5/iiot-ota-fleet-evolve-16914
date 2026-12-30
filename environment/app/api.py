"""Controller wiring planner, manifest gate, watcher and rollback.

The controller owns the fleet registry, the telemetry watcher and the
slot command registry. Durable Postgres writes and shared Redis state
are injected by the main entry point when the deployment provides
them; without that environment the controller runs on its in memory
working set, which is the local unit level configuration. Core module
files are watched by modification time so a freshly applied rollout
implementation is picked up by the long lived HTTP process.
"""

import importlib
import json
import os
import pathlib
import threading
import time

from environment.app import (
    health_watcher,
    manifest_guard,
    ring_planner,
    rollback_mgr,)
from environment.app.audit_log import AuditLog
from environment.app.config import config_from_env
from environment.app.fleet_index import FleetIndex
from environment.app.metrics import ServiceMetrics
from environment.app.postgres_store import PostgresFleetStore
from environment.app.redis_cache import RedisFleetCache
from environment.app.reporting import RolloutRollup
from environment.app.seed_fleet import generate_fleet
from environment.app.validation import validate_heartbeat_payload

_CORE_MODULES = (ring_planner, manifest_guard, health_watcher, rollback_mgr)


def _module_mtimes():
    stamps = {}
    for module in _CORE_MODULES:
        try:
            stamps[module.__name__] = pathlib.Path(module.__file__).stat().st_mtime_ns
        except (OSError, TypeError):
            stamps[module.__name__] = 0
    return stamps


class FleetController:
    """Wires planner, manifest gate, watcher, and rollback together."""

    def __init__(self, gateways=None, env=None, postgres=None, cache=None):
        source = os.environ if env is None else env
        self.env = dict(source)
        self.config = config_from_env(self.env)
        self.gateways = list(gateways) if gateways is not None else generate_fleet()
        self.index = FleetIndex(self.gateways)
        self._by_id = {gateway["id"]: gateway for gateway in self.gateways}
        self.postgres = postgres if postgres is not None else PostgresFleetStore(self.env)
        self.cache = cache if cache is not None else RedisFleetCache(
            capacity=self.config.cache_capacity,
            ttl_seconds=self.config.cache_ttl_seconds,
            env=self.env,)
        self.metrics = ServiceMetrics()
        self.audit = AuditLog()
        self.rollup = RolloutRollup()
        self._lock = threading.Lock()
        self._mtimes = _module_mtimes()
        self.watcher = health_watcher.HealthWatcher(
            failure_rate_limit=self.config.failure_rate_limit,
            min_samples=self.config.min_samples,
            watchdog_reset_limit=self.config.watchdog_reset_limit,)
        self.rollback = rollback_mgr.RollbackManager(self.gateways)

    def _refresh_core(self):
        """Reload core modules when their files changed on disk."""
        stamps = _module_mtimes()
        if stamps == self._mtimes:
            return False
        with self._lock:
            if stamps == self._mtimes:
                return False
            for module in _CORE_MODULES:
                importlib.reload(module)
            self.watcher = health_watcher.HealthWatcher(
                failure_rate_limit=self.config.failure_rate_limit,
                min_samples=self.config.min_samples,
                watchdog_reset_limit=self.config.watchdog_reset_limit,)
            self.rollback = rollback_mgr.RollbackManager(self.gateways)
            self._mtimes = _module_mtimes()
            return True

    def seed_live(self):
        """Seed durable registry and shared cache when they are enabled."""
        result = {"postgres": {"enabled": False}, "redis": {"enabled": False}}
        if self.postgres.enabled:
            result["postgres"] = self.postgres.seed_gateways(self.gateways)
        if self.cache.enabled:
            result["redis"] = self.cache.seed_zone_members(self.gateways)
        return result

    def record_http(self, status, elapsed_ms):
        """Feed one HTTP outcome into the metrics registry."""
        self.metrics.record_request(status, elapsed_ms)

    def get_gateways(self):
        """Parity surface: the long lived gateway response shape."""
        self._refresh_core()
        return 200, {
            "gateways": [
                {
                    "id": gateway["id"],
                    "zone": gateway["zone"],
                    "hardware_abi": gateway["hardware_abi"],
                    "safety_interlock": gateway["safety_interlock"],
                    "active_slot": self.rollback.active_slot(gateway["id"]),
                    "firmware": gateway["firmware"],}
                for gateway in self.gateways
            ],
            "count": len(self.gateways),}

    def post_plan(self, payload=None):
        """Compute, persist and cache one canary wave plan."""
        self._refresh_core()
        request = payload or {}
        fractions = request.get("fractions") or self.config.wave_fractions
        try:
            plan = ring_planner.plan_waves(
                self.gateways, tuple(float(value) for value in fractions))
        except (TypeError, ValueError) as exc:
            return 400, {"error": "validation_error", "detail": str(exc)}
        persisted = self.postgres.record_plan(plan)
        self.cache.put_gateway_state(
            "plan-latest",
            json.dumps(
                {
                    "quotas": plan["quotas"],
                    "eligible_total": plan["eligible_total"],
                    "deferred": len(plan["deferred"]),},
                sort_keys=True,),)
        self.metrics.record_wave(sum(len(wave) for wave in plan["waves"]))
        self.audit.append(
            "plan", "rollout", "quotas=" + ",".join(str(q) for q in plan["quotas"]),
            int(time.time()),)
        body = dict(plan)
        body["plan_id"] = persisted.get("plan_id")
        return 200, body

    def post_manifest(self, payload):
        """Gate a bundle for one gateway; 422 before any dispatch."""
        self._refresh_core()
        gateway = self._by_id.get(payload.get("gateway_id", ""))
        if gateway is None:
            return 404, {"error": "gateway_not_found"}
        manifest = payload.get("manifest")
        try:
            manifest_guard.verify_manifest(
                manifest,
                payload["signature_hex"],
                payload["public_key_hex"],
                gateway["hardware_abi"],)
        except manifest_guard.ManifestRejected as exc:
            self._persist_manifest(payload, manifest, False, exc.reason)
            self.audit.append(
                "manifest_rejected", gateway["id"], exc.reason, int(time.time()))
            return exc.status_code, {"error": exc.reason}
        except (KeyError, TypeError, AttributeError):
            return 422, {"error": "malformed_request"}
        self._persist_manifest(payload, manifest, True, None)
        self.cache.put_gateway_state(
            gateway["id"],
            "manifest-accepted:" + str(manifest["bundle_id"]),
            zone=gateway["zone"],)
        self.audit.append(
            "manifest_accepted", gateway["id"], str(manifest["bundle_id"]),
            int(time.time()),)
        return 200, {"accepted": True, "bundle_id": manifest["bundle_id"]}

    def _persist_manifest(self, payload, manifest, accepted, reason):
        if not isinstance(manifest, dict):
            return
        needed = ("bundle_id", "version", "hardware_abi", "payload_sha256")
        if any(field not in manifest for field in needed):
            return
        if not isinstance(manifest["hardware_abi"], (list, tuple)):
            return
        self.postgres.record_manifest(
            manifest, payload.get("signature_hex", ""), accepted, reason)

    def post_heartbeat(self, payload):
        """Record one heartbeat and answer with promotion state."""
        self._refresh_core()
        try:
            observation = validate_heartbeat_payload(payload)
        except Exception as exc:
            return 400, {"error": "validation_error", "detail": str(exc)}
        gateway = self._by_id.get(observation["gateway_id"])
        if gateway is None:
            return 404, {"error": "gateway_not_found"}
        self.watcher.record(
            observation["gateway_id"],
            observation["ok"],
            observation["watchdog_resets"],)
        self.metrics.record_heartbeat(observation["ok"])
        self.rollup.record(
            gateway["zone"], observation["ok"], int(time.time()),
            observation["watchdog_resets"],)
        persisted = self.postgres.record_heartbeat(
            observation["gateway_id"],
            observation["ok"],
            observation["watchdog_resets"],)
        self.cache.put_gateway_state(
            observation["gateway_id"],
            "heartbeat-ok" if observation["ok"] else "heartbeat-failed",
            zone=gateway["zone"],)
        stats = self.watcher.stats()
        return 200, {
            "can_promote": self.watcher.can_promote(),
            "stats": stats,
            "heartbeat_id": persisted.get("heartbeat_id"),}

    def post_rollback(self, payload):
        """Open or advance one A/B slot switch command."""
        self._refresh_core()
        try:
            if payload.get("action") == "begin":
                command = self.rollback.begin(
                    payload["gateway_id"], payload["idempotency_key"])
            else:
                command = self.rollback.transition(
                    payload["command_id"], payload["to_state"])
        except rollback_mgr.InvalidTransition as exc:
            return 409, {"error": str(exc)}
        except KeyError:
            return 404, {"error": "not_found"}
        gateway = self._by_id.get(command["gateway_id"], {})
        active = self.rollback.active_slot(command["gateway_id"])
        self.postgres.record_slot_command(command, active_slot=active)
        self.cache.put_gateway_state(
            command["gateway_id"],
            "slot-" + active + ":" + command["state"],
            zone=gateway.get("zone"),)
        self.audit.append(
            "slot_command", command["gateway_id"],
            command["command_id"] + ":" + command["state"], int(time.time()),)
        body = dict(command)
        body["active_slot"] = active
        return 200, body

    def metrics_snapshot(self):
        """Metrics, watcher, registry and dependency counters."""
        self._refresh_core()
        return {
            "metrics": self.metrics.snapshot(),
            "watcher": self.watcher.stats(),
            "rollback": self.rollback.summary(),
            "fleet": self.index.stats(),
            "rollup": self.rollup.summary(),
            "audit": self.audit.summary(),
            "postgres": self.postgres.describe(),
            "redis": self.cache.describe(),}

    def health_state(self):
        """Dependency health with live counts when stores are enabled."""
        checks = {}
        status = "ok"
        try:
            postgres = self.postgres.ping()
            if self.postgres.enabled:
                postgres = dict(postgres)
                postgres["counts"] = self.postgres.counts()
            checks["postgres"] = postgres
            if self.postgres.enabled and postgres.get("status") != "ok":
                status = "degraded"
        except Exception as exc:
            checks["postgres"] = {
                "enabled": self.postgres.enabled,
                "status": "down",
                "detail": str(exc),}
            status = "down"
        try:
            redis_state = self.cache.ping()
            if self.cache.enabled:
                redis_state = dict(redis_state)
                redis_state["stats"] = self.cache.stats()
            checks["redis"] = redis_state
            if self.cache.enabled and redis_state.get("status") != "ok":
                status = "degraded" if status == "ok" else status
        except Exception as exc:
            checks["redis"] = {
                "enabled": self.cache.enabled,
                "status": "down",
                "detail": str(exc),}
            status = "down"
        return {"status": status, "postgres": checks["postgres"],
                "redis": checks["redis"]}
