"""逐层逐轮读正文、补选和分析；每一步检查点保留预算中断时的进度。"""

import asyncio
from collections import defaultdict
from functools import partial

from apps.auto_weekly.analysis.stratified import sample_from_rows

from .asr_review import review_batches


async def review_strata(data, manifest, client, run, source=None, worker=None):
    plan = run.result["asr"]["sampling"]
    segments, tasks = defaultdict(list), defaultdict(list)
    for row in data.get("asr_segments", []):
        segments[row["call_id"]].append(row)
    for row in data.get("asr_tasks", []):
        tasks[row["call_id"]].append(row)
    for layer in plan["layers"]:
        offset = 0
        for turn in layer["rounds"]:
            turn.update(
                status="selecting",
                candidate_calls=len(layer["candidate_order"]) - offset,
            )
            run.checkpoint()
            batch = []
            while (
                offset < len(layer["candidate_order"])
                and len(batch) < plan["per_round"]
            ):
                run.log.budget.check()
                await asyncio.sleep(0)
                call_id = layer["candidate_order"][offset]
                directory = tasks[call_id]
                unavailable = source is None and (
                    not manifest.get("asr_collection") or not directory
                )
                rows = segments[call_id]
                task_ids = {r["task_id"] for r in directory if r["task_id"] is not None}
                # 同一通话读取全部任务，合并后只分析一次。
                if (
                    source is not None
                    and task_ids
                    and any(r.get("nonempty_segments") for r in directory)
                ):
                    assert worker is not None
                    rows = []
                    for task_id in sorted(task_ids):
                        rows.extend(
                            await worker.call(
                                partial(source.read_asr, call_id, task_id)
                            )
                        )
                sample, reason = sample_from_rows(
                    data, call_id, rows, unavailable=unavailable
                )
                offset += 1
                layer["inspected"].append(
                    dict(
                        call_id=call_id,
                        round=turn["round"],
                        status="skipped" if reason else "eligible",
                        reason=reason,
                    )
                )
                if sample is not None:
                    sample["sampling"] = dict(
                        stratum_id=layer["stratum_id"],
                        kind=layer["kind"],
                        value=layer["value"],
                        name=layer["name"],
                        round=turn["round"],
                    )
                    turn["selected_call_ids"].append(call_id)
                    batch.append(sample)
                run.checkpoint()
            turn["status"] = "reviewing"
            run.checkpoint()
            await review_batches(batch, client, run)
            turn["status"] = "complete"
            run.checkpoint()
    run.coverage["status"] = (
        "not_executed"
        if not manifest.get("asr_collection")
        else "partial"
        if run.coverage["failed_calls"]
        or any(
            r["status"] == "skipped"
            for layer in plan["layers"]
            for r in layer["inspected"]
        )
        else "complete"
    )
    run.checkpoint()
