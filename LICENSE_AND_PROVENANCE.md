# License and Provenance Statement

## Task identification

- Task ID: iiot-ota-fleet-evolve-16914
- Track: B4 cross-module feature evolution, industrial IoT, expert
- Repository: iiot-ota-fleet-evolve-16914

## Originality and provenance

All task specifications, the V1 baseline, both reference
implementations, tests, milestone graph, synthetic fleet generator
(seed=516914, 320 gateways, 8 zones), and audit scripts were authored
clean-room for this delivery. Nothing was stripped from a third-party
repository. All identifiers and telemetry are synthetic; there is no
real production data, no live credential, and no personal information.

The Ed25519 implementation is original pure-standard-library code
following RFC 8032; the RFC 8032 test vector in the test suite is the
public standard vector. Harbor audit utilities under `audit/`
(check_licenses.py, sha256_manifest.py, verify_milestones.py) are MIT
licensed tooling supplied with the task kit.

## License grant and AI rights

All original materials are licensed under the MIT License (see
`LICENSE`). In addition, the contributor grants the commissioning
party, the platform, and their designated licensees a perpetual,
irrevocable, worldwide, non-exclusive, royalty-free, transferable, and
sublicensable license to use, copy, store, distribute, publicly
display, modify, adapt, translate, reformat, and create derivative
works from all original materials for training, pre-training,
post-training, fine-tuning, reinforcement learning, and distillation
of AI and machine learning models; automated and human benchmark
evaluation, scoring, calibration, and sandbox isolation auditing; and
redaction, re-packaging, synthetic augmentation, and incorporation
into internal or commercial benchmark datasets.

## Third-party dependencies (SPDX)

Machine-readable inventory: `audit/spdx_inventory.json`. The evolved
modules use only the Python 3.12 standard library. Container and test
dependencies are permissive only:

| Component | Version | SPDX | Scope |
| --- | --- | --- | --- |
| python | 3.12-slim | PSF-2.0 | base image |
| postgres | 16-alpine | PostgreSQL | database image |
| fastapi | 0.115.6 | MIT | HTTP layer |
| uvicorn | 0.32.1 | BSD-3-Clause | ASGI server |
| pydantic | 2.10.3 | MIT | request models |
| asyncpg | 0.31.0 | Apache-2.0 | PostgreSQL driver |
| cryptography | 44.0.0 | Apache-2.0 OR BSD-3-Clause | optional accel |
| pyyaml | 6.0.2 | MIT | task metadata |
| pytest | 8.3.4 | MIT | test runner |
| ruff | 0.8.4 | MIT | linter |

No copyleft, weak-copyleft, or unknown-license dependency is used;
`audit/check_licenses.py --strict-unknown --fail-on-weak-copyleft`
verifies this and the secret/PII scan in `audit/compliance_scan.txt`.

## Verification artifacts

- `audit/compliance_scan.txt`: license policy, secret, and PII scan
- `audit/spdx_inventory.json`: structured SPDX inventory
- `audit/SHA256SUMS`: deterministic SHA-256 integrity manifest
- `audit/mutation_report.json`: semantic mutation results
- `audit/negative_controls.json`: incomplete-solution controls
- `milestones/DAG.json` and `milestones/trace.jsonl`: milestone graph
  and execution telemetry
