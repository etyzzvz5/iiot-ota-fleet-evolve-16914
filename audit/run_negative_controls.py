#!/usr/bin/env python3
"""Negative controls: incomplete solutions must fail the grading tests.

Controls: nop baseline, planner-only partial, signature-gate shortcut,
and a hardcoded-prefix planner stub. Each runs tests/test_outputs.py in
a fresh copy; failing test names are recorded to
audit/negative_controls.json.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
APP = Path("environment/app")
EVOLVED = ["ring_planner.py", "manifest_guard.py", "health_watcher.py",
           "rollback_mgr.py"]


def fresh_copy(dst: Path) -> None:
    shutil.copytree(
        ROOT, dst,
        ignore=shutil.ignore_patterns(".git", "__pycache__", "audit"),
    )
    subprocess.run(["git", "init", "-q"], cwd=dst, check=True,
                   capture_output=True)


def apply_patch(dst: Path, patch: str) -> None:
    subprocess.run(["git", "apply", patch], cwd=dst, check=True,
                   capture_output=True)


def run_tests(dst: Path) -> tuple[int, list[str]]:
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", "tests.test_outputs", "-v"],
        cwd=dst, capture_output=True, text=True, timeout=300,
    )
    failed = sorted(set(re.findall(
        r"^(?:FAIL|ERROR): (\w+) \(", proc.stderr, re.M)))
    return proc.returncode, failed


def main() -> int:
    controls = {}
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)

        nop = tmp_path / "nop"
        fresh_copy(nop)
        controls["nop_baseline"] = run_tests(nop)

        partial = tmp_path / "partial"
        fresh_copy(partial)
        apply_patch(partial, "checkpoints/m2/m2.patch")
        controls["partial_planner_only"] = run_tests(partial)

        shortcut = tmp_path / "shortcut"
        fresh_copy(shortcut)
        apply_patch(shortcut, "solution/reference.patch")
        baseline_guard = (ROOT / APP / "manifest_guard.py").read_text()
        (shortcut / APP / "manifest_guard.py").write_text(baseline_guard)
        controls["shortcut_skip_signature_gate"] = run_tests(shortcut)

        stub = tmp_path / "stub"
        fresh_copy(stub)
        apply_patch(stub, "solution/reference.patch")
        planner = (stub / APP / "ring_planner.py").read_text()
        planner = planner.replace(
            'eligible = [g for g in ordered if not g.get("safety_interlock")]',
            "eligible = list(ordered)",
        )
        (stub / APP / "ring_planner.py").write_text(planner)
        controls["stub_ignore_interlock"] = run_tests(stub)

    report = {
        name: {"exit_code": code, "failed_tests": failed,
               "failed_count": len(failed)}
        for name, (code, failed) in controls.items()
    }
    (ROOT / "audit" / "negative_controls.json").write_text(
        json.dumps(report, indent=2) + "\n"
    )
    print(json.dumps({name: {"exit_code": r["exit_code"],
                              "failed_count": r["failed_count"]}
                      for name, r in report.items()}))
    return 0 if all(r["exit_code"] != 0 for r in report.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
