#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
TARGET="${1:-$(cd "$SCRIPT_DIR/.." && pwd)}"
if [ "${ALT:-0}" = "1" ]; then
  PATCH="$SCRIPT_DIR/alt_impl.patch"
  LABEL="alternative solution applied"
else
  PATCH="$SCRIPT_DIR/reference.patch"
  LABEL="reference solution applied"
fi
python3 "$SCRIPT_DIR/apply_patch.py" "$PATCH" "$TARGET"
echo "$LABEL"
