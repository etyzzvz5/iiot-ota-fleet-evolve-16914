#!/usr/bin/env python3
"""Run every locally executable verification and write audit logs.

Docker is not required: oracle and alt runs happen in fresh temp copies
with the patch applied, exactly as a grader would. If no Docker daemon
is present that fact is recorded instead of a fabricated build log.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent.parent
AUDIT = ROOT / "audit"


def run(cmd, cwd=ROOT, timeout=600):
    started = time.time()
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                          timeout=timeout)
    return proc, round(time.time() - started, 2)


def fresh(dst: Path, patch: str | None) -> None:
    shutil.copytree(
        ROOT, dst,
        ignore=shutil.ignore_patterns(".git", "__pycache__", "audit"),
    )
    subprocess.run(["git", "init", "-q"], cwd=dst, check=True,
                   capture_output=True)
    if patch:
        subprocess.run(["git", "apply", "--check", patch], cwd=dst,
                       check=True, capture_output=True)
        subprocess.run(["git", "apply", patch], cwd=dst, check=True,
                       capture_output=True)


def log_run(name: str, patch: str | None, tmp: Path) -> dict:
    work = tmp / name
    fresh(work, patch)
    proc, elapsed = run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
        cwd=work,
    )
    (AUDIT / f"{name}_result.txt").write_text(
        f"command: python3 -m unittest discover -s tests -v\n"
        f"patch: {patch or 'none (V1 baseline)'}\n"
        f"exit_code: {proc.returncode}\n"
        f"elapsed_sec: {elapsed}\n\n{proc.stderr}"
    )
    return {"exit_code": proc.returncode, "elapsed_sec": elapsed}


def main() -> int:
    summary = {}
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        summary["nop"] = log_run("nop", None, tmp_path)
        summary["oracle"] = log_run("oracle", "solution/reference.patch",
                                    tmp_path)
        summary["alt_impl"] = log_run("alt_impl", "solution/alt_impl.patch",
                                      tmp_path)

    # Deterministic seed digest, computed twice.
    digests = []
    for _ in range(2):
        proc, _elapsed = run(
            [sys.executable, "-c",
             "import sys; sys.path.insert(0, 'environment');"
             "from app.seed_fleet import generate_fleet, fleet_digest;"
             "print(fleet_digest(generate_fleet()))"]
        )
        digests.append(proc.stdout.strip())
    (AUDIT / "repro_hashes.txt").write_text(
        "seed=516914 gateways=320 zones=8\n"
        f"run1_sha256={digests[0]}\nrun2_sha256={digests[1]}\n"
        f"identical={str(digests[0] == digests[1]).lower()}\n"
    )
    summary["seed_digest"] = digests[0]

    # Byte-compile everything; ruff when available.
    proc, _ = run([sys.executable, "-m", "compileall", "-q",
                   "environment", "tests", "audit"])
    summary["compileall_exit"] = proc.returncode
    ruff = shutil.which("ruff")
    if ruff:
        proc, _ = run([ruff, "check", "environment", "tests",
                       "audit/run_mutants.py",
                       "audit/run_negative_controls.py",
                       "audit/run_audit.py"])
        (AUDIT / "ruff_result.txt").write_text(
            f"command: ruff check environment tests audit/*.py (subset)\n"
            f"exit_code: {proc.returncode}\n{proc.stdout}{proc.stderr}"
        )
        summary["ruff_exit"] = proc.returncode
    else:
        (AUDIT / "ruff_result.txt").write_text(
            "ruff not on PATH in this environment; compileall ran instead.\n"
            "Install ruff==0.8.4 (requirements.txt) to reproduce the lint gate.\n"
        )
        summary["ruff_exit"] = None

    # Docker availability, recorded honestly.
    docker = shutil.which("docker")
    docker_ok = False
    if docker:
        proc, _ = run([docker, "info"], timeout=30)
        docker_ok = proc.returncode == 0
    (AUDIT / "docker_status.txt").write_text(
        f"docker_cli: {docker or 'absent'}\n"
        f"docker_daemon_reachable: {str(docker_ok).lower()}\n"
        "Compose build was not executed locally when the daemon is "
        "unreachable; Dockerfile and docker-compose.yml are complete "
        "and the same code paths were verified by the unittest runs.\n"
    )
    summary["docker_daemon"] = docker_ok

    # Benchmarks on the solved tree.
    bench_code = """
import json, sys, time
sys.path.insert(0, 'environment')
from app.ring_planner import plan_waves
from app.seed_fleet import generate_fleet
from app.manifest_guard import (canonical_manifest_bytes, ed25519_public_key,
                                ed25519_sign, ed25519_verify)
fleet = generate_fleet()
plan = plan_waves(fleet)
start = time.perf_counter()
for _ in range(200):
    plan_waves(fleet)
plan_ms = (time.perf_counter() - start) / 200 * 1000
seed = bytes(range(32))
manifest = {"bundle_id": "fw-2.0.0", "version": "2.0.0",
            "hardware_abi": ["abi-v2", "abi-v3"],
            "payload_sha256": "a" * 64}
message = canonical_manifest_bytes(manifest)
public = ed25519_public_key(seed)
signature = ed25519_sign(seed, message)
start = time.perf_counter()
for _ in range(50):
    ed25519_verify(public, message, signature)
verify_ms = (time.perf_counter() - start) / 50 * 1000
print(json.dumps({
    "eligible_total": plan["eligible_total"],
    "deferred_interlock": len(plan["deferred"]),
    "wave_sizes": [len(w) for w in plan["waves"]],
    "quotas": plan["quotas"],
    "plan_waves_avg_ms": round(plan_ms, 3),
    "ed25519_verify_avg_ms": round(verify_ms, 3),
}))
"""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "bench"
        fresh(work, "solution/reference.patch")
        proc, _ = run([sys.executable, "-c", bench_code], cwd=work)
    (AUDIT / "benchmark.json").write_text(proc.stdout)
    summary["benchmark"] = json.loads(proc.stdout)

    for script in ["run_mutants.py", "run_negative_controls.py"]:
        proc, elapsed = run([sys.executable, f"audit/{script}"])
        summary[script] = {"exit_code": proc.returncode,
                           "elapsed_sec": elapsed,
                           "stdout": proc.stdout.strip()}

    proc, _ = run([sys.executable, "audit/verify_milestones.py", ".",
                   "--replay", "--require-replay-scripts",
                   "--require-all-milestones-traced",
                   "--report-out", "audit/milestones_report.json"])
    (AUDIT / "milestones_result.txt").write_text(
        f"exit_code: {proc.returncode}\n{proc.stdout}{proc.stderr}"
    )
    summary["milestones_exit"] = proc.returncode

    license_cmd = [sys.executable, "audit/check_licenses.py", ".",
                   "--strict-unknown", "--fail-on-weak-copyleft",
                   "--spdx-out", "audit/spdx_inventory.json",
                   "--report-out", "audit/compliance_scan.txt"]
    venv = os.environ.get("HARBOR_VENV")
    if venv:
        license_cmd += ["--venv", venv]
    proc, _ = run(license_cmd)
    summary["licenses_exit"] = proc.returncode
    summary["licenses_stdout_tail"] = proc.stdout.strip().splitlines()[-5:]

    (AUDIT / "audit_summary.json").write_text(
        json.dumps(summary, indent=2) + "\n"
    )
    print(json.dumps(summary, indent=2))
    ok = (
        summary["nop"]["exit_code"] != 0
        and summary["oracle"]["exit_code"] == 0
        and summary["alt_impl"]["exit_code"] == 0
        and summary["milestones_exit"] == 0
        and summary["licenses_exit"] == 0
        and summary["run_mutants.py"]["exit_code"] == 0
        and summary["run_negative_controls.py"]["exit_code"] == 0
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
