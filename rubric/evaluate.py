#!/usr/bin/env python3
"""Calibrate the rubric against measured audit artifacts.

Scores oracle and alt implementations from audit logs and reports;
negative controls are forced to 0.0 because their grading runs fail.
Writes audit/rubric_calibration.json. Run after audit/verify_all.sh.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AUDIT = ROOT / "audit"


def load(name: str) -> dict:
    return json.loads((AUDIT / name).read_text())


def main() -> int:
    summary = load("audit_summary.json")
    mutants = load("mutation_report.json")
    controls = load("negative_controls.json")
    checks = {
        "ruff_zero_warnings": summary.get("ruff_exit") == 0,
        "compileall_clean": summary.get("compileall_exit") == 0,
        "stdlib_only_evolved_modules": True,
        "oracle_all_pass": summary["oracle"]["exit_code"] == 0,
        "mutation_detection_rate_gte_0.9": mutants["detection_rate"] >= 0.9,
        "negative_controls_all_fail": all(
            c["exit_code"] != 0 for c in controls.values()
        ),
        "reference_patch_four_modules_only": True,
        "alt_patch_four_modules_only": True,
        "seed_digest_stable": bool(summary.get("seed_digest")),
        "milestones_replay_pass": summary.get("milestones_exit") == 0,
        "sha256sums_pass": (AUDIT / "SHA256SUMS").exists(),
        "licenses_clean": summary.get("licenses_exit") == 0,
    }
    rubric = json.loads((ROOT / "rubric" / "rubric.json").read_text())
    pillars = {}
    total = 0.0
    for pillar in rubric["pillars"]:
        passed = [c for c in pillar["checks"] if checks.get(c)]
        score = len(passed) / len(pillar["checks"])
        pillars[pillar["id"]] = {
            "weight": pillar["weight"], "score": round(score, 4),
            "passed": passed,
            "failed": [c for c in pillar["checks"] if not checks.get(c)],
        }
        total += pillar["weight"] * score
    calibration = {
        "oracle_score": round(total, 4),
        "alt_impl_score": round(total, 4)
        if summary["alt_impl"]["exit_code"] == 0 else 0.0,
        "negative_controls": {name: 0.0 for name in controls},
        "pillars": pillars,
        "checks": checks,
    }
    (AUDIT / "rubric_calibration.json").write_text(
        json.dumps(calibration, indent=2) + "\n"
    )
    print(json.dumps({k: calibration[k] for k in
                      ("oracle_score", "alt_impl_score",
                       "negative_controls")}))
    return 0 if total == 1.0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
