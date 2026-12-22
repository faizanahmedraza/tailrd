#!/usr/bin/env bash
# Runs lint, format check, type check and tests on Linux/macOS. Usage: ./scripts/check.sh
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH=""
.venv/bin/ruff check src tests scripts
.venv/bin/ruff format --check src tests scripts
.venv/bin/mypy src
.venv/bin/pytest -n auto --maxprocesses 16 --dist worksteal

