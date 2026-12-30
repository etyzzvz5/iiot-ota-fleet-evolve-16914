"""Replay milestone checkpoints in a throwaway copy.

M1 runs against the starting tree. The reference solution is then
applied to the replay copy and M2 to M4 run against it. Checkpoint
scripts are POSIX shell, disable bytecode writing, redirect output
to a temporary file and check the exit code before printing.
"""

import argparse
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
OFFLINE_ENV = {
    key: value
    for key, value in os.environ.items()
    if key not in ("REQUIRE_LIVE_INFRA", "PGHOST", "REDIS_HOST", "API_BASE_URL")
}
OFFLINE_ENV["PYTHONDONTWRITEBYTECODE"] = "1"


def load_dag():
    dag = json.loads((ROOT / "milestones" / "DAG.json").read_text(encoding="utf-8"))
    nodes = {node["id"]: node for node in dag["nodes"]}
    if set(nodes) != {"M1", "M2", "M3", "M4"}:
        raise AssertionError("DAG must carry M1 to M4")
    order = []
    seen = set()

    def visit(node_id, path):
        if node_id in path:
            raise AssertionError("cycle in milestone DAG")
        if node_id in seen:
            return
        for dependency in nodes[node_id]["depends_on"]:
            visit(dependency, path + [node_id])
        seen.add(node_id)
        order.append(node_id)

    for node_id in nodes:
        visit(node_id, [])
    for node in dag["nodes"]:
        checkpoint = ROOT / node["checkpoint"]
        if not checkpoint.is_dir():
            raise AssertionError("checkpoint is not a directory: " + node["checkpoint"])
        script = checkpoint / "verify.sh"
        if not script.exists():
            raise AssertionError("checkpoint verify.sh is missing: " + node["checkpoint"])
        text = script.read_text(encoding="utf-8")
        if not text.startswith("#!/bin/sh"):
            raise AssertionError("checkpoint script lacks a POSIX shebang")
        if not os.access(script, os.X_OK):
            raise AssertionError("checkpoint script is not executable: " + str(script))
    return dag, order


def run_checkpoint(work, node):
    script = work / node["checkpoint"] / "verify.sh"
    started = time.perf_counter()
    proc = subprocess.run(
        ["sh", str(script), str(work)],
        cwd=work,
        capture_output=True,
        text=True,
        timeout=300,
        env=OFFLINE_ENV,
    )
    wait_ms = max(1, int(round((time.perf_counter() - started) * 1000)))
    output = proc.stdout + proc.stderr
    if proc.returncode != 0:
        raise AssertionError(
            "checkpoint " + node["id"] + " failed:\n"
            + "\n".join(output.splitlines()[-30:])
        )
    return {
        "milestone_id": node["id"],
        "checkpoint": node["checkpoint"],
        "wait_ms": wait_ms,
        "status": "pass",
    }


def replay(out_dir=None):
    dag, order = load_dag()
    nodes = {node["id"]: node for node in dag["nodes"]}
    rows = []
    with tempfile.TemporaryDirectory() as td:
        work = pathlib.Path(td) / "replay"
        shutil.copytree(
            ROOT,
            work,
            ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"),
        )
        rows.append(run_checkpoint(work, nodes["M1"]))
        subprocess.run(
            ["bash", "solution/solve.sh", str(work)],
            cwd=work,
            check=True,
            capture_output=True,
            text=True,
            timeout=120,
            env=OFFLINE_ENV,
        )
        for milestone_id in ("M2", "M3", "M4"):
            rows.append(run_checkpoint(work, nodes[milestone_id]))
    report = {
        "dag_order": order,
        "acyclic": True,
        "checkpoints": [nodes[node_id]["checkpoint"] for node_id in order],
        "replay": rows,
    }
    if out_dir:
        target = pathlib.Path(out_dir)
        target.mkdir(parents=True, exist_ok=True)
        (target / "milestones_report.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8"
        )
    else:
        (ROOT / "audit" / "milestones_report.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8"
        )
    print(json.dumps(report))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Milestone checkpoint replay")
    parser.add_argument("--out-dir", default=None)
    args = parser.parse_args(argv)
    return replay(out_dir=args.out_dir)


if __name__ == "__main__":
    sys.exit(main())
