# iiot-ota-fleet-evolve-16914

Harbor style task environment, version v3.0.0: evolve an IIoT
firmware OTA controller into canary ring OTA with interlock deferral,
Ed25519 signed manifest and hardware ABI gating, heartbeat anomaly
auto-halt, and atomic A/B rollback. Difficulty: expert. Synthetic
fleet: 320 gateways, 8 zones, seed 516914. Category: B4.

## Layout

1. `task.yaml`: task metadata, services, drivers and limits
2. `instruction.md`: the evolution spec given to the solver
3. `environment/app/`: 27 business modules covering the four core
   evolution targets plus configuration, fleet indexing, metrics,
   audit chaining, queueing, rate limiting, reporting, the Postgres
   store, the Redis cache, the HTTP transport and the main entry
4. `db/init/001_schema.sql`: the single PostgreSQL 16.4 init script
5. `fixtures/`: small synthetic fleet and manifest samples
6. `solution/solve.sh` with `solution/reference.patch` and
   `solution/alt_impl.patch`: two independent valid implementations
7. `tests/`: behaviour, platform, runtime, anti-cheat and live
   integration suites plus the `tests/test.sh` entry point
8. `milestones/DAG.json` and `checkpoints/m1` to `checkpoints/m4`:
   milestone graph with POSIX checkpoint scripts
9. `audit/`: offline verification driver, mutation runner, negative
   controls, milestone replay, layout and SPDX scans, SHA256SUMS

## Runtime stack

1. `requirements.lock` pins `pg8000==1.31.2` (BSD-3-Clause) and
   `redis==5.2.1` (MIT) with their transitive dependencies.
2. `Dockerfile` installs the lock file and packages only the
   starting source, `db/init/`, `fixtures/` and `instruction.md`.
3. `docker-compose.yml` runs `db` (postgres:16.4-alpine with a
   `pg_isready` healthcheck), `cache` (redis:7.2-alpine with a
   `redis-cli ping` healthcheck), `api` (ThreadingHTTPServer on
   port 8080 with a `/health` probe), `solve` (starting source
   mounted read write, nothing else) and `verify` (full suite with
   `REQUIRE_LIVE_INFRA=1`) on an internal bridge network.
4. The database module connects through `pg8000.dbapi` when
   `PGHOST` is set and the cache module through `redis.Redis` when
   `REDIS_HOST` is set; both close clients in `finally` blocks and
   keep an in memory fallback for local unit level runs.

## Measured behaviour

1. Starting tree: the behaviour suite fails while platform, runtime
   and anti-cheat suites pass.
2. Reference solution: the full offline suite passes, and the live
   suite passes against Postgres, Redis and the HTTP service.
3. Alternative implementation: the same suites pass with a
   different planner ordering, affine coordinate Ed25519, counter
   based watcher aggregates and history based slot commands.
4. Fleet plan at default fractions: 278 eligible gateways, 42
   interlock deferred, wave sizes 14, 56 and 208 against cumulative
   quotas 14, 70 and 278.
5. Mutation and negative control results land in
   `audit/mutation_report.json` and `audit/negative_controls.txt`.

## Reproduce

Offline verification without a Docker daemon:

```bash
bash audit/verify_all.sh
python3 -B audit/rebuild_checksums.py --check
```

Live verification with real infrastructure:

```bash
docker compose up --build -d db cache api
docker compose run --rm verify
```

## License

MIT. See `LICENSE`, `LICENSE_AND_PROVENANCE.md` and
`spdx_inventory.json` for the dependency inventory and the AI
training, evaluation and modification grant.
