"""固定的工作流与取数入口；不接收 shell、运行目录或凭据参数。"""

import asyncio
import hashlib
import json
import logging
import os
import sys
from pathlib import Path
from types import SimpleNamespace

from agentscope.message import TextBlock, ToolResultState
from agentscope.permission import PermissionBehavior, PermissionDecision
from agentscope.tool import ToolBase, ToolChunk

from .boundary import BoundaryError
from .chapter_offload import CHAPTERS
from .data import Notices, aggregate, export_query
from .file_tools import failure
from .statistics import collect_statistics

logger = logging.getLogger(__name__)


def reject_links(directory):
    """复制 Skill 之前检查来源；不让 copytree 把外部链接展开进副本。"""
    directory = Path(directory)
    if directory.is_symlink():
        raise BoundaryError("Skill 来源不能是符号链接")
    for root, directories, files in os.walk(directory, followlinks=False):
        for name in directories + files:
            path = Path(root) / name
            if path.is_symlink() or (path.is_file() and path.stat().st_nlink > 1):
                raise BoundaryError("Skill 来源包含链接，未导入")


def fingerprint(directory):
    """摘要包含配置、脚本和资源；忽略 Python 自己生成的缓存。"""
    if not Path(directory).is_dir():
        raise BoundaryError("Skill 副本不存在")
    reject_links(directory)
    digest = hashlib.sha256()
    for path in sorted(Path(directory).rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        digest.update(path.relative_to(directory).as_posix().encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()


class FixedActions:
    """宿主绑定依赖；模型只能选择动作和现有查询/专题标识。"""

    def __init__(self, boundary, view, settings):
        self.boundary, self.view, self.settings = boundary, view, settings
        self.skill = boundary.root / boundary.skill
        self.run = boundary.root / "report"
        self.version = fingerprint(self.skill)

    def check(self):
        self.boundary.check_tree(self.skill)
        self.boundary.check_tree(self.run)
        if fingerprint(self.skill) != self.version:
            raise BoundaryError(
                "Skill 副本在本轮运行期间发生变化，请由宿主重新核对后重启"
            )

    def record_version(self, source):
        """仅追加宿主日志，不替换 Skill 或已有版本记录。"""
        path = self.boundary.root / "logs/skill_versions.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            source_hash = fingerprint(source)
        except BoundaryError:
            # 恢复使用当前副本，源目录缺失或不可导入不应触发自动替换。
            source_hash = None
        record = {
            "session_skill_sha256": self.version,
            "source_skill_sha256": source_hash,
        }
        with path.open("a", encoding="utf-8") as output:
            output.write(json.dumps(record) + "\n")

    async def prepare_data(self):
        """在模型装配前顺序准备材料；复用原件，失败或取消后不进入写作。"""
        self.check()
        manifest_path = self.run / "manifest.json"
        if not manifest_path.is_file():
            # 半初始化目录可能保留用户材料，不能覆盖后重新 init。
            if self.run.exists():
                raise BoundaryError(
                    "report 已存在但缺少 manifest.json，请先排查初始化状态"
                )
            logger.info("宿主数据准备：初始化 report")
            await self.workflow("init")

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        reused = manifest.get("status") == "prepared"
        if not reused:
            logger.info("宿主数据准备：采集统计接口")
            await self.data("collect")
            queries = manifest["queries"]
            for index, query in enumerate(queries, 1):
                logger.info(
                    "宿主数据准备：导出 %s/%s query=%s",
                    index,
                    len(queries),
                    query["key"],
                )
                # 复用现有 export：零行文件有效，取消须等待原子导出收尾。
                await self.data("export", query=query["key"])
            logger.info("宿主数据准备：生成 prepared")
            await self.workflow("prepare")

        # 只核对交接入口是否存在，不新增 count、业务复核或回执要求。
        # 已 prepared 时不重建，避免让已有报告重新变成 stale。
        required = (
            "prepared/统计.json",
            "prepared/02-标签统计分析.json",
            "prepared/03-用户洞察/索引.json",
            "prepared/05-话术分析/索引.json",
            "model_inputs/04-案例.json",
        )
        self.check()
        missing = [name for name in required if not (self.run / name).is_file()]
        # 新版把内部映射移到evidence；旧会话仍可使用原目录，不复制两份。
        if not any(
            (self.run / name).is_file()
            for name in ("evidence/引用目录.json", "model_inputs/引用目录.json")
        ):
            missing.append("evidence/引用目录.json")
        if missing:
            raise BoundaryError(f"prepared 材料缺失：{missing}")
        logger.info("宿主数据准备完成：reused=%s", reused)
        return {"status": "prepared", "reused": reused}

    async def workflow(self, action):
        if action not in {"init", "prepare", "render"}:
            raise BoundaryError("未知 workflow 动作")
        self.check()
        # 使用已有范围，init 不允许覆盖或混用现存报告。
        if action == "init" and self.run.exists():
            raise BoundaryError("report 已存在，请复用现有范围与文件，不要重复 init")
        if action != "init" and not (self.run / "manifest.json").is_file():
            raise BoundaryError("缺少 report/manifest.json，请先执行 init")
        environment = {
            "PATH": "/opt/homebrew/bin:" + os.defpath,
            "LANG": "en_US.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-I",
            "-B",
            str(self.skill / "scripts/workflow.py"),
            action,
            "--run-dir",
            str(self.run),
            cwd=self.skill,
            env=environment,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await process.communicate()
        except BaseException:
            if process.returncode is None:
                process.kill()
                await process.communicate()
            raise
        if process.returncode:
            # 完整宿主诊断写日志；模型只接收经过路径投影与脱敏的错误。
            logger.error(
                "workflow %s failed: %s", action, stderr.decode(errors="replace")
            )
            raise RuntimeError(self.view.text(stderr.decode(errors="replace")))
        self.boundary.check_tree(self.run)
        return {
            "action": action,
            "run_dir": "report",
            "output": self.view.text(stdout.decode(errors="replace")),
        }

    async def data(self, action, *, source="all", query=None, topics=None):
        if action not in {"collect", "export", "aggregate"}:
            raise BoundaryError("未知取数动作")
        if (
            (action != "collect" and source != "all")
            or (action != "export" and query is not None)
            or (action != "aggregate" and topics is not None)
        ):
            raise BoundaryError("参数与动作不对应")
        self.check()
        manifest = json.loads((self.run / "manifest.json").read_text())
        if action == "aggregate":
            if not topics:
                raise BoundaryError(
                    "aggregate 需要 topics；使用专题索引对应的目录/文件名，无需读取完整引用目录"
                )
            return aggregate(self.run, topics)
        # 所有联网参数来自已经解析的宿主配置，不重新信任模型或 CLI 参数。
        values = self.settings.values
        notices = Notices(values)
        if action == "export":
            if not query:
                raise BoundaryError(
                    "export 缺少 query；请读取 report/manifest.json 的 queries 字段"
                )
            if query not in {q["key"] for q in manifest["queries"]}:
                raise BoundaryError("query 不在 report/manifest.json 的 queries 字段中")
            if (
                Path(query).name != query
                or any(c in query for c in "/\\")
                or query in {".", ".."}
            ):
                raise BoundaryError("无效的查询 key")
            # 线程不能被取消；收尾必须等原子导出完成，避免恢复后两次导出
            # 争用同一个 .tmp 文件。连接与读取超时仍由既有配置控制。
            task = asyncio.create_task(
                asyncio.to_thread(
                    export_query,
                    self.run,
                    query,
                    SimpleNamespace(values=values, no_ssh=self.settings.no_ssh),
                )
            )
            try:
                result = await asyncio.shield(task)
            except asyncio.CancelledError:
                try:
                    await task
                except Exception:
                    logger.exception("取消导出时收尾失败")
                raise
            return self.view.project(result)
        if source not in {"all", "overview", "labelValueStats"}:
            raise BoundaryError("未知统计接口")
        request = (self.run / "request.json").read_text()
        return self.view.project(
            [
                await collect_statistics(
                    values, notices, request, item, self.run / "raw"
                )
                for item in (
                    ["overview", "labelValueStats"] if source == "all" else [source]
                )
            ]
        )


class ActionTool(ToolBase):
    """固定 schema 拒绝额外参数；不提供任意执行或路径覆盖入口。"""

    is_concurrency_safe = False
    is_read_only = False

    def __init__(
        self, actions, *, data=False, analysis_only=False, chapter_offloader=None
    ):
        """用同一个封装创建两种模型工具。

        actions：两个工具共用的宿主执行对象，绑定配置、Skill 和报告目录。
        data：构造时选择工具类型，不是模型调用参数；False 创建
            WeeklyWorkflow，True 创建 WeeklyData。
        analysis_only：宿主完成数据准备后收窄动作，只保留报告装配、章末
            卸载和专题去重合计；该标志本身不执行数据准备。
        chapter_offloader：Agent 装配时绑定的会话卸载器，不由模型提供。
        """
        super().__init__()
        self.actions, self.data_action = actions, data
        self.analysis_only = analysis_only
        self.chapter_offloader = chapter_offloader
        self.is_state_injected = not data
        if analysis_only:
            self.allowed_actions = (
                ["aggregate"] if data else ["render", "finish_chapter"]
            )
        else:
            # WeeklyData：collect 采集统计接口；export 按 manifest 查询 key
            # 导出数据；aggregate 对指定 topics 按 call_id 去重合计。
            # finish_chapter 只卸载已保存章节的工具结果，不运行 Skill 脚本。
            self.allowed_actions = (
                ["collect", "export", "aggregate"]
                if data
                else ["init", "prepare", "render", "finish_chapter"]
            )
        self.name = "WeeklyData" if data else "WeeklyWorkflow"
        self.description = (
            "Use fixed host data operations: collect statistics, export one manifest query, or aggregate referenced topics. Credentials and report directory are host-managed."
            if data
            else "Run init, prepare, render, or finish_chapter after saving a completed chapter. finish_chapter requires chapter (01-06), archives its long Read/Grep results and retains references without a model call. The host supplies all paths; no shell is accepted."
        )
        if analysis_only:
            self.description = (
                "Host preparation is complete. Only aggregate referenced topics "
                "by call_id; collection and export are unavailable."
                if data
                else "Host preparation is complete. Render written chapters or use "
                "finish_chapter with chapter (01-06) after finishing one chapter to "
                "archive its long Read/Grep results. Initialization and preparation "
                "are unavailable."
            )
        properties = {
            "action": {
                "type": "string",
                "enum": self.allowed_actions,
            }
        }
        if data:
            # 这些是模型可传的业务参数；凭据、SQL 和运行目录由宿主固定。
            # source 仅用于 collect，query 仅用于 export，topics 仅用于 aggregate。
            properties.update(
                {
                    "source": {
                        "type": "string",
                        "enum": ["all", "overview", "labelValueStats"],
                    },
                    "query": {
                        "type": "string",
                        "description": "Required for export: one key from report/manifest.json queries.",
                    },
                    "topics": {
                        "type": "array",
                        "minItems": 1,
                        "items": {"type": "string"},
                    },
                }
            )
            if analysis_only:
                # 分析模式不再采集或导出，因此也不向模型展示对应参数。
                del properties["source"]
                del properties["query"]
        else:
            properties["chapter"] = {
                "type": "string",
                "enum": list(CHAPTERS),
                "description": "Required only for finish_chapter: completed chapter number. Save the full chapter first, not just a draft or one topic.",
            }
        self.input_schema = {
            "type": "object",
            "properties": properties,
            "required": ["action"],
            "additionalProperties": False,
        }

    async def check_permissions(self, tool_input, context):
        return PermissionDecision(
            behavior=PermissionBehavior.ALLOW, message="只开放宿主固定周报操作"
        )

    async def call(self, action, _agent_state=None, **kwargs):
        try:
            # schema 外也检查；旧历史调用和直接调用不能绕过分析模式。
            if action not in self.allowed_actions:
                raise BoundaryError("当前模式不允许该动作")
            if self.analysis_only and self.data_action and set(kwargs) - {"topics"}:
                raise BoundaryError("分析模式只接受 aggregate 的 topics 参数")
            if self.data_action:
                if set(kwargs) - {"source", "query", "topics"}:
                    raise BoundaryError(
                        "不接受运行目录、配置路径、SQL 或命令等额外参数"
                    )
                result = await self.actions.data(action, **kwargs)
            elif action == "finish_chapter":
                if set(kwargs) != {"chapter"}:
                    raise BoundaryError("finish_chapter 仅接受必填参数 chapter")
                if self.chapter_offloader is None:
                    raise BoundaryError("尚未绑定章节卸载器，未修改上下文")
                self.actions.check()
                result = await self.chapter_offloader.finish(
                    kwargs["chapter"], _agent_state
                )
            else:
                if kwargs:
                    raise BoundaryError("该 workflow 动作不接受额外参数")
                result = await self.actions.workflow(action)
            return ToolChunk(
                content=[TextBlock(text=json.dumps(result, ensure_ascii=False))],
                state=ToolResultState.SUCCESS,
            )
        except Exception as exc:  # noqa: BLE001 - 工具边界统一脱敏；取消继续传播
            return failure(self.actions.view.text(str(exc)), "operation_failed")
