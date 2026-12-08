#!/usr/bin/env bash
# Resolve the project venv Python when available, otherwise fall back to python3.
set -euo pipefail

HOOK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$HOOK_DIR/../.." && pwd)"

if [[ -x "$REPO_ROOT/.venv/bin/python" ]]; then
  exec "$REPO_ROOT/.venv/bin/python" "$@"
elif [[ -x "$REPO_ROOT/.venv/Scripts/python.exe" ]]; then
  exec "$REPO_ROOT/.venv/Scripts/python.exe" "$@"
else
  exec python3 "$@"
fi
