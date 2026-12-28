# iiot-ota-fleet-evolve-16914

Harbor task environment: evolve a V1 flat-broadcast IIoT firmware OTA
controller into canary-ring OTA with interlock deferral, Ed25519 signed
manifest and hardware ABI gating, heartbeat anomaly auto-halt, and
atomic A/B rollback. Difficulty: expert. Synthetic fleet: 320 gateways,
8 zones, seed=516914.

## Layout

- `task.yaml` / `task.toml`: Harbor task metadata (difficulty expert)
- `instruction.md`: the evolution spec given to the solver
- `environment/app/`: V1 baseline modules plus `api.py` and `seed_fleet.py`
- `environment/db/schema.sql`: PostgreSQL 16 schema
- `solution/solve.sh` + `solution/reference.patch`: reference solution
- `solution/alt_impl.patch`: second, distinct valid implementation
- `tests/`: 33 behaviour tests, 6 isolation tests, 5 shortcut-resistance
  tests (44 total)
- `milestones/DAG.json`, `milestones/trace.jsonl`, `checkpoints/m1..m4/`:
  milestone graph, telemetry trace, cumulative checkpoint patches
- `rubric/`: four-pillar rubric, blocking criteria, calibration evaluator
- `audit/`: verification driver, mutation runner, negative controls,
  license and compliance scan, SHA256SUMS, measured logs

## Measured results (see audit/ for raw logs)

- V1 baseline (nop): grading tests fail, exit code non-zero
- Reference solution: 44/44 tests pass
- Alternative implementation: 44/44 tests pass
- Mutation suite: 24 semantic mutants, detection rate in
  `audit/mutation_report.json`
- Negative controls: nop, planner-only partial, signature-gate
  shortcut, and interlock-ignoring stub all fail
  (`audit/negative_controls.json`)
- Fleet plan: 278 eligible gateways, 42 interlock-deferred, wave sizes
  14 / 56 / 208 (cumulative quotas 14 / 70 / 278)

## Reproduce

No Docker required for the core verification (Python 3.12 stdlib):

```bash
bash audit/verify_all.sh
python3 audit/sha256_manifest.py verify .
```

Docker path (2 containers, app plus postgres:16-alpine, 1.5 GB total):

```bash
docker compose up --build
curl localhost:8000/api/v1/gateways
```

The audit logs record honestly whether a Docker daemon was reachable
in the authoring environment (`audit/docker_status.txt`); no build is
claimed that did not run.

## License

MIT. See `LICENSE` and `LICENSE_AND_PROVENANCE.md` for the SPDX
inventory and the AI training, evaluation, and modification grant.
