#!/usr/bin/env bash
set -euo pipefail
PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$PROJECT_DIR"
.venv/bin/ruff check --select E9,F,I apps/auto_weekly2 tests/auto_weekly2
.venv/bin/ruff format --check apps/auto_weekly2 tests/auto_weekly2
bash -n scripts/auto_weekly2/run.sh
.venv/bin/python -m unittest discover -s tests/auto_weekly2 -p 'test_*.py'
