# Runs lint, format check, type check and tests. Usage: .\scripts\check.ps1
$ErrorActionPreference = "Stop"
$py = Join-Path $PSScriptRoot "..\.venv\Scripts\python.exe"
& $py -m ruff check src tests scripts
& $py -m ruff format --check src tests scripts
& $py -m mypy src
& $py -m pytest -n auto --maxprocesses 16 --dist worksteal
