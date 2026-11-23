"""限定取数与工作流工具。工具由 Agent 选择，SQL 与统计口径来自 Skill。"""

import asyncio
import hashlib
import json
import os
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

from agentscope.message import UserMsg
from agentscope.permission import PermissionBehavior, PermissionDecision
from agentscope.tool import FunctionTool

from .database import connection
from .statistics import collect_statistics


def json_value(value):
    """保留 ID 原值、十进制精度和 SQL NULL；不把缺失值补成零。"""
    if isinstance(value, (Decimal, date, datetime)):
        return str(value)
    raise TypeError(f"无法导出数据库类型 {type(value).__name__}")


class ReportTools:
    """一次启动对应一个固定报告目录，防止不同任务范围混用。"""

    def __init__(self, settings, records, skill_dir, model):
        self.settings, self.records, self.model = settings, records, model
        self.skill_dir = Path(skill_dir).resolve()
        self.root = records.directory.resolve()
        self.run = self.root / "report"
        self.query_hashes = {}
        self.request_text = None

    def path(self, path):
        target = Path(path)
        target = (
            (self.root / target).resolve()
            if not target.is_absolute()
            else target.resolve()
        )
        if not target.is_relative_to(self.root):
            raise ValueError("路径必须位于本次工作区")
        return target

    async def read_file(self, file_path: str) -> str:
        """完整读取本次工作区的文本文件。不分页、不截断；过大时返回明确错误。

        Args:
            file_path: 文件绝对路径或相对工作区的路径。
        """
        text = self.path(file_path).read_text(encoding="utf-8")
        tokens = await self.model.count_tokens(
            [UserMsg(name="user", content=text)], tools=None
        )
        # 为系统提示、工具定义、历史和输出预留空间，不将超限预览当成完整材料。
        if tokens > int(self.settings.context_size * 0.4):
            raise ValueError(
                f"完整文件估算 {tokens} token，超过单文件预算；请提高真实上下文配置，"
                "或在 Skill 取数前减少抽样并新建任务。不得截断专题冒充完成。"
            )
        return text

    async def run_workflow(self, action: Literal["init", "prepare", "render"]) -> dict:
        """执行 Skill 的固定 Python 工作流，替代手工运行 workflow.py。

        Args:
            action: init 初始化；prepare 整理完整原始材料；render 渲染已有章节。
        """
        # 不让文件编辑工具修改的脚本变成任意宿主执行代码。
        actual = self.skill_dir / "scripts" / "workflow.py"
        from .config import ROOT

        original = ROOT / "skills" / "auto-weekly-report-v2"
        for folder in ("scripts", "runtime"):
            for source in (original / folder).rglob("*.py"):
                copied = self.skill_dir / source.relative_to(original)
                if copied.read_bytes() != source.read_bytes():
                    raise ValueError("Skill 执行代码已修改，请新建工作区")
        expected_config = "".join(
            f"{key} = {value!r}\n" for key, value in self.settings.scope.items()
        )
        if (self.skill_dir / "config.py").read_text(
            encoding="utf-8"
        ) != expected_config:
            raise ValueError("Skill 配置与本次 .env 范围不一致；修改 .env 后重新启动")
        if action == "init" and self.run.exists():
            raise ValueError("本次目录已初始化；继续已有步骤或重启新任务，不能覆盖")
        # 子进程只运行包内确定的命令，不经 shell，不继承模型和数据库凭据。
        env = {
            k: v
            for k, v in os.environ.items()
            if not any(
                marker in k.upper()
                for marker in (
                    "KEY",
                    "TOKEN",
                    "PASSWORD",
                    "SECRET",
                    "MYSQL",
                    "SSH",
                    "OPENAI",
                )
            )
        }
        env["PYTHONPATH"] = str(self.skill_dir)
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            str(actual),
            action,
            "--run-dir",
            str(self.run),
            cwd=self.skill_dir,
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await process.communicate()
        except asyncio.CancelledError:
            process.kill()
            await process.wait()
            raise
        self.records.write(
            "workflow",
            action=action,
            returncode=process.returncode,
            stdout=stdout.decode(errors="replace"),
            stderr=stderr.decode(errors="replace"),
        )
        if process.returncode:
            raise RuntimeError(self.records.clean(stderr.decode(errors="replace")))
        if action == "init":
            self.query_hashes = {
                p.stem: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in (self.run / "queries").glob("*.sql")
            }
            self.request_text = (self.run / "request.json").read_text(encoding="utf-8")
        manifest = json.loads((self.run / "manifest.json").read_text(encoding="utf-8"))
        return {"run_dir": str(self.run), "manifest": manifest}

    async def collect_statistics(
        self, source: Literal["overview", "labelValueStats"]
    ) -> dict:
        """按本次 request.json 调用统计接口，完整原始 JSON 落盘。

        Args:
            source: overview 或 labelValueStats。
        """
        if source not in ("overview", "labelValueStats") or self.request_text is None:
            raise ValueError("先执行 init，再选择规定的统计接口")
        if (self.run / "request.json").read_text(encoding="utf-8") != self.request_text:
            raise ValueError("request.json 已改变，请新建任务")
        return await collect_statistics(
            self.settings.values,
            self.records,
            self.request_text,
            source,
            self.run / "raw",
        )

    def _export_query(self, query_name):
        sql_path = self.run / "queries" / f"{query_name}.sql"
        if query_name not in self.query_hashes:
            raise ValueError("只接受 init 生成的查询名称")
        sql = sql_path.read_bytes()
        if hashlib.sha256(sql).hexdigest() != self.query_hashes[query_name]:
            raise ValueError("生成 SQL 已修改，拒绝执行")
        target = self.run / "raw" / query_name / "part-0001.jsonl"
        if target.exists():
            return {"path": str(target), "reused": True}
        staging = target.with_suffix(".jsonl.tmp")
        count = 0
        try:
            with (
                connection(self.settings) as db,
                db.cursor() as cursor,
                staging.open("w", encoding="utf-8") as handle,
            ):
                cursor.execute(sql.decode("utf-8"))
                for row in cursor:
                    handle.write(
                        json.dumps(row, ensure_ascii=False, default=json_value) + "\n"
                    )
                    count += 1
            staging.replace(target)  # 完整读取成功才发布分片，空结果也保留空文件。
        except Exception:
            self.records.write(
                "sql_export_failed", query=query_name, partial_path=str(staging)
            )
            raise
        self.records.write("sql_export", query=query_name, rows=count, path=str(target))
        return {"path": str(target), "rows": count}

    async def export_query(self, query_name: str) -> dict:
        """完整导出 init 生成的一组 SQL；不接收任意 SQL，不截断材料行。

        Args:
            query_name: manifest.queries 中的 key，例如 tag-001、intent-low。
        """
        task = asyncio.create_task(asyncio.to_thread(self._export_query, query_name))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            # 线程不能强制杀死；等待只读导出清理连接，避免后台继续修改文件。
            await task
            raise

    async def aggregate_topics(self, topics: list[str]) -> dict:
        """按引用映射去重合计指定专题的通话数，不相加各专题样本数。

        Args:
            topics: 引用目录 topics 中的完整专题键，必须至少一个。
        """
        references = json.loads(
            (self.run / "model_inputs/引用目录.json").read_text(encoding="utf-8")
        )["topics"]
        if not topics or any(name not in references for name in topics):
            raise ValueError("请提供引用目录中存在的专题键")
        ids = {row["call_id"] for name in topics for row in references[name]}
        return {"topics": topics, "unique_calls": len(ids)}

    def registered(self):
        allow = PermissionDecision(
            behavior=PermissionBehavior.ALLOW, message="本次周报固定工具"
        )
        return [
            FunctionTool(func, name=name, permission=allow, is_concurrency_safe=False)
            for name, func in (
                ("ReadFile", self.read_file),
                ("RunWorkflow", self.run_workflow),
                ("CollectStatistics", self.collect_statistics),
                ("ExportQuery", self.export_query),
                ("AggregateTopics", self.aggregate_topics),
            )
        ]
