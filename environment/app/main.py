"""Main entry point for the IIoT OTA fleet controller.

The entry point assembles configuration, the Postgres fleet store, the
Redis gateway cache, the controller and the HTTP transport. Startup
seeds the durable registry, runs the runtime diagnostics once, and the
health route runs the same diagnostics so operators see dependency
state beside component state. Diagnostics exercise every business
module at runtime, which keeps the module graph honest.
"""

import argparse
import hashlib
import json
import os
import sys

from environment.app import (
    api,
    audit_log,
    capacity,
    clock,
    config,
    errors,
    fleet_index,
    health,
    health_watcher,
    http_server,
    manifest_guard,
    metrics,
    models,
    postgres_store,
    queueing,
    rate_limit,
    redis_cache,
    reporting,
    repository,
    ring_planner,
    rollback_mgr,
    rollout_report,
    schema_registry,
    seed_fleet,
    serialization,
    validation,)

MODULES = [
    "api",
    "audit_log",
    "capacity",
    "clock",
    "config",
    "errors",
    "fleet_index",
    "health",
    "health_watcher",
    "http_server",
    "main",
    "manifest_guard",
    "metrics",
    "models",
    "postgres_store",
    "queueing",
    "rate_limit",
    "redis_cache",
    "reporting",
    "repository",
    "ring_planner",
    "rollback_mgr",
    "rollout_report",
    "schema_registry",
    "seed_fleet",
    "serialization",
    "validation",]

SAMPLE_EPOCH = 1767225600


def build_controller(env=None):
    """Assemble a controller from an environment mapping."""
    source = os.environ if env is None else env
    return api.FleetController(env=source)


def runtime_diagnostics(controller=None, env=None):
    """Exercise every module and report dependency state."""
    source = os.environ if env is None else env
    controller = controller or build_controller(source)
    fleet = controller.gateways

    manual = clock.ManualClock(SAMPLE_EPOCH)
    manual.advance(60)
    clock_state = {
        "system_epoch": clock.SystemClock().epoch_seconds(),
        "manual_epoch": manual.epoch_seconds(),
        "window_bounds": clock.window_bounds(SAMPLE_EPOCH + 3600, 3600),
        "in_window": clock.in_window(SAMPLE_EPOCH + 1, SAMPLE_EPOCH + 3600, 3600),
        "age_seconds": clock.age_seconds(SAMPLE_EPOCH, SAMPLE_EPOCH + 60),
        "bucket_start": clock.bucket_start(SAMPLE_EPOCH + 3599, 3600),
        "bucket_range": clock.bucket_range(SAMPLE_EPOCH, SAMPLE_EPOCH + 7200, 3600),
        "formatted": clock.format_epoch(SAMPLE_EPOCH),}
    profile = config.config_for_profile("local")
    config_state = {
        "profiles": config.profile_names(),
        "local_cache_capacity": profile.cache_capacity,
        "service": controller.config.as_dict(),
        "overridden_port": controller.config.with_overrides(port=9090).port,
        "from_env_port": config.config_from_env({"API_PORT": "8081"}).port,}
    error_status, error_body, error_headers = errors.error_response(
        errors.OverloadError(controller.config.retry_after_seconds))
    error_state = {
        "overload_status": error_status,
        "overload_body": error_body,
        "overload_headers": error_headers,
        "retryable": errors.is_retryable(errors.OverloadError(1)),
        "not_found_status": errors.status_for_code("not_found"),
        "validation": errors.ValidationError("gateway_id", "bad id").body(),
        "conflict_status": errors.ConflictError("clash").status,
        "not_found_code": errors.NotFoundError("gone").code,}
    gateway_record = models.GatewayRecord.from_mapping(fleet[0])
    manifest_record = models.ManifestRecord(
        "fw-diagnostics", "2.0.0", ("abi-v2", "abi-v3"),
        hashlib.sha256(b"diagnostics-image").hexdigest(),)
    heartbeat_record = models.HeartbeatRecord.from_mapping(
        {"gateway_id": fleet[0]["id"], "ok": True, "watchdog_resets": 1})
    command_record = models.SlotCommandRecord(
        "cmd-diagnostics", fleet[0]["id"], "PENDING", "A", "B", "diag-key")
    model_state = {
        "gateway": gateway_record.to_dict(),
        "parity": gateway_record.parity_view("B"),
        "manifest": manifest_record.to_dict(),
        "heartbeat": heartbeat_record.to_dict(),
        "command": command_record.to_dict(),
        "command_terminal": command_record.terminal,}
    validation_state = {
        "gateway_id": validation.require_gateway_id(" " + fleet[0]["id"] + " "),
        "identifier": validation.require_identifier("bundle_1", "bundle_id"),
        "nonnegative": validation.require_nonnegative_int(3, "watchdog_resets"),
        "positive": validation.require_positive_int(2, "parallel"),
        "abi": validation.normalize_abi("ABI_V3"),
        "slot": validation.require_slot("b"),
        "clamped_rate": validation.clamp_rate(1.4),
        "fraction": validation.require_fraction(0.25),
        "heartbeat": validation.validate_heartbeat_payload(
            {"gateway_id": fleet[0]["id"], "ok": True}),}
    migrated = schema_registry.migrate_payload(
        {"gw": fleet[0]["id"], "zone": fleet[0]["zone"], "abi": "abi-v2", "lock": False,
         "slot": "A", "fw": "1.4.0"},
        1,)
    schema_state = {
        "versions": schema_registry.supported_versions(),
        "schema_v1": schema_registry.describe_schema(1),
        "schema_v2": schema_registry.describe_schema(2),
        "migrated_valid": schema_registry.validate_payload(migrated, 2),
        "downgraded": schema_registry.downgrade_payload(migrated),}
    encoded = serialization.encode_gateway(fleet[0])
    serialisation_state = {
        "canonical": serialization.canonical_json({"b": 1, "a": 2}),
        "digest": serialization.digest_payload({"a": 1}),
        "decoded": serialization.decode_gateway(encoded),
        "decoded_batch": serialization.decode_gateways(
            serialization.encode_gateways(fleet[:2])),
        "csv": serialization.parse_csv_line(
            serialization.csv_line(["gw-0001", "zone-1"])),
        "gateway_digest": serialization.gateway_digest(fleet[:4]),
        "fingerprint": serialization.manifest_fingerprint(
            manifest_record.to_dict(), "ab" * 64),}
    index = fleet_index.FleetIndex(fleet)
    index_state = {
        "stats": index.stats(),
        "zone_1": len(index.by_zone("zone-1")),
        "abi_v2": len(index.by_abi("abi-v2")),
        "zones": index.zones(),
        "eligible": len(index.eligible_ids()),
        "interlocked": len(index.interlocked_ids()),
        "search": len(index.search(zone="zone-1", safety_interlock=False)),
        "zone_summary": index.zone_summary()["zone-1"],
        "contains_first": fleet[0]["id"] in index,
        "first": index.get(fleet[0]["id"]),
        "length": len(index),}
    plan = ring_planner.plan_waves(fleet)
    planner_state = {
        "quotas": plan["quotas"],
        "wave_sizes": [len(wave) for wave in plan["waves"]],
        "eligible_total": plan["eligible_total"],
        "deferred": len(plan["deferred"]),
        "summary": ring_planner.fleet_summary(fleet),
        "sorted_first": ring_planner.sorted_gateways(fleet)[0]["id"],
        "ids_first": ring_planner.gateway_ids(fleet[:1]),
        "zone_counts": ring_planner.zone_counts(fleet),
        "abi_counts": ring_planner.abi_counts(fleet),
        "slot_counts": ring_planner.slot_counts(fleet),
        "interlock_count": ring_planner.interlock_count(fleet),
        "cumulative": ring_planner.cumulative_quotas(278),
        "sizes_from_quotas": ring_planner.wave_sizes([14, 70, 278]),
        "sort_key": ring_planner.gateway_sort_key(fleet[0]),}
    seed_state = {
        "digest": seed_fleet.fleet_digest(fleet),
        "summary": seed_fleet.summarise_fleet(fleet),
        "zone_1_members": len(seed_fleet.zone_members(fleet, "zone-1")),
        "interlocked": len(seed_fleet.interlocked_ids(fleet)),
        "problems": seed_fleet.validate_fleet(fleet),
        "regenerated_digest": seed_fleet.fleet_digest(seed_fleet.generate_fleet()),}
    manifest = manifest_record.to_dict()
    seed_bytes = bytes(range(32))
    signature = manifest_guard.ed25519_sign(
        seed_bytes, manifest_guard.canonical_manifest_bytes(manifest))
    public = manifest_guard.ed25519_public_key(seed_bytes)
    manifest_state = {
        "canonical_bytes": len(manifest_guard.canonical_manifest_bytes(manifest)),
        "digest": manifest_guard.manifest_digest(manifest),
        "present_fields": manifest_guard.present_fields(manifest),
        "abi_matrix": manifest_guard.abi_matrix(manifest),
        "decoded_hex": manifest_guard.decode_hex("abcd", 2).hex(),
        "is_hex_digest": manifest_guard.is_hex_digest(manifest["payload_sha256"]),
        "describe": manifest_guard.describe_manifest(manifest),
        "public_key_bytes": len(public),
        "signature_bytes": len(signature),
        "verify": manifest_guard.ed25519_verify(
            public, manifest_guard.canonical_manifest_bytes(manifest), signature),
        "accepted": manifest_guard.verify_manifest(
            manifest, signature.hex(), public.hex(), "abi-v2"
        )["bundle_id"],
        "rejected_status": manifest_guard.ManifestRejected("probe").status_code,}
    watcher = health_watcher.HealthWatcher()
    watcher.record(fleet[0]["id"], True)
    watcher.record_batch([(fleet[1]["id"], True, 0), (fleet[2]["id"], False, 1)])
    watcher_state = {
        "stats": watcher.stats(),
        "can_promote": watcher.can_promote(),
        "halted": watcher.halted,
        "halt_reason": watcher.halt_reason,
        "failures": watcher.failures(),
        "watchdog_resets": watcher.watchdog_resets(),
        "failure_rate": watcher.failure_rate(),
        "per_gateway": watcher.per_gateway(),
        "recent": watcher.recent(2),}
    watcher.reset()
    watcher_state["after_reset_samples"] = watcher.stats()["samples"]
    manager = rollback_mgr.RollbackManager(fleet)
    command = manager.begin(fleet[0]["id"], "diagnostics-key")
    manager.transition(command["command_id"], "FLASHING")
    rollback_state = {
        "command": manager.command(command["command_id"]),
        "commands": len(manager.commands()),
        "commands_for": len(manager.commands_for(fleet[0]["id"])),
        "active_slot": manager.active_slot(fleet[0]["id"]),
        "slot_map_size": len(manager.slot_map()),
        "state_counts": manager.state_counts(),
        "summary": manager.summary(),
        "other_slot": rollback_mgr.other_slot("A"),
        "is_terminal": rollback_mgr.is_terminal("VERIFIED"),
        "states": list(rollback_mgr.STATES),}
    capacity_state = capacity.plan_capacity(278, (0.05, 0.25, 1.0))
    capacity_state.update(
        {
            "headcounts": capacity.wave_headcounts(278, (0.05, 0.25, 1.0)),
            "dispatch_seconds": capacity.estimate_dispatch_seconds(56, 16, 45.0),
            "required_parallel": capacity.required_parallel(208, 45.0, 900.0),
            "utilisation": capacity.utilisation(10, 0.05, 4),
            "inflight": capacity.little_law_inflight(20, 0.25),
            "cache_entries": capacity.cache_entries_for_memory(64),
            "cache_memory_mb": capacity.cache_memory_mb(5000),
            "headroom": capacity.throughput_headroom(120, 200),})
    service_metrics = metrics.ServiceMetrics()
    service_metrics.record_request(200, 5.0)
    service_metrics.record_cache(True)
    service_metrics.record_wave(14)
    service_metrics.record_heartbeat(False)
    counters = metrics.CounterRegistry()
    counters.increment("diagnostics", 2)
    histogram = metrics.LatencyHistogram()
    histogram.record(5.0)
    histogram.record(15.0)
    metrics_state = {
        "snapshot": service_metrics.snapshot(),
        "counter": counters.value("diagnostics"),
        "counter_snapshot": counters.snapshot(),
        "latency": histogram.summary(),
        "p50": histogram.percentile(0.5),}
    log = audit_log.AuditLog()
    log.append("diagnostics", fleet[0]["id"], "probe", SAMPLE_EPOCH)
    audit_state = {
        "summary": log.summary(),
        "chain_valid": log.verify_chain(),
        "entries_for": len(log.entries_for(fleet[0]["id"])),
        "latest_kind": log.latest()["kind"],
        "length": len(log),
        "controller_audit": controller.audit.summary(),}
    job_queue = queueing.DispatchQueue(max_attempts=3)
    job = job_queue.push("flash", {"gateway_id": fleet[0]["id"]}, priority=1, run_at=0)
    due = job_queue.pop_due(now=1, limit=1)
    if due:
        job_queue.complete(due[0])
    retry_job = job_queue.push("verify", {"gateway_id": fleet[1]["id"]}, run_at=0)
    popped = job_queue.pop_due(now=1, limit=1)
    if popped:
        job_queue.fail(popped[0], now=1)
    queue_state = {
        "job": job.to_dict(),
        "retry_job": retry_job.to_dict(),
        "stats": job_queue.stats(),
        "length": len(job_queue),}
    bucket = rate_limit.TokenBucket(3, 1.0)
    limiter = rate_limit.SlidingWindowLimiter(10, 60)
    limiter_state = {
        "token_allowed": bucket.allow(),
        "token_available": bucket.available(),
        "token_stats": bucket.stats(),
        "window_allowed": limiter.allow(fleet[0]["id"]),
        "window_remaining": limiter.remaining(fleet[0]["id"]),
        "window_stats": limiter.stats(),}
    query_specs = [
        repository.gateway_upsert_query(fleet[0]),
        repository.gateways_by_zone_query("zone-1"),
        repository.heartbeat_insert_query(fleet[0]["id"], True, 0),
        repository.heartbeat_window_query(fleet[0]["id"]),
        repository.manifest_insert_query(manifest, signature.hex(), True, None),
        repository.slot_command_upsert_query(command),
        repository.slot_command_update_query(command),
        repository.zone_rollup_query(),]
    repository_state = {
        "queries": [spec.describe() for spec in query_specs],
        "expected_indexes": repository.expected_indexes(),
        "explain": repository.parse_explain_plan(
            "Index Scan using idx_gateways_zone on gateways "
            "(cost=0.43..8.45 rows=12 width=32)"),}
    rollup = reporting.RolloutRollup()
    rollup.record("zone-1", True, SAMPLE_EPOCH + 10)
    rollup.record("zone-1", False, SAMPLE_EPOCH + 20, watchdog_resets=2)
    reporting_state = {
        "hourly": rollup.hourly(),
        "summary": rollup.summary(),
        "zone_mix": rollup.zone_mix(),
        "csv": reporting.render_csv(rollup.hourly(), ["bucket_start", "samples"]),
        "json": reporting.render_json(rollup.summary()),
        "top_zones": reporting.top_zones(rollup.zone_mix(), 1),}
    report_state = {
        "summary": rollout_report.summarise_plan(plan, fleet),
        "zone_matrix": rollout_report.wave_zone_matrix(plan, fleet),
        "abi_matrix": rollout_report.wave_abi_matrix(plan, fleet),
        "deferred": rollout_report.deferred_summary(plan, fleet),
        "readiness": rollout_report.promotion_readiness(watcher_state["stats"], plan),
        "text": rollout_report.render_plan_text(plan, fleet),}
    registry = health.HealthRegistry()
    registry.register("fleet", health.fleet_check(index))
    registry.register("watcher", health.watcher_check(watcher))
    local_cache = redis_cache.RedisFleetCache(capacity=3, ttl_seconds=60, env={})
    local_cache.put_gateway_state(fleet[0]["id"], "diagnostics", zone="zone-1")
    health_state = {
        "registry": registry.run(),
        "names": registry.names(),
        "default": health.default_registry(index, local_cache, watcher).run(),
        "cache_check": health.cache_check(local_cache, 3)(),}
    gateways_status, gateways_body = controller.get_gateways()
    api_state = {
        "gateways_status": gateways_status,
        "gateways_count": gateways_body["count"],
        "metrics": controller.metrics_snapshot()["fleet"],}
    dependency = controller.health_state()
    status = dependency["status"]
    if status == "ok" and health_state["default"]["status"] != "ok":
        status = "degraded"
    return {
        "status": status,
        "version": "v3.0.0",
        "modules": list(MODULES),
        "routes": http_server.supported_routes(),
        "clock": clock_state,
        "config": config_state,
        "errors": error_state,
        "models": model_state,
        "validation": validation_state,
        "schema": schema_state,
        "serialisation": serialisation_state,
        "fleet_index": index_state,
        "planner": planner_state,
        "seed": seed_state,
        "manifest": manifest_state,
        "watcher": watcher_state,
        "rollback": rollback_state,
        "capacity": capacity_state,
        "metrics": metrics_state,
        "audit": audit_state,
        "queue": queue_state,
        "rate_limit": limiter_state,
        "repository": repository_state,
        "reporting": reporting_state,
        "rollout_report": report_state,
        "health": health_state,
        "api": api_state,
        "postgres": dependency["postgres"],
        "redis": dependency["redis"],
        "postgres_config": controller.postgres.describe(),
        "redis_config": controller.cache.describe(),
        "postgres_store_class": postgres_store.PostgresFleetStore.__name__,
        "redis_cache_class": redis_cache.RedisFleetCache.__name__,}


def serve(host="0.0.0.0", port=8080, env=None):
    """Seed live stores, report diagnostics and serve HTTP."""
    source = os.environ if env is None else env
    controller = build_controller(source)
    seeded = controller.seed_live()
    diagnostics = runtime_diagnostics(controller, source)
    print(
        json.dumps(
            {
                "status": diagnostics["status"],
                "host": host,
                "port": int(port),
                "modules": len(diagnostics["modules"]),
                "seeded": seeded,},
            sort_keys=True,
            default=str,),
        flush=True,)
    return http_server.serve(
        host,
        int(port),
        controller,
        health_provider=lambda: runtime_diagnostics(controller, source),)


def main(argv=None):
    """Command line entry: self check or HTTP serving."""
    parser = argparse.ArgumentParser(description="IIoT OTA fleet controller")
    parser.add_argument("--host", default=os.environ.get("API_HOST", "0.0.0.0"))
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("API_PORT") or os.environ.get("PORT") or 8080),)
    parser.add_argument("--self-check", action="store_true")
    args = parser.parse_args(argv)
    if args.self_check:
        diagnostics = runtime_diagnostics()
        print(json.dumps(diagnostics, sort_keys=True, default=str))
        return 0 if diagnostics["status"] == "ok" else 1
    serve(host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
