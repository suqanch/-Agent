"""报告主流程：固定统计、批量 ASR 核对与有引用依据的报告生成。"""

from datetime import date
from pathlib import Path

from apps.auto_weekly.analysis.asr import select_samples
from apps.auto_weekly.analysis.metrics import calculate, load_mapping
from apps.auto_weekly.analysis.model_input import build_metric_catalog
from apps.auto_weekly.common.definitions import TAGS
from apps.auto_weekly.data import snapshot
from apps.auto_weekly.reporting.results import mapping_summary, save_debug

from .context import ReportRun


def validate_inputs(manifest, data):
    """检查输入版本、业务范围及记录关联完整性。

    调用：reporting.weekly。
    输入：manifest 为快照或数据源清单；data 为按数据集组织的记录字典。
    输出：范围起止日期元组；不合法时抛出 ValueError。
    """
    required: set[str] = set(snapshot.REQUIRED)
    if manifest.get("asr_collection"):
        required.update(snapshot.ASR_DATASETS)
    if (
        manifest.get("status") != "complete"
        or manifest.get("snapshot_version") != snapshot.SNAPSHOT_VERSION
        or manifest.get("input_version") != snapshot.INPUT_VERSION
        or not required.issubset(data)
    ):
        raise ValueError("快照版本、采集状态或必需数据集无效")
    scope = manifest["scope"]
    start, end = (
        date.fromisoformat(scope["start_inclusive"]),
        date.fromisoformat(scope["end_exclusive"]),
    )
    if start >= end or not scope.get("tenant_id") or not scope.get("timezone"):
        raise ValueError("快照范围无效")
    for name in ("calls", "tags", "details", "asr_segments"):
        rows = data.get(name, [])
        ids = [r["id"] for r in rows]
        if len(set(ids)) != len(ids):
            raise ValueError("记录标识重复")
        if any(not isinstance(r["call_id"], str) or not r["call_id"] for r in rows):
            raise ValueError("通话标识无效")
    calls = {r["call_id"] for r in data["calls"]}
    for name in ("tags", "details", "asr_tasks", "asr_segments"):
        if any(r["call_id"] not in calls for r in data.get(name, [])):
            raise ValueError("记录超出快照通话范围")
    for row in data.get("asr_segments", []):
        if row["text"] is not None and not isinstance(row["text"], str):
            raise ValueError("ASR 正文类型错误")
    return start, end


def compact_coverage(coverage):
    """汇总跳过原因并保留需要定位的异常。

    调用：reporting.weekly。
    输入：coverage 为样本覆盖与跳过记录。
    输出：紧凑覆盖字典；移除输入 coverage 的 skipped 字段。
    """
    skipped = coverage.pop("skipped")
    reasons = {}
    exceptions = []
    for row in skipped:
        reason = row["reason"]
        reasons[reason] = reasons.get(reason, 0) + 1
        if reason not in ("无非空 ASR 正文", "超过样本数量上限"):
            exceptions.append(row)
    return dict(coverage, skip_reason_counts=reasons, exceptions=exceptions)


async def load_inputs(
    run: ReportRun, output_dir, snapshot_id, requested_scope, source, worker
):
    """读取并验证唯一数据源；调用：主流程；返回清单、记录及限制。"""
    meta = run.meta
    if source is None:
        manifest, data, issues = snapshot.read_snapshot(
            Path(output_dir) / "snapshots", snapshot_id, requested_scope
        )
    else:
        assert worker is not None
        # 同步数据库操作放在独占线程中；await 等它完成，让出事件循环。
        manifest, data, issues = await worker.call(source.load)
    # manifest 是范围/版本/采集信息，data 是 calls、tags、details 等记录。
    start, end = validate_inputs(manifest, data)
    # 仅容许“代码或查询定义变化”的提示，其余完整性问题阻止后续分析。
    if any(not i.startswith("查询或代码定义已变化") for i in issues):
        raise ValueError("快照完整性检查失败")
    meta.update(
        scope=manifest["scope"],
        collected_at=manifest["collected_at"],
        input_version=manifest["input_version"],
        title="汽车周报"
        if (end - start).days == 7 and manifest["scope"].get("industry") == "汽车"
        else "周期分析报告",
    )

    return manifest, data, issues


def calculate_metrics(run: ReportRun, data, issues, mapping_file):
    """计算固定统计和初始证据；调用：主流程；原地更新运行结果。"""
    result, log = run.result, run.log
    mapping, digest = load_mapping(Path(mapping_file))
    save_debug(
        run.directory,
        "mapping.json",
        {"config": mapping, "digest": digest, "version": mapping["version"]},
    )
    log.watch("mapping", mapping)
    result["mapping"] = mapping_summary(mapping, digest)
    result["metrics"] = calculate(data, mapping)
    # limits 与 result["limitations"] 共用列表；pop 将指标里的限制移到统一位置。
    limits = result["limitations"]
    limits.extend(issues + result["metrics"].pop("issues", []))
    limits.extend(
        [
            "缺少上期数据；不生成跨期变化指标。",
            "ASR 为有目的的样本观察，不能外推总体标签准确率。",
            "说话人编号不代表身份；意愿不代表实际到店或成交。",
            "未读取 QA 和知识正文。",
        ]
    )
    if result["mapping"]["pending_features"]:
        limits.append("业务映射待确认，不补全业务率。")
    # 先登记可用数字；后续 ASR 核对和成功 SQL 查询会继续扩充 evidence。
    evidence, run.unavailable, run.evidence_diagnostics = build_metric_catalog(
        result["metrics"], result["mapping"], run.meta["scope"]
    )
    log.watch("evidence", evidence)

    run.evidence.update(evidence)
    run.checkpoint()


def prepare_asr(
    run: ReportRun,
    manifest,
    data,
    asr_limit,
    skip_asr,
    source,
    *,
    mode="legacy",
    per_round=10,
    rounds=2,
    seed=0,
):
    """整理样本及覆盖；调用：主流程；返回待核对通话。"""
    result = run.result
    limits = result["limitations"]
    if mode == "stratified":
        from apps.auto_weekly.analysis.stratified import BOUNDARY, sampling_plan

        result["asr"]["sampling"] = sampling_plan(
            data, run.meta["scope"], per_round, rounds, seed
        )
        result["asr"]["coverage"] = dict(
            candidate_calls=len({r["call_id"] for r in data["calls"]}),
            tagged_calls=len(
                {
                    r["call_id"]
                    for r in data["tags"]
                    if r["tag_name"] in TAGS and str(r["tag_value"] or "").strip()
                }
            ),
            sampling_mode="stratified",
            analyzed_calls=0,
            failed_calls=0,
            selected_calls=0,
            unanalyzed_calls=len({r["call_id"] for r in data["calls"]}),
            status="pending",
        )
        limits.append(BOUNDARY)
        if skip_asr or not manifest.get("asr_collection"):
            result["asr"]["coverage"].update(
                status="not_executed",
                reason="用户跳过 ASR" if skip_asr else "快照未采集 ASR",
            )
            if skip_asr:
                for layer in result["asr"]["sampling"]["layers"]:
                    for turn in layer["rounds"]:
                        turn["status"] = "not_executed"
            limits.append("ASR 未执行：" + result["asr"]["coverage"]["reason"])
        run.checkpoint()
        return []
    samples, coverage = select_samples(data, asr_limit)
    if source is None:
        collected = {r["call_id"] for r in data.get("asr_tasks", [])}
        for row in coverage["skipped"]:
            if row["reason"] == "无非空 ASR 正文" and (
                not manifest.get("asr_collection") or row["call_id"] not in collected
            ):
                row["reason"] = "未采集、无法判断"
    if source is not None:
        # 公司模式可能只加载限额内正文：目录显示有正文但未加载，
        # 应记为超过样本上限，不能误记为数据库没有 ASR。
        available = {
            r["call_id"] for r in data.get("asr_tasks", []) if r["nonempty_segments"]
        }
        loaded = {r["call_id"] for r in data.get("asr_segments", [])}
        for row in coverage["skipped"]:
            if (
                row["reason"] == "无非空 ASR 正文"
                and row["call_id"] in available - loaded
            ):
                row["reason"] = "超过样本数量上限"
    # 汇总跳过原因，保留需定位的异常，不把所有跳过通话逐条写出。
    coverage = compact_coverage(coverage)
    if source is not None and not skip_asr:
        # 公司模式按 ASR 目录计候选数，可能大于已加载正文的通话数。
        coverage["candidate_calls"] = len(
            {r["call_id"] for r in data.get("asr_tasks", []) if r["nonempty_segments"]}
        )
    # coverage 随后由 review_batches 原地更新；它不是调用模型后的副本。
    coverage.update(
        analyzed_calls=0,
        failed_calls=0,
        unanalyzed_calls=coverage["tagged_calls"],
        status="pending",
    )
    result["asr"]["coverage"] = coverage
    # 跳过 ASR 仍可生成基于固定统计的报告，但会明确记录未核对的限制。
    if skip_asr or not manifest.get("asr_collection") or not samples:
        coverage.update(
            status="not_executed",
            reason="用户跳过 ASR"
            if skip_asr
            else "快照未采集 ASR"
            if not manifest.get("asr_collection")
            else "无可分析样本或上限为零",
        )
        limits.append("ASR 未执行：" + coverage["reason"])
        samples = []

    run.checkpoint()
    return samples


def prepare_report_evidence(run: ReportRun):
    """ASR 结束后补齐分层与覆盖证据；不注册工具、不调用模型。"""
    result, meta, log, evidence = run.result, run.meta, run.log, run.evidence
    from apps.auto_weekly.analysis.stratified import summary_catalog

    evidence.update(summary_catalog(result["asr"].get("stratified_summary", [])))
    coverage_metrics, unavailable, diagnostics = build_metric_catalog(
        {"asr_coverage": {k: v for k, v in run.coverage.items() if k != "exceptions"}},
        scope=meta["scope"],
    )
    evidence.update(coverage_metrics)
    run.unavailable.extend(unavailable)
    run.evidence_diagnostics["missing_definitions"].extend(
        diagnostics["missing_definitions"]
    )
    log.watch("evidence", evidence)
    run.checkpoint()


async def generate_report(run: ReportRun, client, source, budget):
    """兼容旧入口；正式主流程在 weekly.py 显式准备证据并注册工具。"""
    from .section_context import EvidenceTools
    from .sections import generate_sections

    prepare_report_evidence(run)
    tools = EvidenceTools(run.evidence, run.meta["scope"], client.input_budget)
    await client.configure_evidence_tools(tools)
    await generate_sections(run, client, source, budget, evidence_tools=tools)


def determine_status(run: ReportRun, source):
    """判断完整性；调用：主流程；不把报告生成等同于覆盖完整。"""
    result, meta, coverage = run.result, run.meta, run.coverage
    if source is not None and source.incomplete:
        result["limitations"].append(
            "追加查询存在拒绝、失败、截断或预算不足；详见 queries，不将缺口解释为零。"
        )
    # ⑦ 有报告不等于完整成功：查询不完整、ASR 未完整覆盖或映射待确认都为 partial。
    # 已记录但修复成功的错误保留用于追踪，本身不强制将最终状态设为 failed。
    meta["status"] = (
        "partial"
        if (source is not None and source.incomplete)
        or coverage["status"] != "complete"
        or result["metrics"]["metric_status"] == "pending_mapping"
        else "success"
    )
