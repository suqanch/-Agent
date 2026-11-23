#!/usr/bin/env bash
set -euo pipefail
PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$PROJECT_DIR"
export PYTHONPATH="$PROJECT_DIR/src:$PROJECT_DIR"
export PATH="/opt/homebrew/bin:$PATH"
offline=false
model_only=false
model_args=()
while (($#)); do
    case "$1" in
        --offline) offline=true; shift ;;
        --model-only) model_only=true; shift ;;
        --env-file|--output-dir|--role)
            if (($# < 2)); then printf '参数缺少值：%s\n' "$1" >&2; exit 2; fi
            model_args+=("$1" "$2"); shift 2 ;;
        -h|--help)
            printf '用法：bash scripts/auto_weekly5/check.sh [--offline | --model-only] [--env-file PATH] [--role all|leader|worker]\n'
            exit 0 ;;
        *) printf '未知参数：%s\n' "$1" >&2; exit 2 ;;
    esac
done
if [[ "$offline" == true && "$model_only" == true ]]; then
    printf '%s\n' '--offline 不能与 --model-only 同用' >&2; exit 2
fi
if [[ "$offline" == false ]]; then
    .venv/bin/python -m apps.auto_weekly5.preflight ${model_args[@]+"${model_args[@]}"}
    if [[ "$model_only" == true ]]; then exit 0; fi
fi
.venv/bin/python -m unittest discover -s tests/auto_weekly5 -v
.venv/bin/ruff check apps/auto_weekly5 tests/auto_weekly5
bash -n scripts/auto_weekly5/run.sh
bash -n scripts/auto_weekly5/check.sh
