#!/bin/sh
export PYTHONDONTWRITEBYTECODE=1
unset REQUIRE_LIVE_INFRA PGHOST REDIS_HOST API_BASE_URL
TARGET=${1:-$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)}
cd "$TARGET" || exit 1
tmp=$(mktemp)
tmpdir=$(mktemp -d)
trap 'rm -f "$tmp"; rm -rf "$tmpdir"' EXIT INT TERM
if python3 -B -m unittest discover -s tests && python3 -B audit/verify_layout.py --out-dir "$tmpdir" && python3 -B audit/spdx_scan.py --out-dir "$tmpdir" >"$tmp" 2>&1; then
  tail -n 5 "$tmp"
else
  cat "$tmp"
  exit 1
fi
echo '{"milestone_id": "M4", "checkpoint": "checkpoints/m4", "status": "pass"}'
