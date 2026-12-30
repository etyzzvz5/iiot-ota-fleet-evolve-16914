"""Behaviour coverage for the supporting service modules."""

import unittest

from environment.app.audit_log import AuditLog
from environment.app.capacity import (
    cache_entries_for_memory,
    cache_memory_mb,
    estimate_dispatch_seconds,
    little_law_inflight,
    plan_capacity,
    required_parallel,
    throughput_headroom,
    utilisation,
    wave_headcounts,
)
from environment.app.clock import (
    ManualClock,
    age_seconds,
    bucket_range,
    bucket_start,
    format_epoch,
    in_window,
)
from environment.app.config import (
    ServiceConfig,
    config_for_profile,
    config_from_env,
    profile_names,
)
from environment.app.errors import (
    ConflictError,
    NotFoundError,
    OverloadError,
    ValidationError,
    error_response,
    is_retryable,
    status_for_code,
)
from environment.app.fleet_index import FleetIndex
from environment.app.health import (
    HealthRegistry,
    cache_check,
    default_registry,
    fleet_check,
    watcher_check,
)
from environment.app.health_watcher import HealthWatcher
from environment.app.metrics import CounterRegistry, LatencyHistogram, ServiceMetrics
from environment.app.models import (
    GatewayRecord,
    HeartbeatRecord,
    ManifestRecord,
    SlotCommandRecord,
)
from environment.app.queueing import DispatchQueue
from environment.app.rate_limit import SlidingWindowLimiter, TokenBucket
from environment.app.reporting import (
    RolloutRollup,
    render_csv,
    render_json,
    top_zones,
)
from environment.app.repository import (
    expected_indexes,
    gateways_by_zone_query,
    heartbeat_insert_query,
    manifest_insert_query,
    parse_explain_plan,
    slot_command_upsert_query,
    zone_rollup_query,
)
from environment.app.rollout_report import (
    deferred_summary,
    promotion_readiness,
    render_plan_text,
    summarise_plan,
    wave_abi_matrix,
    wave_zone_matrix,
)
from environment.app.schema_registry import (
    describe_schema,
    downgrade_payload,
    migrate_payload,
    supported_versions,
    validate_payload,
)
from environment.app.seed_fleet import (
    fleet_digest,
    generate_fleet,
    interlocked_ids,
    summarise_fleet,
    validate_fleet,
    zone_members,
)
from environment.app.serialization import (
    canonical_json,
    csv_line,
    decode_gateway,
    decode_gateways,
    digest_payload,
    encode_gateway,
    encode_gateways,
    gateway_digest,
    manifest_fingerprint,
    parse_csv_line,
)
from environment.app.validation import (
    clamp_rate,
    normalize_abi,
    require_fraction,
    require_gateway_id,
    require_identifier,
    require_nonnegative_int,
    require_positive_int,
    require_slot,
    validate_heartbeat_payload,
)

T0 = 1767225600


class TestConfigAndErrors(unittest.TestCase):
    def test_default_config_values(self):
        config = ServiceConfig()
        self.assertEqual(config.port, 8080)
        self.assertEqual(config.cache_capacity, 5000)
        self.assertEqual(config.min_samples, 10)
        self.assertEqual(config.as_dict()["wave_fractions"], [0.05, 0.25, 1.0])

    def test_config_rejects_incoherent_values(self):
        with self.assertRaises(ValueError):
            ServiceConfig(port=0)
        with self.assertRaises(ValueError):
            ServiceConfig(failure_rate_limit=1.5)
        with self.assertRaises(ValueError):
            ServiceConfig(wave_fractions=(0.5, 0.25, 1.0))
        with self.assertRaises(ValueError):
            ServiceConfig(wave_fractions=(0.5,))

    def test_config_from_env_and_profiles(self):
        config = config_from_env({"API_PORT": "9090", "OTA_MIN_SAMPLES": "20"})
        self.assertEqual(config.port, 9090)
        self.assertEqual(config.min_samples, 20)
        self.assertIn("production", profile_names())
        self.assertEqual(config_for_profile("production").cache_capacity, 10000)
        with self.assertRaises(ValueError):
            config_for_profile("missing")
        with self.assertRaises(ValueError):
            config_from_env({"API_PORT": "wide"})

    def test_config_overrides_are_checked(self):
        changed = ServiceConfig().with_overrides(port=9091)
        self.assertEqual(changed.port, 9091)
        with self.assertRaises(ValueError):
            ServiceConfig().with_overrides(unknown_key=1)

    def test_error_shapes(self):
        status, body, headers = error_response(OverloadError(4))
        self.assertEqual(status, 503)
        self.assertEqual(body["retry_after"], 4)
        self.assertEqual(headers["Retry-After"], "4")
        self.assertTrue(is_retryable(OverloadError(1)))
        self.assertFalse(is_retryable(ValidationError("gateway_id", "bad")))
        self.assertEqual(status_for_code("not_found"), 404)
        self.assertEqual(NotFoundError("gone").status, 404)
        self.assertEqual(ConflictError("clash").status, 409)
        self.assertEqual(ValidationError("ts", "bad").body()["field"], "ts")


class TestClockValidationModels(unittest.TestCase):
    def test_manual_clock_and_windows(self):
        clock = ManualClock(100.0)
        self.assertEqual(clock.advance(30), 130.0)
        self.assertEqual(clock.epoch_seconds(), 130)
        with self.assertRaises(ValueError):
            clock.advance(-1)
        self.assertTrue(in_window(T0, T0 + 3599, 3600))
        self.assertFalse(in_window(T0, T0 + 3600, 3600))
        self.assertTrue(in_window(T0, T0, 3600))
        self.assertEqual(bucket_start(T0 + 3599, 3600), T0)
        self.assertEqual(len(bucket_range(T0, T0 + 7200, 3600)), 3)
        self.assertEqual(age_seconds(T0, T0 + 60), 60)
        self.assertTrue(format_epoch(T0).endswith("Z"))

    def test_validation_helpers(self):
        self.assertEqual(require_gateway_id(" gw-0001 "), "gw-0001")
        self.assertEqual(require_identifier("bundle_1", "bundle_id"), "bundle_1")
        for bad in ("", "has space", 42, None):
            with self.assertRaises(ValidationError):
                require_identifier(bad, "bundle_id")
        self.assertEqual(require_nonnegative_int(0, "resets"), 0)
        with self.assertRaises(ValidationError):
            require_nonnegative_int(-1, "resets")
        with self.assertRaises(ValidationError):
            require_positive_int(0, "parallel")
        self.assertEqual(normalize_abi("ABI_V3"), "abi-v3")
        with self.assertRaises(ValidationError):
            normalize_abi("abi-v9")
        self.assertEqual(require_slot("b"), "B")
        self.assertEqual(clamp_rate(1.4), 1.0)
        self.assertEqual(require_fraction(0.25), 0.25)
        with self.assertRaises(ValidationError):
            require_fraction(0)
        payload = validate_heartbeat_payload({"gateway_id": "gw-0001", "ok": True})
        self.assertEqual(payload["watchdog_resets"], 0)

    def test_records_round_trip(self):
        fleet = generate_fleet()
        record = GatewayRecord.from_mapping(fleet[0])
        self.assertEqual(record.to_dict(), fleet[0])
        self.assertEqual(record.parity_view("B")["active_slot"], "B")
        with self.assertRaises(ValueError):
            GatewayRecord("gw-1", "zone-1", "abi-v9", False, "A", "1.4.0")
        manifest = ManifestRecord("fw-1", "2.0.0", ["abi-v2"], "a" * 64)
        self.assertEqual(manifest.to_dict()["hardware_abi"], ["abi-v2"])
        heartbeat = HeartbeatRecord.from_mapping(
            {"gateway_id": "gw-0001", "ok": False, "watchdog_resets": 2}
        )
        self.assertEqual(heartbeat.to_dict()["watchdog_resets"], 2)
        command = SlotCommandRecord("cmd-1", "gw-0001", "PENDING", "A", "B", "k")
        self.assertFalse(command.terminal)
        self.assertEqual(
            SlotCommandRecord.from_mapping(command.to_dict()).command_id, "cmd-1"
        )


class TestFleetSeedAndIndex(unittest.TestCase):
    def test_seed_summary_and_validation(self):
        fleet = generate_fleet()
        summary = summarise_fleet(fleet)
        self.assertEqual(summary["gateways"], 320)
        self.assertEqual(summary["safety_interlock"], 42)
        self.assertEqual(summary["zones"]["zone-1"], 40)
        self.assertEqual(summary["digest"], fleet_digest(fleet))
        self.assertEqual(len(zone_members(fleet, "zone-1")), 40)
        self.assertEqual(len(interlocked_ids(fleet)), 42)
        self.assertEqual(validate_fleet(fleet), [])
        broken = [dict(fleet[0]), dict(fleet[0])]
        self.assertTrue(validate_fleet(broken))

    def test_fleet_index_views(self):
        fleet = generate_fleet()
        index = FleetIndex(fleet)
        self.assertEqual(len(index), 320)
        self.assertIn(fleet[0]["id"], index)
        self.assertEqual(index.get(fleet[0]["id"])["zone"], fleet[0]["zone"])
        self.assertIsNone(index.get("gw-9999"))
        self.assertEqual(len(index.by_zone("zone-1")), 40)
        self.assertEqual(len(index.zones()), 8)
        self.assertEqual(len(index.eligible_ids()), 278)
        self.assertEqual(len(index.interlocked_ids()), 42)
        self.assertEqual(
            len(index.search(zone="zone-1", safety_interlock=True))
            + len(index.search(zone="zone-1", safety_interlock=False)),
            40,
        )
        self.assertEqual(index.zone_summary()["zone-1"]["total"], 40)
        self.assertEqual(index.stats()["eligible"], 278)
        self.assertEqual(len(index.ids()), 320)
        self.assertGreater(len(index.by_abi("abi-v2")), 0)


class TestCapacityMetricsQueue(unittest.TestCase):
    def test_capacity_arithmetic(self):
        self.assertEqual(wave_headcounts(278, (0.05, 0.25, 1.0)), [14, 56, 208])
        self.assertEqual(estimate_dispatch_seconds(56, 16, 45.0), 180.0)
        self.assertGreaterEqual(required_parallel(208, 45.0, 900.0), 11)
        self.assertEqual(utilisation(10, 0.05, 4), 0.125)
        self.assertEqual(little_law_inflight(20, 0.25), 5.0)
        entries = cache_entries_for_memory(64)
        self.assertGreater(entries, 200000)
        self.assertAlmostEqual(cache_memory_mb(entries), 64.0, places=2)
        headroom = throughput_headroom(120, 200)
        self.assertEqual(headroom["headroom_per_second"], 80)
        plan = plan_capacity(278, (0.05, 0.25, 1.0))
        self.assertEqual([w["gateways"] for w in plan["waves"]], [14, 56, 208])
        self.assertGreater(plan["total_dispatch_seconds"], 0)

    def test_counters_and_latency(self):
        counters = CounterRegistry()
        counters.increment("requests", 3)
        counters.increment("requests")
        self.assertEqual(counters.value("requests"), 4)
        self.assertEqual(counters.snapshot()["requests"], 4)
        histogram = LatencyHistogram()
        for value in (1, 2, 3, 4, 100):
            histogram.record(value)
        summary = histogram.summary()
        self.assertEqual(summary["count"], 5)
        self.assertEqual(summary["p50_ms"], 3.0)
        self.assertEqual(summary["max_ms"], 100.0)
        self.assertGreater(summary["p95_ms"], summary["p50_ms"])

    def test_service_metrics_snapshot(self):
        metrics = ServiceMetrics()
        metrics.record_request(200, 12.0)
        metrics.record_request(503, 1.0)
        metrics.record_cache(True)
        metrics.record_cache(False)
        metrics.record_wave(14)
        metrics.record_heartbeat(False)
        snapshot = metrics.snapshot()
        self.assertEqual(snapshot["counters"]["requests"], 2)
        self.assertEqual(snapshot["cache_hit_rate"], 0.5)
        self.assertEqual(snapshot["counters"]["gateways_dispatched"], 14)
        self.assertEqual(snapshot["error_count"], 1)

    def test_dispatch_queue_retry_and_dead_letter(self):
        queue = DispatchQueue(max_attempts=2)
        job = queue.push("flash", {"gateway_id": "gw-0001"}, priority=1, run_at=0)
        later = queue.push("verify", {"gateway_id": "gw-0002"}, priority=5, run_at=100)
        due = queue.pop_due(now=1, limit=10)
        self.assertEqual([row.job_id for row in due], [job.job_id])
        queue.fail(job, now=1)
        self.assertEqual(job.state, "queued")
        self.assertGreater(job.run_at, 1)
        due = queue.pop_due(now=1000, limit=10)
        self.assertEqual(len(due), 2)
        for row in due:
            if row.job_id == job.job_id:
                queue.fail(row, now=1000)
            else:
                queue.complete(row)
        self.assertEqual(job.state, "dead")
        self.assertEqual(queue.stats()["dead_lettered"], 1)
        self.assertEqual(later.state, "complete")

    def test_dispatch_queue_backoff_doubles(self):
        queue = DispatchQueue(max_attempts=3)
        job = queue.push("flash", {"gateway_id": "gw-0001"}, run_at=0)
        queue.pop_due(now=0, limit=1)
        queue.fail(job, now=100, base_delay_seconds=5.0)
        self.assertEqual(job.run_at, 105.0)
        queue.pop_due(now=105, limit=1)
        queue.fail(job, now=200, base_delay_seconds=5.0)
        self.assertEqual(job.run_at, 210.0)

    def test_rate_limiters(self):
        now = [1000.0]
        bucket = TokenBucket(2, 1.0, clock=lambda: now[0])
        self.assertTrue(bucket.allow())
        self.assertTrue(bucket.allow())
        self.assertFalse(bucket.allow())
        now[0] += 1.0
        self.assertTrue(bucket.allow())
        self.assertEqual(bucket.stats()["denied"], 1)
        limiter = SlidingWindowLimiter(2, 60, clock=lambda: now[0])
        self.assertTrue(limiter.allow("gw-0001"))
        self.assertTrue(limiter.allow("gw-0001"))
        self.assertFalse(limiter.allow("gw-0001"))
        self.assertEqual(limiter.remaining("gw-0001"), 0)
        now[0] += 61
        self.assertTrue(limiter.allow("gw-0001"))


class TestAuditRepositoryReporting(unittest.TestCase):
    def test_audit_chain(self):
        log = AuditLog()
        log.append("plan", "rollout", "quotas=14,70,278", T0)
        log.append("manifest_accepted", "gw-0001", "fw-2.0.0", T0 + 1)
        self.assertTrue(log.verify_chain())
        self.assertEqual(len(log), 2)
        self.assertEqual(len(log.entries_for("gw-0001")), 1)
        self.assertEqual(log.latest()["kind"], "manifest_accepted")
        self.assertEqual(log.summary()["entries"], 2)
        log._entries[0]["detail"] = "tampered"
        self.assertFalse(log.verify_chain())

    def test_query_shapes_use_bound_parameters(self):
        zone_query = gateways_by_zone_query("zone-1")
        self.assertIn("zone = %s", zone_query.sql)
        self.assertEqual(zone_query.params, ("zone-1",))
        heartbeat = heartbeat_insert_query("gw-0001", True, 0)
        self.assertIn("INSERT INTO heartbeats", heartbeat.sql)
        manifest = manifest_insert_query(
            {"bundle_id": "fw-1", "version": "2.0.0",
             "hardware_abi": ["abi-v2"], "payload_sha256": "a" * 64},
            "ab" * 64, True, None,
        )
        self.assertIn("ON CONFLICT (bundle_id)", manifest.sql)
        command = slot_command_upsert_query(
            {"command_id": "cmd-1", "gateway_id": "gw-0001", "state": "PENDING",
             "origin_slot": "A", "target_slot": "B", "idempotency_key": "k"}
        )
        self.assertEqual(command.params[0], "cmd-1")
        self.assertIn("GROUP BY zone", zone_rollup_query().sql)
        self.assertIn("idx_gateways_zone", expected_indexes())
        self.assertEqual(zone_query.describe()["name"], "gateways_by_zone")

    def test_explain_plan_parsing(self):
        plan = (
            "Index Scan using idx_gateways_zone on gateways "
            "(cost=0.43..8.45 rows=12 width=32)\n"
            "Seq Scan on heartbeats rows=900"
        )
        parsed = parse_explain_plan(plan)
        self.assertEqual(parsed["index_scans"], 1)
        self.assertEqual(parsed["seq_scans"], 1)
        self.assertEqual(parsed["max_rows"], 900)
        self.assertTrue(parsed["uses_expected_index"])

    def test_rollup_and_rendering(self):
        rollup = RolloutRollup()
        rollup.record("zone-1", True, T0 + 10)
        rollup.record("zone-1", False, T0 + 20, watchdog_resets=2)
        rollup.record("zone-2", True, T0 + 3700)
        rows = rollup.hourly()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["samples"], 2)
        self.assertEqual(rows[0]["failure_rate"], 0.5)
        self.assertEqual(rollup.summary()["samples"], 3)
        self.assertEqual(rollup.zone_mix()["zone-1"]["failures"], 1)
        self.assertIn("bucket_start,samples", render_csv(rows, ["bucket_start", "samples"]))
        self.assertIn('"samples": 3', render_json(rollup.summary()))
        self.assertEqual(top_zones(rollup.zone_mix(), 1)[0], ("zone-1", 2))

    def test_rollout_report_views(self):
        fleet = generate_fleet()
        plan = {
            "waves": [[fleet[0]["id"]], [fleet[1]["id"], fleet[2]["id"]]],
            "quotas": [1, 3],
            "deferred": [fleet[3]["id"]],
            "eligible_total": 3,
        }
        summary = summarise_plan(plan, fleet)
        self.assertEqual(summary["scheduled"], 3)
        self.assertEqual(summary["wave_sizes"], [1, 2])
        self.assertEqual(len(wave_zone_matrix(plan, fleet)), 2)
        self.assertEqual(len(wave_abi_matrix(plan, fleet)), 2)
        self.assertEqual(deferred_summary(plan, fleet)["deferred"], 1)
        readiness = promotion_readiness(
            {"halted": False, "halt_reason": None, "samples": 5,
             "failure_rate": 0.0},
            plan,
        )
        self.assertTrue(readiness["can_promote"])
        self.assertIn("wave 1", render_plan_text(plan, fleet))

    def test_health_registry(self):
        fleet = generate_fleet()
        index = FleetIndex(fleet)
        registry = HealthRegistry()
        registry.register("fleet", fleet_check(index))
        registry.register("warm", lambda: {"status": "degraded"})
        self.assertEqual(registry.run()["status"], "degraded")
        self.assertEqual(registry.names(), ["fleet", "warm"])
        broken = HealthRegistry()
        broken.register("boom", lambda: 1 / 0)
        self.assertEqual(broken.run()["status"], "down")
        mixed = HealthRegistry()
        mixed.register("warm", lambda: {"status": "degraded"})
        mixed.register("boom", lambda: 1 / 0)
        self.assertEqual(mixed.run()["status"], "down")


        class FakeCache:
            def stats(self):
                return {"entries": 2}

        combined = default_registry(index, FakeCache(), HealthWatcher())
        self.assertEqual(combined.run()["status"], "ok")
        self.assertEqual(cache_check(FakeCache(), 5)()["entries"], 2)
        self.assertEqual(watcher_check(HealthWatcher())()["status"], "ok")


class TestSerialisationAndSchema(unittest.TestCase):
    def test_canonical_json_and_digest(self):
        self.assertEqual(canonical_json({"b": 1, "a": 2}), '{"a":2,"b":1}')
        self.assertEqual(digest_payload({"a": 1}), digest_payload({"a": 1}))
        self.assertNotEqual(digest_payload({"a": 1}), digest_payload({"a": 2}))

    def test_gateway_encoding_round_trip(self):
        fleet = generate_fleet()
        self.assertEqual(decode_gateway(encode_gateway(fleet[0])), fleet[0])
        self.assertEqual(decode_gateways(encode_gateways(fleet[:3])), fleet[:3])
        self.assertEqual(gateway_digest(fleet[:2]), gateway_digest(fleet[:2]))
        self.assertEqual(parse_csv_line(csv_line(["gw-0001", "zone-1"])),
                         ["gw-0001", "zone-1"])
        fingerprint = manifest_fingerprint({"bundle_id": "fw-1"}, "ab" * 64)
        self.assertEqual(len(fingerprint), 16)

    def test_schema_migration(self):
        self.assertEqual(supported_versions(), [1, 2])
        self.assertIn("gw", describe_schema(1)["fields"])
        migrated = migrate_payload(
            {"gw": "gw-0001", "zone": "zone-1", "abi": "abi-v2",
             "lock": False, "slot": "A", "fw": "1.4.0"},
            1,
        )
        self.assertEqual(migrated["id"], "gw-0001")
        self.assertTrue(validate_payload(migrated, 2))
        self.assertEqual(downgrade_payload(migrated)["gw"], "gw-0001")
        with self.assertRaises(ValueError):
            describe_schema(9)


if __name__ == "__main__":
    unittest.main()
