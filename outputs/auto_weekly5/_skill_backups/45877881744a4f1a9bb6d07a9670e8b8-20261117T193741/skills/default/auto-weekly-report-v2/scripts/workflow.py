"""纯标准库文件工作流。公司智能体执行接口和SQL；此程序不访问网络。"""

import argparse
import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import config
from runtime.preprocessing.topic_materials import prepare_topics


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


def response(run, name):
    """直接读取已保存的接口data，不执行交接校验。"""
    return read(run / "raw" / name / "response.json")["data"]


def statistics(data):
    """只映射接口指标，不将客户数转换成通话数。缺项保持None。"""

    def count(v):
        if v is not None and (type(v) is not int or v < 0):
            raise ValueError("接口计数须为非负整数")
        return v

    for k, v in data.items():
        if k.endswith("Count") or k == "callCountOverTenSeconds":
            count(v)

    def distribution(key):
        result = {}
        for item in data.get(key, []):
            name = item["rangeName"]
            if name in result:
                raise ValueError("接口分档重复: " + name)
            result[name] = count(item.get("callCount"))
        return result

    bands = distribution("durationDistributions")
    names = ["30-60秒", "60-120秒", "120秒以上"]
    longer = (
        sum(bands[n] for n in names)
        if all(bands.get(n) is not None for n in names)
        else None
    )
    counts = [data.get("totalCallCount"), data.get("answeredCallCount"), longer]
    limitations = [
        "平均时长分母未明示；时长档端点按接口原名，恰好30秒的归档待确认。",
        "客户意向不是通话正式评分，不能与SQL候选分组互相补数。",
    ]
    invalid = any(
        a is not None and b is not None and b > a for a, b in zip(counts, counts[1:])
    )
    if invalid:
        limitations.append("漏斗数量不单调，保留原值，相邻转化及流失率不计算。")
    duration = data.get("totalCallDuration")
    seconds = None
    if duration is not None:
        m = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", duration)
        if m and any(m.groups()):
            h, minute, sec = [int(x or 0) for x in m.groups()]
            seconds = h * 3600 + minute * 60 + sec
        else:
            limitations.append("总时长格式无法转换为秒，保留接口原值。")
    adjacent = [None if invalid else ratio(counts[i + 1], counts[i]) for i in (0, 1)]
    return dict(
        calls_total=counts[0],
        answered_calls=counts[1],
        longer_calls=longer,
        duration_total_seconds=seconds,
        duration_total_raw=duration,
        duration_average_seconds=data.get("averageCallDuration"),
        call_type={"呼入": data.get("callInCount"), "呼出": data.get("callOutCount")},
        duration_bands=bands,
        time_period=distribution("hourDistributions"),
        customer_metrics={
            k: v
            for k, v in data.items()
            if "CustomerCount" in k or k in ("customerCount", "employeeCount")
        },
        interface_over_ten_seconds=data.get("callCountOverTenSeconds"),
        funnel=dict(
            labels=["总通话", "应答通话", "30–60秒、60–120秒、120秒以上合计"],
            counts=counts,
            overall_ratios=[ratio(n, counts[0]) for n in counts],
            adjacent_conversion=adjacent,
            adjacent_loss=[1 - v if v is not None else None for v in adjacent],
        ),
        limitations=limitations,
        source="overview",
    )


def tag_statistics(data, routes):
    policy = routes["统计用途"]
    tags, coverage, samples, unknown = [], [], [], []
    known = (
        set(policy["分布统计"])
        | set(policy["仅作案例分析材料"])
        | set(routes["背景用途"])
        | set(policy["已有主表统计，不在第二章重复"])
    )
    names = set()
    for group in data:
        name = group["labelName"]
        if name in names:
            raise ValueError("重复标签组: " + name)
        names.add(name)
        if name in policy["不参与统计与抽样"]:
            continue
        if group.get("isSample") not in (0, 1):
            raise ValueError("缺少或非法isSample")
        if name not in known:
            unknown.append(group)
        if group["isSample"] == 1:
            samples.append(group)
            continue
        n = group.get("callCount")
        if type(n) is not int or n < 0:
            raise ValueError("标签覆盖须为非负整数")
        coverage.append(dict(tag_name=name, nonempty_calls=n))
        if name in policy["分布统计"]:
            for item in group["labelValueStats"]:
                if (
                    item["tagName"] != name
                    or type(item["callCount"]) is not int
                    or item["callCount"] < 0
                ):
                    raise ValueError("标签原值字段错误")
                tags.append(
                    dict(
                        tag_name=name,
                        tag_value=item["tagValue"],
                        count=item["callCount"],
                    )
                )
    return (
        dict(
            tags=tags,
            coverage=[r for r in coverage if r["tag_name"] in policy["分布统计"]],
            preprocessing={"rules": "接口原值，不规范化、不合并计数"},
        ),
        coverage,
        samples,
        unknown,
    )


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
    for name in ("overview", "labelValueStats"):
        (run / "raw" / name).mkdir()
    write(run / "manifest.json", manifest)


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
    stats = statistics(response(run, "overview"))
    tagstats, coverage, interface_samples, unknown = tag_statistics(
        response(run, "labelValueStats"), routes
    )
    cases, sources, seen, groups, intent, speech = {}, {}, {}, [], [], []
    for query in state["queries"]:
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
                sources={
                    name: read(run / "raw" / name / "complete.json")
                    if (run / "raw" / name / "complete.json").exists()
                    else None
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
        ("接口标签样本", interface_samples),
    ]:
        write(out / (name + ".json"), value)
    prepare_topics(out, groups, ordered, coverage, speech, write, samples_per_tag=limit)
    usage = read(out / "标签用途.json")
    usage["interface_unclassified"] = unknown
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
    for folder in ("chapters", "analysis/03", "analysis/05"):
        (run / folder).mkdir(parents=True, exist_ok=True)
    state.update(status="prepared", report_status="stale")
    write(run / "manifest.json", state)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["init", "prepare", "render"])
    parser.add_argument("--run-dir", type=Path)
    args = parser.parse_args()
    run = args.run_dir or ROOT / "runs" / (
        datetime.now().strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:8]
    )
    if args.action == "init":
        init(run)
    elif args.run_dir is None:
        parser.error("需要--run-dir")
    elif args.action == "prepare":
        # 一旦开始重建即撤销旧prepared的可发布状态；失败仍保留来源和旧稿。
        state = read(run / "manifest.json")
        state.update(status="preparing", report_status="stale")
        write(run / "manifest.json", state)
        prepare(run)
    else:
        if read(run / "manifest.json")["status"] != "prepared":
            raise ValueError("请先prepare")
        from scripts.render_report import render

        render(run)
    print(run.resolve())


if __name__ == "__main__":
    main()
