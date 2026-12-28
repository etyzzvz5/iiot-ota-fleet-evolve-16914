#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  git apply solution/reference.patch
else
  patch -p1 < solution/reference.patch
fi
echo "reference solution applied"
