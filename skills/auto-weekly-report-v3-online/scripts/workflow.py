"""纯标准库文件工作流。宿主工具执行SQL；此程序不访问网络。"""

import argparse
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import config
from chart_data import configure_charts, prepare_chart_data
from runtime.preprocessing.topic_materials import prepare_topics
from sql_workflow import (
    add_initial_statistics,
    expand_queries,
    require_collected,
    sql_statistics,
)


def read(p):
    return json.loads(p.read_text(encoding="utf-8"))


def write(p, value):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def literal(value):
    if value is None:
        return "NULL"
    if type(value) is int:
        return str(value)
    return "CONVERT(X'" + str(value).encode().hex() + "' USING utf8mb4)"


def ratio(n, d):
    return n / d if n is not None and d else None


def init(run):
    start, end = (
        date.fromisoformat(config.AUTO_WEEKLY2_START_DATE),
        date.fromisoformat(config.AUTO_WEEKLY2_END_DATE),
    )
    limit = config.AUTO_WEEKLY2_TAG_ASR_SAMPLES
    if (
        start >= end
        or not config.AUTO_WEEKLY2_ACCOUNT_ID.strip()
        or type(limit) is not int
        or limit <= 0
    ):
        raise ValueError("账号、日期或抽样上限无效")
    run.mkdir(parents=True, exist_ok=False)
    scope = dict(
        account_id=config.AUTO_WEEKLY2_ACCOUNT_ID,
        start=str(start),
        end=str(end),
        tenant_id=None,
        industry=None,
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
    queries = [
        (f"tag-{i:03}", "03_tag_samples.sql", "tag", name)
        for i, name in enumerate(tags, 1)
    ]
    queries += [
        (f"{kind}-{group}", file, kind, group)
        for kind, file, groups in [
            ("intent", "04_intent_samples.sql", ["low", "middle_high"]),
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
    for key, file, kind, group in queries:
        params = dict(scope, sample_limit=limit, tag_name=group, sample_group=group)
        sql = (ROOT / "sql" / file).read_text().split("*/", 1)[-1].strip().rstrip(";")
        sql = re.sub(r"%\((\w+)\)s", lambda m: literal(params[m[1]]), sql)
        (run / "queries" / f"{key}.sql").write_text(sql, encoding="utf-8")
        (run / "raw" / key).mkdir(parents=True)
        manifest["queries"].append(dict(key=key, kind=kind, group=group))
    write(run / "manifest.json", manifest)
    add_initial_statistics(run)


def ingest(run, query):
    """按文件名顺序读取结果；不核对回执、行数、范围或抽样条件。"""
    folder = run / "raw" / query["key"]
    rows = [
        json.loads(line)
        for part in sorted(folder.glob("part-*.jsonl"))
        for line in part.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    selected = {row["call_id"]: row for row in rows if row["record_type"] == "sample"}
    return rows, selected


def prepare(run):
    state = read(run / "manifest.json")
    scope = state["scope"]
    limit = state["sampling"]["tag_asr_samples"]
    routes = read(ROOT / "runtime/resources/topic_routes.json")
    require_collected(run, state)
    state.update(status="preparing", report_status="stale")
    write(run / "manifest.json", state)
    stats, tagstats, coverage, unknown = sql_statistics(run, state, routes)
    cases, sources, seen, groups, intent, speech = {}, {}, {}, [], [], []
    for query in state["queries"]:
        if query["kind"] == "statistics":
            continue
        rows, selected = ingest(run, query)
        if query["kind"] == "tag":
            groups.append(dict(tag_name=query["group"], call_ids=sorted(selected)))
        else:
            dest = intent if query["kind"] == "intent" else speech
            dest.extend(
                {
                    k: v
                    for k, v in row.items()
                    if k
                    in (
                        "call_id",
                        "duration",
                        "score",
                        "positive_emotion",
                        "sample_group",
                    )
                }
                for row in selected.values()
            )
        for row in rows:
            cid = row["call_id"]
            case = cases.setdefault(cid, dict(call_id=cid, tags=[], details=[], asr=[]))
            ref = sources.setdefault(
                cid, dict(call_id=cid, details=[], asr=[], tags=[], selections=[])
            )
            reason = dict(kind=query["kind"], group=query["group"])
            if reason not in ref["selections"]:
                ref["selections"].append(reason)
            kind = row["record_type"]
            if kind == "sample":
                continue
            prefix = {"tag": "tag", "detail": "detail", "asr": "asr"}.get(kind)
            if prefix is None:
                raise ValueError("未知材料类型")
            source_id = row[prefix + "_id"]
            if type(source_id) is not int:
                raise ValueError("来源ID须为整数")
            token = (kind, source_id)
            payload = {
                k: row.get(k)
                for k in {
                    "tag": ["tag_name", "tag_value"],
                    "detail": ["detail_type", "label_name", "text_result"],
                    "asr": ["task_id", "spk", "begin", "end", "asr_text"],
                }[kind]
            }
            fingerprint = dict(call_id=cid, **payload)
            if token in seen:
                if seen[token] != fingerprint:
                    raise ValueError("同来源ID内容冲突，请重新取数")
                continue
            seen[token] = fingerprint
            if kind == "tag":
                if row["tag_name"] in routes["统计用途"]["不参与统计与抽样"]:
                    continue
                case["tags"].append(
                    dict(tag_name=row["tag_name"], tag_value=row["tag_value"])
                )
                ref["tags"].append(dict(id=source_id, tag_name=row["tag_name"]))
            elif kind == "detail":
                case["details"].append(
                    dict(
                        id=source_id,
                        type=row["detail_type"],
                        label_name=row["label_name"],
                        text_result=row["text_result"],
                    )
                )
            else:
                case["asr"].append(
                    dict(
                        id=source_id,
                        task_id=row["task_id"],
                        spk=row["spk"],
                        begin=row["begin"],
                        end=row["end"],
                        text=row["asr_text"],
                    )
                )
    for cid, case in cases.items():
        for kind, number in [("details", "detail_no"), ("asr", "segment_no")]:
            case[kind].sort(
                key=(lambda r: (r["begin"], r["id"]))
                if kind == "asr"
                else (lambda r: (r["type"], r["label_name"], r["id"]))
            )
            for i, row in enumerate(case[kind], 1):
                sources[cid][kind].append(
                    dict(
                        **{number: i},
                        id=row.pop("id"),
                        **({"task_id": row.pop("task_id")} if kind == "asr" else {}),
                    )
                )
                row[number] = i
        case["asr_status"] = "available" if case["asr"] else "missing"
    out = run / "prepared"
    ordered = [cases[k] for k in sorted(cases)]
    for name, value in [
        ("统计", stats),
        (
            "运行范围",
            dict(
                scope=scope,
                sources={q["key"]: q for q in state["queries"]},
                rules={
                    "statistics": "SQL_REFERENCE.md / sql/online",
                    "business_pool": "duration>10 AND call_category NOT IN ('internal','invalid')",
                    "tag_sampling": "业务池; analyze_status=2; BINARY call_id; 每标签限量",
                    "funnel": "全量总通话→全量应答→业务分析池",
                },
            ),
        ),
        ("02-标签统计分析", tagstats),
        (
            "04-通话转化漏斗",
            dict(
                funnel=stats["funnel"],
                customer_metrics=stats["customer_metrics"],
                samples=intent,
            ),
        ),
        ("05-话术质量", dict(samples=speech, topic_index="05-话术分析/索引.json")),
        ("案例文本", ordered),
        ("来源映射", [sources[k] for k in sorted(sources)]),
    ]:
        write(out / (name + ".json"), value)
    prepare_topics(out, groups, ordered, coverage, speech, write, samples_per_tag=limit)
    usage = read(out / "标签用途.json")
    usage["sql_unclassified"] = unknown
    write(out / "标签用途.json", usage)
    write(
        run / "model_inputs/04-案例.json",
        [c for c in ordered if c["call_id"] in {s["call_id"] for s in intent}],
    )
    refs = read(out / "专题引用映射.json")
    write(
        run / "model_inputs/引用目录.json",
        dict(
            topics=refs,
            unique_calls=len({r["call_id"] for rows in refs.values() for r in rows}),
        ),
    )
    for folder in ("chapters", "analysis/03", "analysis/05", "charts"):
        (run / folder).mkdir(parents=True, exist_ok=True)
    prepare_chart_data(run, stats, routes, write)
    state.update(status="prepared", report_status="stale")
    write(run / "manifest.json", state)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=[
            "init",
            "expand-queries",
            "prepare",
            "chart-data",
            "chart-config",
            "render",
        ],
    )
    parser.add_argument("--run-dir", type=Path)
    parser.add_argument("--chapter", choices=[f"{n:02}" for n in range(1, 7)])
    parser.add_argument(
        "--candidate",
        action="append",
        default=[],
        help="本章目录中的候选图ID，可重复传入",
    )
    parser.add_argument("--dataset-id", help="chart-data只输出指定图表数据集")
    parser.add_argument("--tag-name", help="chart-data按标签原名精确筛选")
    args = parser.parse_args()
    run = args.run_dir or ROOT / "runs" / (
        datetime.now().strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:8]
    )
    if args.action == "init":
        init(run)
    elif args.run_dir is None:
        parser.error("需要--run-dir")
    elif args.action == "expand-queries":
        expand_queries(run)
    elif args.action == "prepare":
        # 一旦开始重建即撤销旧prepared的可发布状态；失败仍保留来源和旧稿。
        state = read(run / "manifest.json")
        state.update(status="preparing", report_status="stale")
        write(run / "manifest.json", state)
        prepare(run)
    elif args.action == "chart-data":
        if not args.dataset_id:
            parser.error("chart-data需要--dataset-id")
        if read(run / "manifest.json")["status"] != "prepared":
            raise ValueError("请先prepare")
        data = read(run / "prepared/chart_data.json")["datasets"][args.dataset_id]
        if args.tag_name:
            data["rows"] = [
                r for r in data["rows"] if r.get("tag_name") == args.tag_name
            ]
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    elif args.action == "chart-config":
        if not args.chapter:
            parser.error("chart-config需要--chapter")
        if read(run / "manifest.json")["status"] != "prepared":
            raise ValueError("请先prepare")
        result = configure_charts(run, args.chapter, args.candidate)
        print(
            "\n".join("<!-- chart:" + item["id"] + " -->" for item in result["charts"])
        )
    else:
        if read(run / "manifest.json")["status"] != "prepared":
            raise ValueError("请先prepare")
        from scripts.render_report import render

        render(run)
    print(run.resolve())


if __name__ == "__main__":
    main()
