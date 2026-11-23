#!/usr/bin/env bash
set -euo pipefail
PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
export PYTHONPATH="$PROJECT_DIR/src:$PROJECT_DIR${PYTHONPATH:+:$PYTHONPATH}"
export PATH="/opt/homebrew/bin:$PATH"
exec "$PROJECT_DIR/.venv/bin/python" -m apps.auto_weekly4 "$@"
