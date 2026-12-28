#!/usr/bin/env python3
"""Semantic mutation runner.

Copies the solved tree per mutant, applies one precise source mutation
to an evolved module, and runs the mapped behavioural test class.
A mutant is detected when the mapped tests fail. Writes
audit/mutation_report.json and prints a one-line summary.
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent.parent
APP = "environment/app"

# (id, file, old, new, test class)
MUTANTS = [
    ("planner-floor-quota", "ring_planner.py", "math.ceil(fraction * total)",
     "math.floor(fraction * total)", "PlannerTests"),
    ("planner-ignore-interlock", "ring_planner.py",
     'eligible = [g for g in ordered if not g.get("safety_interlock")]',
     "eligible = list(ordered)", "PlannerTests"),
    ("planner-deferred-empty", "ring_planner.py",
     'deferred = [g for g in ordered if g.get("safety_interlock")]',
     "deferred = []", "PlannerTests"),
    ("planner-no-fraction-validation", "ring_planner.py",
     "if list(fractions) != sorted(fractions) or fractions[-1] != 1.0:",
     "if False:", "PlannerTests"),
    ("planner-wave-overlap", "ring_planner.py",
     "wave = [g[\"id\"] for g in eligible[cursor:quota]]",
     "wave = [g[\"id\"] for g in eligible[:quota]]", "PlannerTests"),
    ("guard-skip-abi", "manifest_guard.py",
     "if gateway_abi not in abi_matrix:", "if False:", "ManifestTests"),
    ("guard-skip-signature", "manifest_guard.py",
     "if not ed25519_verify(public_key, message, signature):",
     "if False:", "ManifestTests"),
    ("guard-skip-digest", "manifest_guard.py",
     'if not _DIGEST_RE.match(str(manifest["payload_sha256"])):',
     "if False:", "ManifestTests"),
    ("guard-skip-required-fields", "manifest_guard.py",
     "if field not in manifest:", "if False:", "ManifestTests"),
    ("guard-verify-always-true", "manifest_guard.py",
     "return _encode_point(left) == _encode_point(right)",
     "return True", "ManifestTests"),
    ("guard-accept-empty-abi-matrix", "manifest_guard.py",
     "if not isinstance(abi_matrix, list) or not abi_matrix:",
     "if not isinstance(abi_matrix, list):", "ManifestTests"),
    ("watcher-limit-40pct", "health_watcher.py",
     "FAILURE_RATE_LIMIT = 0.04", "FAILURE_RATE_LIMIT = 0.40",
     "WatcherTests"),
    ("watcher-ge-instead-of-gt", "health_watcher.py",
     "failures / total > self.failure_rate_limit",
     "failures / total >= self.failure_rate_limit", "WatcherTests"),
    ("watcher-no-min-samples", "health_watcher.py",
     "MIN_SAMPLES = 10", "MIN_SAMPLES = 1", "WatcherTests"),
    ("watcher-watchdog-limit-huge", "health_watcher.py",
     "WATCHDOG_RESET_LIMIT = 10", "WATCHDOG_RESET_LIMIT = 1000",
     "WatcherTests"),
    ("watcher-promote-always", "health_watcher.py",
     "return not self.halted", "return True", "WatcherTests"),
    ("watcher-reset-keeps-halt", "health_watcher.py",
     "self._halted = False\n            self._halt_reason = None",
     "pass", "WatcherTests"),
    ("rollback-allow-skip-flashing", "rollback_mgr.py",
     '"PENDING": {"FLASHING"},', '"PENDING": {"FLASHING", "VERIFIED"},',
     "RollbackTests"),
    ("rollback-no-idempotency", "rollback_mgr.py",
     "if replay is not None:", "if False:", "RollbackTests"),
    ("rollback-verified-no-flip", "rollback_mgr.py",
     'self._slots[command["gateway_id"]] = command["target_slot"]',
     "pass", "RollbackTests"),
    ("rollback-restores-target", "rollback_mgr.py",
     'self._slots[command["gateway_id"]] = command["origin_slot"]',
     'self._slots[command["gateway_id"]] = command["target_slot"]',
     "RollbackTests"),
    ("rollback-terminal-reopen", "rollback_mgr.py",
     '"VERIFIED": set(),', '"VERIFIED": {"FLASHING"},', "RollbackTests"),
    ("rollback-target-equals-origin", "rollback_mgr.py",
     '"target_slot": "B" if origin == "A" else "A",',
     '"target_slot": origin,', "RollbackTests"),
    ("rollback-unknown-gateway-ok", "rollback_mgr.py",
     "if gateway_id not in self._slots:\n                raise KeyError(gateway_id)",
     'self._slots.setdefault(gateway_id, "A")', "RollbackTests"),
]


def solved_tree(dst: Path) -> None:
    shutil.copytree(
        ROOT, dst,
        ignore=shutil.ignore_patterns(".git", "__pycache__", "audit"),
    )
    subprocess.run(
        ["git", "init", "-q"], cwd=dst, check=True, capture_output=True
    )
    subprocess.run(
        ["git", "apply", "solution/reference.patch"], cwd=dst,
        check=True, capture_output=True,
    )


def main() -> int:
    started = time.time()
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "base"
        solved_tree(base)
        for mutant_id, filename, old, new, test_class in MUTANTS:
            work = Path(tmp) / mutant_id
            shutil.copytree(base, work)
            target = work / APP / filename
            source = target.read_text()
            if old not in source:
                results.append({"id": mutant_id, "detected": False,
                                "error": "pattern_not_found"})
                continue
            target.write_text(source.replace(old, new, 1))
            proc = subprocess.run(
                [sys.executable, "-m", "unittest",
                 f"tests.test_outputs.{test_class}"],
                cwd=work, capture_output=True, text=True, timeout=120,
            )
            results.append(
                {"id": mutant_id, "file": filename, "test_class": test_class,
                 "detected": proc.returncode != 0}
            )
    detected = sum(1 for r in results if r["detected"])
    report = {
        "mutants_total": len(results),
        "detected": detected,
        "detection_rate": round(detected / len(results), 4) if results else 0,
        "elapsed_sec": round(time.time() - started, 2),
        "results": results,
    }
    out = ROOT / "audit" / "mutation_report.json"
    out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: report[k] for k in
                      ("mutants_total", "detected", "detection_rate",
                       "elapsed_sec")}))
    return 0 if report["detection_rate"] >= 0.9 else 1


if __name__ == "__main__":
    raise SystemExit(main())
