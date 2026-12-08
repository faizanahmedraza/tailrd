#!/usr/bin/env bash
# Launch Tailrd's privacy-guarded MCP stdio server from the repository root.
set -euo pipefail

HOOK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$HOOK_DIR/../.." && pwd)"
cd "$REPO_ROOT"

if [[ -x "$REPO_ROOT/.venv/bin/tailrd" ]]; then
  exec "$REPO_ROOT/.venv/bin/tailrd" mcp
elif [[ -x "$REPO_ROOT/.venv/Scripts/tailrd.exe" ]]; then
  exec "$REPO_ROOT/.venv/Scripts/tailrd.exe" mcp
else
  exec tailrd mcp
fi
