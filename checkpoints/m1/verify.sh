#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
cp -r "$ROOT/environment" "$ROOT/tests" "$ROOT/solution" "$ROOT/checkpoints" "$TMP/"
cd "$TMP"
git init -q
if [ -s "checkpoints/m1/m1.patch" ]; then
  git apply "checkpoints/m1/m1.patch"
fi
python3 -m unittest tests.test_outputs.ApiParityTests.test_seed_reproducible tests.test_outputs.ApiParityTests.test_v1_gateways_shape
