"""按营销意向原值规划互斥样本；散列排序不依赖输入行顺序或随机库版本。"""

import hashlib
import json
import math
from collections import defaultdict

from apps.auto_weekly.agents.models import DIMENSION_STATUSES, DIMENSIONS
from apps.auto_weekly.common.definitions import TAGS

ALGORITHM = "intent-sha256-v1"
COUNT_NAMES = {
    "candidate_calls": "本轮开始时剩余候选数",
    "layer_candidate_calls": "本层全部候选数",
    "inspected_calls": "已检查候选数",
    "eligible_calls": "已检查候选中正文合格数",
    "selected_calls": "入选样本数",
    "success_calls": "分析成功样本数",
    "failed_calls": "分析失败样本数",
    "pending_calls": "入选后待完成样本数",
    "dimension_denominator": "已执行维度分析的成功样本数",
    "dimensions_unavailable_calls": "成功但未执行维度分析样本数",
}
BOUNDARY = "固定分层配额，仅描述本层已成功分析样本；混合样本比例不代表总体，两批重复观察不证明统计显著性。"


def sampling_plan(data, scope, per_round=10, rounds=2, seed=0):
    """生成候选目录；保留非空原值，不去空格归并，不将多值通话重复分层。"""
    if not 1 <= per_round <= 10 or not 1 <= rounds <= 2:
        raise ValueError("每层每轮数量必须为 1..10，轮次必须为 1..2")
    values = defaultdict(set)
    calls = {r["call_id"] for r in data["calls"]}
    for row in data["tags"]:
        value = row["tag_value"]
        if (
            row["call_id"] in calls
            and row["tag_name"] == "营销意向"
            and isinstance(value, str)
            and value.strip()
        ):
            values[row["call_id"]].add(value)
    groups = defaultdict(list)
    for call_id in sorted(calls):
        raw = values[call_id]
        key = (
            ("missing", None)
            if not raw
            else ("multiple", None)
            if len(raw) > 1
            else ("value", next(iter(raw)))
        )
        groups[key].append(call_id)
    layers = []
    # 固定辅助层，即使为空也能看到覆盖情况；类型区分同名业务原值。
    groups[("missing", None)]
    groups[("multiple", None)]
    for (kind, value), ids in sorted(
        groups.items(), key=lambda pair: json.dumps(pair[0], ensure_ascii=False)
    ):
        identity = json.dumps([kind, value], ensure_ascii=False)

        def rank(call_id):
            return hashlib.sha256(
                json.dumps(
                    [ALGORITHM, seed, kind, value, call_id], ensure_ascii=False
                ).encode()
            ).hexdigest(), call_id

        layers.append(
            dict(
                stratum_id=hashlib.sha256(identity.encode()).hexdigest()[:16],
                kind=kind,
                value=value,
                name=value
                if kind == "value"
                else "意向缺失"
                if kind == "missing"
                else "意向多值待核对",
                candidate_calls=len(ids),
                candidate_order=sorted(ids, key=rank),
                inspected=[],
                rounds=[
                    dict(
                        round=i + 1,
                        candidate_calls=None,
                        selected_call_ids=[],
                        status="pending",
                    )
                    for i in range(rounds)
                ],
            )
        )
    return dict(
        mode="stratified",
        algorithm=ALGORITHM,
        seed=seed,
        per_round=per_round,
        rounds=rounds,
        scope=scope,
        layers=layers,
        limitations=BOUNDARY,
    )


def sample_from_rows(
    data, call_id, rows, *, unavailable=False
) -> tuple[dict | None, str | None]:
    """检验目录、正文和任务；按 call_id 合并任务，拒绝截断或串用通话，缺采集与无正文分开。"""
    tasks = {
        r["task_id"]
        for r in data.get("asr_tasks", [])
        if r["call_id"] == call_id and r["task_id"] is not None
    }
    tasks.update(r["task_id"] for r in rows)
    reason = None
    if unavailable:
        reason = "未采集、无法判断"
    elif not any(isinstance(r["text"], str) and r["text"].strip() for r in rows):
        reason = "无非空 ASR 正文"
    elif not tasks or None in tasks:
        reason = "任务标识缺失"
    elif any(
        type(r["begin"]) not in (int, float) or not math.isfinite(r["begin"])
        for r in rows
    ):
        reason = "片段时间无效"
    elif any(r["call_id"] != call_id for r in rows):
        reason = "片段通话归属错误"
    elif sum(len(r["text"] or "") for r in rows) > 12000:
        reason = "正文超过 12000 字符，未截断"
    if reason:
        return None, reason
    return dict(
        call_id=call_id,
        task_id=next(iter(tasks)) if len(tasks) == 1 else call_id,
        task_ids=sorted(tasks),
        tags=[
            dict(tag_id=str(r["id"]), tag_name=r["tag_name"], tag_value=r["tag_value"])
            for r in sorted(data["tags"], key=lambda r: str(r["id"]))
            if r["call_id"] == call_id
            and r["tag_name"] in TAGS
            and str(r["tag_value"] or "").strip()
        ],
        segments=[
            dict(r, segment_id=str(r["id"]))
            for r in sorted(rows, key=lambda r: (r["begin"], r["id"]))
        ],
    ), None


def summarize(plan, reviews):
    """只从已提交成功 reviews 计数；未执行维度分析为不可用，不补零。"""
    records = {r["call_id"]: r for r in reviews}
    rows = []
    for layer in plan["layers"]:
        for turn in layer["rounds"]:
            selected = turn["selected_call_ids"]
            successful = [
                records[c]
                for c in selected
                if records.get(c, {}).get("status") == "success"
            ]
            executed = [r for r in successful if r["review"].get("dimension_reviews")]
            inspected = [r for r in layer["inspected"] if r["round"] == turn["round"]]
            dimensions = (
                {d: {s: 0 for s in DIMENSION_STATUSES} for d in DIMENSIONS}
                if executed
                else None
            )
            if dimensions is not None:
                for record in executed:
                    for item in record["review"]["dimension_reviews"]:
                        dimensions[item["dimension"]][item["status"]] += 1
            failed = sum(records.get(c, {}).get("status") == "failed" for c in selected)
            rows.append(
                dict(
                    stratum_id=layer["stratum_id"],
                    name=layer["name"],
                    kind=layer["kind"],
                    value=layer["value"],
                    round=turn["round"],
                    candidate_calls=turn["candidate_calls"],
                    layer_candidate_calls=layer["candidate_calls"],
                    inspected_calls=len(inspected),
                    eligible_calls=sum(r["status"] == "eligible" for r in inspected),
                    selected_calls=len(selected),
                    success_calls=len(successful),
                    failed_calls=failed,
                    pending_calls=len(selected) - len(successful) - failed,
                    status=turn["status"],
                    dimension_status_counts=dimensions,
                    dimension_denominator=len(executed),
                    dimensions_unavailable_calls=len(successful) - len(executed),
                    unit="通",
                    denominator_definition="本层本轮成功且已执行七维分析的通话；合格数仅限已检查候选",
                    scope=plan["scope"],
                )
            )
    return rows


def summary_catalog(summary):
    """为程序计数登记可引用证据；与固定业务指标使用不同命名空间。"""
    catalog = {}
    for row in summary:
        prefix = f"S/{row['stratum_id']}/{row['round']}"
        context = {
            k: row[k]
            for k in (
                "stratum_id",
                "name",
                "kind",
                "value",
                "round",
                "dimension_denominator",
                "layer_candidate_calls",
            )
        }

        def add(path, value, name, denominator, definition):
            if value is None:
                return
            ref = prefix + "/" + path
            catalog[ref] = dict(
                ref=ref,
                kind="metric",
                group="data_quality",
                value=value,
                unit="通",
                name=name,
                status="supported",
                scope=row["scope"],
                definition=definition,
                context=dict(context, denominator=denominator),
                limitations=BOUNDARY,
            )

        for field in (
            "candidate_calls",
            "layer_candidate_calls",
            "inspected_calls",
            "eligible_calls",
            "selected_calls",
            "success_calls",
            "failed_calls",
            "pending_calls",
            "dimension_denominator",
            "dimensions_unavailable_calls",
        ):
            add(
                field,
                row[field],
                COUNT_NAMES[field],
                row["selected_calls"]
                if field in ("success_calls", "failed_calls", "pending_calls")
                else row["layer_candidate_calls"],
                "本层本轮流程计数；合格数仅限已检查候选；候选数为本轮开始时剩余候选，不可跨轮相加",
            )
        if row["dimension_status_counts"] is not None:
            for i, dimension in enumerate(DIMENSIONS):
                for j, status in enumerate(DIMENSION_STATUSES):
                    add(
                        f"dimensions/{i}/{j}",
                        row["dimension_status_counts"][dimension][status],
                        dimension + "：" + status,
                        row["dimension_denominator"],
                        row["denominator_definition"],
                    )
    return catalog
