"""snapshot 新报告流程。阶段顺序在这里显式呈现，不进行数据库回源。"""

import asyncio
import time
from pathlib import Path
from typing import Any

from apps.auto_weekly.agents.call_retrieval import (
    CallIndex,
    ConversationTools,
    OpenAIEmbedding,
    register_text,
)
from apps.auto_weekly.analysis.call_documents import (
    FILTER_LABELS,
    build_documents,
    chunk_documents,
    sales_data,
)
from apps.auto_weekly.analysis.section_statistics import build_statistics
from apps.auto_weekly.common.budget import TaskBudget
from apps.auto_weekly.reporting.chapter_tasks import generate_chapters
from apps.auto_weekly.reporting.context import ReportRun
from apps.auto_weekly.reporting.results import save_debug
from apps.auto_weekly.reporting.section_context import EvidenceTools
from apps.auto_weekly.reporting.stages import calculate_metrics, load_inputs


async def run_retrieval_report(
    output_dir,
    snapshot_id,
    mapping_file,
    env_file,
    *,
    client_factory,
    embedding_factory=OpenAIEmbedding,
    task_timeout=600,
    report_timeout=600,
    requested_scope=None,
    log_level="info",
    skip_asr=False,
):
    """读取 → 销售统计 → 构建资料 → 索引 → 章节 → 建议 → 总览 → 双格式输出。

    embedding_factory 是离线测试注入点，生产默认使用显式配置的 embedding。
    资料缺失会反映在覆盖与 limitations，不要求全量转写才能完成摘要分析。
    """
    from apps.auto_weekly.reporting.weekly import close_resources, save_results

    budget = TaskBudget(task_timeout)
    run = ReportRun(output_dir, snapshot_id, budget, log_level=log_level)
    run.meta.update(
        workflow="retrieval",
        output_version=3,
        report_validation="disabled",
    )
    run.log.emit("报告写入校验已关闭：模型文字、数字、引用和单位不再阻止展示")
    heartbeat = asyncio.create_task(run.log.heartbeat())
    client, index, embedding = None, None, None
    try:
        async with asyncio.timeout_at(budget.deadline) as timeout:
            # ① 先验证完整快照，然后建立销售子集；原清单和文件完全不变。
            manifest, original, issues = await load_inputs(
                run, output_dir, snapshot_id, requested_scope, None, None
            )
            data = sales_data(original)
            run.meta["source_scope"] = manifest["scope"]
            run.meta["scope"] = dict(manifest["scope"], call_category="car_sales")
            run.meta["source_calls"] = len(original["calls"])
            run.meta["sales_calls"] = len(data["calls"])
            if not data["calls"]:
                raise ValueError("snapshot 中没有 car_sales 通话")
            run.set_stage("calculate_metrics")
            calculate_metrics(run, data, issues, mapping_file)
            run.result["limitations"] = [
                s for s in run.result["limitations"] if not s.startswith("ASR 为有目的")
            ]

            # ② 无前置 ASR Agent；摘要和原文共同构成一通电话的阅读资料。
            run.set_stage("build_call_documents")
            if skip_asr:
                data = dict(data, asr_segments=[])
            documents = build_documents(data)
            run.result["filter_fields"] = sorted(
                {
                    key
                    for doc in documents
                    for key in doc["metadata"]["fields"]
                    if key.split(":")[-1] in FILTER_LABELS
                }
            )
            corpus: dict[str, Any] = dict(
                calls=len(documents),
                text_calls=sum(bool(d["parts"]) for d in documents),
                asr_calls=sum(d["metadata"]["has_asr"] for d in documents),
                invalid_segments=sum(
                    d["metadata"]["invalid_segments"] for d in documents
                ),
            )
            run.result["corpus"] = corpus
            run.result["asr"]["coverage"] = dict(
                status="not_applicable", mode="chapter_retrieval"
            )
            run.result["limitations"].extend(
                [
                    "仅索引 snapshot 中的销售通话，已有分析文本并非客户逐字原话。",
                    "检索用于选取案例，不代表穷尽全部语义事件；未命中不代表未发生。",
                    "保留实际周期；非单周数据不称为单周趋势。",
                ]
            )
            if run.result["corpus"]["asr_calls"] < len(documents):
                run.result["limitations"].append(
                    "部分销售通话没有采集转写；可使用已有摘要，不能补造对话。"
                )
            if run.result["corpus"]["text_calls"] < len(documents):
                run.result["limitations"].append(
                    "部分销售通话无可检索正文，仅参与数据库字段统计。"
                )
            if run.result["corpus"]["invalid_segments"]:
                run.result["limitations"].append(
                    "存在无效时间位置的转写片段，未参与对话合并。"
                )
            save_debug(run.directory, "call_documents.json", documents)
            extra, charts, groups = build_statistics(documents, run.meta["scope"])
            run.evidence.update(extra)

            # ③ 两种模型独立配置；建库阶段也受任务预算及超时约束。
            run.set_stage("model_setup")
            client = client_factory(env_file)
            if hasattr(client, "configure_logging"):
                client.configure_logging(run.log, run.directory)
            chunks = chunk_documents(documents, client.input_budget)
            register_text(chunks, run.evidence, run.meta["scope"])
            run.set_stage("build_vector_index")
            embedding = embedding_factory(env_file)
            identity_scope = dict(
                snapshot_id=snapshot_id,
                scope=run.meta["scope"],
                datasets={k: v.get("sha256") for k, v in manifest["datasets"].items()},
            )
            index = CallIndex(
                Path(output_dir) / "indexes",
                documents,
                chunks,
                embedding,
                budget,
                identity_scope,
            )
            await index.build()
            corpus.update(
                index_fingerprint=index.fingerprint,
                reused=index.reused,
                chunks=len(chunks),
            )
            tools = EvidenceTools(run.evidence, run.meta["scope"], client.input_budget)
            tools.conversations = ConversationTools(index, tools)
            await client.configure_evidence_tools(tools)

            # ④ 报告预算独立于建库预算。章节按职责检索，最后才生成开头。
            budget.deadline = time.monotonic() + report_timeout
            timeout.reschedule(budget.deadline)
            run.log.budget = budget
            await generate_chapters(run, client, index, budget, tools, charts, groups)
            run.meta["status"] = (
                "partial"
                if run.result.get("failed_sections")
                or run.result["mapping"]["pending_features"]
                or run.result["corpus"]["text_calls"] < len(documents)
                or run.result["corpus"]["invalid_segments"]
                else "success"
            )
    except (Exception, asyncio.CancelledError) as exc:
        budget.stopped.set()
        run.fail(exc)
    finally:
        try:
            try:
                if index is not None:
                    await asyncio.wait_for(index.close(), 10)
                elif embedding is not None:
                    await asyncio.wait_for(embedding.close(), 10)
            except Exception as exc:
                run.fail(exc)
            await close_resources(run, client, None, None)
        finally:
            await save_results(run, heartbeat)
    return run.directory, run.meta["status"]
