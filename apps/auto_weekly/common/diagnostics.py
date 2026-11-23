"""每次报告独立的实时运行日志与安全诊断。"""

import asyncio
import hashlib
import json
import sys
import time
from collections import Counter
from datetime import datetime


class RunLog:
    """输出阶段、已过滤错误及指定业务变量的限长更新，不读取环境配置。"""

    PREVIEW_LIMIT = 1200

    def __init__(self, directory, result, budget):
        self.result, self.budget = result, budget
        self.started = time.monotonic()
        self.seen = 0
        self.stage = None
        self.stream = None
        self.variable_digests = {}
        self.level = "info"
        self.summary_state = None
        try:
            self.stream = (directory / "run.log").open("a", encoding="utf-8")
        except OSError:
            self.emit("日志文件无法写入，继续向终端输出")
        self.emit("运行目录：" + str(directory))

    def emit(self, message):
        line = datetime.now().astimezone().isoformat(timespec="seconds") + " " + message
        print(line, file=sys.stderr, flush=True)
        if self.stream:
            try:
                self.stream.write(line + "\n")
                self.stream.flush()
            except OSError:
                self.stream.close()
                self.stream = None
                print(
                    "日志文件写入失败；后续日志仅输出到终端",
                    file=sys.stderr,
                    flush=True,
                )

    def watch(self, name, value):
        """打印变量的变化字段；完整值用于判变，日志预览最多 PREVIEW_LIMIT 字符。

        调用：报告主流程、ASR 批次及 update；输入：变量名和值；输出：无。
        保存字段摘要而非对象引用，因此能识别字典、列表内部的原地修改。
        """
        if self.level != "debug":
            if name == "mapping":
                rules = value.get("features", {})
                ready = sum(
                    v.get("status") == "ready"
                    if value.get("version") == 2
                    else v.get("confirmed") is True
                    for v in rules.values()
                )
                self.emit(
                    f"映射：可执行 {ready} 项；待核对 {len(rules) - ready} 项；见 mapping.json"
                )
            elif name == "evidence":
                counts = (
                    sum(
                        e.get("kind") == "metric" and not k.startswith("Q")
                        for k, e in value.items()
                    ),
                    sum(e.get("kind") == "asr" for e in value.values()),
                    sum(k.startswith("Q") for k in value),
                )
                if counts != getattr(self, "evidence_counts", None):
                    previous = getattr(self, "evidence_counts", (0, 0, 0))
                    self.emit(
                        f"证据：指标 {counts[0]}、原话 {counts[1]}、SQL {counts[2]}；新增 {sum(counts) - sum(previous)}；分类 {dict(Counter(e.get('group', 'unknown') for e in value.values()))}；见 evidence.json"
                    )
                    self.evidence_counts = counts
            return
        fields = value if isinstance(value, dict) else {"value": value}
        digests = {}
        changed = {}
        previous = self.variable_digests.get(name, {})
        for key, item in fields.items():
            serialized = json.dumps(
                item, ensure_ascii=False, sort_keys=True, default=str
            )
            digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
            digests[key] = digest
            if previous.get(key) != digest:
                changed[key] = item
        removed = [key for key in previous if key not in digests]
        initial = name not in self.variable_digests
        self.variable_digests[name] = digests
        if not initial and not changed and not removed:
            return
        # 只显示发生变化的字段，避免 result 的静态指标挤掉后续报告或错误。
        preview = json.dumps(
            {"更新": changed, "删除": removed}, ensure_ascii=False, default=str
        )
        if len(preview) > self.PREVIEW_LIMIT:
            omitted = len(preview) - self.PREVIEW_LIMIT
            preview = preview[: self.PREVIEW_LIMIT] + f"…[截断，省略 {omitted} 字符]"
        # 字段名称也限长；完整内容仍按原流程保存到 analysis.json。
        keys = ", ".join(str(key) for key in list(changed) + removed)
        if len(keys) > 160:
            keys = keys[:160] + "…"
        self.emit(f"变量更新：{name}（变化字段：{keys or '空对象'}）= {preview}")

    def update(self, *, variables=True):
        # 进度仍定期打印；变量只有实际变化时才打印，心跳不会重复刷整份结果。
        if variables:
            self.watch("meta", self.result["meta"])
            self.watch("result", {k: v for k, v in self.result.items() if k != "meta"})
        meta = self.result["meta"]
        stage = meta["stage"]
        if stage != self.stage:
            if self.stage:
                self.emit("阶段结束：" + self.stage)
            self.stage = stage
            self.emit("阶段开始：" + stage)
        for error in self.result["errors"][self.seen :]:
            details = error.get("details", {})
            location = (
                (details["group"] + " 第" + str(details["index"] + 1) + "条；")
                if "group" in details
                else ""
            )
            self.emit(
                "错误："
                + error["stage"]
                + "；"
                + location
                + error["code"]
                + "："
                + error["message"]
                + "；"
                + json.dumps(details, ensure_ascii=False)[:400]
            )
        self.seen = len(self.result["errors"])
        coverage = self.result.get("asr", {}).get("coverage", {})
        summary = (
            stage,
            meta["asr_batch_attempts"],
            meta["report_attempts"],
            coverage.get("analyzed_calls"),
            coverage.get("failed_calls"),
        )
        if variables and summary != self.summary_state:
            self.emit(
                f"状态：{stage}；ASR 尝试 {summary[1]}，成功 {summary[3] or 0}，失败 {summary[4] or 0}；报告尝试 {summary[2]}"
            )
            self.summary_state = summary

    def progress(self):
        meta = self.result["meta"]
        stage = meta["stage"]
        self.emit(
            f"进度：{stage}；耗时 {time.monotonic() - self.started:.1f}s；剩余 {max(0, self.budget.deadline - asyncio.get_running_loop().time()):.1f}s；ASR尝试 {meta['asr_batch_attempts']}；报告尝试 {meta['report_attempts']}"
        )

    async def heartbeat(self):
        while True:
            await asyncio.sleep(15)
            self.progress()

    def finish(self):
        self.update()
        result = self.result
        reasons = []
        if result["meta"]["status"] == "failed":
            reasons = [e["code"] + "：" + e["message"] for e in result["errors"]]
        elif result["meta"]["status"] == "partial":
            if result["mapping"] and result["mapping"]["pending_features"]:
                reasons.append("业务映射待确认")
            if result["asr"]["coverage"].get("status") not in (
                "complete",
                "not_applicable",
            ):
                reasons.append("ASR核对未完整覆盖")
            if result.get("failed_sections"):
                reasons.append("部分章节未完成")
            if result.get("corpus", {}).get("text_calls", 0) < result.get(
                "corpus", {}
            ).get("calls", 0):
                reasons.append("部分销售通话无可检索正文")
            if result.get("corpus", {}).get("invalid_segments"):
                reasons.append("部分转写时间位置无效")
            if any("追加查询存在" in x for x in result["limitations"]):
                reasons.append("追加查询不完整")
        result["diagnostics"] = dict(
            reasons=reasons,
            elapsed_seconds=round(time.monotonic() - self.started, 3),
            log_file="run.log",
            recovered_errors=sum(
                e["stage"] == "report_analysis" for e in result["errors"]
            )
            if result.get("report") is not None
            else 0,
        )

        self.watch("result", {k: v for k, v in result.items() if k != "meta"})

    def close(self):
        if self.stream:
            self.stream.close()
