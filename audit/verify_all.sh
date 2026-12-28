#!/usr/bin/env bash
# Full local verification. Docker checks are documented in README.md;
# this script runs every check executable without a Docker daemon.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 audit/run_audit.py
