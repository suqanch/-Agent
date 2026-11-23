#!/usr/bin/env bash
# 串行采集快照、计算 baseline、生成离线报告；每次创建独立目录。
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd -- "$SCRIPT_DIR/../.." && pwd)"
PYTHON="$PROJECT_DIR/.venv/bin/python"
export PYTHONPATH="$PROJECT_DIR${PYTHONPATH:+:$PYTHONPATH}"

usage() {
    cat <<'HELP'
用法：bash scripts/auto_weekly/run.sh --tenant-id TENANT --start YYYY-MM-DD --end YYYY-MM-DD [选项]
必填：--tenant-id、--start、--end（结束日期不包含）
可选：--account-id、--industry、--env-file、--mapping-file、--output-dir
      --include-tagged-asr [--asr-tag-mode nonempty|records]
      --report-mode retrieval|legacy（默认 retrieval）、--asr-mode stratified|legacy、--asr-per-layer N、--asr-rounds N、--asr-seed N
      --asr-limit N、--skip-asr、--task-timeout SECONDS、--report-timeout SECONDS、--log-level info|debug、--no-ssh
默认使用项目 .venv；输出到 outputs/auto_weekly/pipelines/<唯一编号>/。
采集前预检聊天模型；retrieval 模式另预检 embedding 单条、批量及维度，失败立即停止。
默认不采集 ASR 正文；需要原话核对时显式指定 --include-tagged-asr。
HELP
}

scope=()
connection=()
collection=()
report=()
mapping=()
output="$PROJECT_DIR/outputs/auto_weekly"
model_env=()
report_mode=retrieval
tenant=''
start=''
end=''
while (($#)); do
    case "$1" in
        -h|--help) usage; exit 0 ;;
        --tenant-id|--start|--end|--account-id|--industry|--env-file|--mapping-file|--output-dir|--report-mode|--asr-tag-mode|--asr-mode|--asr-per-layer|--asr-rounds|--asr-seed|--asr-limit|--task-timeout|--report-timeout|--log-level)
            if (($# < 2)) || [[ "$2" == --* ]]; then
                printf '参数缺少值：%s\n' "$1" >&2; exit 2
            fi
            case "$1" in
                --tenant-id) tenant="$2"; scope+=("$1" "$2") ;;
                --start) start="$2"; scope+=("$1" "$2") ;;
                --end) end="$2"; scope+=("$1" "$2") ;;
                --account-id|--industry) scope+=("$1" "$2") ;;
                --env-file) connection+=("$1" "$2"); model_env=("$1" "$2") ;;
                --mapping-file) mapping+=("$1" "$2") ;;
                --output-dir) output="$2" ;;
                --asr-tag-mode) collection+=("$1" "$2") ;;
                --report-mode) report_mode="$2"; report+=("$1" "$2") ;;
                --asr-mode|--asr-per-layer|--asr-rounds|--asr-seed|--asr-limit|--task-timeout|--report-timeout|--log-level) report+=("$1" "$2") ;;
            esac
            shift 2 ;;
        --include-tagged-asr) collection+=("$1"); shift ;;
        --no-ssh) connection+=("$1"); shift ;;
        --skip-asr) report+=("$1"); shift ;;
        *) printf '未知参数：%s\n' "$1" >&2; usage >&2; exit 2 ;;
    esac
done
if [[ -z "$tenant" || -z "$start" || -z "$end" ]]; then
    usage >&2; exit 2
fi
if [[ ! -x "$PYTHON" ]]; then
    printf '找不到项目 Python：%s\n' "$PYTHON" >&2; exit 2
fi

# 独立目录消除同时运行时误选“最新快照/报告”的风险；失败结果也保留。
mkdir -p -- "$output/pipelines"
pipeline="$(mktemp -d "$output/pipelines/run-XXXXXXXX")"
printf '执行代码目录：%s\nPython：%s\n' "$PROJECT_DIR" "$PYTHON"
printf '本次输出目录：%s\n' "$pipeline"
trap 'printf "流程中断，已有结果保留：%s\n" "$pipeline" >&2; exit 130' INT
trap 'printf "流程中断，已有结果保留：%s\n" "$pipeline" >&2; exit 143' TERM

printf '\n[0/3] 测试模型连通性、流式响应和结构化输出\n'
if "$PYTHON" -m apps.auto_weekly.agents.preflight ${model_env[@]+"${model_env[@]}"} --output-dir "$pipeline"; then
    :
else
    code=$?; printf '模型预检失败，停止采集。诊断保留：%s/model_preflight.log\n' "$pipeline" >&2; exit "$code"
fi

if [[ "$report_mode" == retrieval ]]; then
    printf '\n[0/3] 测试 embedding 单条、批量及向量维度\n'
    if "$PYTHON" -m apps.auto_weekly.agents.preflight --embedding ${model_env[@]+"${model_env[@]}"} --output-dir "$pipeline"; then
        :
    else
        code=$?; printf 'Embedding 预检失败，停止采集。诊断保留：%s/embedding_preflight.log\n' "$pipeline" >&2; exit "$code"
    fi
fi

printf '\n[1/3] 采集快照\n'
if "$PYTHON" -m apps.auto_weekly snapshot "${scope[@]}" ${connection[@]+"${connection[@]}"} ${collection[@]+"${collection[@]}"} --output-dir "$pipeline"; then
    :
else
    code=$?; printf '采集失败，停止后续步骤。结果保留：%s\n' "$pipeline" >&2; exit "$code"
fi
# 从清单读编号与状态，不解析终端中文输出。
snapshot_id="$("$PYTHON" - "$pipeline" <<'PY'
import json
import sys
from pathlib import Path
files = list((Path(sys.argv[1]) / 'snapshots').glob('*/manifest.json'))
if len(files) != 1:
    raise SystemExit('未找到唯一快照清单，停止后续步骤')
manifest = json.loads(files[0].read_text(encoding='utf-8'))
if manifest.get('status') != 'complete' or manifest.get('snapshot_id') != files[0].parent.name:
    raise SystemExit('快照未完整采集或编号不一致，停止后续步骤')
print(manifest['snapshot_id'])
PY
)"
printf '\n[2/3] 计算 baseline（快照 %s）\n' "$snapshot_id"
if "$PYTHON" -m apps.auto_weekly baseline --snapshot-id "$snapshot_id" ${mapping[@]+"${mapping[@]}"} --output-dir "$pipeline"; then
    :
else
    code=$?; printf 'baseline 未成功，停止生成报告。结果保留：%s\n' "$pipeline" >&2; exit "$code"
fi
printf '\n[3/3] 生成报告（复用同一快照）\n'
code=0
"$PYTHON" -m apps.auto_weekly report --snapshot-id "$snapshot_id" ${connection[@]+"${connection[@]}"} ${mapping[@]+"${mapping[@]}"} ${report[@]+"${report[@]}"} --output-dir "$pipeline" || code=$?
printf '\n流程结束。快照：%s\n输出目录：%s\n' "$snapshot_id" "$pipeline"
"$PYTHON" - "$pipeline" <<'PY'
import json
import sys
from pathlib import Path
for path in sorted((Path(sys.argv[1]) / 'runs').glob('*/analysis.json')):
    result = json.loads(path.read_text(encoding='utf-8'))
    report = path.with_name('report.md')
    print(('报告' if report.exists() else 'baseline') + '：' + str(report if report.exists() else path))
    print('状态：' + result['meta']['status'])
PY
exit "$code"
