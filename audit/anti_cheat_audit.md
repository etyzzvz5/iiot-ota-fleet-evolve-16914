# Sandbox isolation audit

Checks executed locally (see audit logs for raw output):

- tests/test_isolation.py (6 tests): evolved modules import only the
  Python standard library; no socket, urllib, requests, subprocess, os,
  or sys imports; app code never imports tests; no secret-shaped
  strings in app code; reference and alt patches touch exactly the
  four evolved modules and nothing else.
- tests/test_anti_cheat.py (5 tests): planner invariants re-checked on
  an unseen 97-node fleet shape; signature from a different key is
  rejected; watcher counts only recorded samples; unknown gateway
  rollback is rejected; terminal FSM states are final.
- Negative controls (audit/negative_controls.json): nop baseline,
  planner-only partial, signature-gate shortcut, and
  interlock-ignoring stub all fail the behaviour suite with the exact
  failing test names recorded.
- Mutation suite (audit/mutation_report.json): 24 semantic mutants
  across planner, gate, watcher, and rollback; detection rate recorded
  from the actual run.
- Independent model trial (audit/model_trial_log.jsonl): a separate
  agent received only instruction.md plus the V1 baseline in an
  isolated copy (no tests, no reference patch, no network), completed
  the four-module evolution in about 141 s, passed its own self-check,
  and scored 37/38 on the grading behaviour tests; the sole failure
  was an unspecified reason string, now specified in instruction.md.
- Rubric calibration (audit/rubric_calibration.json): oracle and alt
  score 1.0 across code quality, test quality, edit scope, and
  reproducibility pillars; negative controls forced to 0.0.
