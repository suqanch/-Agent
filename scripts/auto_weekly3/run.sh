#!/usr/bin/env bash
set -euo pipefail
PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
export PYTHONPATH="$PROJECT_DIR/src:$PROJECT_DIR${PYTHONPATH:+:$PYTHONPATH}"
export PATH="/opt/homebrew/bin:$PATH"
# 沿用当前激活的 conda / venv，不暗中切换解释器。
exec python -m apps.auto_weekly3 "$@"
