"""V3 Online Skill：保留取数/分析流程，改为章节级 Markdown→HTML。"""

import argparse
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import config
from runtime.charts.query_plan import add_chart_queries
from runtime.files import (
    bind_sql,
    read_json,
    response_data,
    sql_literal,
    write_json,
)
from runtime.preprocessing.case_materials import collect_case_materials, ingest  # noqa: F401
from runtime.preprocessing.overview_statistics import ratio, statistics  # noqa: F401
from runtime.preprocessing.sql_analysis import write_sql_analysis_handoffs
from runtime.preprocessing.tag_statistics import tag_statistics
from runtime.preprocessing.topic_materials import prepare_topics

# 保留旧公开名，避免现有调用方与测试导入失效。
read = read_json
write = write_json
literal = sql_literal
response = response_data


def init(run):
    start, end = (
        date.fromisoformat(config.AUTO_WEEKLY3_START_DATE),
        date.fromisoformat(config.AUTO_WEEKLY3_END_DATE),
    )
    limit = config.AUTO_WEEKLY3_TAG_ASR_SAMPLES
    if (
        start >= end
        or not config.AUTO_WEEKLY3_ACCOUNT_ID.strip()
        or type(limit) is not int
        or limit <= 0
    ):
        raise ValueError("账号、日期或抽样上限无效")
    run.mkdir(parents=True, exist_ok=False)
    scope = dict(
        account_id=config.AUTO_WEEKLY3_ACCOUNT_ID,
        start=str(start),
        end=str(end),
        tenant_id=None,
        industry=None,
    )
    write(
        run / "request.json",
        dict(
            accountId=scope["account_id"],
            startTime=str(start) + " 00:00:00",
            endTime=(
                datetime.combine(end, datetime.min.time()) - timedelta(seconds=1)
            ).strftime("%Y-%m-%d %H:%M:%S"),
        ),
    )
    routes = read(ROOT / "runtime/resources/topic_routes.json")
    tags = sorted(
        {
            name
            for section in ("用户洞察", "话术分析")
            for group in routes[section].values()
            for name in group
        }
    )
    bundles = [
        (f"tag-{i:03}", "03_tag_samples.sql", "tag", name)
        for i, name in enumerate(tags, 1)
    ]
    bundles += [
        (f"{kind}-{group}", file, kind, group)
        for kind, file, groups in [
            ("speech", "05_speech_samples.sql", ["middle_high", "positive_emotion"]),
        ]
        for group in groups
    ]
    manifest = dict(
        scope=scope,
        sampling={"tag_asr_samples": limit},
        status="collecting",
        queries=[],
    )
    (run / "queries").mkdir()
    for bundle, file, kind, group in bundles:
        template = (
            (ROOT / "sql" / file).read_text().split("*/", 1)[-1].strip().rstrip(";")
        )
        for record_type in ("sample", "tag", "detail", "asr"):
            key = f"{bundle}-{record_type}"
            params = dict(
                scope,
                sample_limit=limit,
                tag_name=group,
                sample_group=group,
                record_type=record_type,
            )
            sql = bind_sql(template, params)
            (run / "queries" / f"{key}.sql").write_text(sql, encoding="utf-8")
            (run / "raw" / key).mkdir(parents=True)
            manifest["queries"].append(
                dict(
                    key=key,
                    bundle=bundle,
                    record_type=record_type,
                    kind=kind,
                    group=group,
                )
            )
    add_chart_queries(run, ROOT, manifest, routes)
    for name in ("overview", "labelValueStats"):
        (run / "raw" / name).mkdir()
    write(run / "manifest.json", manifest)


def prepare(run):
    state = read(run / "manifest.json")
    scope = state["scope"]
    limit = state["sampling"]["tag_asr_samples"]
    routes = read(ROOT / "runtime/resources/topic_routes.json")
    stats = statistics(response(run, "overview"))
    processing = dict(
        # 旧运行副本可能只有四项范围配置；使用新版默认值即可离线升级。
        calls_per_topic=10,
        asr_max_chars=getattr(config, "AUTO_WEEKLY3_ASR_MAX_CHARS", 1500),
    )
    if any(type(v) is not int or v <= 0 for v in processing.values()):
        raise ValueError("每专题通话上限和ASR字符上限须为正整数")
    tagstats, coverage, unknown = tag_statistics(
        response(run, "labelValueStats"), routes
    )
    if unknown:
        stats["unclassified_tags"] = unknown
    ordered, sources, groups, speech = collect_case_materials(
        run, state["queries"], routes
    )
    out = run / "prepared"
    for name, value in [
        ("统计", stats),
        (
            "运行范围",
            dict(
                scope=scope,
                sources={
                    name: (
                        read(run / "raw" / name / "complete.json")
                        if (run / "raw" / name / "complete.json").exists()
                        else None
                    )
                    for name in ("overview", "labelValueStats")
                },
                rules={
                    "statistics": "公司接口",
                    "tag_sampling": "duration>=30; BINARY call_id; 每标签限量",
                    "funnel": "总量→应答→接口后三档时长合计",
                },
            ),
        ),
        ("02-标签统计分析", tagstats),
    ]:
        write(out / (name + ".json"), value)
    write_sql_analysis_handoffs(run, out)
    chart_catalog = run / "chart_data/catalog.json"
    write(
        out / "图表目录.json",
        read(chart_catalog)
        if chart_catalog.is_file()
        else {
            "schema_version": 1,
            "contains_values": False,
            "status": "not_available",
            "datasets": {},
        },
    )
    refs = prepare_topics(
        out,
        groups,
        ordered,
        coverage,
        speech,
        write,
        samples_per_tag=limit,
        **processing,
    )
    processing["sql_analysis_handoff"] = {
        "timing": "chapter_task",
        "chapters": ["02", "03"],
    }
    # 引用映射在报告写完后仍用于定位来源；只保留一份，和写作输入分开。
    write(run / "evidence/来源映射.json", [sources[k] for k in sorted(sources)])
    write(
        run / "evidence/引用目录.json",
        dict(
            topics=refs,
            unique_calls=len({r["call_id"] for rows in refs.values() for r in rows}),
            section_unique_calls={
                section: len(
                    {
                        r["call_id"]
                        for key, rows in refs.items()
                        if key.startswith(section + "/")
                        for r in rows
                    }
                )
                for section in ("03-用户洞察", "05-话术分析")
            },
        ),
    )
    # 兼容旧运行：退出活动目录的文件归档，防止智能体继续读取旧入口。
    obsolete = [
        out / (name + ".json")
        for name in (
            "04-通话转化漏斗",
            "05-话术质量",
            "案例文本",
            "接口标签样本",
            "专题引用映射",
            "标签用途",
            "来源映射",
        )
    ] + [
        out / "04-案例.json",
        run / "model_inputs/04-案例.json",
        run / "model_inputs/引用目录.json",
    ]
    existing = [p for p in obsolete if p.exists()]
    if existing:
        archive = (
            run
            / "archive"
            / (
                "obsolete-"
                + datetime.now().strftime("%Y%m%dT%H%M%S")
                + "-"
                + uuid4().hex[:8]
            )
        )
        for path in existing:
            target = archive / path.relative_to(run)
            target.parent.mkdir(parents=True, exist_ok=True)
            path.rename(target)
    legacy_model_inputs = run / "model_inputs"
    if legacy_model_inputs.is_dir() and not any(legacy_model_inputs.iterdir()):
        legacy_model_inputs.rmdir()
    for folder in ("chapters", "analysis/03", "analysis/05", "html/chapters"):
        (run / folder).mkdir(parents=True, exist_ok=True)
    state.update(status="prepared", report_status="stale", preprocessing=processing)
    write(run / "manifest.json", state)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=[
            "init",
            "collect",
            "prepare",
            "charts",
            "build-chapter",
            "build-report",
            "validate-report",
        ],
    )
    parser.add_argument("--run-dir", type=Path)
    parser.add_argument("--chapter", type=Path)
    args = parser.parse_args()
    run = args.run_dir or ROOT / "runs" / (
        datetime.now().strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:8]
    )
    if args.action == "init":
        init(run)
    elif args.run_dir is None:
        parser.error("需要--run-dir")
    elif args.action == "collect":
        # 数据库驱动只在取数时加载，不影响纯离线action。
        from scripts.collect_sql import collect_from_environment

        collect_from_environment(run)
    elif args.action == "prepare":
        # 一旦开始重建即撤销旧prepared的可发布状态；失败仍保留来源和旧稿。
        state = read(run / "manifest.json")
        state.update(status="preparing", report_status="stale")
        write(run / "manifest.json", state)
        prepare(run)
    elif args.action == "charts":
        from runtime.charts.data import build_chart_data

        routes = read(ROOT / "runtime/resources/topic_routes.json")
        build_chart_data(run, routes)
    elif args.action in {"build-chapter", "build-report", "validate-report"}:
        if read(run / "manifest.json")["status"] != "prepared":
            raise ValueError("请先prepare")
        from scripts.html_pipeline import build_chapter, build_report, validate_report

        if args.action == "build-chapter":
            if args.chapter is None:
                parser.error("build-chapter 需要--chapter")
            build_chapter(run.resolve(), args.chapter)
        elif args.action == "build-report":
            build_report(run.resolve())
        else:
            validate_report(run.resolve())
    print(run.resolve())


if __name__ == "__main__":
    main()
