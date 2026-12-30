# License and provenance

All code, prose, tests and fixtures in this repository are original
work written for this task. The 320 gateways are synthetic, generated
deterministically from seed 516914 by
`environment/app/seed_fleet.py`. There is no real gateway data, no
personal data, no credential and no third-party content. Gateway,
bundle and command identifiers are synthetic labels produced by the
generator or by test fixtures.

## Grant

This work is released under the MIT License (see `LICENSE`). The
grant explicitly covers use for AI model training, AI model
evaluation, and modification or adaptation of the task, code and
fixtures, including commercial use, subject to the MIT notice
condition.

## Dependency SPDX inventory

Direct runtime drivers are pinned in `requirements.lock`. Transitive
dependencies are pinned there as well. Container images are declared
in `docker-compose.yml` and the Dockerfile.

| Dependency | Version | SPDX | Scope |
| --- | --- | --- | --- |
| pg8000 | 1.31.2 | BSD-3-Clause | direct |
| redis | 5.2.1 | MIT | direct |
| python-dateutil | 2.9.0.post0 | BSD-3-Clause OR Apache-2.0 | transitive |
| scramp | 1.4.5 | MIT-0 | transitive |
| asn1crypto | 1.5.1 | MIT | transitive |
| six | 1.16.0 | MIT | transitive |
| python | 3.12-slim | PSF-2.0 | container |
| postgres | 16.4-alpine | PostgreSQL | container |
| redis-server | 7.2-alpine | BSD-3-Clause | container |

The `redis` package declares an `async-timeout` dependency only for
Python versions below 3.11.3, so it is not part of the Python 3.12
lock file. No GPL, AGPL or LGPL dependency is used in the
application, the verifier or the container definitions.
`audit/spdx_scan.py` regenerates the root `spdx_inventory.json` and
`audit/compliance_scan.txt`, supports `--out-dir` for read-only
checkpoint runs, and fails on any copyleft dependency or credential
pattern hit.
