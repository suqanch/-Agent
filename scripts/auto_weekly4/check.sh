#!/usr/bin/env bash
set -euo pipefail
PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$PROJECT_DIR"
export PYTHONPATH="$PROJECT_DIR/src:$PROJECT_DIR"
export PATH="/opt/homebrew/bin:$PATH"

# 默认先在使用者的网络环境中检查模型；离线开发显式传 --offline。
offline=false
model_only=false
limited=false
model_args=()
while (($#)); do
    case "$1" in
        --offline) offline=true; shift ;;
        --model-only) model_only=true; shift ;;
        --env-file|--output-dir|--until)
            if (($# < 2)); then
                printf '参数缺少值：%s\n' "$1" >&2; exit 2
            fi
            if [[ "$1" == --until ]]; then limited=true; fi
            model_args+=("$1" "$2"); shift 2 ;;
        -h|--help)
            printf '用法：bash scripts/auto_weekly4/check.sh [--offline | --model-only] [--env-file PATH] [--output-dir PATH] [--until PHASE]\n'
            exit 0 ;;
        *) printf '未知参数：%s\n' "$1" >&2; exit 2 ;;
    esac
done
if [[ "$offline" == true && ( "$model_only" == true || "$limited" == true ) ]]; then
    printf '%s\n' '--offline 不能与 --model-only 或 --until 同用' >&2; exit 2
fi
if [[ "$limited" == true && "$model_only" == false ]]; then
    printf '%s\n' '--until 需要与 --model-only 同用，避免把部分预检当作完整验证' >&2; exit 2
fi
if [[ "$offline" == false ]]; then
    printf '\n[0/3] 分阶段检查聊天、首轮输入、工具往返及压缩协议\n'
    # set -e 保证模型预检失败后停止；诊断目录由预检程序打印。
    .venv/bin/python -m apps.auto_weekly4.preflight ${model_args[@]+"${model_args[@]}"}
    if [[ "$model_only" == true ]]; then exit 0; fi
else
    printf '\n[0/3] 离线模式，跳过真实模型连通性检查\n'
fi
printf '\n[1/3] 离线单元测试\n'
.venv/bin/python -m unittest discover -s tests/auto_weekly4 -v
printf '\n[2/3] Ruff 检查\n'
.venv/bin/ruff check apps/auto_weekly4 tests/auto_weekly4
printf '\n[3/3] Shell 语法检查\n'
bash -n scripts/auto_weekly4/run.sh
bash -n scripts/auto_weekly4/check.sh
