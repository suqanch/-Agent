"""ASR 样本选择及原话、标签、片段归属校验。"""

import hashlib
import json
import math
from collections import defaultdict
from typing import Any

from apps.auto_weekly.agents.models import DIMENSIONS, AsrReview
from apps.auto_weekly.common.definitions import TAGS


def select_samples(data, limit) -> tuple[list[dict], dict[str, Any]]:
    """选择有允许标签且正文有效的 ASR 样本。

    调用：reporting.weekly。
    输入：data 为按数据集组织的记录字典；limit 为样本数量上限。
    输出：样本列表及覆盖、跳过情况字典。
    """
    calls = {r["call_id"] for r in data["calls"]}
    tags, segments, tasks = defaultdict(list), defaultdict(list), defaultdict(set)
    for row in data["tags"]:
        if (
            row["call_id"] in calls
            and row["tag_name"] in TAGS
            and str(row["tag_value"] or "").strip()
        ):
            tags[row["call_id"]].append(
                dict(
                    tag_id=str(row["id"]),
                    tag_name=row["tag_name"],
                    tag_value=row["tag_value"],
                )
            )
    for row in data.get("asr_tasks", []):
        if row["task_id"] is not None:
            tasks[row["call_id"]].add(row["task_id"])
    for row in data.get("asr_segments", []):
        tasks[row["call_id"]].add(row["task_id"])
        segments[row["call_id"]].append(row)
    skipped, eligible = [], []
    candidates = 0
    for call_id in sorted(tags):
        rows = segments[call_id]
        nonempty = [r for r in rows if isinstance(r["text"], str) and r["text"].strip()]
        if nonempty:
            candidates += 1
        reason = None
        if not nonempty:
            reason = "无非空 ASR 正文"
        elif not tasks[call_id] or None in tasks[call_id]:
            reason = "任务标识缺失"
        elif any(
            type(r["begin"]) not in (int, float) or not math.isfinite(r["begin"])
            for r in rows
        ):
            reason = "片段时间无效"
        elif sum(len(r["text"] or "") for r in rows) > 12000:
            reason = "正文超过 12000 字符，未截断"
        if reason:
            skipped.append({"call_id": call_id, "reason": reason})
            continue
        ordered = sorted(rows, key=lambda r: (r["begin"], r["id"]))
        eligible.append(
            {
                "call_id": call_id,
                "task_id": ordered[0]["task_id"]
                if len(tasks[call_id]) == 1
                else call_id,
                "task_ids": sorted(tasks[call_id]),
                "tags": sorted(tags[call_id], key=lambda r: r["tag_id"]),
                "segments": [dict(r, segment_id=str(r["id"])) for r in ordered],
            }
        )
    selected = eligible[:limit]
    skipped.extend(
        {"call_id": r["call_id"], "reason": "超过样本数量上限"}
        for r in eligible[limit:]
    )
    return selected, {
        "tagged_calls": len(tags),
        "candidate_calls": candidates,
        "eligible_calls": len(eligible),
        "selected_calls": len(selected),
        "skipped": skipped,
    }


def validate_review(raw, sample):
    """校验标签核对结果与逐字原话的归属。

    调用：reporting.weekly。
    输入：raw 为模型返回的待校验结果；sample 为当前通话样本及原始标签、片段。
    输出：经校验并补齐证据编号、片段定位的核对字典。
    """
    review = AsrReview.model_validate(raw).model_dump()
    expected = {t["tag_id"] for t in sample["tags"]}
    received = [t["tag_id"] for t in review["labels"]]
    if len(received) != len(expected) or set(received) != expected:
        raise ValueError("原标签核对不完整或重复")
    dimensions = review["dimension_reviews"]
    names = [item["dimension"] for item in dimensions]
    if len(names) != len(DIMENSIONS) or set(names) != set(DIMENSIONS):
        raise ValueError("七个分析维度不完整或重复")
    for item in dimensions:
        if item["status"] == "有观察" and not item["evidence"]:
            raise ValueError("有观察必须提供原话；分层或标签不能充当证据")
    segments = {s["segment_id"]: s for s in sample["segments"]}
    for item in review["labels"] + review["discoveries"] + dimensions:
        if item.get("verdict") in ("支持", "冲突") and not item["evidence"]:
            raise ValueError("支持或冲突缺少原话")
        for quote in item["evidence"]:
            segment = segments.get(quote["segment_id"])
            if (
                not segment
                or segment["call_id"] != sample["call_id"]
                or segment["task_id"] not in sample.get("task_ids", [sample["task_id"]])
                or not quote["quote"].strip()
                or quote["quote"] not in (segment["text"] or "")
            ):
                raise ValueError("原话或片段引用无效")
            identity = json.dumps(
                [sample["call_id"], segment["task_id"], segment["id"], quote["quote"]],
                ensure_ascii=False,
            )
            quote.update(
                evidence_id="A/" + hashlib.sha256(identity.encode()).hexdigest()[:24],
                call_id=sample["call_id"],
                task_id=segment["task_id"],
                begin=segment["begin"],
                end=segment["end"],
                spk=segment["spk"],
            )
    # Preserve the original label next to each verdict; never overwrite snapshot tags.
    originals = {t["tag_id"]: t for t in sample["tags"]}
    for item in review["labels"]:
        item["original_tag"] = originals[item["tag_id"]]
    return review
