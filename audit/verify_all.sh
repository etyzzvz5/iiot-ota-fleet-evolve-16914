#!/usr/bin/env bash
# Deterministic offline verification.
# Live Postgres, Redis and HTTP checks run through the Compose verify
# service. This entry point isolates the offline cases from live
# environment variables so the starting, reference and alternative
# trees are measured on the same behaviour suite without shared state.
set -u
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
PY="${PYTHON:-python3}"
export PYTHONDONTWRITEBYTECODE=1
unset REQUIRE_LIVE_INFRA PGHOST REDIS_HOST API_BASE_URL
fail=0

run_case() {
  name="$1"
  mode="$2"
  outfile="$3"
  expect="$4"
  tmp="$(mktemp -d)"
  cp -r environment tests solution db fixtures "$tmp/"
  cp instruction.md task.yaml README.md Dockerfile docker-compose.yml \
    requirements.lock spdx_inventory.json LICENSE_AND_PROVENANCE.md "$tmp/"
  if [ "$mode" = "reference" ]; then
    (cd "$tmp" && bash solution/solve.sh "$tmp") > "$tmp/solve.log" 2>&1
  elif [ "$mode" = "alt" ]; then
    (cd "$tmp" && ALT=1 bash solution/solve.sh "$tmp") > "$tmp/solve.log" 2>&1
  fi
  (cd "$tmp" && "$PY" -B -m unittest discover -s tests -v) > "$ROOT/$outfile" 2>&1
  code=$?
  echo "$name exit=$code expect=$expect" >> "$ROOT/$outfile"
  echo "$name exit=$code (expected $expect)"
  if [ "$expect" = "pass" ] && [ "$code" -ne 0 ]; then fail=1; fi
  if [ "$expect" = "fail" ] && [ "$code" -eq 0 ]; then fail=1; fi
  rm -rf "$tmp"
}

run_case nop none audit/nop_result.txt fail
run_case oracle reference audit/oracle_result.txt pass
run_case alt_impl alt audit/alt_impl_result.txt pass
"$PY" -B audit/run_negative_controls.py || fail=1
"$PY" -B audit/run_mutants.py || fail=1
"$PY" -B audit/verify_milestones.py || fail=1
layout_tmp="$(mktemp -d)"
"$PY" -B audit/verify_layout.py --out-dir "$layout_tmp" || fail=1
"$PY" -B audit/spdx_scan.py --out-dir "$layout_tmp" || fail=1
if ! cmp -s spdx_inventory.json "$layout_tmp/spdx_inventory.json"; then
  echo "spdx_inventory.json is stale"
  fail=1
fi
rm -rf "$layout_tmp"
"$PY" -B -c "from environment.app.seed_fleet import fleet_digest, generate_fleet, summarise_fleet; fleet = generate_fleet(); print(fleet_digest(fleet)); print(fleet_digest(fleet)); print(summarise_fleet(fleet))" > audit/repro_hashes.txt || fail=1
find . -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null || true
find . -name '*.pyc' -type f -delete 2>/dev/null || true
find . -name .ruff_cache -type d -prune -exec rm -rf {} + 2>/dev/null || true
"$PY" -B audit/rebuild_checksums.py || fail=1
"$PY" -B audit/rebuild_checksums.py --check || fail=1
echo "verify_all fail=$fail"
exit $fail
