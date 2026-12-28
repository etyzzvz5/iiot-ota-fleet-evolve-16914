#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
cp -r "$ROOT/environment" "$ROOT/tests" "$ROOT/solution" "$ROOT/checkpoints" "$TMP/"
cd "$TMP"
git init -q
if [ -s "checkpoints/m3/m3.patch" ]; then
  git apply "checkpoints/m3/m3.patch"
fi
python3 -m unittest tests.test_outputs.PlannerTests tests.test_outputs.ManifestTests
