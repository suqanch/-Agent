"""ASR 核对：分批 → 请求模型 → 逐通校验 → 重试失败子集 → 提交结果。"""

import json
from typing import Any

from apps.auto_weekly.agents.models import AsrBatch, AsrReview
from apps.auto_weekly.analysis.asr import validate_review
from apps.auto_weekly.common.errors import error_record
from apps.auto_weekly.common.types import ModelClient

from .asr_input import compact_call
from .context import ReportRun
from .results import save_debug

MAX_BATCH_CALLS = 10
MAX_BATCH_CHARS = 24000
MAX_REVIEW_ATTEMPTS = 2


def batches(samples):
    """按通话数及正文字符数分批；调用：review_batches；产出完整通话样本批次。"""
    batch, chars = [], 0
    for sample in samples:
        length = sum(len(s["text"] or "") for s in sample["segments"])
        if batch and (
            len(batch) >= MAX_BATCH_CALLS
            or chars + length > MAX_BATCH_CHARS
            or batch[0].get("sampling") != sample.get("sampling")
        ):
            yield batch
            batch, chars = [], 0
        batch.append(sample)
        chars += length
    if batch:
        yield batch


def build_payload(pending, errors, *, retry):
    """构造本轮输入；调用：request_reviews；重试只附本轮待处理通话的错误。"""
    call_ids = {sample["call_id"] for sample in pending}
    return {
        "payload_version": 2,
        "calls": [compact_call(sample) for sample in pending],
        "review_schema": AsrReview.model_json_schema(),
        "validation_feedback": [
            error for error in errors if error.get("call_id") in call_ids
        ][-len(pending) :]
        if retry
        else [],
    }


async def request_reviews(pending, client: ModelClient, run: ReportRun, *, retry):
    """调用模型并按通话分组；调用：review_batch；模型/整体结构失败返回空分组。"""
    run.meta["asr_batch_attempts"] += 1
    run.log.update()
    grouped: dict[str, list[dict[str, Any]]] = {}
    payload = build_payload(pending, run.result["errors"], retry=retry)
    number = run.meta["asr_batch_attempts"]
    context = pending[0].get("sampling", {})
    payload["request_context"] = dict(
        request_batch=number, retry=retry, sampling=context
    )
    run.log.emit(
        f"ReAct [asr 实际请求批次 {number}] 分层={context.get('name', '旧顺序样本')} 抽样轮次={context.get('round', '无')} 重试={retry}"
    )
    audit = dict(
        input_payload=payload,
        source_calls=pending,
        output=None,
        status="running",
        validation=None,
        request_batch=number,
    )
    filename = f"asr_attempts/attempt-{number:04}.json"
    save_debug(run.directory, filename, audit)
    try:
        raw = await client.analyze("asr", payload, AsrBatch)
        audit["output"] = raw
        envelope = AsrBatch.model_validate(raw)
        for item in envelope.reviews:
            call_id = item.get("call_id")
            if isinstance(call_id, str):
                grouped.setdefault(call_id, []).append(item)
    except Exception as exc:
        audit["output"] = (
            audit["output"]
            if audit["output"] is not None
            else getattr(client, "last_asr_output", None)
        )
        audit["error"] = error_record(exc, "asr_reviews")
        # 取消不属于 Exception，仍向上传播，由报告主流程负责超时/取消收尾。
        run.result["errors"].append(error_record(exc, "asr_reviews"))
    finally:
        audit["status"] = "response_received" if grouped else "failed_or_interrupted"
        save_debug(run.directory, filename, audit)
    return grouped


def validate_call(sample, items):
    """校验唯一结果、任务及原话；调用：accept_reviews；返回成功通话记录。"""
    if len(items) != 1 or items[0].get("task_id") != sample["task_id"]:
        raise ValueError("遗漏、重复或任务错误")
    review = validate_review(
        {k: v for k, v in items[0].items() if k not in ("call_id", "task_id")},
        sample,
    )
    return dict(
        call_id=sample["call_id"],
        task_id=sample["task_id"],
        task_ids=sample.get("task_ids", [sample["task_id"]]),
        status="success",
        **({"sampling": sample["sampling"]} if "sampling" in sample else {}),
        review=review,
    )


def accept_reviews(pending, grouped, accepted, run: ReportRun):
    """逐通接收成功结果；调用：review_batch；返回失败子集供下一轮重试。"""
    failed = []
    for sample in pending:
        call_id = sample["call_id"]
        try:
            accepted[call_id] = validate_call(sample, grouped.get(call_id, []))
        except Exception as exc:
            run.result["errors"].append(
                error_record(exc, "asr_reviews", call_id=call_id)
            )
            failed.append(sample)
    return failed


def update_coverage(run: ReportRun, *, final):
    """从已提交记录更新覆盖数；调用：批次核对；最终提交时计入失败及覆盖状态。"""
    reviews, coverage = run.result["asr"]["reviews"], run.coverage
    coverage["analyzed_calls"] = sum(r["status"] == "success" for r in reviews)
    coverage["unanalyzed_calls"] = (
        coverage.get("candidate_calls", coverage["tagged_calls"])
        - coverage["analyzed_calls"]
        if "sampling" in run.result["asr"]
        else coverage["tagged_calls"] - coverage["analyzed_calls"]
    )
    if final:
        coverage["failed_calls"] = sum(r["status"] == "failed" for r in reviews)
        coverage["status"] = (
            "complete" if not coverage["unanalyzed_calls"] else "partial"
        )


def register_quotes(records, run: ReportRun):
    """将已通过验证的原话与成功结果一起落盘，包含重试前的成功子集。"""
    for record in records:
        if record["status"] != "success":
            continue
        for item in (
            record["review"]["labels"]
            + record["review"]["discoveries"]
            + record["review"].get("dimension_reviews", [])
        ):
            for quote in item["evidence"]:
                run.evidence[quote["evidence_id"]] = dict(
                    quote,
                    ref=quote["evidence_id"],
                    kind="asr",
                    sampling=record.get("sampling"),
                    group="asr_quotes",
                    name="已核对 ASR 原话",
                    status="supported",
                    scope=run.meta["scope"],
                    definition="原文连续子串，归属已校验通话、任务和片段",
                    limitations="仅限该样本；说话人编号不代表身份；不能外推总体。",
                )


def commit_batch(batch, previous, accepted, run: ReportRun):
    """按样本原顺序提交成功/失败记录及已校验原话；调用：review_batch。"""
    records = [
        accepted.get(
            sample["call_id"],
            dict(
                call_id=sample["call_id"],
                task_id=sample["task_id"],
                status="failed",
                **({"sampling": sample["sampling"]} if "sampling" in sample else {}),
                issue="模型调用、结构或原话校验失败",
            ),
        )
        for sample in batch
    ]
    run.result["asr"]["reviews"] = previous + records
    register_quotes(records, run)
    update_coverage(run, final=True)
    run.log.watch("evidence", run.evidence)
    run.checkpoint()


async def review_batch(batch, client: ModelClient, run: ReportRun):
    """核对单批：最多两轮，仅失败子集重试；保留已完成批次和每轮成功结果。"""
    previous = list(run.result["asr"]["reviews"])
    accepted: dict[str, dict[str, Any]] = {}
    pending = batch
    for attempt in range(MAX_REVIEW_ATTEMPTS):
        if not pending:
            break
        grouped = await request_reviews(pending, client, run, retry=attempt > 0)
        requested = pending
        pending = accept_reviews(pending, grouped, accepted, run)
        filename = f"asr_attempts/attempt-{run.meta['asr_batch_attempts']:04}.json"
        audit = json.loads((run.directory / filename).read_text())
        failed_ids = {s["call_id"] for s in pending}
        audit.update(
            status="validated",
            validation_errors=[
                e for e in run.result["errors"] if e.get("call_id") in failed_ids
            ][-len(pending) :]
            if pending
            else [],
            validation=[
                dict(
                    call_id=s["call_id"],
                    status="failed" if s["call_id"] in failed_ids else "success",
                )
                for s in requested
            ],
        )
        save_debug(run.directory, filename, audit)
        # 重试前先落盘成功子集；此时不将尚可重试的通话标为最终失败。
        run.result["asr"]["reviews"] = previous + list(accepted.values())
        register_quotes(list(accepted.values()), run)
        update_coverage(run, final=False)
        run.checkpoint()
    commit_batch(batch, previous, accepted, run)


async def review_batches(samples, client: ModelClient, run: ReportRun):
    """ASR 主入口：分批并顺序核对；调用：weekly；通过 run 更新结果与检查点。

    空样本不调用模型；每批保留检查点，只有最终校验通过的原话进入 evidence。
    """
    for batch in batches(samples):
        await review_batch(batch, client, run)
