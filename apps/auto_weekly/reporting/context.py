"""单次报告状态与主协程检查点，不改变落盘结果结构。"""

from collections import Counter
from copy import deepcopy
from pathlib import Path
from typing import Any

from apps.auto_weekly.common.diagnostics import RunLog
from apps.auto_weekly.common.errors import error_record
from apps.auto_weekly.data import snapshot
from apps.auto_weekly.reporting.results import save_analysis, save_debug


class ReportLog(RunLog):
    """变量预览和日志输出属于辅助功能，失败不能中断资源清理。"""

    def emit(self, message):
        try:
            super().emit(message)
        except Exception:
            pass

    def update(self, *, variables=True):
        try:
            super().update(variables=variables)
        except Exception:
            self.emit("日志进度更新失败，业务流程继续")

    def close(self):
        try:
            super().close()
        except Exception:
            pass

    def watch(self, name, value):
        try:
            super().watch(name, value)
        except Exception:
            self.emit("变量预览失败：" + name)


class ReportRun:
    """管理共享结果、证据与检查点；仅由报告主协程及其工具协程更新。"""

    def __init__(self, output_dir, snapshot_id, budget, source=None, log_level="info"):
        self.directory = Path(output_dir) / "runs" / snapshot.new_id()
        self.directory.mkdir(parents=True, mode=0o700, exist_ok=False)
        self.result: dict[str, Any] = dict(
            meta=dict(
                output_version=2,
                snapshot_id=snapshot_id,
                scope=None,
                status="failed",
                stage="validate_snapshot",
                database_query_count=0,
                asr_batch_attempts=0,
                report_attempts=0,
            ),
            mapping=None,
            metrics=None,
            asr={"coverage": {}, "reviews": []},
            report=None,
            limitations=[],
            issues=[],
            errors=[],
        )
        self.evidence: dict[str, Any] = {}
        self.unavailable = []
        self.evidence_diagnostics = {}
        self.diagnostic_summary = None
        self.log = ReportLog(self.directory, self.result, budget)
        self.log.level = log_level
        if source is not None:
            self.meta["source"] = "company_database"
            self.result["queries"] = []

            def publish_queries():
                # 回调在 query_analysis 的 await 之后执行，工作线程不再写 result。
                self.meta["database_query_count"] = source.count
                self.result["queries"] = deepcopy(source.tools.records)
                self.evidence.update(source.tools.evidence())
                self.unavailable = [
                    e for e in self.unavailable if not e.get("ref", "").startswith("Q")
                ]
                self.unavailable.extend(
                    e
                    for record in source.tools.records
                    for e in record.get("unavailable_metrics", [])
                )
                self.checkpoint()

            source.checkpoint = publish_queries

    @property
    def meta(self):
        return self.result["meta"]

    @property
    def coverage(self):
        return self.result["asr"]["coverage"]

    def set_stage(self, stage):
        """切换阶段并打印进度；调用：主流程。"""
        self.meta["stage"] = stage
        self.log.update()

    def checkpoint(self):
        """提交变量日志并原子保存；调用：阶段、ASR 批次及查询完成。"""
        self.log.update()
        self.log.watch("evidence", self.evidence)
        if self.evidence_diagnostics:
            self.evidence_diagnostics["category_counts"] = dict(
                Counter(e["group"] for e in self.evidence.values())
            )
            summary = str(
                dict(
                    filtered=self.evidence_diagnostics["filtered"],
                    missing_definitions=self.evidence_diagnostics[
                        "missing_definitions"
                    ],
                    unavailable=dict(Counter(e["status"] for e in self.unavailable)),
                )
            )
            if summary != self.diagnostic_summary:
                self.log.emit(
                    "证据筛选摘要（过滤、缺少定义字段、不可用指标）：" + summary[:1200]
                )
                self.diagnostic_summary = summary
            self.log.watch("evidence_diagnostics", self.evidence_diagnostics)
        if "sampling" in self.result["asr"]:
            from apps.auto_weekly.analysis.stratified import summarize

            plan = self.result["asr"]["sampling"]
            summary = summarize(plan, self.result["asr"]["reviews"])
            self.result["asr"]["stratified_summary"] = summary
            coverage = self.coverage
            coverage.update(
                selected_calls=sum(r["selected_calls"] for r in summary),
                analyzed_calls=sum(r["success_calls"] for r in summary),
                failed_calls=sum(r["failed_calls"] for r in summary),
                eligible_calls=sum(r["eligible_calls"] for r in summary),
                pending_calls=sum(r["pending_calls"] for r in summary),
            )
            coverage["unanalyzed_calls"] = (
                coverage["candidate_calls"] - coverage["analyzed_calls"]
            )
            save_debug(self.directory, "asr_sampling.json", plan)
        save_debug(self.directory, "evidence.json", self.evidence)
        save_debug(
            self.directory,
            "evidence_diagnostics.json",
            dict(self.evidence_diagnostics, unavailable_metrics=self.unavailable),
        )
        save_analysis(self.directory, self.result)

    def fail(self, exc):
        """记录阶段失败；调用：主流程异常分支。"""
        self.meta["status"] = "failed"
        self.result["errors"].append(error_record(exc, self.meta["stage"]))
        self.result["issues"].append("阶段 " + self.meta["stage"] + " 失败；未回源。")
