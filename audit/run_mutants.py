"""Mutation testing against the reference implementation.

Each mutant is one textual change in a throwaway copy of the
repository with the reference solution applied. The full offline
behaviour suite runs against every mutant; a mutant counts as
detected when the suite fails. Results land in
audit/mutation_report.json.
"""

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
ENV = {
    key: value
    for key, value in os.environ.items()
    if key not in ("REQUIRE_LIVE_INFRA", "PGHOST", "REDIS_HOST", "API_BASE_URL")
}
ENV["PYTHONDONTWRITEBYTECODE"] = "1"

MUTANTS = [
    ('ring_planner.py', 'if gateway.get("safety_interlock"):', 'if not gateway.get("safety_interlock"):'),
    ('ring_planner.py', 'math.ceil(float(fraction) * int(total))', 'math.floor(float(fraction) * int(total))'),
    ('ring_planner.py', 'if cleaned[-1] != 1.0:', 'if False:'),
    ('ring_planner.py', 'if later <= earlier:', 'if False:'),
    ('manifest_guard.py', 'if gateway_abi not in matrix:', 'if False:'),
    ('manifest_guard.py', 're.compile(r"^[0-9a-fA-F]{64}$")', 're.compile(r"^[0-9a-fA-F]{63}$")'),
    ('manifest_guard.py', 'raise ManifestRejected("missing_field:" + field)', 'raise ManifestRejected("missing:" + field)'),
    ('manifest_guard.py', 'nonce_point + public + bytes(message)', 'public + nonce_point + bytes(message)'),
    ('manifest_guard.py', 'separators=(",", ":")', 'separators=(", ", ": ")'),
    ('health_watcher.py', 'failures / total > self.failure_rate_limit', 'failures / total >= self.failure_rate_limit'),
    ('health_watcher.py', 'if total >= self.min_samples', 'if total >= 1'),
    ('health_watcher.py', 'elif resets >= self.watchdog_reset_limit:', 'elif resets > self.watchdog_reset_limit:'),
    ('health_watcher.py', 'self._events.clear()\n            self._halted = False', 'self._events.clear()'),
    ('rollback_mgr.py', '"PENDING": ("FLASHING",),', '"PENDING": ("FLASHING", "VERIFIED"),'),
    ('rollback_mgr.py', 'self._slots[command["gateway_id"]] = command["target_slot"]', 'self._slots[command["gateway_id"]] = command["origin_slot"]'),
    ('rollback_mgr.py', 'if existing is not None:', 'if False:'),
    ('rollback_mgr.py', 'elif to_state == "ROLLED_BACK":', 'elif to_state == "NEVER":'),
    ('seed_fleet.py', 'rng.random() < 0.12', 'rng.random() < 0.20'),
    ('config.py', 'min_samples: int = 10', 'min_samples: int = 11'),
    ('fleet_index.py', 'if not gateway["safety_interlock"]]', 'if gateway["safety_interlock"]]'),
    ('capacity.py', 'math.ceil(float(fraction) * int(eligible_total))', 'math.floor(float(fraction) * int(eligible_total))'),
    ('metrics.py', 'return round(ordered[lower] * (1.0 - weight) + ordered[upper] * weight, 4)', 'return 0.0'),
    ('audit_log.py', 'previous = self._entries[-1]["entry_hash"] if self._entries else GENESIS', 'previous = GENESIS'),
    ('queueing.py', 'float(base_delay_seconds) * (2 ** (job.attempts - 1))', 'float(base_delay_seconds) * (1 ** (job.attempts - 1))'),
    ('rate_limit.py', 'if len(hits) < self.limit:', 'if True:'),
    ('repository.py', '"INSERT INTO heartbeats (gateway_id, ok, watchdog_resets) "', '"INSERT INTO heartbeat_log (gateway_id, ok, watchdog_resets) "'),
    ('reporting.py', '"failure_rate": round(row["failures"] / row["samples"], 4)', '"failure_rate": 0.0'),
    ('rollout_report.py', '"scheduled": sum(len(wave) for wave in waves),', '"scheduled": len(waves),'),
    ('health.py', '_RANK = {"ok": 0, "degraded": 1, "down": 2}', '_RANK = {"ok": 0, "degraded": 2, "down": 1}'),
    ('postgres_store.py', 'import pg8000.dbapi', 'import pg8000'),
    ('postgres_store.py', 'return {"enabled": False, "status": "disabled"}', 'return {"enabled": False, "status": "ok"}'),
    ('redis_cache.py', 'redis.Redis(', 'redis.StrictRedis('),
    ('http_server.py', 'server = ThreadingHTTPServer', 'server = object'),
    ('http_server.py', '"GET /health",', '"GET /healthz",'),
    ('main.py', '"main",', '"main_missing",'),
    ('validation.py', 'value.strip().lower().replace("_", "-")', 'value.strip().lower()'),
    ('serialization.py', 'sort_keys=True', 'sort_keys=False'),
    ('schema_registry.py', '"lock": "safety_interlock",', '"lock": "active_slot",'),
    ('models.py', 'if self.hardware_abi not in ABI_VARIANTS:', 'if False:'),
    ('clock.py', 'return lower < int(event_epoch) <= upper', 'return lower <= int(event_epoch) <= upper'),
    ('errors.py', 'status = 503', 'status = 500'),
    ('api.py', '"count": len(self.gateways),', '"count": len(self.gateways) - 1,'),
]


def main():
    results = []
    started = time.perf_counter()
    with tempfile.TemporaryDirectory() as td:
        base = pathlib.Path(td) / "reference"
        shutil.copytree(
            ROOT, base,
            ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"),
        )
        subprocess.run(
            ["bash", "solution/solve.sh", str(base)],
            cwd=base, check=True, capture_output=True, text=True,
            timeout=120, env=ENV,
        )
        for index, (name, old, new) in enumerate(MUTANTS, 1):
            work = pathlib.Path(td) / ("mutant_%02d" % index)
            shutil.copytree(base, work, ignore=shutil.ignore_patterns("__pycache__"))
            target = work / "environment" / "app" / name
            text = target.read_text(encoding="utf-8")
            if old not in text:
                raise AssertionError(
                    "mutant %d anchor missing in %s" % (index, name)
                )
            target.write_text(text.replace(old, new, 1), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
                cwd=work, capture_output=True, text=True, timeout=300, env=ENV,
            )
            detected = proc.returncode != 0
            results.append({
                "id": index,
                "file": name,
                "change": old + " => " + new,
                "detected": detected,
            })
            print("mutant %02d %s detected=%s" % (index, name, detected))
            shutil.rmtree(work)
    detected = sum(1 for row in results if row["detected"])
    report = {
        "total": len(results),
        "detected": detected,
        "kill_rate": round(detected / len(results), 4) if results else 0.0,
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "mutants": results,
    }
    (ROOT / "audit" / "mutation_report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({
        "total": report["total"],
        "detected": report["detected"],
        "kill_rate": report["kill_rate"],
        "elapsed_seconds": report["elapsed_seconds"],
    }))
    return 0 if report["kill_rate"] >= 0.95 else 1


if __name__ == "__main__":
    raise SystemExit(main())
