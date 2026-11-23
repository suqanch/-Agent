"""报告编排与资源生命周期；业务步骤见 stages.py。"""

import asyncio
import time

from apps.auto_weekly.agents.client import AnalysisClient
from apps.auto_weekly.common.budget import DatabaseWorker, TaskBudget
from apps.auto_weekly.common.errors import error_record
from apps.auto_weekly.reporting.results import save_analysis as save_analysis

from .asr_review import batches as batches
from .asr_review import review_batches
from .context import ReportRun
from .html_report import write_html_report
from .rendering import write_report
from .section_context import EvidenceTools
from .sections import generate_sections
from .stages import (
    calculate_metrics,
    determine_status,
    load_inputs,
    prepare_asr,
    prepare_report_evidence,
)
from .stages import compact_coverage as compact_coverage
from .stages import validate_inputs as validate_inputs
from .stratified_review import review_strata


async def close_resources(run, client, source, worker):
    """关闭模型及数据库；调用：主流程 finally；每项清理独立限时。"""
    meta, result, log = run.meta, run.result, run.log
    if client is not None:
        log.emit("清理：关闭模型客户端")
        try:
            await asyncio.wait_for(client.close(), 10)
        except Exception:
            meta["status"] = "failed"
            result["issues"].append("模型客户端关闭失败。")
            result["errors"].append(
                dict(
                    code="MODEL_CLOSE_FAILED",
                    stage="cleanup",
                    message="模型客户端关闭失败",
                    retryable=False,
                )
            )
    if source is not None:
        log.emit("清理：关闭数据库连接")
        meta["database_query_count"] = source.count
        try:
            assert worker is not None
            # 关闭连接也排到同一数据库线程，避免与尚未结束的查询并发操作连接。
            # 等待超时不代表阻塞的底层线程已被强制终止。
            await asyncio.wait_for(worker.close(source), 50)
        except Exception:
            meta["status"] = "failed"
            result["issues"].append("数据库资源关闭失败。")
            result["errors"].append(
                dict(
                    code="DATABASE_CLOSE_FAILED",
                    stage="cleanup",
                    message="数据库清理未确认完成",
                    retryable=False,
                )
            )


async def save_results(run, heartbeat):
    """最终保存并停止心跳；调用：主流程 finally；保存失败仍记录诊断。"""
    directory, result, evidence, log = run.directory, run.result, run.evidence, run.log
    meta = run.meta
    try:
        # finish 生成 diagnostics；JSON 保存结构化结果，Markdown 用同一证据索引渲染。
        log.finish()
        run.checkpoint()
        write_report(directory, result, evidence)
        write_html_report(directory, result, evidence)
        log.emit("HTML 报告：" + str(directory / "report.html"))
    except Exception as exc:
        # 保存/渲染出错也算失败；再次尝试保存 JSON，让该错误尽可能留下记录。
        meta["status"] = "failed"
        result["errors"].append(error_record(exc, "save_results"))
        log.finish()
        try:
            run.checkpoint()
        except Exception:
            log.emit("analysis.json 保存失败；请查看终端或 run.log")
    finally:
        # cancel 只是发出取消请求；gather 等心跳真正退出，再关闭日志文件。
        heartbeat.cancel()
        await asyncio.gather(heartbeat, return_exceptions=True)
        log.emit(
            "最终状态："
            + meta["status"]
            + "；"
            + "；".join(result["diagnostics"]["reasons"])
        )
        log.close()


async def _run_report(
    output_dir,
    snapshot_id,
    mapping_file,
    env_file,
    *,
    asr_limit=None,
    asr_mode=None,
    asr_per_layer=10,
    asr_rounds=1,
    asr_seed=0,
    skip_asr=False,
    requested_scope=None,
    client_factory=AnalysisClient,
    source=None,
    budget=None,
    worker=None,
    log_level="info",
    report_timeout=600,
):
    """读取 → 统计 → ASR → 报告；所有阶段共用预算，失败仍清理并保存。

    调用：run_report。返回：(本次目录, success/partial/failed)。
    source=None 仅使用快照；状态、证据和检查点统一由 ReportRun 管理。
    """
    if asr_mode == "stratified" and asr_limit is not None:
        raise ValueError("分层模式不能同时指定 asr_limit")
    mode = asr_mode or ("legacy" if asr_limit is not None else "stratified")
    if mode not in ("stratified", "legacy"):
        raise ValueError("未知 ASR 抽样模式")
    if not 1 <= asr_per_layer <= 10 or not 1 <= asr_rounds <= 2:
        raise ValueError("每层每轮数量必须为 1..10，轮次必须为 1..2")
    if asr_limit is not None and asr_limit < 0:
        raise ValueError("asr_limit 不能为负数")
    assert budget is not None
    run = ReportRun(output_dir, snapshot_id, budget, source, log_level)
    heartbeat = asyncio.create_task(run.log.heartbeat())
    client = None
    try:
        run.checkpoint()
        async with asyncio.timeout_at(budget.deadline) as phase_timeout:
            manifest, data, issues = await load_inputs(
                run, output_dir, snapshot_id, requested_scope, source, worker
            )
            run.set_stage("calculate_metrics")
            calculate_metrics(run, data, issues, mapping_file)
            samples = prepare_asr(
                run,
                manifest,
                data,
                asr_limit if asr_limit is not None else 20,
                skip_asr,
                source,
                mode=mode,
                per_round=asr_per_layer,
                rounds=asr_rounds,
                seed=asr_seed,
            )

            run.set_stage("model_setup")
            budget.check()
            client = client_factory(env_file)
            configure_logging = getattr(client, "configure_logging", None)
            if configure_logging is not None:
                configure_logging(run.log, run.directory)
            if source is not None:
                source.mapping = run.result["mapping"]
                # 在线模式：仅 report Agent 注册数据库结构与只读查询工具。
                await client.configure_tools(source.tools)
            run.set_stage("asr_reviews")
            if mode == "stratified" and not skip_asr:
                await review_strata(data, manifest, client, run, source, worker)
            else:
                await review_batches(samples, client, run)
            # ASR 完成后证据目录才完整；两种来源模式都注册证据搜索与按 ID 取证。
            prepare_report_evidence(run)
            evidence_tools = EvidenceTools(
                run.evidence, run.meta["scope"], client.input_budget
            )
            await client.configure_evidence_tools(
                evidence_tools
            )  # report + report_repair，一次注册、逐章复用。

            # 前置阶段结束后重新分配报告预算；日志、查询与外层超时使用同一期限。
            budget.deadline = time.monotonic() + report_timeout
            phase_timeout.reschedule(budget.deadline)
            run.log.budget = budget
            run.set_stage("report_analysis")
            await generate_sections(
                run, client, source, budget, evidence_tools=evidence_tools
            )
            determine_status(run, source)
    except (Exception, asyncio.CancelledError) as exc:
        budget.stopped.set()
        run.fail(exc)
    finally:
        try:
            await close_resources(run, client, source, worker)
        finally:
            await save_results(run, heartbeat)
    return run.directory, run.meta["status"]


async def run_report(
    output_dir,
    snapshot_id,
    mapping_file,
    env_file,
    *,
    asr_limit=None,
    asr_mode=None,
    asr_per_layer=10,
    asr_rounds=2,
    asr_seed=0,
    skip_asr=False,
    requested_scope=None,
    client_factory=AnalysisClient,
    source=None,
    task_timeout=600,
    log_level="info",
    report_timeout=600,
    report_mode="retrieval",
    embedding_factory=None,
):
    """执行有预算的报告。调用：CLI；输入：原报告参数和总时限秒数；输出：结果目录与状态。"""
    if report_timeout <= 0:
        raise ValueError("report_timeout 必须为正数")
    if report_mode == "retrieval":
        from .retrieval_report import run_retrieval_report

        if source is not None or not snapshot_id:
            raise ValueError(
                "检索报告只接受 snapshot；数据库旧流程需显式 report_mode=legacy"
            )
        if asr_limit is not None or asr_mode is not None:
            raise ValueError("ASR 抽样参数仅支持 report_mode=legacy")
        options = (
            {}
            if embedding_factory is None
            else {"embedding_factory": embedding_factory}
        )
        return await run_retrieval_report(
            output_dir,
            snapshot_id,
            mapping_file,
            env_file,
            client_factory=client_factory,
            task_timeout=task_timeout,
            report_timeout=report_timeout,
            requested_scope=requested_scope,
            log_level=log_level,
            skip_asr=skip_asr,
            **options,
        )
    if report_mode != "legacy":
        raise ValueError("未知报告流程")
    budget = TaskBudget(task_timeout)
    worker = DatabaseWorker() if source is not None else None
    if source is not None:
        source.asr_mode = asr_mode or (
            "legacy" if asr_limit is not None else "stratified"
        )
        source.limit = asr_limit if asr_limit is not None else 10
        source.skip_asr = skip_asr
        source.budget = budget
        source.worker = worker
    try:
        return await _run_report(
            output_dir,
            snapshot_id,
            mapping_file,
            env_file,
            asr_limit=asr_limit,
            asr_mode=asr_mode,
            asr_per_layer=asr_per_layer,
            asr_rounds=asr_rounds,
            asr_seed=asr_seed,
            skip_asr=skip_asr,
            requested_scope=requested_scope,
            client_factory=client_factory,
            source=source,
            budget=budget,
            worker=worker,
            log_level=log_level,
            report_timeout=report_timeout,
        )
    finally:
        budget.stopped.set()
        if worker is not None:
            worker.executor.shutdown(wait=False, cancel_futures=False)


async def run_legacy_report(*args, **kwargs):
    """旧 ASR 工作流的显式兼容入口；历史验证不依赖新索引或 embedding。"""
    return await run_report(*args, **dict(kwargs, report_mode="legacy"))
