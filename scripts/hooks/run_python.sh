#!/usr/bin/env bash
# Resolve the project venv Python when available, otherwise fall back to mise, python3, or python.
set -euo pipefail

HOOK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$HOOK_DIR/../.." && pwd)"

if [[ -x "$REPO_ROOT/.venv/bin/python" ]]; then
  exec "$REPO_ROOT/.venv/bin/python" "$@"
elif [[ -x "$REPO_ROOT/.venv/Scripts/python.exe" ]]; then
  exec "$REPO_ROOT/.venv/Scripts/python.exe" "$@"
elif command -v mise >/dev/null 2>&1; then
  exec mise exec -- python "$@"
elif command -v python3 >/dev/null 2>&1; then
  exec python3 "$@"
else
  exec python "$@"
fi
