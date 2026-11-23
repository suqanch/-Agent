"""离线文件工作流；不访问数据库、网络、环境配置或模型。"""

import argparse
import json
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import config
from runtime.preprocessing import prepare_materials, sample_limit, tag_samples
from runtime.preprocessing.collection_math import derive, select_samples

STAGES = [
    "01_calls",
    "02_tag_records",
    "03_details",
    "04_intent_samples_candidates",
    "05_speech_samples_candidates",
    "06_asr",
]
FIELDS = [
    [
        "account_id",
        "call_id",
        "call_type",
        "duration",
        "start_time",
        "end_time",
        "time_period",
    ],
    ["account_id", "call_id", "tag_name", "tag_value"],
    ["account_id", "call_id", "id", "type", "label_name", "text_result"],
    ["account_id", "call_id", "score"],
    ["account_id", "call_id", "score", "positive_emotion"],
    ["account_id", "call_id", "id", "task_id", "spk", "begin", "end", "text"],
]


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    temp.replace(path)


def rows_write(path, rows):
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False, default=str) + "\n" for r in rows),
        encoding="utf-8",
    )


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def literal(value):
    # MySQL字符串使用十六进制转换，避免依赖会话反斜杠模式。
    return "CONVERT(X'" + str(value).encode("utf-8").hex() + "' USING utf8mb4)"


def sql(run, number, ids=None):
    scope = read(run / "manifest.json")["scope"]
    file = sorted((ROOT / "sql").glob(f"{number:02}_*.sql"))[0]
    text = file.read_text(encoding="utf-8").split("*/", 1)[-1].strip()
    values = [scope["account_id"], scope["start"], scope["end"]]
    text = text.replace("{optional_scope}", "").replace(
        "{case_ids}", ",".join(["%s"] * len(ids or [])) or "NULL"
    )
    values += ids or []
    for value in values:
        text = text.replace("%s", literal(value), 1)
    if "%s" in text:
        raise ValueError("SQL参数未完成")
    return text


def export_query(run, number, ids=None):
    query = sql(run, number, ids)
    out = run / "queries"
    out.mkdir(exist_ok=True)
    (out / f"{number:02}.sql").write_text(query, encoding="utf-8")
    # 外层计数用于核对导出完整性，不是报告业务统计。
    (out / f"{number:02}_count.sql").write_text(
        "SELECT COUNT(*) AS expected_rows FROM (\n" + query + "\n) AS exported",
        encoding="utf-8",
    )


def ingest(run, index):
    name = STAGES[index]
    folder = run / "raw" / name
    receipt = read(folder / "complete.json")
    parts = sorted(folder.glob("part-*.jsonl"))
    if not parts:
        raise ValueError(name + ": 缺少分片（空结果也需空文件）")
    if receipt.get("complete") is not True or receipt.get("parts") != [
        p.name for p in parts
    ]:
        raise ValueError(name + ": 分片未确认完整")
    manifest = read(run / "manifest.json")
    scope = manifest["scope"]
    rows = []
    for part in parts:
        for line in part.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            if not isinstance(r, dict) or any(k not in r for k in FIELDS[index]):
                raise ValueError(name + ": 缺少字段")
            if r["account_id"] != scope["account_id"] or not isinstance(
                r["call_id"], str
            ):
                raise ValueError(name + ": 范围/通话ID错误")
            for key in ("id", "type", "spk", "begin", "end", "duration"):
                if (
                    key in r
                    and r[key] is not None
                    and (isinstance(r[key], bool) or not isinstance(r[key], int))
                ):
                    raise ValueError(name + ": " + key + "须为整数或null")
            if index == 0 and not (scope["start"] <= r["start_time"] < scope["end"]):
                raise ValueError("日期范围错误")
            if "score" in r and r["score"] is not None:
                r["score"] = Decimal(str(r["score"]))
            if index == 4 and r["positive_emotion"] not in (0, 1):
                raise ValueError("positive_emotion须为0或1")
            rows.append(r)
    if (
        type(receipt.get("expected_rows")) is not int
        or len(rows) != receipt["expected_rows"]
    ):
        raise ValueError(name + ": 导出行数与查询计数不一致")
    rows_write(run / (name + ".jsonl"), rows)
    manifest["stages"][name] = dict(status="success", rows=len(rows), receipt=receipt)
    write(run / "manifest.json", manifest)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["init", "select", "prepare", "render"])
    parser.add_argument("--run-dir", type=Path)
    args = parser.parse_args()
    if args.action == "init":
        start = date.fromisoformat(config.AUTO_WEEKLY2_START_DATE)
        end = date.fromisoformat(config.AUTO_WEEKLY2_END_DATE)
        if start >= end or not config.AUTO_WEEKLY2_ACCOUNT_ID.strip():
            raise ValueError("账号/日期配置无效")
        n = sample_limit(config.AUTO_WEEKLY2_TAG_ASR_SAMPLES)
        run = args.run_dir or ROOT / "runs" / (
            datetime.now().strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:8]
        )
        run.mkdir(parents=True, exist_ok=False)
        write(
            run / "manifest.json",
            dict(
                scope=dict(
                    account_id=config.AUTO_WEEKLY2_ACCOUNT_ID,
                    start=str(start),
                    end=str(end),
                    tenant_id=None,
                    industry=None,
                ),
                sampling=dict(tag_asr_samples=n),
                status="collecting",
                stages={},
            ),
        )
        for i, name in enumerate(STAGES):
            (run / "raw" / name).mkdir(parents=True)
        for i in range(1, 6):
            export_query(run, i)
        print(run.resolve())
        return
    if args.run_dir is None:
        parser.error("需要--run-dir")
    run = args.run_dir
    if args.action == "select":
        calls, tags, details, intent, speech = [ingest(run, i) for i in range(5)]
        valid = {r["call_id"] for r in calls}
        if any(
            r["call_id"] not in valid
            for group in (tags, details, intent, speech)
            for r in group
        ):
            raise ValueError("来源包含范围外通话")
        stats, anomalies = derive(calls, details)
        write(run / "statistics.json", stats)
        rows_write(run / "intent_anomalies.jsonl", anomalies)
        intent = select_samples(intent)
        speech = select_samples(speech, True)
        rows_write(run / "04_intent_samples.jsonl", intent)
        rows_write(run / "05_speech_samples.jsonl", speech)
        groups = tag_samples(
            calls, tags, read(run / "manifest.json")["sampling"]["tag_asr_samples"]
        )
        write(run / "03_tag_samples.json", groups)
        ids = sorted(
            {r["call_id"] for r in intent + speech}
            | {cid for g in groups for cid in g["call_ids"]}
        )
        write(run / "selected_call_ids.json", ids)
        export_query(run, 6, ids)
        state = read(run / "manifest.json")
        state.pop("previous_status", None)
        state["status"] = "selected"
        state["report_status"] = "stale"
        write(run / "manifest.json", state)
        print("执行queries/06.sql并导出06_asr；空名单也执行返回空结果的查询。")
    elif args.action == "prepare":
        if (
            read(run / "manifest.json").get(
                "previous_status", read(run / "manifest.json")["status"]
            )
            != "selected"
        ):
            raise ValueError("请先成功执行select")
        segments = ingest(run, 5)
        ids = set(read(run / "selected_call_ids.json"))
        if any(r["call_id"] not in ids for r in segments):
            raise ValueError("ASR包含未入选通话")
        out = prepare_materials(run)
        cases = read(out / "案例文本.json")
        four = read(out / "04-通话转化漏斗.json")
        selected = {r["call_id"] for r in four["samples"]}
        write(
            run / "model_inputs/04-案例.json",
            [c for c in cases if c["call_id"] in selected],
        )
        refs = read(out / "专题引用映射.json")
        write(
            run / "model_inputs/引用目录.json",
            dict(
                topics=refs,
                unique_calls=len(
                    {r["call_id"] for rows in refs.values() for r in rows}
                ),
            ),
        )
        (run / "chapters").mkdir(exist_ok=True)
        (run / "analysis/03").mkdir(parents=True, exist_ok=True)
        (run / "analysis/05").mkdir(parents=True, exist_ok=True)
        state = read(run / "manifest.json")
        state.pop("previous_status", None)
        state["status"] = "prepared"
        write(run / "manifest.json", state)
        print(out)
    else:
        if (
            read(run / "manifest.json").get(
                "previous_status", read(run / "manifest.json")["status"]
            )
            != "prepared"
        ):
            raise ValueError("请先成功执行prepare")
        from scripts.render_report import render

        render(run)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        if "--run-dir" in sys.argv:
            path = Path(sys.argv[sys.argv.index("--run-dir") + 1]) / "manifest.json"
            if path.exists() and sys.argv[1] != "init":
                state = read(path)
                state.setdefault("previous_status", state["status"])
                state.update(
                    status="failed",
                    report_status="blocked",
                    failed_action=sys.argv[1],
                    error_type=type(exc).__name__,
                )
                write(path, state)
        raise
