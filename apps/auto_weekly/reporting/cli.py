"""命令参数校验与任务分派；仅在线分支导入数据库依赖。"""

import argparse
import hashlib
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from apps.auto_weekly.common.paths import PROJECT_ROOT as ROOT
from apps.auto_weekly.common.paths import RESOURCE_ROOT


def main(argv=None):
    """解析命令参数并分派采集、统计或报告任务。

    调用：__main__、reporting.cli。
    输入：argv 为命令行参数列表，None 表示读取进程参数。
    输出：退出码：成功为 0，部分完成或失败为 1；任务会写入结果目录。
    """
    parser = argparse.ArgumentParser(description="汽车周报采集、离线统计与模型报告")
    parser.add_argument(
        "command", choices=["baseline", "snapshot", "discover-tenants", "report"]
    )
    parser.add_argument("--snapshot-id")
    parser.add_argument(
        "--report-mode",
        choices=["retrieval", "legacy"],
        default="retrieval",
        help="默认：销售通话资料检索；legacy 保留旧 ASR 抽样流程",
    )
    parser.add_argument("--tenant-id")
    parser.add_argument("--account-id")
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--industry")
    parser.add_argument(
        "--mapping-file", type=Path, default=RESOURCE_ROOT / "metric_mapping.json"
    )
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--no-ssh", action="store_true")
    parser.add_argument(
        "--include-tagged-asr",
        action="store_true",
        help="snapshot 额外采集有允许标签通话的 ASR 任务目录和正文",
    )
    parser.add_argument(
        "--asr-tag-mode",
        choices=["nonempty", "records"],
        default=None,
        help="nonempty：至少一个允许标签非空（默认）；records：存在允许标签记录即可",
    )
    parser.add_argument("--output-dir", type=Path, default=ROOT / "outputs/auto_weekly")
    parser.add_argument("--asr-limit", type=int, default=None)
    parser.add_argument("--asr-mode", choices=["stratified", "legacy"])
    parser.add_argument(
        "--asr-per-layer", type=int, default=10, help="每层每轮最多通话数，1..10"
    )
    parser.add_argument("--asr-rounds", type=int, default=2, help="抽样轮次，1..2")
    parser.add_argument("--asr-seed", type=int, default=0)
    parser.add_argument(
        "--task-timeout",
        type=int,
        default=600,
        help="读取、统计与建库预算秒数（legacy 为 ASR 阶段），默认 600",
    )
    parser.add_argument(
        "--report-timeout", type=int, default=600, help="独立报告生成预算秒数，默认 600"
    )
    parser.add_argument("--log-level", choices=["info", "debug"], default="info")
    parser.add_argument("--skip-asr", action="store_true")
    args = parser.parse_args(argv)
    if args.report_timeout <= 0:
        parser.error("report-timeout 必须为正整数")
    if args.task_timeout <= 0:
        parser.error("task-timeout 必须为正整数")
    if args.include_tagged_asr and args.command != "snapshot":
        parser.error("--include-tagged-asr 仅用于主动 snapshot 采集")
    if args.asr_tag_mode and not args.include_tagged_asr:
        parser.error("--asr-tag-mode 需配合 --include-tagged-asr")
    if args.asr_mode == "stratified" and args.asr_limit is not None:
        parser.error("--asr-mode stratified 与 --asr-limit 冲突")
    if not 1 <= args.asr_per_layer <= 10 or not 1 <= args.asr_rounds <= 2:
        parser.error("asr-per-layer 必须为 1..10，asr-rounds 必须为 1..2")
    if args.command == "report":
        if args.report_mode == "retrieval" and (
            not args.snapshot_id
            or args.asr_mode is not None
            or args.asr_limit is not None
        ):
            parser.error(
                "检索报告需要 snapshot-id；在线报告或 ASR 抽样参数请显式使用 --report-mode legacy"
            )
        if (args.asr_limit is not None and args.asr_limit < 0) or (
            not args.snapshot_id
            and (
                not (args.tenant_id or "").strip()
                or not args.start
                or not args.end
                or args.start >= args.end
            )
        ):
            parser.error(
                "report 需要 snapshot-id，或明确 tenant-id/start/end；asr-limit 不能为负数"
            )
        import asyncio

        from apps.auto_weekly.reporting.weekly import run_report

        source = None
        if not args.snapshot_id:
            from apps.auto_weekly.data.live import CompanySource

            source = CompanySource(
                dict(
                    tenant_id=args.tenant_id,
                    account_id=args.account_id,
                    industry=args.industry,
                    start_inclusive=args.start.isoformat(),
                    end_exclusive=args.end.isoformat(),
                    timezone="Asia/Shanghai",
                ),
                args.env_file,
                args.no_ssh,
                args.asr_limit,
                args.skip_asr,
            )
        try:
            directory, status = asyncio.run(
                run_report(
                    args.output_dir,
                    args.snapshot_id,
                    args.mapping_file,
                    args.env_file,
                    report_mode=args.report_mode,
                    asr_limit=args.asr_limit,
                    asr_mode=args.asr_mode,
                    asr_per_layer=args.asr_per_layer,
                    asr_rounds=args.asr_rounds,
                    asr_seed=args.asr_seed,
                    skip_asr=args.skip_asr,
                    source=source,
                    task_timeout=args.task_timeout,
                    report_timeout=args.report_timeout,
                    log_level=args.log_level,
                    requested_scope={
                        "tenant_id": args.tenant_id,
                        "account_id": args.account_id,
                        "industry": args.industry,
                        "start_inclusive": args.start.isoformat()
                        if args.start
                        else None,
                        "end_exclusive": args.end.isoformat() if args.end else None,
                    },
                )
            )
        except Exception as exc:
            import sys

            from apps.auto_weekly.common.errors import error_record

            print(
                "报告启动或运行失败："
                + json.dumps(error_record(exc, "report_entry"), ensure_ascii=False),
                file=sys.stderr,
                flush=True,
            )
            return 1
        print("状态：" + status + "；结果：" + str(directory))
        return 0 if status == "success" else 1
    from apps.auto_weekly.common.files import new_id, write_json

    if args.snapshot_id:
        if args.command != "baseline":
            parser.error("snapshot-id 仅供 baseline 离线复用")
        from apps.auto_weekly.analysis.metrics import calculate, load_mapping
        from apps.auto_weekly.data.snapshot import (
            INPUT_VERSION,
            REQUIRED,
            SNAPSHOT_VERSION,
            read_snapshot,
        )

        requested = {
            "tenant_id": args.tenant_id,
            "account_id": args.account_id,
            "industry": args.industry,
            "start_inclusive": args.start.isoformat() if args.start else None,
            "end_exclusive": args.end.isoformat() if args.end else None,
        }
        try:
            manifest, datasets, issues = read_snapshot(
                args.output_dir / "snapshots", args.snapshot_id, requested
            )
            mapping, mapping_digest = load_mapping(args.mapping_file)
        except (ValueError, OSError) as exc:
            # File errors include no credential contents; no fallback connection exists.
            parser.error(str(exc))
        compatible = (
            manifest.get("status") == "complete"
            and manifest.get("input_version") == INPUT_VERSION
            and manifest.get("snapshot_version") == SNAPSHOT_VERSION
            and set(REQUIRED).issubset(datasets)
        )
        if manifest.get("asr_collection"):
            from apps.auto_weekly.data.snapshot import ASR_DATASETS

            compatible = compatible and set(ASR_DATASETS).issubset(datasets)
        result = {
            "status": "success" if compatible else "partial",
            "scope": manifest["scope"],
            "snapshot_id": args.snapshot_id,
            "collected_at": manifest["collected_at"],
            "database_query_count": 0,
            "queries": [],
            "issues": issues,
            "limitations": [],
            "mapping_digest": mapping_digest,
            "mapping": mapping,
            "operations": [
                "read_manifest",
                "verify_checksums_and_inputs",
                "load_confirmed_mapping",
            ],
        }
        if compatible:
            try:
                result["metrics"] = calculate(datasets, mapping)
                result["operations"].append(
                    "calculate_call_sets_distributions_and_crosses"
                )
            except ValueError as exc:
                result["status"] = "partial"
                result["issues"].append(str(exc))
        if result.get("metrics", {}).get("metric_status") == "pending_mapping":
            result["limitations"].append(
                "样例业务指标映射待确认；success 仅指离线处理完成。"
            )
        directory = args.output_dir / "runs" / new_id()
        directory.mkdir(parents=True, mode=0o700, exist_ok=False)
        from apps.auto_weekly.reporting.results import mapping_summary, save_analysis

        save_analysis(
            directory,
            {
                "meta": dict(
                    output_version=2,
                    status=result["status"],
                    snapshot_id=args.snapshot_id,
                    scope=manifest["scope"],
                    collected_at=manifest["collected_at"],
                    database_query_count=0,
                    stage="calculate_metrics",
                ),
                "mapping": mapping_summary(mapping, mapping_digest),
                "metrics": result.get("metrics"),
                "asr": {"coverage": {}, "reviews": []},
                "report": None,
                "limitations": result["limitations"],
                "issues": result["issues"],
            },
        )
        print("状态：" + result["status"] + "；结果：" + str(directory))
        return 0 if result["status"] == "success" else 1

    discovery = args.command == "discover-tenants"
    if not discovery and not (args.tenant_id or "").strip():
        parser.error("在线 baseline/snapshot 必须提供非空 tenant-id")
    if discovery and any(
        v is not None for v in (args.tenant_id, args.account_id, args.industry)
    ):
        parser.error("discover-tenants 不接受 tenant-id/account-id/industry")
    if bool(args.start) != bool(args.end):
        parser.error("在线 start 和 end 必须一起指定")
    if args.command == "snapshot" and (args.start is None or args.end is None):
        parser.error("主动采集 snapshot 必须明确 start 和 end")
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    end = args.end or (None if discovery else today - timedelta(days=today.weekday()))
    start = args.start or (
        None if discovery or end is None else end - timedelta(days=7)
    )
    if start is not None and end is not None and start >= end:
        parser.error("start 必须早于 end（结束日期不包含）")
    scope = {
        "tenant_id": args.tenant_id,
        "account_id": args.account_id,
        "industry": args.industry,
        "start_inclusive": start.isoformat() if start else None,
        "end_exclusive": end.isoformat() if end else None,
        "timezone": "Asia/Shanghai",
    }
    # Only the online branch may import settings, dotenv, SSH or PyMySQL.
    from apps.auto_weekly.common.config import load_config
    from apps.auto_weekly.data.baseline import Runner, run, save_report
    from apps.auto_weekly.data.database import connect
    from apps.auto_weekly.data.discovery import discover_tenants

    try:
        values = load_config(args.env_file, args.no_ssh)
    except ValueError as exc:
        parser.error(str(exc))
    if args.command == "snapshot":
        from apps.auto_weekly.data.snapshot import collect

        directory = args.output_dir / "snapshots" / new_id()
        identity = {
            "database": values["MYSQL_DATABASE"],
            "endpoint_id": hashlib.sha256(
                json.dumps(
                    [
                        values.get("MYSQL_REMOTE_HOST", values["MYSQL_HOST"]),
                        values.get("MYSQL_REMOTE_PORT", values["MYSQL_PORT"]),
                        values["MYSQL_DATABASE"],
                    ],
                    ensure_ascii=False,
                ).encode()
            ).hexdigest(),
        }
        try:
            with connect(values, args.no_ssh) as connection:
                manifest = collect(
                    connection,
                    directory,
                    scope,
                    identity,
                    include_tagged_asr=args.include_tagged_asr,
                    asr_tag_mode=args.asr_tag_mode or "nonempty",
                )
        except FileExistsError:
            parser.error("输出快照目录已存在，未覆盖；请重新主动采集生成新 ID")
        except Exception:
            # May fail before collection or while rolling back/closing the transaction.
            directory.mkdir(parents=True, mode=0o700, exist_ok=True)
            path = directory / "manifest.json"
            manifest = (
                json.loads(path.read_text(encoding="utf-8"))
                if path.exists()
                else {
                    "snapshot_id": directory.name,
                    "scope": scope,
                    "collected_at": datetime.now().astimezone().isoformat(),
                    "datasets": {},
                }
            )
            manifest.update(
                status="failed", issue="连接、只读事务或采集失败；不可作为完整快照。"
            )
            write_json(path, manifest)
        print("状态：" + manifest["status"] + "；快照：" + directory.name)
        return 0 if manifest["status"] == "complete" else 1
    directory = args.output_dir / new_id()
    directory.mkdir(parents=True, mode=0o700, exist_ok=False)
    runner = None
    try:
        with connect(values, args.no_ssh) as connection:
            runner = Runner(connection, directory)
            result = (
                discover_tenants(
                    runner, scope["start_inclusive"], scope["end_exclusive"]
                )
                if discovery
                else run(
                    runner,
                    values["MYSQL_DATABASE"],
                    args.tenant_id,
                    scope["start_inclusive"],
                    scope["end_exclusive"],
                    args.industry,
                    args.account_id,
                )
            )
    except Exception:
        result = {
            "status": "failed",
            "scope": scope,
            "issues": [
                "连接或任务失败；检查网络、SSH、权限及查询日志，失败不解释为零。"
            ],
            "limitations": [],
            "queries": runner.evidence if runner else [],
        }
    save_report(
        directory,
        result,
        stem="tenants" if discovery else "baseline",
        title="租户分布（汇总发现）" if discovery else "周报基础数据预览",
    )
    print("状态：" + result["status"] + "；结果：" + str(directory))
    return 0 if result["status"] == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
