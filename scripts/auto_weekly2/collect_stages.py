"""独立分阶段取数：不调用模型，不修改现有报告入口。

从项目根目录使用 .venv/bin/python scripts/auto_weekly2/collect_stages.py --help。
每阶段一份SQL，同一只读事务；每阶段完成立即保存，失败保留之前结果。
"""

import argparse
import json
import os
import sys
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from uuid import uuid4

# 支持从任意工作目录启动；复用现有只读连接，不加载报告生成入口。
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from dotenv import dotenv_values  # noqa: E402

from apps.auto_weekly2.database import connect  # noqa: E402
from apps.auto_weekly2.preprocessing import (
    aggregate_tags,
    prepare_materials,
    read_rows,
    sample_limit,
    tag_samples,
    usable_records,
)  # noqa: E402
from apps.auto_weekly2.preprocessing.collection_math import (  # noqa: E402
    derive,
    score_value as score_value,
    select_samples,
)

SQL_ROOT = ROOT / "apps/auto_weekly2/resources/sql/stages"


def write_json(path, value):
    """先写临时文件再替换，防止进程中断留下半个JSON。"""
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str))
    temporary.replace(path)


def parse_options(argv=None):
    """先加载配置，再解析业务默认范围；命令行 > 环境变量 > 配置文件。"""
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("tenant-id", "account-id", "start", "end"):
        parser.add_argument("--" + name)
    parser.add_argument("--industry")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument(
        "--output-dir", type=Path, default=ROOT / "outputs/auto_weekly2_collection"
    )
    parser.add_argument("--no-ssh", action="store_true")
    args = parser.parse_args(argv)
    config = {**dotenv_values(args.env_file, interpolate=False), **os.environ}
    try:
        args.tag_asr_samples = sample_limit(
            config.get("AUTO_WEEKLY2_TAG_ASR_SAMPLES", 10)
        )
    except ValueError as exc:
        parser.error(str(exc))
    # tenant_id只接受显式命令行过滤，不从配置推断租户。
    for field, key in (
        ("account_id", "AUTO_WEEKLY2_ACCOUNT_ID"),
        ("start", "AUTO_WEEKLY2_START_DATE"),
        ("end", "AUTO_WEEKLY2_END_DATE"),
    ):
        value = getattr(args, field)
        value = config.get(key) if value is None else value
        if value is None or not str(value).strip():
            parser.error(f"缺少有效的 --{field.replace('_', '-')} 或配置 {key}")
        setattr(args, field, str(value).strip())
    if args.tenant_id is not None:
        args.tenant_id = args.tenant_id.strip()
        if not args.tenant_id:
            parser.error("tenant-id不能是空白")
    try:
        start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
    except ValueError:
        parser.error("start和end必须为合法日期（YYYY-MM-DD）")
    if start >= end:
        parser.error("start必须早于end，结束日期不包含")
    args.start, args.end = start.isoformat(), end.isoformat()
    return args, config


def main():
    args, config = parse_options()
    directory = args.output_dir / (
        datetime.now().strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:8]
    )
    directory.mkdir(parents=True)
    scope = {
        k: getattr(args, k)
        for k in ("tenant_id", "account_id", "industry", "start", "end")
    }
    state = dict(
        scope=scope,
        sampling=dict(tag_asr_samples=args.tag_asr_samples),
        status="running",
        stages={},
    )
    state_path = directory / "manifest.json"
    write_json(state_path, state)
    print("取数结果目录：", directory, flush=True)

    def run_stage(connection, name, case_ids=None):
        """一个阶段执行一个SELECT；记录实际SQL、绑定参数及状态，不写连接凭据。"""
        optional, params = [], [args.account_id, args.start, args.end]
        # 账号是主范围；租户仅在显式传入时追加。
        for field in ("tenant_id", "industry"):
            value = getattr(args, field)
            if value is not None:
                optional.append(f"AND m.{field} = %s")
                params.append(value)
        sql = (
            (SQL_ROOT / (name + ".sql"))
            .read_text()
            .format(
                optional_scope="\n    ".join(optional),
                case_ids=",".join(["%s"] * len(case_ids or [])) or "NULL",
            )
        )
        params.extend(case_ids or [])
        state["stages"][name] = dict(status="running")
        write_json(state_path, state)
        write_json(directory / (name + "_query.json"), dict(sql=sql, params=params))
        print("正在取数：" + name, flush=True)
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            rows = cursor.fetchall()
        if name == "02_tags":
            # 多值标签不能把各原值计数相加当覆盖数，因此使用通话集合分别统计。
            save_rows("02_tag_records", rows)
            counts, coverage = aggregate_tags(rows)
            save_rows(
                "02_tag_coverage",
                [dict(account_id=args.account_id, **r) for r in coverage],
            )
            rows = [dict(account_id=args.account_id, **r) for r in counts]
        # 查询返回全集；抽样阶段另存候选，确保样本选择可以追溯。
        if name.startswith(("04_", "05_")):
            save_rows(name + "_candidates", rows)
            rows = select_samples(rows, speech=name.startswith("05_"))
        save_rows(name, rows)
        state["stages"][name] = dict(status="success", rows=len(rows))
        write_json(state_path, state)
        return rows

    def save_rows(name, rows):
        """每行一个JSON对象，便于核对SQL返回粒度和按通话追溯。"""
        with (directory / (name + ".jsonl")).open("w") as file:
            for row in rows:
                file.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")

    try:
        # 同一连接、同一只读一致性快照，避免阶段之间数据变化。
        with connect(config, args.no_ssh) as connection:
            calls = run_stage(connection, "01_calls")
            run_stage(connection, "02_tags")
            details = run_stage(connection, "03_details")
            stats, anomalies = derive(calls, details)
            write_json(directory / "statistics.json", stats)
            save_rows("intent_anomalies", anomalies)
            intent = run_stage(connection, "04_intent_samples")
            speech = run_stage(connection, "05_speech_samples")
            records = usable_records(read_rows(directory, "02_tag_records"))
            tag_groups = tag_samples(calls, records, args.tag_asr_samples)
            write_json(directory / "03_tag_samples.json", tag_groups)
            selected = sorted(
                {r["call_id"] for r in intent + speech}
                | {cid for group in tag_groups for cid in group["call_ids"]}
            )
            segments = run_stage(connection, "06_asr", selected)
            # 分别查询的明细与ASR在这里关联，避免SQL一对多JOIN放大片段数量。
            detail_map, asr_map = defaultdict(list), defaultdict(list)
            for row in details:
                if row["call_id"] in selected:
                    detail_map[row["call_id"]].append(row)
            for row in segments:
                asr_map[row["call_id"]].append(row)
            save_rows(
                "cases",
                [
                    dict(
                        account_id=args.account_id,
                        call_id=k,
                        groups=[
                            r["sample_group"]
                            for r in intent + speech
                            if r["call_id"] == k
                        ],
                        tags=[r for r in records if r["call_id"] == k],
                        details=detail_map[k],
                        asr=asr_map[k],
                        asr_status="available" if asr_map[k] else "missing",
                    )
                    for k in selected
                ],
            )
        # 数据库连接退出后，统一交给preprocessing生成统计和专题材料。
        prepare_materials(directory)
        state["status"] = "success"
    except Exception as exc:
        # 只记录异常类型，避免数据库异常回显连接密码等敏感信息。
        state["status"] = "failed"
        state["error_type"] = type(exc).__name__
        for stage in state["stages"].values():
            if stage["status"] == "running":
                stage["status"] = "failed"
        print("取数失败：" + type(exc).__name__ + "；已完成结果保留。", flush=True)
    finally:
        write_json(state_path, state)
    return 0 if state["status"] == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
